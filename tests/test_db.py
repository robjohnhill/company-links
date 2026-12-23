import tempfile
import unittest
from pathlib import Path

import duckdb

from links.db import connect, init_schema


class DbTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "links.duckdb"

    def open(self, path=None):
        con = connect(path or self.path)
        self.addCleanup(con.close)
        return con

    def columns(self, con, table):
        return con.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = ? ORDER BY ordinal_position", [table]).fetchall()

    # REQ-CH-001
    def test_schema(self):
        con = self.open()
        init_schema(con)
        self.assertEqual(self.columns(con, "companies"), [
            ("company_number", "VARCHAR"), ("name", "VARCHAR"), ("status", "VARCHAR"),
            ("category", "VARCHAR"), ("incorporation_date", "DATE"),
            ("dissolution_date", "DATE"), ("postcode", "VARCHAR"),
            ("sic_codes", "VARCHAR[]"), ("snapshot_date", "DATE"),
            ("name_key", "VARCHAR"), ("postcode_key", "VARCHAR")])
        self.assertEqual(self.columns(con, "load_runs"), [
            ("feed", "VARCHAR"), ("source_file", "VARCHAR"), ("snapshot_date", "DATE"),
            ("rows", "BIGINT"), ("rejected_rows", "BIGINT"),
            ("repaired_rows", "BIGINT"),
            ("started_at", "TIMESTAMP"), ("finished_at", "TIMESTAMP")])

    # REQ-CH-002
    def test_repeated_init_keeps_rows(self):
        con = connect(self.path)
        init_schema(con)
        con.execute("INSERT INTO companies (company_number) VALUES ('TS000001')")
        con.execute("INSERT INTO load_runs (feed) VALUES ('companies')")
        con.close()
        con = self.open()
        init_schema(con)
        self.assertEqual(con.execute("SELECT company_number FROM companies").fetchall(),
                         [("TS000001",)])
        self.assertEqual(con.execute("SELECT feed FROM load_runs").fetchall(),
                         [("companies",)])

    # REQ-CH-024
    def test_creates_parent_directories(self):
        path = self.dir / "a" / "b" / "links.duckdb"
        init_schema(self.open(path))
        self.assertTrue(path.is_file())

    # REQ-CH-024
    def test_zero_byte_file_counts_as_missing(self):
        self.path.touch()
        con = self.open()
        init_schema(con)
        self.assertEqual(con.execute("SELECT count(*) FROM companies").fetchone(), (0,))

    # REQ-CH-029 is met by the CLI; here: read-only never creates anything (design 4.4)
    def test_read_only_creates_nothing(self):
        path = self.dir / "missing" / "links.duckdb"
        with self.assertRaises(duckdb.Error):
            connect(path, read_only=True)
        self.assertFalse(path.parent.exists())

    # REQ-NFR-002
    def test_connection_settings(self):
        con = self.open()
        settings = dict(con.execute("SELECT name, value FROM duckdb_settings()").fetchall())
        self.assertEqual(settings["memory_limit"], "1.8 GiB")  # 2GB
        self.assertLessEqual(int(settings["threads"]), 4)
        for name in ("preserve_insertion_order", "autoinstall_known_extensions",
                     "autoload_known_extensions"):
            self.assertEqual(settings[name], "false", name)


if __name__ == "__main__":
    unittest.main()
