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
            ("started_at", "TIMESTAMP"), ("finished_at", "TIMESTAMP"),
            ("suppliers_without_id", "BIGINT")])

    # REQ-CON-001
    def test_contract_tables(self):
        con = self.open()
        init_schema(con)
        self.assertEqual(self.columns(con, "contracts"), [
            ("ocid", "VARCHAR"), ("award_id", "VARCHAR"), ("release_id", "VARCHAR"),
            ("release_date", "TIMESTAMP"), ("title", "VARCHAR"),
            ("buyer_name", "VARCHAR"), ("status", "VARCHAR"), ("award_date", "DATE"),
            ("value_amount", "DECIMAL(18,2)"), ("value_currency", "VARCHAR")])
        self.assertEqual(self.columns(con, "contract_suppliers"), [
            (name, "VARCHAR") for name in (
                "ocid", "award_id", "supplier_id", "name", "postcode",
                "identifier_scheme", "identifier_id", "coh_number", "name_key",
                "postcode_key")])
        self.assertEqual(self.columns(con, "supplier_company_links"), [
            ("ocid", "VARCHAR"), ("award_id", "VARCHAR"), ("supplier_id", "VARCHAR"),
            ("company_number", "VARCHAR"), ("method", "VARCHAR"),
            ("confidence", "DOUBLE"), ("unmatched_reason", "VARCHAR"),
            ("companies_snapshot_date", "DATE")])

    def earlier_schema(self):
        """A database as feature 001 left it, holding one row in each table."""
        con = self.open()
        init_schema(con)
        for table in ("contracts", "contract_suppliers", "supplier_company_links"):
            con.execute(f"DROP TABLE {table}")
        con.execute("ALTER TABLE load_runs DROP COLUMN suppliers_without_id")
        con.execute("INSERT INTO companies (company_number) VALUES ('TS000001')")
        con.execute('INSERT INTO load_runs (feed, "rows") VALUES (\'companies\', 1)')
        return con

    # REQ-CON-019, REQ-CON-034, REQ-CON-038
    def test_upgrade_keeps_rows(self):
        con = self.earlier_schema()
        init_schema(con)
        init_schema(con)
        self.assertEqual(con.execute("SELECT company_number FROM companies").fetchall(),
                         [("TS000001",)])
        self.assertEqual(
            con.execute('SELECT feed, "rows", suppliers_without_id FROM load_runs').fetchall(),
            [("companies", 1, 0)])
        self.assertEqual(con.execute("SELECT count(*) FROM contracts").fetchone(), (0,))

    # REQ-CON-034
    def test_upgraded_and_new_databases_have_the_same_columns(self):
        upgraded = self.earlier_schema()
        init_schema(upgraded)
        new = self.open(self.dir / "new.duckdb")
        init_schema(new)
        for table in ("companies", "load_runs", "contracts", "contract_suppliers",
                      "supplier_company_links"):
            with self.subTest(table=table):
                self.assertEqual(self.columns(upgraded, table), self.columns(new, table))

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
