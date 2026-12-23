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

DEFAULT_URL = "https://www.contractsfinder.service.gov.uk"
LOAD = ("load", "contracts", "--from", "2026-12-01", "--to", "2026-12-31")


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class ContractsCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LINKS_DB", None)
        self.load = self.fake("links.contracts.load", "load_contracts",
                              return_value=(3, 4, 1))
        self.link = self.fake("links.contracts.link", "link_suppliers",
                              return_value=(5, 2))

    def fake(self, module, function, **kwargs):
        """Stand in for a module's function, whether or not it is built yet."""
        func = mock.Mock(**kwargs)
        fake_module = types.ModuleType(module)
        setattr(fake_module, function, func)
        patcher = mock.patch.dict(sys.modules, {module: fake_module})
        patcher.start()
        self.addCleanup(patcher.stop)
        return func

    # REQ-CON-027
    def test_load_output_and_defaults(self):
        self.assertEqual(
            run(*LOAD),
            (0, "loaded 3 awards, 4 suppliers, rejected 1 awards\n", ""))
        self.load.assert_called_once_with(
            Path("data/links.duckdb"), DEFAULT_URL,
            date(2026, 12, 1), date(2026, 12, 31))

    # REQ-CON-003
    def test_base_url_and_database(self):
        for url, expected in (
            ("http://127.0.0.1:8000/", "http://127.0.0.1:8000"),
            ("https://example.invalid/api", "https://example.invalid/api"),
        ):
            with self.subTest(url=url):
                self.assertEqual(run(*LOAD, "--base-url", url, "--db", "d.db")[0], 0)
                self.assertEqual(self.load.call_args.args[:2], (Path("d.db"), expected))

    # REQ-CON-009
    def test_single_day_range_is_allowed(self):
        code, _, _ = run("load", "contracts",
                         "--from", "2026-12-01", "--to", "2026-12-01")
        self.assertEqual(code, 0)

    # REQ-CON-009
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
            (("--from", "20261201", "--to", good), bad_from),
            (("--from", "2026-12-1", "--to", good), bad_from),
            (("--from", "2026-02-30", "--to", good), bad_from),
            (("--from", good + "\n", "--to", good), bad_from),
            (("--from", good, "--to", "2026-12-31T00:00:00"), bad_to),
            (("--from", good, "--to", "tomorrow"), bad_to),
            (("--from", "2026-12-02", "--to", good), "--from is later than --to"),
        ]
        cases += [(("--from", good, "--to", good, "--base-url", url), bad_url)
                  for url in ("", "example.invalid", "ftp://example.invalid",
                              "file:///tmp/x", "http://", "http://:80",
                              "http://host:port", "http://[::1")]
        for args, message in cases:
            with self.subTest(args=args):
                self.assertEqual(run("load", "contracts", *args),
                                 (1, "", f"error: {message}\n"))
        self.load.assert_not_called()
        self.assertEqual(os.listdir("."), [])

    # REQ-CON-035, REQ-CON-036
    def test_link_output(self):
        os.environ["LINKS_DB"] = "env.duckdb"
        for args, expected in (
            (("link", "suppliers"), "env.duckdb"),
            (("link", "suppliers", "--db", "a.db"), "a.db"),
            (("--db", "b.db", "link", "suppliers"), "b.db"),
        ):
            with self.subTest(args=args):
                self.assertEqual(run(*args),
                                 (0, "linked 5 suppliers, unmatched 2\n", ""))
                self.link.assert_called_with(Path(expected))

    # REQ-CON-008, REQ-CON-028, REQ-CON-037
    def test_failures(self):
        for args, func, name in (
            (LOAD, self.load, "load contracts"),
            (("link", "suppliers"), self.link, "link suppliers"),
        ):
            for error, message in (
                (LinksError("cannot read from the search service"),
                 "cannot read from the search service"),
                (ValueError("SECRET SUPPLIER"), f"{name} failed (ValueError)"),
                (KeyboardInterrupt(), f"{name} failed (KeyboardInterrupt)"),
            ):
                with self.subTest(name=name, error=type(error).__name__):
                    func.side_effect = error
                    self.assertEqual(run(*args), (1, "", f"error: {message}\n"))

    def test_help(self):
        code, out, _ = run("link")
        self.assertEqual(code, 2)
        self.assertIn("suppliers", out)
        code, out, _ = run("load", "contracts", "--help")
        self.assertEqual(code, 0)
        for text in ("--from", "--to", "--base-url", "--db"):
            self.assertIn(text, out)


if __name__ == "__main__":
    unittest.main()
