import io
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from links.__main__ import main
from links.errors import LinksError
from links.loaders import companies_house_api

DEFAULT_URL = "https://api.company-information.service.gov.uk"
KEY = "test-key-0000"
OFFICERS = ("load", "officers")
DISQUALIFICATIONS = ("load", "disqualifications")
LOADS = (OFFICERS, DISQUALIFICATIONS)


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class DisqualifiedCliTests(unittest.TestCase):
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
        os.environ["COMPANIES_HOUSE_API_KEY"] = KEY
        self.officers = self.fake(
            "links.disqualified.load_officers", "load_officers",
            return_value=(1, 2, 3))
        self.disqualifications = self.fake(
            "links.disqualified.load_disqualifications",
            "load_disqualifications", return_value=(1, 2, 3, 4, 5))
        self.report = self.fake("links.disqualified.report", "write_report",
                                return_value=(3, 2, 1))
        self.cache = self.fake("links.disqualified.cache", "ResponseCache")
        patcher = mock.patch.object(companies_house_api, "Client")
        self.client = patcher.start()
        self.addCleanup(patcher.stop)

    def fake(self, module, function, **kwargs):
        """Stand in for a module's function, whether or not it is built yet."""
        func = mock.Mock(**kwargs)
        fake_module = types.ModuleType(module)
        setattr(fake_module, function, func)
        patcher = mock.patch.dict(sys.modules, {module: fake_module})
        patcher.start()
        self.addCleanup(patcher.stop)
        return func

    def assert_nothing_started(self):
        self.client.assert_not_called()
        self.cache.assert_not_called()
        self.officers.assert_not_called()
        self.disqualifications.assert_not_called()
        self.assertEqual(os.listdir("."), [])

    # REQ-DISQ-019, REQ-DISQ-027
    def test_load_output_lines(self):
        self.assertEqual(
            run(*OFFICERS),
            (0, "loaded 1 officers for 2 companies, not found 3\n", ""))
        self.assertEqual(
            run(*DISQUALIFICATIONS),
            (0, "searched 1 names, found 2 disqualified officers, possible "
                "matches 3, truncated searches 4, not found 5\n", ""))

    # REQ-DISQ-006, REQ-DISQ-011
    def test_load_defaults(self):
        for command, load in zip(LOADS, (self.officers, self.disqualifications)):
            with self.subTest(command=command):
                before = datetime.now(timezone.utc).replace(tzinfo=None)
                self.assertEqual(run(*command)[0], 0)
                after = datetime.now(timezone.utc).replace(tzinfo=None)
                self.client.assert_called_with(DEFAULT_URL, KEY)
                raw, url, max_age, started_at = self.cache.call_args.args
                self.assertEqual((raw, url, max_age),
                                 (Path("data/raw"), DEFAULT_URL, 30))
                self.assertTrue(before <= started_at <= after)
                load.assert_called_once_with(
                    Path("data/links.duckdb"), self.client.return_value,
                    self.cache.return_value)

    # REQ-DISQ-006, REQ-DISQ-011, REQ-DISQ-048
    def test_load_options(self):
        os.environ["LINKS_DATA"] = "cache"
        for value, days in (("0", 0), ("007", 7), ("36500", 36500),
                            ("36501", 36500), ("9" * 5000, 36500)):
            with self.subTest(value=value[:10]):
                code, _, _ = run(*OFFICERS, "--base-url",
                                 "http://127.0.0.1:8000/", "--max-age", value,
                                 "--db", "d.db")
                self.assertEqual(code, 0)
                self.client.assert_called_with("http://127.0.0.1:8000", KEY)
                self.assertEqual(self.cache.call_args.args[:3],
                                 (Path("cache"), "http://127.0.0.1:8000", days))
                self.assertEqual(self.officers.call_args.args[0], Path("d.db"))

    # REQ-DISQ-048, REQ-DISQ-011, REQ-DISQ-003
    def test_refusals_in_order_start_nothing(self):
        url_error = ("error: --base-url must be https, or http to localhost "
                     "or 127.0.0.1\n")
        age_error = "error: --max-age is not a whole number of days\n"
        key_error = "error: COMPANIES_HOUSE_API_KEY is not set\n"
        bad_url = ("--base-url", "http://example.invalid")
        cases = [(bad_url + ("--max-age", "x"), None, url_error),
                 (bad_url, KEY, url_error)]
        cases += [(("--max-age", value), None, age_error)
                  for value in ("", "-1", "1.5", "x", " 3")]
        cases += [((), None, key_error), ((), "", key_error)]
        for command in LOADS:
            for options, key, expected in cases:
                with self.subTest(command=command, options=options, key=key):
                    os.environ.pop("COMPANIES_HOUSE_API_KEY", None)
                    if key is not None:
                        os.environ["COMPANIES_HOUSE_API_KEY"] = key
                    self.assertEqual(run(*command, *options), (1, "", expected))
                    self.assert_nothing_started()

    # REQ-DISQ-012, REQ-DISQ-014, REQ-DISQ-004
    def test_load_failures_print_one_safe_line(self):
        for command, load in zip(LOADS, (self.officers, self.disqualifications)):
            name = " ".join(command)
            for failure, expected in (
                (LinksError("a list response is incomplete"),
                 "error: a list response is incomplete\n"),
                (OSError(f"SAMPLE TS000001 {KEY}"),
                 f"error: {name} failed (OSError)\n"),
            ):
                with self.subTest(command=command, failure=type(failure)):
                    load.side_effect = failure
                    self.assertEqual(run(*command), (1, "", expected))

    # REQ-DISQ-035, REQ-DISQ-043
    def test_report(self):
        os.environ.pop("COMPANIES_HOUSE_API_KEY")
        line = "reported 3 possible matches, 2 overlaps, 1 with permission to act\n"
        self.assertEqual(run("report", "disqualified"), (0, line, ""))
        self.report.assert_called_with(Path("data/links.duckdb"), Path("reports"))
        self.assertEqual(
            run("--db", "d.db", "report", "disqualified", "--out", "out"),
            (0, line, ""))
        self.report.assert_called_with(Path("d.db"), Path("out"))
        self.client.assert_not_called()

    # REQ-DISQ-043
    def test_report_failure_and_bare_group(self):
        self.report.side_effect = LinksError("load officers first")
        self.assertEqual(run("report", "disqualified"),
                         (1, "", "error: load officers first\n"))
        code, out, _ = run("report")
        self.assertEqual(code, 2)
        self.assertIn("disqualified", out)

    # REQ-DISQ-006, REQ-DISQ-035
    def test_help(self):
        for command, options in (
            (OFFICERS, ("--base-url", "--max-age", "--db")),
            (DISQUALIFICATIONS, ("--base-url", "--max-age", "--db")),
            (("report", "disqualified"), ("--out", "--db")),
        ):
            with self.subTest(command=command):
                code, out, _ = run(*command, "--help")
                self.assertEqual(code, 0)
                for option in options:
                    self.assertIn(option, out)


if __name__ == "__main__":
    unittest.main()
