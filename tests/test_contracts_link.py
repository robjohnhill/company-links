import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import duckdb

from links.contracts import link
from links.contracts.link import (link_suppliers, rebuild_links,
                                  unlabelled_number_sql)
from links.db import connect, init_schema

SNAPSHOT = date(2026, 1, 1)
CF, FTS = "Contracts Finder", "Find a Tender"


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
                 award="A1", source=CF, scheme=None, identifier=None):
        self.con.execute(
            "INSERT INTO contract_suppliers (ocid, award_id, supplier_id, name_key, "
            "postcode_key, coh_number, source, identifier_scheme, identifier_id) "
            "VALUES ('O1', ?, ?, ?, ?, ?, ?, ?, ?)",
            [award, supplier_id, name_key, postcode_key, coh, source, scheme,
             identifier])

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

    # REQ-FTS-023, REQ-FTS-028
    def test_unlabelled_number_shapes(self):
        statement = f"SELECT {unlabelled_number_sql('?::VARCHAR', '?::VARCHAR')}"
        for scheme, identifier, expected in (
                (None, "99000001", "99000001"),
                (None, "ZZ000002", "ZZ000002"),
                (None, "zz000002", "ZZ000002"),
                (None, " \t\n\v\u00a0zZ000002\u2003\r\n", "ZZ000002"),
                (None, None, None),
                (None, "", None),
                (None, " ", None),
                (None, "9900001", None),  # never padded
                (None, "990000011", None),
                (None, "ZZ0000021", None),
                (None, "Z0000002", None),
                (None, "ZZZ00002", None),
                (None, "9900 0001", None),
                (None, "GB-COH-99000001", None),
                (None, "99000001\n99000001", None),
                (None, "\u0669" * 8, None),  # digits that are not ASCII
                ("GB-COH", "99000001", None),
                ("GB-VAT", "99000001", None)):
            with self.subTest(scheme=scheme, identifier=identifier):
                self.assertEqual(
                    self.con.execute(statement, [scheme, identifier]).fetchone(),
                    (expected,))

    # REQ-FTS-023
    def test_unlabelled_number_beats_the_name_rules(self):
        self.company("99000001", "ACME LTD", "ZZ9 9ZZ", status="Dissolved")
        self.company("99000002", "ACME LTD", "ZZ1 1ZZ")
        self.company("99000003", "BETA LTD", "ZZ1 1ZZ")
        self.company("99000004", "BETA LTD", "ZZ1 1ZZ")
        self.supplier("S1", "ACME LTD", "ZZ1 1ZZ", source=FTS, identifier="99000001")
        self.supplier("S2", "ACME LTD", source=FTS, identifier="99000001")
        self.supplier("S3", "BETA LTD", "ZZ1 1ZZ", source=FTS, identifier=" 99000004 ")
        self.assertEqual(rebuild_links(self.con), (3, 0))
        self.assertEqual(self.links(), {
            "S1": ("99000001", "unlabelled_number", 0.9, None),
            "S2": ("99000001", "unlabelled_number", 0.9, None),
            "S3": ("99000004", "unlabelled_number", 0.9, None)})

    # REQ-FTS-023: only a row that `company_number` does not link
    def test_company_number_beats_the_unlabelled_number(self):
        self.company("99000001", "ACME LTD")
        self.company("99000002", "OTHER LTD")
        self.supplier("S1", "ACME LTD", coh="99000002", source=FTS, identifier="99000001")
        self.supplier("S2", "ACME LTD", coh="99999999", source=FTS, identifier="99000001")
        rebuild_links(self.con)
        self.assertEqual(self.links(), {
            "S1": ("99000002", "company_number", 1.0, None),
            "S2": ("99000001", "unlabelled_number", 0.9, None)})

    # REQ-FTS-024
    def test_unlabelled_number_of_another_name_is_not_used(self):
        self.company("99000001", "ALPHA LTD", "ZZ1 1ZZ")
        self.company("ZZ000002", "BETA LTD", "ZZ2 2ZZ")
        self.company("99000003")
        self.company("99000004", "")
        self.supplier("S1", "BETA LTD", "ZZ2 2ZZ", source=FTS, identifier="99000001")
        self.supplier("S2", "BETA LTD", source=FTS, identifier="99000001")
        self.supplier("S3", "GAMMA LTD", source=FTS, identifier="99000001")
        self.supplier("S4", "GAMMA LTD", source=FTS, identifier="99999999")
        self.supplier("S5", source=FTS, identifier="99000003")
        self.supplier("S6", "", source=FTS, identifier="99000004")
        # The owner of the number is also a supplier, so it is a candidate company.
        self.supplier("S7", "ALPHA LTD", source=FTS, identifier="99000001")
        rebuild_links(self.con)
        self.assertEqual(self.links(), {
            "S1": ("ZZ000002", "name_postcode", 0.8, None),
            "S2": ("ZZ000002", "name", 0.5, None),
            "S3": (None, "unmatched", None, "no_match"),
            "S4": (None, "unmatched", None, "no_match"),
            "S5": (None, "unmatched", None, "no_name"),
            "S6": (None, "unmatched", None, "no_name"),
            "S7": ("99000001", "unlabelled_number", 0.9, None)})

    # REQ-FTS-023: not with a scheme, and never on a Contracts Finder row
    def test_unlabelled_rule_needs_find_a_tender_and_no_scheme(self):
        self.company("99000001", "ACME LTD", status="Dissolved")
        self.supplier("S1", "ACME LTD", source=FTS, scheme="GB-VAT", identifier="99000001")
        self.supplier("S2", "ACME LTD", source=CF, identifier="99000001")
        self.assertEqual(rebuild_links(self.con), (0, 2))
        expected = (None, "unmatched", None, "no_match")
        self.assertEqual(self.links(), {"S1": expected, "S2": expected})

    # REQ-FTS-022, REQ-FTS-025
    def test_equal_keys_in_both_sources_get_a_link_each(self):
        self.company("99000001", "ACME LTD", status="Dissolved")
        self.company("99000002", "ACME LTD")
        for source in (CF, FTS):
            self.supplier(name_key="ACME LTD", source=source, identifier="99000001")
        for _ in range(2):  # re-linking keeps one link per supplier row
            self.assertEqual(rebuild_links(self.con), (2, 0))
            self.assertEqual(
                self.con.execute(
                    "SELECT source, ocid, award_id, supplier_id, company_number, method "
                    "FROM supplier_company_links ORDER BY source").fetchall(),
                [(CF, "O1", "A1", "S1", "99000002", "name"),
                 (FTS, "O1", "A1", "S1", "99000001", "unlabelled_number")])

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
