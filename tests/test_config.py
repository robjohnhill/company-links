import os
import unittest
from pathlib import Path
from unittest import mock

from links.config import db_path, raw_dir


class DbPathTests(unittest.TestCase):
    # REQ-CH-003
    def test_cli_value_wins_over_environment(self):
        with mock.patch.dict(os.environ, {"LINKS_DB": "env.duckdb"}):
            self.assertEqual(db_path("cli.duckdb"), Path("cli.duckdb"))

    # REQ-CH-003
    def test_environment_used_without_cli_value(self):
        with mock.patch.dict(os.environ, {"LINKS_DB": "env.duckdb"}):
            self.assertEqual(db_path(None), Path("env.duckdb"))

    # REQ-CH-003
    def test_default_when_unset_or_empty(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(db_path(None), Path("data/links.duckdb"))
        with mock.patch.dict(os.environ, {"LINKS_DB": ""}):
            self.assertEqual(db_path(None), Path("data/links.duckdb"))


class RawDirTests(unittest.TestCase):
    # REQ-CH-003 (design 4.1: the raw directory)
    def test_environment_and_default(self):
        with mock.patch.dict(os.environ, {"LINKS_DATA": "cache"}):
            self.assertEqual(raw_dir(), Path("cache"))
        with mock.patch.dict(os.environ, {"LINKS_DATA": ""}):
            self.assertEqual(raw_dir(), Path("data/raw"))


if __name__ == "__main__":
    unittest.main()
