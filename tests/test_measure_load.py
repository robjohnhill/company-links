import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "measure_load", Path(__file__).resolve().parent.parent / "scripts" / "measure_load.py"
)
measure_load = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(measure_load)

# Stands in for `python -m links`; records its arguments in a file beside the stub.
STUB = """
import pathlib, sys
pathlib.Path(__file__).with_name("args.txt").write_text("\\n".join(sys.argv[1:]))
pathlib.Path(sys.argv[sys.argv.index("--db") + 1]).write_text("db")
print("SECRET NAME LTD")
print("error: SECRET DETAIL", file=sys.stderr)
{body}
"""
OK = 'print("loaded 12 rows, rejected 3 rows")'


@unittest.skipUnless(sys.platform == "linux", "peak memory is measured on Linux")
class MeasureLoadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.file = self.dir / "snap-2026-01-01.csv"
        self.file.write_text("data")

    def measure(self, body=OK, **limits):
        stub = self.dir / "stub.py"
        stub.write_text(STUB.format(body=body))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = measure_load.main(
                ["--file", str(self.file)], command=[sys.executable, str(stub)], **limits
            )
        self.assertNotIn("SECRET", out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    # REQ-NFR-001, REQ-NFR-002
    def test_success_prints_only_counts_and_measurements(self):
        code, out, err = self.measure()
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(
            out,
            r"\Arows loaded: 12\nrows rejected: 3\nseconds: \d+\.\d\n"
            r"peak resident memory: [1-9]\d* MB\n\Z",
        )
        args = (self.dir / "args.txt").read_text().split("\n")
        self.assertEqual(args[:4], ["load", "companies", "--file", str(self.file)])
        database = Path(args[args.index("--db") + 1])
        self.assertEqual(database.parent.parent, self.dir)
        self.assertFalse(database.parent.exists(), "temporary database not removed")

    # REQ-NFR-001, REQ-NFR-002
    def test_failed_load_exits_1(self):
        code, out, err = self.measure(body="sys.exit(7)")
        self.assertEqual(code, 1)
        self.assertIn("load failed with exit code 7", err)
        self.assertNotIn("rows", out)

    # REQ-CH-030
    def test_repaired_count_is_accepted_and_printed(self):
        code, out, err = self.measure(
            body='print("loaded 12 rows, rejected 3 rows, 2 repaired")')
        self.assertEqual((code, err), (0, ""))
        self.assertIn("rows rejected: 3\nrows repaired: 2\nseconds: ", out)

    def test_success_without_counts_exits_1(self):
        code, _, err = self.measure(body="")
        self.assertEqual(code, 1)
        self.assertIn("no row counts", err)

    # REQ-NFR-001
    def test_time_limit_exits_1(self):
        code, _, err = self.measure(body="import time; time.sleep(0.3)\n" + OK, time_limit=0.2)
        self.assertEqual(code, 1)
        self.assertIn("time limit", err)

    # REQ-NFR-002
    def test_memory_limit_exits_1(self):
        body = "block = b'x' * (200 * 10**6)\n" + OK
        code, _, err = self.measure(body=body, memory_limit=150 * 10**6)
        self.assertEqual(code, 1)
        self.assertIn("memory limit", err)

    # REQ-NFR-001, REQ-NFR-002: the limits the script applies by default.
    def test_default_limits(self):
        self.assertEqual(measure_load.TIME_LIMIT_SECONDS, 600)
        self.assertEqual(measure_load.MEMORY_LIMIT_BYTES, 4 * 10**9)

    def test_missing_file_exits_1(self):
        self.file.unlink()
        code, out, err = self.measure()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("file not found", err)
        self.assertFalse((self.dir / "args.txt").exists())


if __name__ == "__main__":
    unittest.main()
