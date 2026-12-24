"""Unit tests for the disqualification load. Invented data, fake client only."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import duckdb

from links.db import connect, init_schema
from links.disqualified import load_disqualifications as module
from links.disqualified.cache import ResponseCache
from links.disqualified.load_disqualifications import load_disqualifications
from links.errors import LinksError

BASE = "http://127.0.0.1:9"
ALEX = "ALEX QUINN SAMPLE"
TABLES = ("officers", "disqualified_officers", "disqualifications",
          "permissions_to_act", "disqualification_matches", "load_runs")


def result(officer_id, birth="1970-03-15", kind="natural"):
    item = {"links": {"self": f"/disqualified-officers/{kind}/{officer_id}"}}
    if birth is not None:
        item["date_of_birth"] = birth
    return item


def search(*items, total=None):
    return 200, {"total_results": len(items) if total is None else total,
                 "items": list(items)}


def details(forename="Alex", surname="SAMPLE", other="Quinn", birth="1970-03-15",
            disqualifications=None, permissions=None):
    if disqualifications is None:
        disqualifications = [{"case_identifier": "CASE1",
                              "disqualified_from": "2025-01-01",
                              "disqualified_until": "2030-01-01",
                              "company_names": ["Invented Old Co"]}]
    return 200, {"forename": forename, "other_forenames": other, "surname": surname,
                 "date_of_birth": birth, "disqualifications": disqualifications,
                 "permissions_to_act": permissions or []}


class FakeClient:
    """Answers by name searched and by officer ID; records every request.

    A list of answers for a name gives its pages in turn.
    """

    def __init__(self, searches=None, officers=None, before=None):
        self.searches = searches or {}
        self.officers = officers or {}
        self.requests = []
        self.before = before

    def get(self, path, params=None):
        if self.before:
            self.before()
        if params:
            ident = params["q"]
            self.requests.append(("search", ident, params["start_index"]))
            answer = self.searches.get(ident, search())
            if isinstance(answer, list):
                answer = answer[sum(r[1] == ident for r in self.requests) - 1]
        else:
            ident = path.rsplit("/", 1)[1]
            self.requests.append(("details", ident))
            answer = self.officers[ident]
        if isinstance(answer, Exception):
            raise answer
        return answer


class LoadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = self.root / "links.duckdb"
        con = connect(self.db)
        init_schema(con)
        con.close()

    def sql(self, statement, values=None):
        con = connect(self.db)
        try:
            return con.execute(statement, values).fetchall()
        finally:
            con.close()

    def officer(self, key=ALEX, month=3, year=1970, company="TS000001"):
        self.sql("INSERT INTO officers VALUES (?, 'OFF1', 'SAMPLE, Alex Quinn', "
                 "'director', DATE '2020-01-01', ?, ?, ?, TIMESTAMP '2026-12-23')",
                 [company, month, year, key])

    def cache(self, max_age=30):
        return ResponseCache(self.root / "raw", BASE, max_age,
                             datetime.now(timezone.utc))

    def load(self, client, max_age=30):
        return load_disqualifications(self.db, client, self.cache(max_age))

    def snapshot(self):
        return {t: sorted(self.sql(f"SELECT * FROM {t}"), key=repr) for t in TABLES}


class SearchTests(LoadTest):
    # REQ-DISQ-020
    def test_one_search_per_distinct_name_with_a_birth_date(self):
        self.officer("ZOE SAMPLE")
        self.officer(ALEX)
        self.officer(ALEX, month=4, company="TS000002")
        self.officer("NO MONTH", month=None)
        self.officer("NO YEAR", year=None)
        self.officer(None)
        client = FakeClient()
        self.assertEqual(self.load(client), (2, 0, 0, 0, 0))
        self.assertEqual(client.requests,
                         [("search", ALEX, 0), ("search", "ZOE SAMPLE", 0)])

    # REQ-DISQ-023
    def test_births_of_every_officer_of_the_name_select_candidates(self):
        self.officer()
        self.officer(month=4, company="TS000002")
        client = FakeClient(
            {ALEX: search(result("DQ1"), result("DQ2", "1970-04-01"),
                          result("DQ3", "1980-01-01"),
                          result("DQ4", kind="corporate"))},
            {"DQ1": details(), "DQ2": details(birth="1970-04-01")})
        self.assertEqual(self.load(client)[1], 2)
        self.assertEqual([r[1] for r in client.requests if r[0] == "details"],
                         ["DQ1", "DQ2"])

    # REQ-DISQ-022
    def test_truncated_search_is_counted(self):
        self.officer()
        page = search(result("DQ1", "1980-01-01"), total=9)
        client = FakeClient({ALEX: [page] * 5})
        self.assertEqual(self.load(client), (1, 0, 0, 1, 0))

    # REQ-DISQ-026
    def test_details_not_found_are_counted_once_and_read_once(self):
        self.officer()
        self.officer("SAM SAMPLE")
        found = search(result("GONE"), result("DQ1"))
        client = FakeClient({ALEX: found, "SAM SAMPLE": found},
                            {"GONE": (404, None), "DQ1": details()})
        self.assertEqual(self.load(client, max_age=0), (2, 1, 1, 0, 1))
        self.assertEqual([r[1] for r in client.requests if r[0] == "details"],
                         ["GONE", "DQ1"])


class StoreTests(LoadTest):
    # REQ-DISQ-025, REQ-DISQ-029
    def test_only_officers_equal_in_name_and_birth_are_stored(self):
        self.officer()
        client = FakeClient(
            {ALEX: search(result("DQ1", None), result("DQ2", None),
                          result("DQ3", None), result("DQ4", None))},
            {"DQ1": details(permissions=[{
                "company_names": ["Invented A Ltd", "Invented B Ltd"],
                "granted_on": "2025-01-01", "expires_on": "2026-01-01",
                "court_name": "Invented Court"}]),
             "DQ2": details(forename="Other"),
             "DQ3": details(birth="1971-03-15"),
             "DQ4": details(birth=None)})
        self.assertEqual(self.load(client), (1, 1, 1, 0, 0))
        self.assertEqual(
            self.sql("SELECT officer_id, name, birth_month, birth_year, name_key "
                     "FROM disqualified_officers"),
            [("DQ1", "Alex Quinn SAMPLE", 3, 1970, ALEX)])
        self.assertEqual(
            self.sql("SELECT * FROM disqualifications"),
            [("DQ1", 1, "CASE1", date(2025, 1, 1), date(2030, 1, 1), False,
              ["Invented Old Co"])])
        self.assertEqual(
            self.sql("SELECT company_name, court_name FROM permissions_to_act "
                     "ORDER BY 1"),
            [("Invented A Ltd", "Invented Court"),
             ("Invented B Ltd", "Invented Court")])
        self.assertEqual(
            self.sql("SELECT disqualified_officer_id FROM disqualification_matches"),
            [("DQ1",)])

    # REQ-DISQ-025
    def test_missing_values_and_several_batches(self):
        self.officer()
        entries = [{"disqualified_until": "rubbish"}, {"company_names": []},
                   {"company_names": ["Invented Old Co"]}]
        client = FakeClient({ALEX: search(result("DQ1"))},
                            {"DQ1": details(disqualifications=entries)})
        with mock.patch.object(module, "_BATCH", 2):
            self.load(client)
        self.assertEqual(
            self.sql('SELECT "position", disqualified_until_unreadable, '
                     "company_names FROM disqualifications ORDER BY 1"),
            [(1, True, None), (2, False, []), (3, False, ["Invented Old Co"])])

    # REQ-DISQ-025
    def test_a_new_load_replaces_the_rows(self):
        self.officer()
        self.load(FakeClient({ALEX: search(result("DQ1"))}, {"DQ1": details()}))
        self.assertEqual(self.load(FakeClient(), max_age=0), (1, 0, 0, 0, 0))
        for table in TABLES[1:5]:
            self.assertEqual(self.sql(f"SELECT * FROM {table}"), [], table)

    # REQ-DISQ-028
    def test_load_run_is_recorded(self):
        self.officer()
        client = FakeClient({ALEX: search(result("DQ1"))}, {"DQ1": details()})
        before = datetime.now(timezone.utc).date()
        self.load(client)
        [row] = self.sql(
            'SELECT feed, source_file, snapshot_date, "rows", rejected_rows, '
            "repaired_rows, suppliers_without_id, started_at <= finished_at "
            "FROM load_runs")
        self.assertIn(row[2], (before, datetime.now(timezone.utc).date()))
        self.assertEqual(row[:2] + row[3:],
                         ("disqualifications", None, 1, 0, 0, 0, True))


class FailureTests(LoadTest):
    """A first load has succeeded; one cache entry has since expired."""

    def setUp(self):
        super().setUp()
        self.officer()
        self.load(FakeClient({ALEX: search(result("DQ1"))}, {"DQ1": details()}))
        written = set((self.root / "raw").rglob("*.json"))
        entry = self.cache().put("search", "OLD NAME", 0, 404, None)
        [self.old] = set((self.root / "raw").rglob("*.json")) - written
        self.old.write_text(self.old.read_text().replace(
            entry.cached_at.isoformat(),
            (entry.cached_at - timedelta(days=60)).isoformat()))

    # REQ-DISQ-012, REQ-DISQ-049
    def test_database_write_failure_rolls_back_and_keeps_the_cache(self):
        self.officer("SAM SAMPLE")
        before = self.snapshot()
        client = FakeClient({"SAM SAMPLE": search(result("DQ2"))},
                            {"DQ2": details(forename="Sam", other=None)})
        with mock.patch.object(module, "rebuild_matches",
                               side_effect=duckdb.IOException("invented")):
            with self.assertRaises(duckdb.IOException):
                self.load(client)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.old.exists())
        again = FakeClient()
        self.load(again)
        self.assertEqual(again.requests, [])

    # REQ-DISQ-012
    def test_failed_request_changes_no_row(self):
        before = self.snapshot()
        client = FakeClient({ALEX: LinksError("request failed with HTTP 500")})
        with self.assertRaises(LinksError):
            self.load(client, max_age=0)
        self.assertEqual(self.snapshot(), before)

    # REQ-DISQ-049
    def test_expired_entries_are_purged_after_success(self):
        self.load(FakeClient())
        self.assertFalse(self.old.exists())

    # REQ-NFR-004
    def test_database_is_closed_while_fetching(self):
        opened = []
        real = module.connect

        def tracking(path):
            opened.append(real(path))
            return opened[-1]

        def closed():
            for con in opened:
                with self.assertRaises(duckdb.ConnectionException):
                    con.execute("SELECT 1")

        client = FakeClient(before=closed)
        with mock.patch.object(module, "connect", tracking):
            self.load(client, max_age=0)
        self.assertTrue(client.requests)
        self.assertEqual(len(opened), 2)


if __name__ == "__main__":
    unittest.main()
