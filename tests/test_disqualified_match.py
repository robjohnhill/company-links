import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from links.db import connect, init_schema
from links.disqualified.match import matches_sql, rebuild_matches

KEY = "ALEX QUINN SAMPLE"
FETCHED = datetime(2026, 12, 23, 23, 59)
OVERLAP = "appointment overlaps disqualification period: verify"
PERMITTED = "permission to act granted"
START_UNKNOWN = "start date unknown: verify"
NO_OVERLAP = "no overlap"


def day(text):
    return date.fromisoformat(text) if text else None


class MatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.con = connect(Path(tmp.name) / "links.duckdb")
        self.addCleanup(self.con.close)
        init_schema(self.con)

    def insert(self, table, *values):
        marks = ", ".join("?" * len(values))
        self.con.execute(f"INSERT INTO {table} VALUES ({marks})", list(values))

    def company(self, number="TS000001", name="Invented Widgets Ltd",
                name_key="INVENTED WIDGETS LTD"):
        self.con.execute(
            "INSERT INTO companies (company_number, name, name_key) VALUES (?, ?, ?)",
            [number, name, name_key])

    def officer(self, company="TS000001", appointed="2020-01-01", month=3, year=1970,
                key=KEY):
        self.insert("officers", company, "OFF1", "SAMPLE, Alex Quinn", "director",
                    day(appointed), month, year, key, FETCHED)

    def disqualified(self, month=3, year=1970, key=KEY):
        self.insert("disqualified_officers", "DQ1", "Alex Quinn SAMPLE",
                    month, year, key, datetime(2026, 12, 22, 9))

    def disqualification(self, start="2025-01-01", end="2030-01-01", position=1,
                         unreadable=False):
        self.insert("disqualifications", "DQ1", position, f"CASE{position}",
                    day(start), day(end), unreadable, ["Invented Old Co"])

    def permission(self, granted, expires, company="INVENTED WIDGETS LIMITED",
                   court="Invented Court", officer_id="DQ1"):
        self.insert("permissions_to_act", officer_id, company, day(granted),
                    day(expires), court)

    def case(self, appointed="2020-01-01", start="2025-01-01", end="2030-01-01"):
        """One officer of one company and one disqualification that match."""
        self.company()
        self.officer(appointed=appointed)
        self.disqualified()
        self.disqualification(start, end)

    def reset(self):
        for table in ("companies", "officers", "disqualified_officers",
                      "disqualifications", "permissions_to_act"):
            self.con.execute(f"DELETE FROM {table}")

    def statuses(self):
        count = rebuild_matches(self.con)
        rows = [row[0] for row in self.con.execute(
            "SELECT status FROM disqualification_matches ORDER BY ALL").fetchall()]
        self.assertEqual(count, len(rows))
        # The report reads the query itself, so both must agree.
        self.assertEqual(rows, [row[0] for row in self.con.execute(
            f"SELECT status FROM ({matches_sql()}) ORDER BY ALL").fetchall()])
        return rows

    def evidence(self, columns):
        return self.con.execute(f"SELECT {columns} FROM ({matches_sql()})").fetchall()

    def permission_evidence(self):
        return self.evidence("permission_companies, permission_granted_on, "
                             "permission_expires_on, permission_court")

    # REQ-DISQ-029
    def test_match_row_columns(self):
        self.case()
        self.assertEqual(rebuild_matches(self.con), 1)
        self.assertEqual(
            self.con.execute("SELECT * FROM disqualification_matches").fetchall(),
            [("TS000001", "OFF1", "director", date(2020, 1, 1), "DQ1", 1, KEY, 3, 1970,
              "name_birth_month_year", OVERLAP)])

    # REQ-DISQ-029
    def test_evidence_columns(self):
        self.case()
        self.assertEqual(
            self.evidence(
                "officer_name, officer_fetched_at, company_name, disqualified_from, "
                "disqualified_until, disqualified_until_unreadable, case_identifier, "
                "disqualification_companies, disqualified_fetched_at"),
            [("SAMPLE, Alex Quinn", FETCHED, "Invented Widgets Ltd", date(2025, 1, 1),
              date(2030, 1, 1), False, "CASE1", ["Invented Old Co"],
              datetime(2026, 12, 22, 9))])
        self.assertEqual(self.permission_evidence(), [(None,) * 4])

    # REQ-DISQ-029
    def test_rebuild_replaces_earlier_matches(self):
        self.case()
        self.assertEqual(rebuild_matches(self.con), 1)
        self.assertEqual(rebuild_matches(self.con), 1)
        self.con.execute("DELETE FROM officers")
        self.assertEqual(self.statuses(), [])

    # REQ-DISQ-029: the caller owns the transaction.
    def test_rebuild_can_be_rolled_back(self):
        self.case()
        rebuild_matches(self.con)
        self.con.execute("BEGIN")
        self.con.execute("DELETE FROM officers")
        self.assertEqual(rebuild_matches(self.con), 0)
        self.con.execute("ROLLBACK")
        self.assertEqual(self.con.execute(
            "SELECT count(*) FROM disqualification_matches").fetchone(), (1,))

    # REQ-DISQ-029
    def test_one_match_per_disqualification(self):
        self.case()
        self.disqualification("2010-01-01", "2012-01-01", position=2)
        self.assertEqual(self.statuses(), [OVERLAP, NO_OVERLAP])

    # REQ-DISQ-029
    def test_duplicate_officer_rows_each_match(self):
        self.case()
        self.officer()
        self.assertEqual(self.statuses(), [OVERLAP] * 2)
        self.permission("2025-01-01", "2030-01-01")
        self.assertEqual(self.statuses(), [PERMITTED] * 2)

    # REQ-DISQ-029
    def test_repeated_company_does_not_duplicate_a_match(self):
        self.case()
        self.company()
        self.permission("2025-01-01", "2030-01-01")
        self.assertEqual(self.statuses(), [PERMITTED])

    # REQ-DISQ-029
    def test_missing_company_keeps_the_match(self):
        self.case()
        self.con.execute("DELETE FROM companies")
        self.permission("2025-01-01", "2030-01-01")
        self.assertEqual(self.statuses(), [OVERLAP])
        self.assertEqual(self.evidence("company_name"), [(None,)])

    # REQ-DISQ-030
    def test_null_key_or_birth_date_never_matches(self):
        for field in ("key", "month", "year"):
            with self.subTest(field):
                self.reset()
                self.officer(**{field: None})
                self.disqualified(**{field: None})
                self.disqualification()
                self.assertEqual(self.statuses(), [])

    # REQ-DISQ-029
    def test_different_key_or_birth_date_does_not_match(self):
        for field, value in (("key", "ALEX SAMPLE"), ("month", 4), ("year", 1971)):
            with self.subTest(field):
                self.reset()
                self.officer()
                self.disqualified(**{field: value})
                self.disqualification()
                self.assertEqual(self.statuses(), [])

    # REQ-DISQ-031, REQ-DISQ-034: both end days belong to a period.
    def test_overlap_boundaries(self):
        cases = (
            ("2026-12-23", "2025-01-01", "2030-01-01", OVERLAP),
            ("2026-12-24", "2025-01-01", "2030-01-01", NO_OVERLAP),
            ("2026-06-01", "2020-01-01", "2026-06-01", OVERLAP),
            ("2026-06-02", "2020-01-01", "2026-06-01", NO_OVERLAP),
            ("2020-01-01", "2026-12-23", "2030-01-01", OVERLAP),
            ("2020-01-01", "2026-12-24", "2030-01-01", NO_OVERLAP),
            (None, "2010-01-01", "2012-01-01", OVERLAP),
            (None, "2026-12-24", None, NO_OVERLAP),
            ("2020-01-01", "2010-01-01", None, OVERLAP),
        )
        for appointed, start, end, status in cases:
            with self.subTest(appointed=appointed, start=start, end=end):
                self.reset()
                self.case(appointed, start, end)
                self.assertEqual(self.statuses(), [status])

    # REQ-DISQ-031
    def test_unreadable_end_date_is_open_ended(self):
        self.company()
        self.officer(appointed="2026-01-01")
        self.disqualified()
        self.disqualification("2010-01-01", None, unreadable=True)
        self.assertEqual(self.statuses(), [OVERLAP])
        self.assertEqual(self.evidence("disqualified_until_unreadable"), [(True,)])

    # REQ-DISQ-033
    def test_unknown_start_date(self):
        for appointed, end in (("2020-01-01", "2030-01-01"), (None, None),
                               ("2020-01-01", "2010-01-01")):
            with self.subTest(appointed=appointed, end=end):
                self.reset()
                self.case(appointed, None, end)
                self.permission("2000-01-01", "2040-01-01")
                self.assertEqual(self.statuses(), [START_UNKNOWN])
                self.assertEqual(self.permission_evidence(), [(None,) * 4])

    # REQ-DISQ-032: the shared period is 2025-01-01 to 2026-12-23.
    def test_permission_must_cover_every_shared_day(self):
        cases = (
            ("2025-01-01", "2026-12-23", PERMITTED),
            ("2025-01-02", "2026-12-23", OVERLAP),
            ("2025-01-01", "2026-12-22", OVERLAP),
            (None, "2030-01-01", OVERLAP),
            ("2025-01-01", None, OVERLAP),
        )
        for granted, expires, status in cases:
            with self.subTest(granted=granted, expires=expires):
                self.reset()
                self.case()
                self.permission(granted, expires)
                self.assertEqual(self.statuses(), [status])

    # REQ-DISQ-032
    def test_permission_for_another_company_or_officer_does_not_count(self):
        self.case()
        self.permission("2025-01-01", "2030-01-01", company="Invented Gadgets Ltd")
        self.permission("2025-01-01", "2030-01-01", company=None)
        self.permission("2025-01-01", "2030-01-01", officer_id="DQ2")
        self.assertEqual(self.statuses(), [OVERLAP])

    # REQ-DISQ-032
    def test_empty_company_keys_are_not_equal(self):
        self.case()
        self.con.execute("UPDATE companies SET name = '!', name_key = ''")
        self.permission("2025-01-01", "2030-01-01", company="?")
        self.assertEqual(self.statuses(), [OVERLAP])

    # REQ-DISQ-032: two permissions together do not cover the period.
    def test_two_partial_permissions_do_not_add_up(self):
        self.case()
        self.permission("2025-01-01", "2025-12-31")
        self.permission("2026-01-01", "2030-01-01")
        self.assertEqual(self.statuses(), [OVERLAP])

    # REQ-DISQ-034
    def test_permission_does_not_change_no_overlap(self):
        self.case(start="2010-01-01", end="2012-01-01")
        self.permission("2000-01-01", "2040-01-01")
        self.assertEqual(self.statuses(), [NO_OVERLAP])
        self.assertEqual(self.permission_evidence(), [(None,) * 4])

    # REQ-DISQ-059
    def test_evidence_is_the_earliest_covering_permission(self):
        self.case()
        self.permission("2024-01-01", "2025-06-01", court="Not Covering")
        self.permission("2024-06-01", "2031-01-01", court="A Later Expiry")
        self.permission("2024-06-01", "2030-01-01", court=None)
        self.permission("2024-06-01", "2030-01-01", court="Court B")
        self.permission("2024-06-01", "2030-01-01", court="Court A")
        self.permission("2024-07-01", "2030-01-01", court="A Later Grant")
        self.assertEqual(self.statuses(), [PERMITTED])
        self.assertEqual(self.permission_evidence(), [
            (["INVENTED WIDGETS LIMITED"], date(2024, 6, 1), date(2030, 1, 1),
             "Court A")])

    # REQ-DISQ-059
    def test_evidence_names_every_company_of_the_permission(self):
        self.case()
        for name in ("Zeta Invented Ltd", "INVENTED WIDGETS LIMITED",
                     "Alpha Invented Ltd", "Zeta Invented Ltd"):
            self.permission("2025-01-01", "2030-01-01", company=name, court=None)
        self.assertEqual(self.statuses(), [PERMITTED])
        self.assertEqual(self.permission_evidence(), [
            (["Alpha Invented Ltd", "INVENTED WIDGETS LIMITED", "Zeta Invented Ltd"],
             date(2025, 1, 1), date(2030, 1, 1), None)])

    # REQ-DISQ-032: each match is judged on its own company and period.
    def test_permission_applies_per_match(self):
        self.case()
        self.company("TS000002", "Invented Gadgets Ltd", "INVENTED GADGETS LTD")
        self.officer(company="TS000002")
        self.officer(appointed="2026-01-01")
        self.permission("2026-01-01", "2030-01-01")
        rebuild_matches(self.con)
        self.assertEqual(self.con.execute(
            "SELECT company_number, appointed_on, status FROM disqualification_matches "
            "ORDER BY ALL").fetchall(), [
                ("TS000001", date(2020, 1, 1), OVERLAP),
                ("TS000001", date(2026, 1, 1), PERMITTED),
                ("TS000002", date(2020, 1, 1), OVERLAP)])


if __name__ == "__main__":
    unittest.main()
