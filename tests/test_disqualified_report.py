import csv
import re
import tempfile
import unittest
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest import mock

from links.db import connect, init_schema
from links.disqualified import report
from links.disqualified.report import write_report
from links.errors import LinksError

KEY = "ALEX QUINN SAMPLE"
OVERLAP = "appointment overlaps disqualification period: verify"
PERMITTED = "permission to act granted"
START_UNKNOWN = "start date unknown: verify"
NO_OVERLAP = "no overlap"
HEADER = (
    "match_label,status,match_method,company_number,company_name,officer_id,"
    "officer_name,officer_role,birth_month,birth_year,appointed_on,"
    "disqualified_officer_id,case_identifier,disqualified_from,disqualified_until,"
    "disqualification_companies,permission_companies,permission_granted_on,"
    "permission_expires_on,permission_court,officers_fetched_on,"
    "disqualification_fetched_on,ocid,award_id,title,buyer_name,award_status,"
    "award_date,value_amount,value_currency,link_method,link_confidence,source"
    ).split(",")
INTRO = """# Disqualified officers report

Each entry is a possible match to be verified. It is not a finding of wrongdoing.

A contract may appear in both Contracts Finder and Find a Tender. A corrected \
notice may appear as a second award.

## Possible matches
"""
EVIDENCE = """- Match method: name_birth_month_year
- Company number: `TS000001`
- Company name: `Invented Widgets Ltd`
- Officer name: `SAMPLE, Alex Quinn`
- Officer role: `director`
- Officer ID: `OFF1`
- Birth month and year: 3/1970
- Appointed on: 2020-01-01
- Disqualified officer ID: `DQ1`
- Case identifier: `CASE1`
- Disqualified from: 2025-01-01
- Disqualified until: 2030-01-01
- Companies named in the disqualification: `Invented Old Co`; `Invented Older Co`
- Officer record fetched on: 2026-12-23
- Disqualification record fetched on: 2026-12-22
"""
CONTRACT = """
Contracts:
- Source: Contracts Finder; OCID: `ocds-1`; Award ID: `A1`; Title: `Invented works`; Buyer: `Invented Council`; \
Award status: `active`; Award date: 2026-01-15; Value: 1000.00 `GBP`; \
Link method: name; Link confidence: 0.5
"""


