import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

from links.__main__ import main
from links.errors import LinksError

DEFAULT_URL = "https://www.find-tender.service.gov.uk"
LOAD = ("load", "tenders", "--from", "2026-12-01", "--to", "2026-12-31")


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TendersCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LINKS_DB", None)
        # Stand in for the load module, whether or not it is built yet.
        self.load = mock.Mock(return_value=(3, 4, 1, 2))
        fake = types.ModuleType("links.tenders.load")
        fake.load_tenders = self.load
        modules = mock.patch.dict(sys.modules, {"links.tenders.load": fake})
        modules.start()
        self.addCleanup(modules.stop)

    # REQ-FTS-001, REQ-FTS-020
    def test_load_output_and_defaults(self):
        self.assertEqual(run(*LOAD), (
            0, "loaded 3 awards, 4 suppliers, rejected 1 awards, "
               "republished 2 awards\n", ""))
        self.load.assert_called_once_with(
            Path("data/links.duckdb"), DEFAULT_URL,
            date(2026, 12, 1), date(2026, 12, 31))

    # REQ-FTS-020
    def test_words_do_not_change_for_a_count_of_one(self):
        self.load.return_value = (1, 1, 1, 1)
        self.assertEqual(
            run(*LOAD)[1], "loaded 1 awards, 1 suppliers, rejected 1 awards, "
                           "republished 1 awards\n")

    # REQ-FTS-002
    def test_base_url_and_database(self):
        os.environ["LINKS_DB"] = "env.duckdb"
        for extra, url, db in (
            (("--base-url", "http://127.0.0.1:8000/"),
             "http://127.0.0.1:8000", "env.duckdb"),
            (("--base-url", "https://example.invalid/api", "--db", "d.db"),
             "https://example.invalid/api", "d.db"),
        ):
            with self.subTest(extra=extra):
                self.assertEqual(run(*LOAD, *extra)[0], 0)
                self.assertEqual(self.load.call_args.args[:2], (Path(db), url))
        self.assertEqual(run("--db", "b.db", *LOAD)[0], 0)
        self.assertEqual(self.load.call_args.args[0], Path("b.db"))

    # REQ-FTS-008
    def test_single_day_range_is_allowed(self):
        self.assertEqual(run("load", "tenders", "--from", "2026-12-01",
                             "--to", "2026-12-01")[0], 0)

    # REQ-FTS-008
    def test_bad_input_prints_an_error_and_does_nothing(self):
        required = "--from and --to are required"
        bad_from = "--from is not a YYYY-MM-DD date"
        bad_to = "--to is not a YYYY-MM-DD date"
        bad_url = "--base-url is not an http or https URL"
        good = "2026-12-01"
        cases = [
            ((), required),
            (("--from", good), required),
            (("--to", good), required),
            (("--from", "", "--to", good), bad_from),
            (("--from", "2026-02-30", "--to", good), bad_from),
            (("--from", good, "--to", "tomorrow"), bad_to),
            (("--from", "2026-12-02", "--to", good), "--from is later than --to"),
            (("--from", good, "--to", good, "--base-url", "ftp://example.invalid"),
             bad_url),
        ]
        for args, message in cases:
            with self.subTest(args=args):
                self.assertEqual(run("load", "tenders", *args),
                                 (1, "", f"error: {message}\n"))
        self.load.assert_not_called()
        self.assertEqual(os.listdir("."), [])

    # REQ-FTS-007, REQ-FTS-021
    def test_failures_print_no_values(self):
        for error, message in (
            (LinksError("request failed with HTTP 500"),
             "request failed with HTTP 500"),
            (ValueError("SECRET SUPPLIER"), "load tenders failed (ValueError)"),
            (KeyboardInterrupt(), "load tenders failed (KeyboardInterrupt)"),
        ):
            with self.subTest(error=type(error).__name__):
                self.load.side_effect = error
                self.assertEqual(run(*LOAD), (1, "", f"error: {message}\n"))

    # REQ-FTS-002
    def test_help(self):
        code, out, _ = run("load")
        self.assertEqual(code, 2)
        self.assertIn("tenders", out)
        code, out, _ = run("load", "tenders", "--help")
        self.assertEqual(code, 0)
        for text in ("--from", "--to", "--base-url", "--db"):
            self.assertIn(text, out)
        self.load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
