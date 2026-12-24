import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import duckdb

from links.contracts import link
from links.contracts.link import link_suppliers, rebuild_links
from links.db import connect, init_schema

SNAPSHOT = date(2026, 1, 1)


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "links.duckdb"
        self.con = connect(self.path)
        self.addCleanup(lambda: self.con.close())
        init_schema(self.con)

    def company(self, number, name_key=None, postcode_key=None, status="Active"):
        self.con.execute(
            "INSERT INTO companies (company_number, name_key, postcode_key, status, "
            "snapshot_date) VALUES (?, ?, ?, ?, ?)",
            [number, name_key, postcode_key, status, SNAPSHOT])

    def supplier(self, supplier_id="S1", name_key=None, postcode_key=None, coh=None,
                 award="A1"):
        self.con.execute(
            "INSERT INTO contract_suppliers (ocid, award_id, supplier_id, name_key, "
            "postcode_key, coh_number) VALUES ('O1', ?, ?, ?, ?, ?)",
            [award, supplier_id, name_key, postcode_key, coh])

    def links(self):
        """supplier_id -> (company_number, method, confidence, unmatched_reason)"""
        rows = self.con.execute(
            "SELECT supplier_id, company_number, method, confidence, unmatched_reason "
            "FROM supplier_company_links").fetchall()
        self.assertEqual(len(rows), len({row[0] for row in rows}))
        return {row[0]: row[1:] for row in rows}

    def assert_link(self, *expected):
        rebuild_links(self.con)
        self.assertEqual(self.links(), {"S1": expected})

    def relink(self):
        """Run `link_suppliers` with this test's own connection closed."""
        self.con.close()
        try:
            return link_suppliers(self.path)
        finally:
            self.con = connect(self.path)

    # REQ-CON-021
    def test_company_number_comes_first(self):
        self.company("TS000001", "OTHER LTD", "ZZ9 9ZZ", status="Dissolved")
        self.company("TS000002", "ACME LTD", "ZZ1 1ZZ")
        self.supplier(name_key="ACME LTD", postcode_key="ZZ1 1ZZ", coh="TS000001")
        self.assert_link("TS000001", "company_number", 1.0, None)

    # REQ-CON-021
    def test_company_number_wins_over_ambiguous_names(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ")
        self.company("TS000002", "ACME LTD", "ZZ1 1ZZ")
        self.supplier(name_key="ACME LTD", postcode_key="ZZ1 1ZZ", coh="TS000002")
        self.assert_link("TS000002", "company_number", 1.0, None)

    # REQ-CON-022
    def test_unknown_company_number_falls_through_to_name_and_postcode(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ", status="Dissolved")
        self.company("TS000002", "ACME LTD", "ZZ2 2ZZ")
        self.supplier(name_key="ACME LTD", postcode_key="ZZ1 1ZZ", coh="TS999999")
        self.assert_link("TS000001", "name_postcode", 0.8, None)

    # REQ-CON-023
    def test_ambiguous_name_and_postcode_is_not_retried_by_name(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ")
        self.company("TS000002", "ACME LTD", "ZZ1 1ZZ", status="Dissolved")
        self.supplier(name_key="ACME LTD", postcode_key="ZZ1 1ZZ")
        self.assert_link(None, "unmatched", None, "ambiguous_name_postcode")

    # REQ-CON-024
    def test_name_links_to_the_only_active_company(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ",
                     status="Active - Proposal to Strike off")
        self.company("TS000002", "ACME LTD", "ZZ2 2ZZ", status="Dissolved")
        self.company("TS000003", "ACME LTD", status=None)
        for postcode in (None, "ZZ3 3ZZ"):
            with self.subTest(postcode=postcode):
                self.con.execute("DELETE FROM contract_suppliers")
                self.supplier(name_key="ACME LTD", postcode_key=postcode)
                self.assert_link("TS000001", "name", 0.5, None)

    # REQ-CON-025
    def test_ambiguous_name(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ")
        self.company("TS000002", "ACME LTD", "ZZ2 2ZZ")
        self.supplier(name_key="ACME LTD", postcode_key="ZZ3 3ZZ")
        self.assert_link(None, "unmatched", None, "ambiguous_name")

    # REQ-CON-025
    def test_no_match(self):
        self.company("TS000001", "ACME LTD", "ZZ1 1ZZ", status="Dissolved")
        self.supplier("S1", name_key="ACME LTD")
        self.supplier("S2", name_key="OTHER LTD", postcode_key="ZZ1 1ZZ")
        self.assertEqual(rebuild_links(self.con), (0, 2))
        expected = (None, "unmatched", None, "no_match")
        self.assertEqual(self.links(), {"S1": expected, "S2": expected})

    # REQ-CON-025
    def test_null_and_empty_keys_never_match(self):
        self.company("TS000001")
        self.company("", "", "")
        self.company("TS000002", "", "ZZ1 1ZZ")
        self.company("TS000003", "ACME LTD", None, status="Dissolved")
        self.company("TS000004", "ACME LTD", "", status="Dissolved")
        self.supplier("S1")
        self.supplier("S2", name_key="", postcode_key="ZZ1 1ZZ", coh="")
        self.supplier("S3", name_key="ACME LTD")
        self.supplier("S4", name_key="ACME LTD", postcode_key="")
        self.assertEqual(rebuild_links(self.con), (0, 4))
        self.assertEqual(self.links(), {
            "S1": (None, "unmatched", None, "no_name"),
            "S2": (None, "unmatched", None, "no_name"),
            "S3": (None, "unmatched", None, "no_match"),
            "S4": (None, "unmatched", None, "no_match")})

    # REQ-CON-039
    def test_snapshot_date(self):
        def stored():
            return self.con.execute(
                "SELECT companies_snapshot_date FROM supplier_company_links").fetchall()

        self.supplier(name_key="ACME LTD")
        rebuild_links(self.con)
        self.assertEqual(stored(), [(None,)])
        self.company("TS000001", "OTHER LTD")
        rebuild_links(self.con)
        self.assertEqual(stored(), [(SNAPSHOT,)])

    # REQ-CON-020, REQ-CON-035, REQ-CON-036
    def test_relink_replaces_every_link(self):
        self.supplier("S1", name_key="ACME LTD")
        self.supplier("S1", name_key="ACME LTD", award="A2")
        self.supplier("S2", name_key="OTHER LTD")
        self.con.execute("INSERT INTO supplier_company_links (ocid) VALUES ('gone')")
        self.assertEqual(self.relink(), (0, 3))
        self.company("TS000001", "ACME LTD")
        self.assertEqual(self.relink(), (2, 1))
        self.assertEqual(
            self.con.execute(
                "SELECT ocid, award_id, supplier_id, company_number "
                "FROM supplier_company_links ORDER BY ALL").fetchall(),
            [("O1", "A1", "S1", "TS000001"), ("O1", "A1", "S2", None),
             ("O1", "A2", "S1", "TS000001")])
        self.assertEqual(self.con.execute("SELECT count(*) FROM load_runs").fetchone(),
                         (0,))

    # REQ-CON-035: the caller owns the transaction
    def test_rebuild_does_not_commit(self):
        self.supplier()
        self.con.execute("BEGIN")
        rebuild_links(self.con)
        self.con.execute("ROLLBACK")
        self.assertEqual(self.links(), {})

    # REQ-CON-037
    def test_failure_after_the_delete_keeps_the_old_links(self):
        self.company("TS000001", "ACME LTD")
        self.supplier(name_key="ACME LTD")
        rebuild_links(self.con)
        before = self.links()
        self.assertEqual(before, {"S1": ("TS000001", "name", 0.5, None)})
        with mock.patch.object(link, "_INSERT_LINKS", "SELECT error('invented')"):
            with self.assertRaises(duckdb.Error):
                self.relink()
        self.assertEqual(self.links(), before)

    # REQ-CON-038
    def test_creates_a_missing_database(self):
        path = self.path.parent / "new" / "links.duckdb"
        self.assertEqual(link_suppliers(path), (0, 0))
        self.assertTrue(path.is_file())

    # REQ-CON-034, REQ-CON-038
    def test_upgrades_an_earlier_database(self):
        for table in ("contracts", "contract_suppliers", "supplier_company_links"):
            self.con.execute(f"DROP TABLE {table}")
        self.con.execute("ALTER TABLE load_runs DROP COLUMN suppliers_without_id")
        self.con.execute("INSERT INTO load_runs (feed) VALUES ('companies')")
        self.company("TS000001")
        self.assertEqual(self.relink(), (0, 0))
        self.assertEqual(
            self.con.execute("SELECT feed, suppliers_without_id FROM load_runs").fetchall(),
            [("companies", 0)])
        self.assertEqual(self.con.execute("SELECT count(*) FROM companies").fetchone(),
                         (1,))


if __name__ == "__main__":
    unittest.main()
