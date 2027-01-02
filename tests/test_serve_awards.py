import contextlib
import importlib.util
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

_SPEC = importlib.util.spec_from_file_location(
    "serve_awards", Path(__file__).resolve().parent.parent / "scripts" / "serve_awards.py"
)
serve_awards = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(serve_awards)


def company(n):
    values = serve_awards.row(n)
    columns = {name.strip(): i for i, name in enumerate(serve_awards.HEADER)}
    return {key: values[columns[column]] for key, column in (
        ("number", "CompanyNumber"), ("name", "CompanyName"),
        ("status", "CompanyStatus"), ("postcode", "RegAddress.PostCode"))}


class ServeAwardsTests(unittest.TestCase):
    def serve(self, awards, companies):
        server = serve_awards.make_server(awards, companies)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        # Cleanups run last first: shutdown, join, close.
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return serve_awards.base_url(server)

    def fetch(self, url):
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.read()

    def walk(self, base, path=serve_awards.SEARCH_PATH):
        url = base + path + "?stages=award"
        bodies = []
        while url:
            bodies.append(self.fetch(url))
            link = json.loads(bodies[-1]).get("links", {}).get("next")
            url = urljoin(url, link) if link else None
            if url:
                self.assertTrue(url.startswith(base + "/"))
        return bodies

    # REQ-NFR-003
    def test_awards_are_served_in_pages_of_100(self):
        pages = [json.loads(body) for body in self.walk(self.serve(250, 1000))]
        self.assertEqual([len(p["releases"]) for p in pages], [100, 100, 50])
        self.assertNotIn("links", pages[-1])
        ids = [(r["ocid"], r["awards"][0]["id"]) for p in pages for r in p["releases"]]
        self.assertEqual(len(set(ids)), 250)

    # REQ-NFR-003
    def test_full_last_page_and_empty_result(self):
        self.assertEqual(len(self.walk(self.serve(200, 10))), 2)
        self.assertEqual([json.loads(b) for b in self.walk(self.serve(0, 10))],
                         [{"releases": []}])

    # REQ-NFR-003
    def test_output_is_repeatable(self):
        first = self.walk(self.serve(150, 500))
        self.assertEqual(first, self.walk(self.serve(150, 500)))

    # REQ-NFR-003: every link method and unmatched occur, whatever the snapshot size.
    def test_every_link_method_occurs_in_the_data(self):
        for companies in (1, 8, 9, 1000):
            snapshot = [company(n) for n in range(1, companies + 1)]
            by_number = {c["number"]: c for c in snapshot}
            by_name = {c["name"]: c for c in snapshot}
            seen = {"company_number": 0, "name_postcode": 0, "name": 0, "unmatched": 0}
            for i in range(1, 401):
                release = serve_awards.release(i, companies)
                party = release["parties"][0]
                self.assertEqual(release["awards"][0]["suppliers"],
                                 [{"id": party["id"], "name": party["name"]}])
                match = by_name.get(party["name"])
                if "identifier" in party:
                    self.assertEqual(party["identifier"]["scheme"], "GB-COH")
                    self.assertIn(party["identifier"]["id"], by_number)
                    seen["company_number"] += 1
                elif match is None:
                    seen["unmatched"] += 1
                elif "address" in party:
                    self.assertTrue(party["address"]["streetAddress"].endswith(
                        ", " + match["postcode"]))
                    seen["name_postcode"] += 1
                else:
                    self.assertTrue(match["status"].startswith("Active"))
                    seen["name"] += 1
            self.assertEqual(set(seen.values()), {100}, companies)

    def test_postcodes_are_only_at_the_end_of_the_street_address(self):
        # REQ-CON-042, REQ-NFR-003: as the real service does, no `postalCode`.
        by_name = {c["name"]: c["postcode"] for c in map(company, range(1, 1001))}
        for i in range(1, 401):
            party = serve_awards.release(i, 1000)["parties"][0]
            if i % 4 not in (0, 2):
                self.assertNotIn("address", party)
                continue
            # 2: the postcode of the supplier's company; 0: one no company has.
            postcode = by_name[party["name"]] if i % 4 == 2 else "ZZ1 1ZZ"
            self.assertEqual(party["address"], {
                "streetAddress": f"{i} Invented Street, Exampletown, {postcode}"})

    # REQ-NFR-007
    def test_tender_awards_are_served_in_pages_of_100_with_relative_next(self):
        path = serve_awards.TENDERS_PATH
        self.assertEqual(path, "/api/1.0/ocdsReleasePackages")
        bodies = self.walk(self.serve(250, 1000), path)
        pages = [json.loads(body) for body in bodies]
        self.assertEqual([len(p["releases"]) for p in pages], [100, 100, 50])
        self.assertEqual(pages[0]["links"]["next"], path + "?cursor=2")
        self.assertNotIn("links", pages[-1])
        releases = [r for p in pages for r in p["releases"]]
        self.assertEqual(len({r["ocid"] for r in releases}), 250)
        for release in releases:
            [award], [contract] = release["awards"], release["contracts"]
            self.assertEqual(contract["awardID"], award["id"])
            self.assertEqual(contract["value"]["currency"], "GBP")
            self.assertIn("dateSigned", contract)
        self.assertEqual(bodies, self.walk(self.serve(250, 1000), path))

    # REQ-NFR-007
    def test_tender_suppliers_are_in_five_equal_parts(self):
        snapshot = [company(n) for n in range(1, 1001)]
        numbers = {c["number"] for c in snapshot}
        by_name = {c["name"]: c for c in snapshot}
        seen = {"company_number": 0, "name_postcode": 0, "name": 0,
                "unmatched": 0, "unlabelled": 0}
        for i in range(1, 501):
            release = serve_awards.tender_release(i, 1000)
            [party] = release["parties"]
            self.assertEqual(release["awards"][0]["suppliers"],
                             [{"id": party["id"], "name": party["name"]}])
            identifier = party.get("identifier")
            if identifier and "scheme" not in identifier:
                self.assertRegex(identifier["id"], r"\A[A-Z]{2}\d{6}\Z")
                self.assertNotIn(identifier["id"], numbers)
                self.assertNotIn(party["name"], by_name)
                seen["unlabelled"] += 1
            elif identifier:
                self.assertIn(identifier["id"], numbers)
                seen["company_number"] += 1
            elif party["name"] not in by_name:
                seen["unmatched"] += 1
            elif "address" in party:
                seen["name_postcode"] += 1
            else:
                seen["name"] += 1
        self.assertEqual(set(seen.values()), {100}, seen)

    def test_unknown_path_and_page_are_404(self):
        base = self.serve(10, 10)
        for path in ("/other", serve_awards.SEARCH_PATH + "?cursor=2",
                     serve_awards.SEARCH_PATH + "?cursor=x"):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                self.fetch(base + path)
            self.assertEqual(raised.exception.code, 404)
            raised.exception.close()

    def test_main_prints_the_base_url_and_stops_on_ctrl_c(self):
        out = io.StringIO()
        with mock.patch.object(serve_awards.ThreadingHTTPServer, "serve_forever",
                               side_effect=KeyboardInterrupt), \
                contextlib.redirect_stdout(out):
            code = serve_awards.main(["--awards", "5", "--port", "0"])
        self.assertEqual(code, 0)
        self.assertRegex(out.getvalue(), r"\Ahttp://127\.0\.0\.1:[1-9]\d*\n\Z")

    def test_bad_arguments_exit_2(self):
        for argv in ([], ["--awards", "-1"], ["--awards", "1", "--companies", "0"],
                     ["--awards", "1", "--port", "70000"]):
            with contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as raised:
                serve_awards.main(argv)
            self.assertEqual(raised.exception.code, 2, argv)


if __name__ == "__main__":
    unittest.main()
