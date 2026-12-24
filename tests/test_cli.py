import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import duckdb

from links import __version__
from links.__main__ import main
from links.errors import LinksError


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LINKS_DB", None)
        os.environ.pop("LINKS_DATA", None)

    def fake(self, module, function, **kwargs):
        """Stand in for a module's function, whether or not it is built yet."""
        func = mock.Mock(**kwargs)
        fake_module = types.ModuleType(module)
        setattr(fake_module, function, func)
        patcher = mock.patch.dict(sys.modules, {module: fake_module})
        patcher.start()
        self.addCleanup(patcher.stop)
        return func

    def test_version(self):
        code, out, _ = run("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"links {__version__}")

    def test_help_without_a_command(self):
        for args, expected in (((), 0), (("db",), 2), (("download",), 2), (("load",), 2)):
            with self.subTest(args=args):
                code, out, _ = run(*args)
                self.assertEqual(code, expected)
                self.assertIn("usage: links", out)

    def test_usage_errors_exit_2(self):
        for args in (("nonsense",), ("load", "companies"), ("stats", "--bogus")):
            with self.subTest(args=args):
                self.assertEqual(run(*args)[0], 2)

    # REQ-CH-001, REQ-CON-001
    def test_db_init_creates_tables(self):
        code, out, _ = run("db", "init")
        self.assertEqual((code, out), (0, "database ready\n"))
        with duckdb.connect("data/links.duckdb", read_only=True) as con:
            tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        self.assertEqual(tables, {"companies", "load_runs", "contracts",
                                  "contract_suppliers", "supplier_company_links",
                                  # REQ-DISQ-001
                                  "officers", "disqualified_officers",
                                  "disqualifications", "permissions_to_act",
                                  "disqualification_matches"})

    # REQ-CH-003
    def test_db_precedence_and_position(self):
        os.environ["LINKS_DB"] = "env.duckdb"
        stats = self.fake("links.stats", "stats_lines", return_value=[])
        for args, expected in (
            (("stats",), "env.duckdb"),
            (("stats", "--db", "after.duckdb"), "after.duckdb"),
            (("--db", "before.duckdb", "stats"), "before.duckdb"),
        ):
            with self.subTest(args=args):
                run(*args)
                stats.assert_called_with(Path(expected))
        run("--db", "init.duckdb", "db", "init")
        self.assertTrue(Path("init.duckdb").is_file())
        self.assertFalse(Path("env.duckdb").exists())

    def test_stats_prints_lines(self):
        self.fake("links.stats", "stats_lines", return_value=["a: 1", "b: 2"])
        self.assertEqual(run("stats"), (0, "a: 1\nb: 2\n", ""))

    # REQ-CH-005
    def test_download_base_url_and_output(self):
        os.environ["LINKS_DATA"] = "cache"
        download = self.fake("links.loaders.companies_house", "download_latest",
                             return_value=(Path("cache/x.zip"), True))
        self.assertEqual(run("download", "companies"), (0, "downloaded x.zip\n", ""))
        download.assert_called_with("https://download.companieshouse.gov.uk",
                                    Path("cache"))
        download.return_value = (Path("cache/x.zip"), False)
        code, out, _ = run("download", "companies", "--base-url", "http://127.0.0.1:1")
        self.assertEqual((code, out), (0, "already downloaded x.zip\n"))
        download.assert_called_with("http://127.0.0.1:1", Path("cache"))

    def test_load_output(self):
        load = self.fake("links.companies.load", "load_companies", return_value=(3, 1, 0))
        self.assertEqual(run("load", "companies", "--file", "s.csv", "--db", "d.db"),
                         (0, "loaded 3 rows, rejected 1 rows\n", ""))
        load.assert_called_with(Path("d.db"), Path("s.csv"))
        # REQ-CH-030: repaired rows are mentioned only when there are any
        load.return_value = (3, 0, 1)
        self.assertEqual(run("load", "companies", "--file", "s.csv"),
                         (0, "loaded 3 rows, rejected 0 rows, 1 repaired\n", ""))

    # REQ-CH-007, REQ-CH-017
    def test_links_error_prints_message(self):
        self.fake("links.loaders.companies_house", "download_latest",
                  side_effect=LinksError("no snapshot linked"))
        self.assertEqual(run("download", "companies"),
                         (1, "", "error: no snapshot linked\n"))

    # REQ-CH-017, REQ-CH-029
    def test_other_errors_print_class_name_only(self):
        for error in (ValueError("SECRET ROW"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                self.fake("links.companies.load", "load_companies", side_effect=error)
                self.assertEqual(
                    run("load", "companies", "--file", "s.csv"),
                    (1, "", f"error: load companies failed ({type(error).__name__})\n"))


if __name__ == "__main__":
    unittest.main()