def day(text):
    return date.fromisoformat(text) if text else None


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = self.dir / "links.duckdb"
        self.out = self.dir / "new" / "reports"
        self.con = connect(self.db)
        self.addCleanup(lambda: self.con.close())
        init_schema(self.con)

    def insert(self, table, *values):
        marks = ", ".join("?" * len(values))
        self.con.execute(f"INSERT INTO {table} VALUES ({marks})", list(values))

    def loaded(self, *feeds):
        for feed in feeds:
            self.con.execute("INSERT INTO load_runs (feed) VALUES (?)", [feed])

    def company(self, number="TS000001", name="Invented Widgets Ltd"):
        self.con.execute(
            "INSERT INTO companies (company_number, name, name_key) VALUES (?, ?, ?)",
            [number, name, "INVENTED WIDGETS LTD"])

    def officer(self, company="TS000001", officer_id="OFF1", role="director",
                appointed="2020-01-01", name="SAMPLE, Alex Quinn"):
        self.insert("officers", company, officer_id, name, role, day(appointed),
                    3, 1970, KEY, datetime(2026, 12, 23, 23, 59))

    def disqualified(self):
        self.insert("disqualified_officers", "DQ1", "Alex Quinn SAMPLE", 3, 1970, KEY,
                    datetime(2026, 12, 22, 9))

    def disqualification(self, start="2025-01-01", end="2030-01-01", position=1,
                         unreadable=False,
                         companies=("Invented Old Co", "Invented Older Co"),
                         case="CASE1"):
        self.insert("disqualifications", "DQ1", position, case, day(start), day(end),
                    unreadable, None if companies is None else list(companies))

    def permission(self, granted="2025-01-01", expires="2030-01-01",
                   company="INVENTED WIDGETS LIMITED", court="Invented Court"):
        self.insert("permissions_to_act", "DQ1", company, day(granted), day(expires),
                    court)

    def link(self, company="TS000001", ocid="ocds-1", award="A1", method="name",
             confidence=0.5, source="Contracts Finder"):
        self.insert("supplier_company_links", ocid, award, "S1", company, method,
                    confidence, None, None, source)

    def contract(self, ocid="ocds-1", award="A1", title="Invented works",
                 buyer="Invented Council", amount="1000", currency="GBP",
                 status="active", awarded="2026-01-15", source="Contracts Finder"):
        self.insert("contracts", ocid, award, "R1", None, title, buyer, status,
                    day(awarded), None if amount is None else Decimal(amount), currency,
                    source, None)

    def case(self, disqualification=True):
        """Both loads, and one officer matching one disqualification."""
        self.loaded("officers", "disqualifications")
        self.company()
        self.officer()
        self.disqualified()
        if disqualification:
            self.disqualification()
        self.link()
        self.contract()

    def write(self):
        # A read-only connection needs the writing one closed.
        self.con.close()
        try:
            return write_report(self.db, self.out)
        finally:
            self.con = connect(self.db)

    def markdown(self):
        return (self.out / "disqualified.md").read_text(encoding="utf-8")

    def rows(self):
        with (self.out / "disqualified.csv").open(encoding="utf-8", newline="") as f:
            table = list(csv.reader(f))
        self.assertEqual(table[0], HEADER)
        return [dict(zip(HEADER, row, strict=True)) for row in table[1:]]

    def column(self, name):
        return [row[name] for row in self.rows()]

    # REQ-DISQ-035, REQ-DISQ-036, REQ-DISQ-037, REQ-DISQ-038, REQ-DISQ-040
    def test_markdown_entry(self):
        self.case()
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertEqual(
            self.markdown(),
            f"{INTRO}\n### Possible match 1: {OVERLAP}\n- Status: {OVERLAP}\n"
            f"{EVIDENCE}{CONTRACT}")

    # REQ-DISQ-039, REQ-DISQ-061
    def test_csv_row(self):
        self.case()
        self.write()
        self.assertEqual([list(row.values()) for row in self.rows()], [[
            f"possible match: {OVERLAP}", OVERLAP, "name_birth_month_year", "TS000001",
            "Invented Widgets Ltd", "OFF1", "SAMPLE, Alex Quinn", "director", "3",
            "1970", "2020-01-01", "DQ1", "CASE1", "2025-01-01", "2030-01-01",
            "Invented Old Co; Invented Older Co", "", "", "", "", "2026-12-23",
            "2026-12-22", "ocds-1", "A1", "Invented works", "Invented Council",
            "active", "2026-01-15", "1000.00", "GBP", "name", "0.5",
            "Contracts Finder"]])
        self.assertTrue(
            (self.out / "disqualified.csv").read_bytes().startswith(b"match_label,"))

    # REQ-DISQ-058, REQ-DISQ-059, REQ-DISQ-061, REQ-DISQ-043
    def test_permission_section(self):
        self.case()
        self.permission()
        self.permission(company="Invented Another Ltd")
        self.assertEqual(self.write(), (1, 0, 1))
        self.assertEqual(
            self.markdown(),
            f"{INTRO}\nNone.\n\n## Permission to act granted\n\n"
            f"### Possible match 1: {PERMITTED}\n- Label: possible match\n"
            f"- Status: {PERMITTED}\n{EVIDENCE}"
            "- Permission companies: `INVENTED WIDGETS LIMITED`; `Invented Another Ltd`\n"
            "- Permission granted on: 2025-01-01\n"
            "- Permission expires on: 2030-01-01\n"
            f"- Permission court: `Invented Court`\n{CONTRACT}")
        row = self.rows()[0]
        self.assertEqual(
            [row[name] for name in HEADER if name.startswith("permission_")],
            ["INVENTED WIDGETS LIMITED; Invented Another Ltd", "2025-01-01",
             "2030-01-01", "Invented Court"])
        self.assertEqual(row["match_label"], f"possible match: {PERMITTED}")

    # REQ-DISQ-059: the earliest granted of two covering permissions.
    def test_earliest_covering_permission(self):
        self.case()
        self.permission(granted="2024-06-01", court="Invented Later Court")
        self.permission(granted="2024-01-01", court="Invented Early Court")
        self.assertEqual(self.write(), (1, 0, 1))
        self.assertEqual(self.column("permission_court"), ["Invented Early Court"])

    # REQ-DISQ-059: partial cover leaves the match flagged, without permission values.
    def test_partial_cover_shows_no_permission(self):
        self.case()
        self.permission(expires="2025-06-30")
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertNotIn("ermission", self.markdown())
        self.assertEqual(self.column("permission_court"), [""])

    # REQ-DISQ-036: a single shared day is an overlap, the day before is not.
    def test_end_day_boundary(self):
        self.case(disqualification=False)
        self.disqualification("2015-01-01", "2019-12-31", 1)
        self.disqualification("2015-01-01", "2020-01-01", 2)
        self.assertEqual(self.write(), (2, 1, 0))
        self.assertEqual(
            [(r["status"], r["disqualified_until"]) for r in self.rows()],
            [(OVERLAP, "2020-01-01"), (NO_OVERLAP, "2019-12-31")])

    # REQ-DISQ-036, REQ-DISQ-058, REQ-DISQ-061, REQ-DISQ-043
    def test_statuses_in_order(self):
        self.case(disqualification=False)
        self.disqualification("2024-01-01", "2024-12-31", 1)
        self.permission("2024-01-01", "2024-12-31")
        self.disqualification("2015-01-01", "2019-12-31", 2)
        self.disqualification(None, "2030-01-01", 3)
        self.disqualification("2025-01-01", "2030-01-01", 4)
        self.assertEqual(self.write(), (4, 1, 1))
        order = [OVERLAP, START_UNKNOWN, NO_OVERLAP, PERMITTED]
        self.assertEqual(self.column("status"), order)
        self.assertEqual(self.column("match_label"), [
            f"possible match: {OVERLAP}", "possible match", "possible match",
            f"possible match: {PERMITTED}"])
        self.assertEqual(
            re.findall("^##+ (.*)$", self.markdown(), re.MULTILINE),
            ["Possible matches",
             *(f"Possible match {n}: {status}" for n, status in enumerate(order[:3], 1)),
             "Permission to act granted", f"Possible match 4: {PERMITTED}"])

    # REQ-DISQ-036: only linked companies with a contract.
    def test_company_without_contract_is_left_out(self):
        self.case()
        self.company("TS000002")
        self.officer("TS000002")
        self.company("TS000003")
        self.officer("TS000003")
        self.link("TS000003", ocid="ocds-gone")
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertEqual(self.column("company_number"), ["TS000001"])
        self.assertNotIn("TS000002", self.markdown())
        self.assertNotIn("TS000003", self.markdown())

    # REQ-DISQ-038
    def test_award_with_two_suppliers_is_listed_once(self):
        self.case()
        self.link(method="company_number", confidence=1.0)
        self.link(method="name_postcode", confidence=0.8)
        self.contract(ocid="ocds-0", title="Invented first")
        self.link(ocid="ocds-0")
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertEqual(
            [(r["ocid"], r["link_method"], r["link_confidence"]) for r in self.rows()],
            [("ocds-0", "name", "0.5"), ("ocds-1", "company_number", "1.0")])
        lines = [line for line in self.markdown().splitlines() if "OCID" in line]
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].endswith(
            "Link method: company_number; Link confidence: 1.0"))

    # REQ-DISQ-038, REQ-DISQ-039: equal keys in two sources are two contracts.
    def test_same_key_in_both_sources(self):
        self.case()
        self.link(method="company_number", confidence=1.0, source="Find a Tender")
        self.contract(title="Invented tender", source="Find a Tender")
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertEqual(
            [(r["source"], r["ocid"], r["award_id"], r["title"], r["link_method"])
             for r in self.rows()],
            [("Contracts Finder", "ocds-1", "A1", "Invented works", "name"),
             ("Find a Tender", "ocds-1", "A1", "Invented tender", "company_number")])
        lines = [line for line in self.markdown().splitlines() if "OCID" in line]
        self.assertEqual(
            [line.split("; OCID")[0] for line in lines],
            ["- Source: Contracts Finder", "- Source: Find a Tender"])

    # REQ-FTS-029, REQ-FTS-035: both sentences, with and without matches.
    def test_notes_are_always_written(self):
        notes = ("A contract may appear in both Contracts Finder and Find a Tender.",
                 "A corrected notice may appear as a second award.")
        self.loaded("officers", "disqualifications")
        for matches in (0, 1):
            with self.subTest(matches=matches):
                if matches:
                    self.company()
                    self.officer()
                    self.disqualified()
                    self.disqualification()
                    self.link()
                    self.contract()
                self.assertEqual(self.write()[0], matches)
                for note in notes:
                    self.assertIn(note, self.markdown())

    # REQ-FTS-026: a database made before this feature is read, not upgraded.
    def test_unmigrated_database_is_left_unchanged(self):
        self.case()
        for table, columns in (("contracts", ("source", "related_lots")),
                               ("supplier_company_links", ("source",))):
            for column in columns:
                self.con.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        self.con.close()
        before = self.db.read_bytes()
        self.assertEqual(write_report(self.db, self.out), (1, 1, 0))
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.column("source"), ["Contracts Finder"])

    # REQ-DISQ-036, REQ-DISQ-043: each officer row is its own possible match.
    def test_duplicate_officer_rows_and_order(self):
        self.case()
        self.officer()
        self.officer(appointed=None)
        self.officer(officer_id=None)
        self.officer(officer_id="OFF0", role="llp-member")
        self.assertEqual(self.write(), (5, 5, 0))
        self.assertEqual(
            [(r["officer_id"], r["appointed_on"]) for r in self.rows()],
            [("OFF0", "2020-01-01"), ("OFF1", "2020-01-01"), ("OFF1", "2020-01-01"),
             ("OFF1", ""), ("", "2020-01-01")])

    # REQ-DISQ-060
    def test_unreadable_end_date(self):
        self.case(disqualification=False)
        self.disqualification(end=None, unreadable=True)
        self.assertEqual(self.write(), (1, 1, 0))
        self.assertIn("- Disqualified until: end date unreadable: verify\n",
                      self.markdown())
        self.assertEqual(self.column("disqualified_until"),
                         ["end date unreadable: verify"])

    # REQ-DISQ-037, REQ-DISQ-038, REQ-DISQ-039
    def test_missing_values(self):
        self.loaded("officers", "disqualifications")
        self.officer(officer_id=None, role=None, appointed=None)
        self.disqualified()
        self.disqualification(None, None, companies=None, case=None)
        self.link()
        self.contract(title=None, buyer=None, amount=None, currency=None, status=None,
                      awarded=None)
        self.assertEqual(self.write(), (1, 0, 0))
        lines = self.markdown().splitlines()
        for label in ("Company name", "Officer role", "Officer ID", "Appointed on",
                      "Case identifier", "Disqualified from",
                      "Companies named in the disqualification"):
            self.assertIn(f"- {label}: not known", lines)
        self.assertIn("- Disqualified until: not given", lines)
        self.assertIn(
            "Title: not known; Buyer: not known; Award status: not known; Award date: "
            "not known; Value: not known (currency not known); Link", lines[-1])
        row = self.rows()[0]
        for name in ("company_name", "officer_id", "officer_role", "appointed_on",
                     "case_identifier", "disqualified_from", "disqualified_until",
                     "disqualification_companies", "title", "buyer_name",
                     "award_status", "award_date", "value_amount", "value_currency"):
            self.assertEqual(row[name], "", name)

    # REQ-DISQ-041
    def test_csv_formula_prefix(self):
        self.case(disqualification=False)
        self.disqualification(companies=("@one", "=two"), case="+1")
        self.con.execute("UPDATE contracts SET title = '=1+1'")
        self.contract(award="A2", title="\tx", buyer="\rx", amount="-5", currency="a=b")
        self.link(award="A2")
        self.write()
        first, second = self.rows()
        self.assertEqual(first["title"], "'=1+1")
        self.assertEqual(first["case_identifier"], "'+1")
        self.assertEqual(first["disqualification_companies"], "'@one; =two")
        self.assertEqual(
            [second[name] for name in ("title", "buyer_name", "value_amount",
                                       "value_currency")],
            ["'\tx", "'\rx", "'-5.00", "a=b"])

    # REQ-DISQ-042
    def test_markdown_values_are_code_spans(self):
        self.case()
        title = "=1+1 | <b>x</b> [y](http://invalid.test)"
        for value, expected in (
            (title, f"`{title}`"),
            ("a`b``c", "```a`b``c```"),
            ("`a", "`` `a ``"),
            ("a`", "`` a` ``"),
            ("a\r\n\n# b\x01\x85\u2028c", "`a   # b   c`"),
            (" \n", "not known"),
            ("", "not known"),
        ):
            with self.subTest(value=value):
                self.con.execute("UPDATE contracts SET title = ?", [value])
                self.write()
                self.assertIn(f"; Title: {expected}; Buyer: ", self.markdown())

    # REQ-DISQ-035
    def test_rerun_replaces_the_files(self):
        self.case()
        self.write()
        self.con.execute("DELETE FROM officers")
        self.assertEqual(self.write(), (0, 0, 0))
        self.assertEqual(self.markdown(), f"{INTRO}\nNone.\n")
        self.assertEqual(self.rows(), [])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["disqualified.csv", "disqualified.md"])

    # REQ-DISQ-035: a failure keeps the earlier files and leaves nothing behind.
    def test_failure_keeps_the_earlier_files(self):
        self.case()
        self.write()
        before = {p: p.read_bytes() for p in self.out.iterdir()}
        self.con.execute("DELETE FROM officers")
        with mock.patch.object(report, "_write_csv", side_effect=OSError):
            with self.assertRaises(OSError):
                self.write()
        self.assertEqual({p: p.read_bytes() for p in self.out.iterdir()}, before)

    # REQ-DISQ-040
    def test_forbidden_words(self):
        self.case()
        self.permission()
        self.disqualification("2015-01-01", "2016-01-01", 2)
        self.disqualification("2024-01-01", "2026-01-01", 3)
        self.assertEqual(self.write(), (3, 1, 1))
        text = self.markdown() + (self.out / "disqualified.csv").read_text("utf-8")
        self.assertNotRegex(text.lower(), "breach|offence")

    # REQ-DISQ-044
    def test_missing_loads_write_nothing(self):
        def refused(db):
            with self.assertRaises(LinksError) as caught:
                write_report(db, self.out)
            self.assertEqual(
                str(caught.exception),
                "load officers and disqualifications before writing the report")
            self.assertFalse(self.out.parent.exists())

        self.con.close()
        refused(self.db)  # no load at all
        for feed in ("officers", "disqualifications"):
            self.con = connect(self.db)
            self.con.execute("DELETE FROM load_runs")
            self.loaded("contracts", feed, feed)
            self.con.close()
            refused(self.db)
        missing = self.dir / "missing.duckdb"
        refused(missing)
        self.assertFalse(missing.exists())
        empty = self.dir / "empty.duckdb"
        empty.touch()
        refused(empty)
        other = self.dir / "other.duckdb"
        connect(other).close()
        refused(other)


if __name__ == "__main__":
    unittest.main()
