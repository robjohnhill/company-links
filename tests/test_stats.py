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
            "Contracts: 1",
            "Awarded suppliers: 5",
            "Suppliers with a postcode: 0",
            "Linked by company_number: 1",
            "Linked by name_postcode: 1",
            "Linked by name: 1",
            "Unmatched: 2",
            "Links made against snapshot: 2026-12-01",
        ])

    # REQ-CON-026 REQ-CON-040 REQ-CON-041
    def test_contracts_without_companies(self):
        self.fill_contracts([("unmatched", None)])
        self.assertEqual(stats_lines(self.path), [
            "no snapshot loaded",
            "Contracts: 1",
            "Awarded suppliers: 1",
            "Suppliers with a postcode: 0",
            "Linked by company_number: 0",
            "Linked by name_postcode: 0",
            "Linked by name: 0",
            "Unmatched: 1",
            "Links made against snapshot: none",
        ])

    # REQ-CON-043
    def test_suppliers_with_a_postcode(self):
        self.fill_contracts([("unmatched", None)] * 5)
        con = connect(self.path)
        # Null and empty do not count; a value that is no UK postcode does.
        for i, postcode in enumerate(("ZZ1 1ZZ", "99999", "", None, "zz22zz")):
            con.execute("UPDATE contract_suppliers SET postcode = ? "
                        "WHERE supplier_id = ?", [postcode, f"supplier-{i}"])
        con.close()
        self.assertIn("Suppliers with a postcode: 3", stats_lines(self.path))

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
