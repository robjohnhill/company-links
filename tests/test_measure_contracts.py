import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import duckdb

_SPEC = importlib.util.spec_from_file_location(
    "measure_contracts",
    Path(__file__).resolve().parent.parent / "scripts" / "measure_contracts.py",
)
measure_contracts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(measure_contracts)

# Stands in for `python -m links`: fetches the first page, writes to the database
# it was given and records what it saw in a file beside the stub.
STUB = """
import json, pathlib, sys, urllib.request
import duckdb
argv = sys.argv[1:]
paths = {"contracts": "/Published/Notices/OCDS/Search",
         "tenders": "/api/1.0/ocdsReleasePackages"}
url = argv[argv.index("--base-url") + 1] + paths[argv[1]]
with urllib.request.urlopen(url, timeout=10) as response:
    page = json.load(response)["releases"]
con = duckdb.connect(argv[argv.index("--db") + 1])
con.execute("CREATE TABLE written (x INTEGER)")
con.close()
seen = pathlib.Path(__file__).with_name("seen.json")
seen.write_text(json.dumps(dict(argv=argv, releases=len(page),
                               tenders="contracts" in page[0])))
print("SECRET NAME LTD")
print("error: SECRET DETAIL", file=sys.stderr)
"""
OK = 'print("loaded 250 awards, 249 suppliers, rejected 1 awards")'
TENDERS_OK = ('print("loaded 248 awards, 247 suppliers, rejected 2 awards, '
              'republished 3 awards")')


@unittest.skipUnless(sys.platform == "linux", "peak memory is measured on Linux")
class MeasureContractsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.db = self.dir / "links.duckdb"
        con = duckdb.connect(str(self.db))
        con.execute("CREATE TABLE companies AS SELECT range AS n FROM range(7)")
        con.close()

    def measure(self, body=OK, feed=None, **limits):
        stub = self.dir / "stub.py"
        stub.write_text(STUB + body)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = measure_contracts.main(
                ["--db", str(self.db), "--awards", "250",
                 *(["--feed", feed] if feed else [])],
                command=[sys.executable, str(stub)], **limits
            )
        self.assertNotIn("SECRET", out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def seen(self):
        return json.loads((self.dir / "seen.json").read_text())

    # REQ-NFR-003
    def test_success_prints_only_counts_and_measurements(self):
        code, out, err = self.measure()
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(
            out,
            r"\Acompanies: 7\nawards loaded: 250\nsuppliers loaded: 249\n"
            r"awards rejected: 1\nseconds: \d+\.\d\n"
            r"peak resident memory: [1-9]\d* MB\n\Z",
        )
        self.assertEqual(self.seen()["argv"][:6],
                         ["load", "contracts", "--from", "2026-01-01",
                          "--to", "2026-01-31"])
        self.assertEqual(self.seen()["releases"], 100)

    # REQ-NFR-007
    def test_tenders_feed_loads_tenders_and_prints_republished(self):
        code, out, err = self.measure(body=TENDERS_OK, feed="tenders")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(
            out,
            r"\Acompanies: 7\nawards loaded: 248\nsuppliers loaded: 247\n"
            r"awards rejected: 2\nawards republished: 3\nseconds: \d+\.\d\n"
            r"peak resident memory: [1-9]\d* MB\n\Z",
        )
        self.assertEqual(self.seen()["argv"][:6],
                         ["load", "tenders", "--from", "2026-01-01",
                          "--to", "2026-01-31"])
        self.assertEqual(self.seen()["releases"], 100)
        self.assertTrue(self.seen()["tenders"], "not Find a Tender releases")

    # REQ-NFR-007
    def test_contracts_feed_can_be_named(self):
        self.assertEqual(self.measure(feed="contracts")[0], 0)
        self.assertEqual(self.seen()["argv"][1], "contracts")
        self.assertFalse(self.seen()["tenders"])

    # REQ-NFR-007
    def test_tenders_line_without_republished_is_no_counts(self):
        code, out, err = self.measure(feed="tenders")
        self.assertEqual(code, 1)
        self.assertIn("no counts", err)
        self.assertNotIn("awards", out)

    # REQ-NFR-007
    def test_tenders_limits_are_the_same(self):
        body = "import time; time.sleep(0.3)\n" + TENDERS_OK
        code, _, err = self.measure(body=body, feed="tenders", time_limit=0.2)
        self.assertEqual(code, 1)
        self.assertIn("time limit", err)

    # REQ-NFR-007
    def test_unknown_feed_is_refused(self):
        with self.assertRaises(SystemExit) as raised:
            self.measure(feed="officers")
        self.assertEqual(raised.exception.code, 2)
        self.assertFalse((self.dir / "seen.json").exists())

    # REQ-NFR-003
    def test_source_database_is_unchanged_and_the_copy_removed(self):
        before = self.db.read_bytes()
        self.assertEqual(self.measure()[0], 0)
        argv = self.seen()["argv"]
        copy = Path(argv[argv.index("--db") + 1])
        self.assertEqual(copy.parent.parent, self.dir)
        self.assertFalse(copy.parent.exists(), "temporary database not removed")
        self.assertEqual(self.db.read_bytes(), before)

    # REQ-NFR-003
    def test_failed_load_exits_1(self):
        code, out, err = self.measure(body="sys.exit(7)")
        self.assertEqual(code, 1)
        self.assertIn("load failed with exit code 7", err)
        self.assertNotIn("awards", out)

    # REQ-NFR-003
    def test_success_without_counts_exits_1(self):
        code, _, err = self.measure(body="")
        self.assertEqual(code, 1)
        self.assertIn("no counts", err)

    # REQ-NFR-003
    def test_time_limit_exits_1(self):
        code, _, err = self.measure(body="import time; time.sleep(0.3)\n" + OK,
                                    time_limit=0.2)
        self.assertEqual(code, 1)
        self.assertIn("time limit", err)

    # REQ-NFR-003
    def test_memory_limit_exits_1(self):
        body = "block = b'x' * (300 * 10**6)\n" + OK
        code, _, err = self.measure(body=body, memory_limit=250 * 10**6)
        self.assertEqual(code, 1)
        self.assertIn("memory limit", err)

    # REQ-NFR-003: the limits the script applies by default.
    def test_default_limits(self):
        self.assertEqual(measure_contracts.TIME_LIMIT_SECONDS, 120)
        self.assertEqual(measure_contracts.MEMORY_LIMIT_BYTES, 4 * 10**9)

    def test_database_without_companies_exits_1(self):
        for content in (None, b"not a database"):
            self.db.unlink()
            if content is None:
                duckdb.connect(str(self.db)).close()
            else:
                self.db.write_bytes(content)
            code, out, err = self.measure()
            self.assertEqual((code, out), (1, ""))
            self.assertIn("no companies loaded", err)
            self.assertFalse((self.dir / "seen.json").exists())

    def test_missing_database_exits_1(self):
        self.db.unlink()
        code, out, err = self.measure()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("database not found", err)
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main()
