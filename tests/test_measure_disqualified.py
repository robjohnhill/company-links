"""scripts/measure_disqualified.py with small sizes and a fake command."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import measure_disqualified  # noqa: E402

from links.disqualified.cache import ResponseCache  # noqa: E402
from links.disqualified.parse import candidate_ids, officer_rows  # noqa: E402

# Records its arguments and environment; prints what a load would, plus a name
# that must never reach the script's own output.
FAKE = """
import json, os, sys
log, fail = sys.argv[1], sys.argv[2]
what = sys.argv[4]
with open(log, "a") as out:
    out.write(json.dumps({"args": sys.argv[3:], "data": os.environ["LINKS_DATA"],
                          "key": os.environ["COMPANIES_HOUSE_API_KEY"]}) + "\\n")
print("SECRET NAME")
print("SECRET NAME", file=sys.stderr)
if fail == what:
    sys.exit(3)
if fail != "silent":
    print({"officers": "loaded 7 officers for 3 companies, not found 0",
           "disqualifications": "searched 7 names, found 1 disqualified officers,"
           " possible matches 1, truncated searches 0, not found 0"}[what])
"""


class MeasureDisqualifiedTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()
        self.log = self.dir / "log"
        self.fake = self.dir / "fake.py"
        self.fake.write_text(FAKE)
        self.parent = self.dir / "data"

    def run_script(self, fail="none", **options):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = measure_disqualified.main(
                ["--officers", "7"], companies=3, parent=self.parent,
                command=[sys.executable, str(self.fake), str(self.log), fail],
                **options)
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def cache(self, raw):
        return ResponseCache(raw, measure_disqualified.BASE_URL, 30,
                             datetime.now(timezone.utc))

    # REQ-NFR-004
    def test_runs_both_loads_and_prints_counts_only(self):
        with mock.patch.dict(os.environ, {"COMPANIES_HOUSE_API_KEY": "real"}):
            code, out, err = self.run_script()
            self.assertEqual("real", os.environ["COMPANIES_HOUSE_API_KEY"])
        self.assertEqual((0, ""), (code, err))
        self.assertNotIn("SECRET", out)
        for line in out.splitlines():
            self.assertRegex(line, r"^[a-z ]+: [0-9.]+( MB)?$")
        for line in ("officers: 7", "companies: 3", "officers loaded: 7",
                     "names searched: 7", "possible matches: 1"):
            self.assertIn(line, out.splitlines())
        first, second = self.calls()
        self.assertEqual(["load", "officers"], first["args"][:2])
        self.assertEqual(["load", "disqualifications"], second["args"][:2])
        for call in (first, second):
            self.assertIn("http://127.0.0.1:9", call["args"])
            self.assertEqual("test-key-0000", call["key"])
            self.assertTrue(call["data"].startswith(str(self.parent)))
        self.assertEqual([], list(self.parent.iterdir()))

    # REQ-NFR-004
    def test_a_failed_load_exits_1_and_stops(self):
        for what, runs in (("officers", 1), ("disqualifications", 2)):
            with self.subTest(what):
                self.log.unlink(missing_ok=True)
                code, out, err = self.run_script(fail=what)
                self.assertEqual(1, code)
                self.assertEqual(f"error: load {what} failed with exit code 3\n", err)
                self.assertNotIn("SECRET", out)
                self.assertEqual(runs, len(self.calls()))

    # REQ-NFR-004
    def test_a_load_without_counts_exits_1(self):
        code, _, err = self.run_script(fail="silent")
        self.assertEqual(1, code)
        self.assertIn("load officers reported no counts", err)

    # REQ-NFR-004
    def test_time_limit_applies_to_the_total(self):
        with mock.patch.object(measure_disqualified, "run_load") as run:
            run.side_effect = [
                (0, "loaded 7 officers for 3 companies, not found 0\n", 6.0, 1),
                (0, "searched 7 names, found 0 disqualified officers, possible"
                    " matches 0, truncated searches 0, not found 0\n", 4.0, 1)]
            code, out, err = self.run_script(time_limit=10)
        self.assertEqual(1, code)
        self.assertIn("seconds in total: 10.0", out)
        self.assertEqual("error: time limit of 10 s reached\n", err)

    # REQ-NFR-004
    def test_memory_limit_exits_1(self):
        code, _, err = self.run_script(memory_limit=1)
        self.assertEqual(1, code)
        self.assertIn("memory limit", err)

    # REQ-NFR-004
    def test_every_response_is_cached(self):
        raw = self.dir / "raw"
        measure_disqualified.make_cache(raw, 250, 2)  # more than one page each
        cache = self.cache(raw)
        rows = []
        for number in ("TS000001", "TS000002"):
            for start in (0, 100):
                entry = cache.get("officers", number, start)
                self.assertEqual(125, entry.body["total_results"])
                rows += officer_rows(number, entry.body, entry.cached_at)[0]
        self.assertEqual(250, len({row.name_key for row in rows}))
        found = []
        for row in rows:
            page = cache.get("search", row.name_key).body
            for identifier in candidate_ids(
                    page, {(row.birth_month, row.birth_year)}):
                self.assertIsNotNone(cache.get("details", identifier))
                found.append(identifier)
        self.assertEqual(["DQ100", "DQ200"], found)

    # REQ-NFR-004
    def test_companies_without_officers_and_the_database(self):
        raw = self.dir / "raw"
        measure_disqualified.make_cache(raw, 1, 2)
        self.assertEqual(
            [], self.cache(raw).get("officers", "TS000002").body["items"])
        database = self.dir / "links.duckdb"
        measure_disqualified.make_companies(database, 5)
        con = duckdb.connect(str(database), read_only=True)
        try:
            self.assertEqual((5,), con.execute(
                "SELECT count(*) FROM supplier_company_links"
                " JOIN companies USING (company_number)").fetchone())
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
