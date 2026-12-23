import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_companies.sh"

# A stand-in `links` package: logs each command, fails the one named in STUB_FAIL.
STUB = """
import os, sys
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "|" + os.environ.get("LINKS_DB", "") + "\\n")
sys.exit(1 if sys.argv[1] == os.environ.get("STUB_FAIL") else 0)
"""


def zip_name(day):
    return f"BasicCompanyDataAsOneFile-{day}.zip"


class RefreshCompaniesTests(unittest.TestCase):
    # REQ-NFR-001: the monthly real-data run (design section 8).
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
        self.work = self.dir / "work"
        self.work.mkdir()

    def run_script(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("LINKS_", "PYTHONPATH"))}
        env.update(STUB_LOG=str(self.dir / "log"), **extra)
        done = subprocess.run(
            ["bash", str(self.dir / "repo" / "scripts" / SCRIPT.name)],
            cwd=self.work, env=env, capture_output=True, text=True,
        )
        log = self.dir / "log"
        return done, log.read_text().splitlines() if log.exists() else []

    def add_zips(self, raw, *days):
        raw.mkdir(parents=True)
        for day in days:
            (raw / zip_name(day)).write_text("zip")

    # REQ-CON-035: links are rebuilt after the load, before stats.
    def test_downloads_loads_newest_links_and_shows_stats(self):
        self.add_zips(self.work / "data" / "raw", "2026-11-01", "2026-12-01", "2026-10-01")
        done, log = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(log, [
            "download companies|",
            f"load companies --file data/raw/{zip_name('2026-12-01')}|",
            "link suppliers|",
            "stats|",
        ])

    def test_honours_links_data_and_links_db(self):
        self.add_zips(self.work / "my raw", "2026-12-01")
        done, log = self.run_script(LINKS_DATA="my raw", LINKS_DB="x.duckdb")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(log[1], f"load companies --file my raw/{zip_name('2026-12-01')}|x.duckdb")

    def test_stops_at_the_first_failure(self):
        self.add_zips(self.work / "data" / "raw", "2026-12-01")
        for failing, ran in (("download", 1), ("load", 2), ("link", 3)):
            (self.dir / "log").unlink(missing_ok=True)
            done, log = self.run_script(STUB_FAIL=failing)
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual(len(log), ran)

    def test_no_zip_is_an_error(self):
        done, log = self.run_script()
        self.assertEqual(done.returncode, 1)
        self.assertIn("error: no BasicCompanyDataAsOneFile zip", done.stderr)
        self.assertEqual(len(log), 1)


if __name__ == "__main__":
    unittest.main()
