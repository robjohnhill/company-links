import json
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

from links.errors import LinksError
from links.loaders.find_tender import fetch_releases
from links.loaders.ocds import fetch_pages

PACKAGES = "/api/1.0/ocdsReleasePackages"
SECRET = "INVENTED-SECRET-VALUE"


def _page(*ids, next_url=None) -> bytes:
    page = {"releases": [{"ocid": i} for i in ids]}
    if next_url is not None:
        page["links"] = {"next": next_url}
    return json.dumps(page).encode()


class FetchTest(unittest.TestCase):
    def setUp(self):
        # Served in order: (status, body, extra headers)
        self.replies: list[tuple[int, bytes, dict]] = []
        self.requests: list[str] = []
        self.sleeps: list[float] = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                test.requests.append(self.path)
                status, body, headers = (
                    test.replies.pop(0) if test.replies else (404, b"", {})
                )
                self.send_response(status)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def reply(self, body=b"", status=200, **headers):
        self.replies.append(
            (status, body, {k.replace("_", "-"): v for k, v in headers.items()})
        )

    def fetch(self, base=None):
        return list(
            fetch_releases(
                base or self.base,
                date(2026, 12, 1),
                date(2026, 12, 7),
                sleep=self.sleeps.append,
            )
        )

    def fails(self, message):
        """The load fails with exactly this fixed text and nothing chained."""
        with self.assertRaises(LinksError) as caught:
            self.fetch()
        error = caught.exception
        self.assertEqual(str(error), message)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)

    # REQ-FTS-001, REQ-FTS-002
    def test_requests_the_date_range_under_the_base_url(self):
        for base in (self.base, self.base + "/"):
            with self.subTest(base=base):
                self.requests.clear()
                self.reply(_page("a"))
                self.assertEqual(self.fetch(base), [{"ocid": "a"}])
                parts = urlsplit(self.requests[0])
                self.assertEqual(parts.path, PACKAGES)
                self.assertEqual(
                    parse_qsl(parts.query),
                    [
                        ("updatedFrom", "2026-12-01T00:00:00"),
                        ("updatedTo", "2026-12-07T23:59:59"),
                        ("stages", "award"),
                        ("limit", "100"),
                    ],
                )
                self.assertIn("T00%3A00%3A00", parts.query)

    # REQ-FTS-003
    def test_follows_next_links_to_the_end(self):
        self.reply(_page("a", next_url=f"{self.base}{PACKAGES}?cursor=2"))
        self.reply(_page("b", next_url="?cursor=3"))
        self.reply(_page("c"))
        self.assertEqual([r["ocid"] for r in self.fetch()], ["a", "b", "c"])
        self.assertEqual(
            self.requests[1:], [f"{PACKAGES}?cursor=2", f"{PACKAGES}?cursor=3"]
        )

    # REQ-FTS-004, REQ-FTS-021
    def test_next_page_on_another_server_is_not_requested(self):
        for url in (
            f"https://127.0.0.1:{self.port}/{SECRET}",
            f"http://localhost:{self.port}/{SECRET}",
            f"http://127.0.0.1:1/{SECRET}",
            f"http://127.0.0.1:{SECRET}/x",
        ):
            with self.subTest(url=url):
                self.requests.clear()
                self.reply(_page("a", next_url=url))
                self.fails("next page is on another server")
                self.assertEqual(len(self.requests), 1)

    # REQ-FTS-004: the origin is that of the base URL, not of the first page
    def test_fetch_pages_compares_next_with_the_base_url(self):
        self.reply(_page("a", next_url="?cursor=2"))
        pages = fetch_pages(f"{self.base}/x", "http://other.invalid")
        self.assertEqual(next(pages), {"ocid": "a"})
        with self.assertRaisesRegex(LinksError, "^next page is on another server$"):
            next(pages)
        self.assertEqual(len(self.requests), 1)

    # REQ-FTS-003, REQ-FTS-007, REQ-FTS-021
    def test_repeated_next_page_fails(self):
        self.reply(_page("a", next_url=f"?cursor={SECRET}"))
        self.reply(_page("b", next_url=f"?cursor={SECRET}"))
        self.fails("next page repeats an earlier page")
        self.assertEqual(len(self.requests), 2)

    # REQ-FTS-005
    def test_next_page_is_requested_only_after_the_previous_one_is_consumed(self):
        self.reply(_page("a", next_url="?cursor=2"))
        self.reply(_page("b"))
        releases = fetch_releases(self.base, date(2026, 12, 1), date(2026, 12, 1))
        self.assertEqual(self.requests, [])
        next(releases)
        self.assertEqual(len(self.requests), 1)
        next(releases)
        self.assertEqual(len(self.requests), 2)

    # REQ-FTS-006
    def test_retry_after_is_used_where_longer(self):
        self.reply(status=429, Retry_After="30")
        self.reply(status=503, Retry_After="1")
        self.reply(status=500)
        self.reply(status=429, Retry_After="9")
        self.reply(_page("a"))
        self.assertEqual(self.fetch(), [{"ocid": "a"}])
        self.assertEqual(self.sleeps, [30, 2, 4, 9])
        self.assertEqual(len(set(self.requests)), 1)

    # REQ-FTS-006, REQ-FTS-007, REQ-FTS-021
    def test_gives_up_after_five_attempts(self):
        for _ in range(6):
            self.reply(SECRET.encode(), 503)
        self.fails("request failed with HTTP 503")
        self.assertEqual(len(self.requests), 5)
        self.assertEqual(self.sleeps, [1, 2, 4, 8])

    # REQ-FTS-007, REQ-FTS-021
    def test_other_statuses_fail_without_retry(self):
        for status in (201, 302, 400, 404):
            with self.subTest(status=status):
                self.requests.clear()
                self.reply(SECRET.encode(), status, Location=f"/{SECRET}")
                self.fails(f"request failed with HTTP {status}")
                self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sleeps, [])

    # REQ-FTS-007, REQ-FTS-021
    def test_response_that_is_not_a_release_package(self):
        for body in (SECRET, "{}", json.dumps({"releases": [SECRET]})):
            with self.subTest(body=body):
                self.reply(body.encode())
                self.fails("response is not a release package")

    # REQ-FTS-007, REQ-FTS-021
    def test_cut_off_body(self):
        self.reply(SECRET.encode(), Content_Length="1000")
        self.fails("cannot read from the search service")


if __name__ == "__main__":
    unittest.main()
