import tempfile
import unittest
from pathlib import Path
from unittest import mock

import duckdb

from links import db
from links.db import connect, init_schema, insert_rows, sourced

DISQUALIFICATION_TABLES = ("officers", "disqualified_officers", "disqualifications",
                           "permissions_to_act", "disqualification_matches")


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
            ("suppliers_without_id", "BIGINT"), ("unsuccessful_awards", "BIGINT"),
            ("republished_awards", "BIGINT")])

    # REQ-CON-001
    def test_contract_tables(self):
        con = self.open()
        init_schema(con)
        self.assertEqual(self.columns(con, "contracts"), [
            ("ocid", "VARCHAR"), ("award_id", "VARCHAR"), ("release_id", "VARCHAR"),
            ("release_date", "TIMESTAMP"), ("title", "VARCHAR"),
            ("buyer_name", "VARCHAR"), ("status", "VARCHAR"), ("award_date", "DATE"),
            ("value_amount", "DECIMAL(18,2)"), ("value_currency", "VARCHAR"),
            ("source", "VARCHAR"), ("related_lots", "VARCHAR")])
        self.assertEqual(self.columns(con, "contract_suppliers"), [
            (name, "VARCHAR") for name in (
                "ocid", "award_id", "supplier_id", "name", "postcode",
                "identifier_scheme", "identifier_id", "coh_number", "name_key",
                "postcode_key", "source")])
        self.assertEqual(self.columns(con, "supplier_company_links"), [
            ("ocid", "VARCHAR"), ("award_id", "VARCHAR"), ("supplier_id", "VARCHAR"),
            ("company_number", "VARCHAR"), ("method", "VARCHAR"),
            ("confidence", "DOUBLE"), ("unmatched_reason", "VARCHAR"),
            ("companies_snapshot_date", "DATE"), ("source", "VARCHAR")])

    # REQ-DISQ-001
    def test_disqualification_tables(self):
        con = self.open()
        init_schema(con)
        text, date, integer = "VARCHAR", "DATE", "INTEGER"
        self.assertEqual(self.columns(con, "officers"), [
            ("company_number", text), ("officer_id", text), ("name", text),
            ("officer_role", text), ("appointed_on", date), ("birth_month", integer),
            ("birth_year", integer), ("name_key", text), ("fetched_at", "TIMESTAMP")])
        self.assertEqual(self.columns(con, "disqualified_officers"), [
            ("officer_id", text), ("name", text), ("birth_month", integer),
            ("birth_year", integer), ("name_key", text), ("fetched_at", "TIMESTAMP")])
        self.assertEqual(self.columns(con, "disqualifications"), [
            ("officer_id", text), ("position", integer), ("case_identifier", text),
            ("disqualified_from", date), ("disqualified_until", date),
            ("disqualified_until_unreadable", "BOOLEAN"),
            ("company_names", "VARCHAR[]")])
        self.assertEqual(self.columns(con, "permissions_to_act"), [
            ("officer_id", text), ("company_name", text), ("granted_on", date),
            ("expires_on", date), ("court_name", text)])
        self.assertEqual(self.columns(con, "disqualification_matches"), [
            ("company_number", text), ("appointment_officer_id", text),
            ("officer_role", text), ("appointed_on", date),
            ("disqualified_officer_id", text), ("position", integer),
            ("name_key", text), ("birth_month", integer), ("birth_year", integer),
            ("method", text), ("status", text)])

    # REQ-DISQ-001
    def test_repeated_init_keeps_disqualification_rows(self):
        con = self.open()
        init_schema(con)
        for table in DISQUALIFICATION_TABLES:
            column = "company_number" if table in (
                "officers", "disqualification_matches") else "officer_id"
            con.execute(f"INSERT INTO {table} ({column}) VALUES ('X')")
        init_schema(con)
        for table in DISQUALIFICATION_TABLES:
            with self.subTest(table=table):
                self.assertEqual(con.execute(f"SELECT count(*) FROM {table}").fetchone(),
                                 (1,))

    def earlier_schema(self):
        """A database as feature 001 left it, holding one row in each table."""
        con = self.open()
        init_schema(con)
        for table in ("contracts", "contract_suppliers", "supplier_company_links",
                      *DISQUALIFICATION_TABLES):
            con.execute(f"DROP TABLE {table}")
        for column in ("republished_awards", "unsuccessful_awards",
                       "suppliers_without_id"):
            con.execute(f"ALTER TABLE load_runs DROP COLUMN {column}")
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
                      "supplier_company_links", *DISQUALIFICATION_TABLES):
            with self.subTest(table=table):
                self.assertEqual(self.columns(upgraded, table), self.columns(new, table))

    def pre_source_schema(self):
        """A database as feature 003 left it: no source, lots or new run counts."""
        con = self.open()
        init_schema(con)
        for table, column in (
                ("contracts", "related_lots"), ("contracts", "source"),
                ("contract_suppliers", "source"), ("supplier_company_links", "source"),
                ("load_runs", "republished_awards"),
                ("load_runs", "unsuccessful_awards")):
            con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        for table in ("contracts", "contract_suppliers", "supplier_company_links"):
            con.execute(f"INSERT INTO {table} (ocid, award_id) VALUES ('O1', 'A1')")
        con.execute("INSERT INTO load_runs (feed) VALUES ('contracts')")
        return con

    # REQ-FTS-025, REQ-FTS-019, REQ-FTS-034
    def test_upgrade_adds_source_and_keeps_rows(self):
        con = self.pre_source_schema()
        init_schema(con)
        init_schema(con)
        for table in ("contracts", "contract_suppliers", "supplier_company_links"):
            with self.subTest(table=table):
                self.assertEqual(
                    con.execute(f"SELECT ocid, award_id, source FROM {table}").fetchall(),
                    [("O1", "A1", "Contracts Finder")])
        self.assertEqual(con.execute("SELECT related_lots FROM contracts").fetchall(),
                         [(None,)])
        self.assertEqual(con.execute(
            "SELECT feed, unsuccessful_awards, republished_awards FROM load_runs"
        ).fetchall(), [("contracts", 0, 0)])
        new = self.open(self.dir / "new.duckdb")
        init_schema(new)
        for table in ("load_runs", "contracts", "contract_suppliers",
                      "supplier_company_links"):
            with self.subTest(table=table):
                self.assertEqual(self.columns(con, table), self.columns(new, table))

    # REQ-FTS-025: `sourced` reads both schemas and changes neither
    def test_sourced(self):
        con = self.pre_source_schema()
        before = self.columns(con, "contracts")
        query = f"SELECT ocid, source FROM {sourced(con, 'contracts')} AS c"
        self.assertEqual(con.execute(query).fetchall(), [("O1", "Contracts Finder")])
        self.assertEqual(self.columns(con, "contracts"), before)
        init_schema(con)
        self.assertEqual(sourced(con, "contracts"), "contracts")

    # REQ-CON-010: rows stay aligned over batches, with computed columns
    def test_insert_rows(self):
        con = self.open()
        init_schema(con)
        with mock.patch.object(db, "_BATCH", 2):
            insert_rows(con, "contracts", {"ocid": "VARCHAR", "award_id": "VARCHAR"},
                        [(f"O{n}", f"A{n}") for n in range(5)],
                        computed={"title": "ocid || award_id"})
        insert_rows(con, "contracts", {"ocid": "VARCHAR"}, [])
        self.assertEqual(
            con.execute("SELECT ocid, award_id, title FROM contracts ORDER BY ocid")
            .fetchall(), [(f"O{n}", f"A{n}", f"O{n}A{n}") for n in range(5)])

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
