import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from links.db import connect, init_schema
from links.stats import stats_lines


class StatsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "links.duckdb"

    def fill(self, statuses, runs=()):
        con = connect(self.path)
        try:
            init_schema(con)
            for i, status in enumerate(statuses, 1):
                con.execute(
                    "INSERT INTO companies (company_number, name, status, postcode, "
                    "snapshot_date) VALUES (?, 'ALPHA TEST LTD', ?, 'ZZ1 1ZZ', ?)",
                    [f"TS{i:06d}", status, date(2026, 12, 1)])
            for finished, rejected in runs:
                con.execute(
                    "INSERT INTO load_runs (feed, rejected_rows, finished_at) "
                    "VALUES ('companies', ?, ?)", [rejected, finished])
        finally:
            con.close()

    # REQ-CH-021
    def test_counts_by_status_then_date_and_rejected(self):
        self.fill(["Liquidation", "Active", "", "Active"],
                  [(datetime(2026, 12, 2), 2)])
        self.assertEqual(stats_lines(self.path), [
            "(none): 1",
            "Active: 2",
            "Liquidation: 1",
            "Latest snapshot: 2026-12-01",
            "Rejected rows: 2",
            "Repaired rows: 0",
        ])

    # REQ-CH-021
    def test_rejected_rows_come_from_latest_finished_load(self):
        self.fill(["Active"], [(datetime(2026, 12, 3), 7), (datetime(2026, 12, 2), 1)])
        self.assertEqual(stats_lines(self.path)[-2], "Rejected rows: 7")

    # REQ-CH-021 REQ-CH-030
    def test_repaired_rows_come_from_latest_finished_load(self):
        self.fill(["Active"])
        con = connect(self.path)
        con.execute("INSERT INTO load_runs (feed, rejected_rows, repaired_rows, finished_at) "
                    "VALUES ('companies', 0, 9, '2026-12-02'), "
                    "('companies', 4, 3, '2026-12-03')")
        con.close()
        self.assertEqual(stats_lines(self.path)[-2:],
                         ["Rejected rows: 4", "Repaired rows: 3"])

    # REQ-CH-025
    def test_missing_database_creates_nothing(self):
        path = self.dir / "missing" / "links.duckdb"
        self.assertEqual(stats_lines(path), ["no snapshot loaded"])
        self.assertFalse(path.parent.exists())

    # REQ-CH-025
    def test_zero_byte_file_is_left_alone(self):
        self.path.touch()
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(list(self.dir.iterdir()), [self.path])

    # REQ-CH-025
    def test_database_without_schema(self):
        connect(self.path).close()
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])
        con = connect(self.path, read_only=True)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SHOW TABLES").fetchall(), [])

    # REQ-CH-025
    def test_initialised_but_nothing_loaded(self):
        self.fill([])
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])

    def fill_contracts(self, links):
        """A contracts load with one supplier per (method, snapshot date) link."""
        con = connect(self.path)
        try:
            init_schema(con)
            con.execute("INSERT INTO load_runs (feed, rejected_rows, finished_at) "
                        "VALUES ('contracts', 5, '2026-12-20')")
            con.execute("INSERT INTO contracts (ocid, award_id) VALUES ('ocid-test', 'a')")
            for i, (method, made_against) in enumerate(links):
                key = ["ocid-test", "a", f"supplier-{i}"]
                con.execute("INSERT INTO contract_suppliers (ocid, award_id, supplier_id) "
                            "VALUES (?, ?, ?)", key)
                con.execute(
                    "INSERT INTO supplier_company_links (ocid, award_id, supplier_id, "
                    "method, companies_snapshot_date) VALUES (?, ?, ?, ?, ?)",
                    [*key, method, made_against])
        finally:
            con.close()

    # REQ-CON-026 REQ-CON-040 REQ-CON-041 REQ-CH-021
    def test_contract_block_follows_company_block(self):
        current = date(2026, 12, 1)
        self.fill(["Active"], [(datetime(2026, 12, 2), 2)])
        self.fill_contracts([(method, current) for method in (
            "company_number", "name_postcode", "name", "unmatched", "unmatched")])
        self.assertEqual(stats_lines(self.path), [
            "Active: 1",
            "Latest snapshot: 2026-12-01",
            "Rejected rows: 2",
            "Repaired rows: 0",
            "Contracts (Contracts Finder): 1",
            "Awarded suppliers (Contracts Finder): 5",
            "Suppliers with a postcode (Contracts Finder): 0",
            "Linked by company_number (Contracts Finder): 1",
            "Linked by name_postcode (Contracts Finder): 1",
            "Linked by name (Contracts Finder): 1",
            "Unmatched (Contracts Finder): 2",
            "Links made against snapshot: 2026-12-01",
        ])

    # REQ-CON-026 REQ-CON-040 REQ-CON-041
    def test_contracts_without_companies(self):
        self.fill_contracts([("unmatched", None)])
        self.assertEqual(stats_lines(self.path), [
            "no snapshot loaded",
            "Contracts (Contracts Finder): 1",
            "Awarded suppliers (Contracts Finder): 1",
            "Suppliers with a postcode (Contracts Finder): 0",
            "Linked by company_number (Contracts Finder): 0",
            "Linked by name_postcode (Contracts Finder): 0",
            "Linked by name (Contracts Finder): 0",
            "Unmatched (Contracts Finder): 1",
            "Links made against snapshot: none",
        ])

    def add_tenders(self, suppliers, runs=True):
        """A tenders load; suppliers as (method, scheme, identifier, name_key)."""
        con = connect(self.path)
        try:
            init_schema(con)
            if runs:
                con.execute("INSERT INTO load_runs (feed, rejected_rows, finished_at) "
                            "VALUES ('tenders', 0, '2026-12-21')")
            # The same key as the Contracts Finder award of fill_contracts.
            con.execute("INSERT INTO contracts (ocid, award_id, source) "
                        "VALUES ('ocid-test', 'a', 'Find a Tender')")
            for i, (method, scheme, identifier, name_key) in enumerate(suppliers):
                key = ["ocid-test", "a", f"supplier-{i}"]
                con.execute(
                    "INSERT INTO contract_suppliers (ocid, award_id, supplier_id, "
                    "identifier_scheme, identifier_id, name_key, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'Find a Tender')",
                    [*key, scheme, identifier, name_key])
                con.execute(
                    "INSERT INTO supplier_company_links (ocid, award_id, supplier_id, "
                    "method, companies_snapshot_date, source) "
                    "VALUES (?, ?, ?, ?, '2026-12-01', 'Find a Tender')", [*key, method])
        finally:
            con.close()

    def tender_block(self, suppliers, unlabelled, different, unmatched):
        return [
            "Contracts (Find a Tender): 1",
            f"Awarded suppliers (Find a Tender): {suppliers}",
            "Suppliers with a postcode (Find a Tender): 0",
            "Linked by company_number (Find a Tender): 0",
            f"Linked by unlabelled_number (Find a Tender): {unlabelled}",
            f"Unlabelled number, different name (Find a Tender): {different}",
            "Linked by name_postcode (Find a Tender): 0",
            "Linked by name (Find a Tender): 0",
            f"Unmatched (Find a Tender): {unmatched}",
        ]

    # REQ-FTS-027
    def test_tenders_only(self):
        self.add_tenders([("unlabelled_number", None, "12345678", "alpha"),
                          ("unmatched", None, None, "beta")])
        self.assertEqual(stats_lines(self.path), [
            "no snapshot loaded",
            *self.tender_block(2, 1, 0, 1),
            "Links made against snapshot: 2026-12-01",
        ])

    # REQ-FTS-027 REQ-CON-026 REQ-CON-040
    def test_a_block_per_source_then_one_link_age(self):
        self.fill(["Active"], [(datetime(2026, 12, 2), 0)])
        self.fill_contracts([("name", date(2026, 11, 1))])
        self.add_tenders([("unmatched", None, None, "alpha")])
        self.assertEqual(stats_lines(self.path)[4:], [
            "Contracts (Contracts Finder): 1",
            "Awarded suppliers (Contracts Finder): 1",
            "Suppliers with a postcode (Contracts Finder): 0",
            "Linked by company_number (Contracts Finder): 0",
            "Linked by name_postcode (Contracts Finder): 0",
            "Linked by name (Contracts Finder): 1",
            "Unmatched (Contracts Finder): 0",
            *self.tender_block(1, 0, 0, 1),
            "Links made against snapshot: 2026-11-01",
            "links are older than the companies snapshot: run `links link suppliers`",
        ])

    # REQ-FTS-028
    def test_unlabelled_number_of_a_company_with_another_name(self):
        self.fill(["Active", "Active"], [(datetime(2026, 12, 2), 0)])  # TS000001, 2
        con = connect(self.path)
        con.execute("UPDATE companies SET company_number = '12345678', name_key = 'alpha' "
                    "WHERE company_number = 'TS000001'")
        con.execute("UPDATE companies SET company_number = 'TS123456', name_key = '' "
                    "WHERE company_number = 'TS000002'")
        con.close()
        self.add_tenders([
            # Counted, however the row is linked.
            ("unmatched", None, "12345678", "beta"),
            ("name", None, " ts123456 ", "gamma"),
            ("unmatched", None, "TS123456", ""),
            ("unmatched", None, "12345678", None),
            # Not counted: same name, a scheme, no such company, not a number.
            ("unlabelled_number", None, "12345678", "alpha"),
            ("unmatched", "GB-XXX", "12345678", "beta"),
            ("unmatched", None, "87654321", "beta"),
            ("unmatched", None, "1234567", "beta"),
        ])
        self.assertIn("Unlabelled number, different name (Find a Tender): 4",
                      stats_lines(self.path))

    # REQ-FTS-027 REQ-CON-026
    def test_no_contract_lines_before_either_load(self):
        self.add_tenders([("unmatched", None, None, "alpha")], runs=False)
        self.assertEqual(stats_lines(self.path), ["no snapshot loaded"])

    # REQ-FTS-026
    def test_unmigrated_database_is_read_and_left_unchanged(self):
        self.fill_contracts([("unmatched", None)])
        con = connect(self.path)
        for table, column in (("contracts", "source"), ("contracts", "related_lots"),
                              ("contract_suppliers", "source"),
                              ("supplier_company_links", "source"),
                              ("load_runs", "unsuccessful_awards"),
                              ("load_runs", "republished_awards")):
            con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        con.close()
        before = self.path.read_bytes()
        lines = stats_lines(self.path)
        self.assertIn("Contracts (Contracts Finder): 1", lines)
        self.assertIn("Unmatched (Contracts Finder): 1", lines)
        self.assertFalse([line for line in lines if "Find a Tender" in line])
        self.assertEqual(self.path.read_bytes(), before)

    # REQ-CON-043
    def test_suppliers_with_a_postcode(self):
        self.fill_contracts([("unmatched", None)] * 5)
        con = connect(self.path)
        # Null and empty do not count; a value that is no UK postcode does.
        for i, postcode in enumerate(("ZZ1 1ZZ", "99999", "", None, "zz22zz")):
            con.execute("UPDATE contract_suppliers SET postcode = ? "
                        "WHERE supplier_id = ?", [postcode, f"supplier-{i}"])
        con.close()
        self.assertIn("Suppliers with a postcode (Contracts Finder): 3", stats_lines(self.path))

    # REQ-CON-040 REQ-CON-041
    def test_older_links_are_reported(self):
        self.fill(["Active"], [(datetime(2026, 12, 2), 0)])
        self.fill_contracts([("name", date(2026, 11, 1)), ("name", date(2026, 12, 1))])
        self.assertEqual(stats_lines(self.path)[-2:], [
            "Links made against snapshot: 2026-11-01",
            "links are older than the companies snapshot: run `links link suppliers`",
        ])

    # REQ-CON-040 REQ-CON-041
    def test_undated_links_are_older_than_a_snapshot(self):
        self.fill(["Active"], [(datetime(2026, 12, 2), 0)])
        self.fill_contracts([("name", date(2026, 12, 1)), ("unmatched", None)])
        self.assertEqual(stats_lines(self.path)[-2:], [
            "Links made against snapshot: none",
            "links are older than the companies snapshot: run `links link suppliers`",
        ])

    # REQ-CON-040 REQ-CON-041
    def test_no_links(self):
        self.fill(["Active"], [(datetime(2026, 12, 2), 0)])
        self.fill_contracts([])
        self.assertEqual(stats_lines(self.path)[-1], "Links made against snapshot: none")

    # REQ-CH-021 REQ-CON-026
    def test_feature_001_database_is_left_unchanged(self):
        self.fill(["Active"], [(datetime(2026, 12, 2), 1)])
        con = connect(self.path)
        for table in ("contracts", "contract_suppliers", "supplier_company_links"):
            con.execute(f"DROP TABLE {table}")
        con.execute("ALTER TABLE load_runs DROP COLUMN suppliers_without_id")
        con.close()
        before = self.path.read_bytes()
        self.assertEqual(stats_lines(self.path), [
            "Active: 1",
            "Latest snapshot: 2026-12-01",
            "Rejected rows: 1",
            "Repaired rows: 0",
        ])
        self.assertEqual(self.path.read_bytes(), before)

    def fill_officers(self, officers=(), links=(), runs=(), matches=(), disqualified=0):
        """Officers as (company, month, year); runs as (feed, finished, rejected)."""
        con = connect(self.path)
        try:
            init_schema(con)
            for company, month, year in officers:
                con.execute("INSERT INTO officers (company_number, birth_month, "
                            "birth_year) VALUES (?, ?, ?)", [company, month, year])
            for company in links:
                con.execute("INSERT INTO supplier_company_links (company_number) "
                            "VALUES (?)", [company])
            for feed, finished, rejected in runs:
                con.execute("INSERT INTO load_runs (feed, finished_at, rejected_rows) "
                            "VALUES (?, ?, ?)", [feed, finished, rejected])
            for status in matches:
                con.execute("INSERT INTO disqualification_matches (status) VALUES (?)",
                            [status])
            for i in range(disqualified):
                con.execute("INSERT INTO disqualified_officers (officer_id) VALUES (?)",
                            [f"DQ{i}"])
        finally:
            con.close()

    # REQ-DISQ-045 REQ-DISQ-062
    def test_officer_counts(self):
        self.fill_officers(
            officers=[("TS000001", 3, 1970), ("TS000001", None, 1970),
                      ("TS000002", 3, None), ("TS000009", None, None)],
            links=["TS000001", "TS000001", "TS000002", "TS000003", None],
            runs=[("officers", datetime(2026, 12, 3), 2),
                  ("officers", datetime(2026, 12, 2), 7)])
        self.assertEqual(stats_lines(self.path), [
            "no snapshot loaded",
            "Officers: 4",
            "Officers without a date of birth: 3",
            "Companies with officers loaded: 2",
            "Linked companies without officers loaded: 1",
            "Unreadable dates: 2",
        ])

    # REQ-DISQ-046
    def test_match_counts_follow_officer_counts(self):
        overlap = "appointment overlaps disqualification period: verify"
        self.fill_officers(
            runs=[("officers", datetime(2026, 12, 2), 0),
                  ("disqualifications", datetime(2026, 12, 3), 0)],
            matches=[overlap, overlap, "permission to act granted", "no overlap",
                     "start date unknown: verify"],
            disqualified=3)
        self.assertEqual(stats_lines(self.path)[-5:], [
            "Unreadable dates: 0",
            "Disqualified officers: 3",
            "Possible matches: 5",
            "Appointments overlapping a disqualification: 2",
            "Permission to act granted: 1",
        ])

    # REQ-DISQ-046
    def test_disqualifications_load_without_officers_load(self):
        self.fill_officers(runs=[("disqualifications", datetime(2026, 12, 3), 0)])
        self.assertEqual(stats_lines(self.path), [
            "no snapshot loaded",
            "Disqualified officers: 0",
            "Possible matches: 0",
            "Appointments overlapping a disqualification: 0",
            "Permission to act granted: 0",
        ])

    # REQ-DISQ-047
    def test_officers_newer_than_disqualifications(self):
        self.fill_officers(runs=[
            ("disqualifications", datetime(2026, 12, 1), 0),
            ("officers", datetime(2026, 12, 2), 0),
            ("disqualifications", datetime(2026, 12, 3), 0),
            ("officers", datetime(2026, 12, 4), 0)])
        self.assertEqual(
            stats_lines(self.path)[-1],
            "officers are newer than disqualifications: "
            "run `links load disqualifications`")


if __name__ == "__main__":
    unittest.main()
