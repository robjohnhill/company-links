import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_contracts.sh"

# A stand-in `links` package: logs each command, fails the one named in STUB_FAIL.
STUB = """
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "|" + os.environ.get("LINKS_DB", "") + "\\n")
sys.exit(1 if sys.argv[1] == os.environ.get("STUB_FAIL") else 0)
"""


class RefreshContractsTests(unittest.TestCase):
    # REQ-CON-026: the real-data contracts run ends with stats (design section 8).
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        # A copy of the script beside a stub package, so it runs the stub.
        (self.dir / "repo" / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, self.dir / "repo" / "scripts")
        package = self.dir / "repo" / "src" / "links"
        package.mkdir(parents=True)
        (package / "__main__.py").write_text(STUB)
        (package / "__init__.py").write_text("")

    def run_script(self, *args, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LINKS_", "PYTHONPATH"))}
        env.update(STUB_LOG=str(self.dir / "log"), **extra)
        done = subprocess.run(
            ["bash", str(self.dir / "repo" / "scripts" / SCRIPT.name), *args],
            cwd=self.dir, env=env, capture_output=True, text=True,
        )
        log = self.dir / "log"
        return done, log.read_text().splitlines() if log.exists() else []

    def test_loads_the_range_and_shows_stats(self):
        done, log = self.run_script("2026-12-01", "2026-12-31")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(log, [
            "load contracts --from 2026-12-01 --to 2026-12-31|",
            "stats|",
        ])

    def test_honours_links_db(self):
        done, log = self.run_script("2026-12-01", "2026-12-31", LINKS_DB="x.duckdb")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line.split("|")[1] for line in log], ["x.duckdb"] * 2)

    def test_stops_at_the_first_failure(self):
        done, log = self.run_script("2026-12-01", "2026-12-31", STUB_FAIL="load")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(len(log), 1)

    def test_wrong_argument_count_prints_usage_and_exits_2(self):
        for args in ((), ("2026-12-01",), ("2026-12-01", "2026-12-31", "extra")):
            done, log = self.run_script(*args)
            self.assertEqual(done.returncode, 2)
            self.assertIn("usage: bash scripts/refresh_contracts.sh", done.stderr)
            self.assertEqual(log, [])


if __name__ == "__main__":
    unittest.main()
