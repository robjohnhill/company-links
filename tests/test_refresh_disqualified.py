import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_disqualified.sh"

# A stand-in `links` package: logs each command, fails the one named in STUB_FAIL.
STUB = """
import os, sys
command = " ".join(sys.argv[1:])
with open(os.environ["STUB_LOG"], "a") as log:
    log.write("|".join([command, os.environ.get("LINKS_DB", ""),
                        os.environ.get("LINKS_DATA", "")]) + "\\n")
sys.exit(1 if command == os.environ.get("STUB_FAIL") else 0)
"""

COMMANDS = [
    "load officers",
    "load disqualifications",
    "report disqualified --out reports",
    "stats",
]


class RefreshDisqualifiedTests(unittest.TestCase):
    # REQ-DISQ-019, REQ-DISQ-027, REQ-DISQ-043: the real-data run of both loads
    # and the report (design section 8).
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

    def commands(self, log):
        return [line.split("|")[0] for line in log]

    def test_runs_the_four_commands_in_order_with_default_out_dir(self):
        done, log = self.run_script()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.commands(log), COMMANDS)

    def test_passes_the_out_dir_to_the_report(self):
        done, log = self.run_script("my reports")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.commands(log)[2], "report disqualified --out my reports")

    def test_honours_links_db_and_links_data(self):
        done, log = self.run_script(LINKS_DB="x.duckdb", LINKS_DATA="cache")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line.split("|")[1:] for line in log], [["x.duckdb", "cache"]] * 4)

    def test_stops_at_the_first_failure(self):
        for index, command in enumerate(COMMANDS):
            (self.dir / "log").unlink(missing_ok=True)
            done, log = self.run_script(STUB_FAIL=command)
            self.assertNotEqual(done.returncode, 0, command)
            self.assertEqual(self.commands(log), COMMANDS[: index + 1])

    def test_more_than_one_argument_prints_usage_and_exits_2(self):
        done, log = self.run_script("out", "extra")
        self.assertEqual(done.returncode, 2)
        self.assertIn("usage: bash scripts/refresh_disqualified.sh", done.stderr)
        self.assertEqual(log, [])


if __name__ == "__main__":
    unittest.main()
