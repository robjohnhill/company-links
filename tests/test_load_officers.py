"""Unit tests for the officers load. Invented data, fake client only."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import duckdb

from links.db import connect, init_schema
from links.disqualified import load_officers as module
from links.disqualified.cache import ResponseCache
from links.disqualified.load_officers import load_officers
from links.errors import LinksError

BASE = "http://127.0.0.1:9"
PATH = "/company/{}/officers"


def officer(name="SAMPLE, Alex Quinn", officer_id="OFF1", **extra):
    return {"name": name, "officer_role": "director", "appointed_on": "2020-01-01",
            "date_of_birth": {"month": 3, "year": 1970},
            "links": {"officer": {"appointments": f"/officers/{officer_id}/appointments"}},
            **extra}


def page(*items, total=None):
    return 200, {"total_results": len(items) if total is None else total,
                 "items": list(items)}


class FakeClient:
    """Answers by company number; a list gives one answer per request."""

    def __init__(self, answers, before=None):
        self.answers = {number: list(value) if isinstance(value, list) else [value]
                        for number, value in answers.items()}
        self.requests = []
        self.before = before

    def get(self, path, params=None):
        if self.before:
            self.before()
        self.requests.append(path)
        answer = self.answers[path.split("/")[2]].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class LoadOfficersTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.db = self.directory / "links.duckdb"
        con = connect(self.db)
        init_schema(con)
        con.close()

    def cache(self, max_age=30):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        return ResponseCache(self.directory / "raw", BASE, max_age, now)

    def sql(self, statement, params=None):
        con = connect(self.db)
        try:
            return con.execute(statement, params).fetchall()
        finally:
            con.close()

    def link(self, *numbers):
        for number in numbers:
            self.sql("INSERT INTO supplier_company_links (company_number) VALUES (?)",
                     [number])

    def old_officer(self):
        self.sql("INSERT INTO officers (company_number, name) VALUES ('TS000009', 'OLD')")

    def load(self, answers, **kwargs):
        client = FakeClient(answers, **kwargs)
        return load_officers(self.db, client, self.cache()), client

    # REQ-DISQ-015
    def test_reads_each_linked_company_once_and_no_other(self):
        self.link("TS000002", "TS000001", "TS000002", None)
        self.sql("INSERT INTO companies (company_number) VALUES ('TS000003')")
        _, client = self.load({"TS000001": page(), "TS000002": page()})
        self.assertEqual(client.requests,
                         [PATH.format("TS000001"), PATH.format("TS000002")])

    # REQ-DISQ-017, REQ-DISQ-019
    def test_replaces_officers_with_the_current_ones(self):
        self.old_officer()
        self.link("TS000001")
        result, _ = self.load({"TS000001": page(
            officer(), officer(officer_id="OFF2", resigned_on="2021-01-01"),
            officer(officer_id="OFF3", officer_role="corporate-secretary"))})
        self.assertEqual(result, (1, 1, 0))
        rows = self.sql("SELECT company_number, officer_id, name, officer_role, "
                        "appointed_on, birth_month, birth_year, name_key, fetched_at "
                        "FROM officers")
        self.assertEqual(rows[0][:8], (
            "TS000001", "OFF1", "SAMPLE, Alex Quinn", "director",
            date(2020, 1, 1), 3, 1970, "ALEX QUINN SAMPLE"))
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(rows[0][8])

    # REQ-DISQ-017
    def test_inserts_every_batch(self):
        self.link("TS000001")
        items = [officer(officer_id=f"OFF{n}") for n in range(5)]
        with mock.patch.object(module, "_BATCH", 2):
            self.load({"TS000001": page(*items)})
        self.assertEqual(
            self.sql("SELECT officer_id FROM officers ORDER BY 1"),
            [(f"OFF{n}",) for n in range(5)])

    # REQ-DISQ-018, REQ-DISQ-019
    def test_counts_companies_found_and_not_found(self):
        self.link("TS000001", "TS000002", "TS000003")
        result, _ = self.load({"TS000001": (404, None), "TS000002": page(),
                               "TS000003": page(officer())})
        self.assertEqual(result, (1, 2, 1))

    # REQ-DISQ-028, REQ-DISQ-062
    def test_records_the_run(self):
        self.link("TS000001")
        before = datetime.now(timezone.utc).replace(tzinfo=None)
        self.load({"TS000001": page(
            officer(), officer(resigned_on="not a date"),
            officer(officer_role="secretary", resigned_on="not a date"))})
        (run,) = self.sql(
            'SELECT feed, source_file, snapshot_date, "rows", rejected_rows, '
            "repaired_rows, suppliers_without_id, started_at, finished_at "
            "FROM load_runs")
        self.assertEqual(run[:7], ("officers", None, run[7].date(), 1, 1, 0, 0))
        self.assertLessEqual(before - timedelta(seconds=1), run[7])
        self.assertLessEqual(run[7], run[8])

    # REQ-DISQ-029
    def test_rebuilds_the_matches(self):
        self.link("TS000001")
        self.sql("INSERT INTO disqualified_officers (officer_id, birth_month, "
                 "birth_year, name_key) VALUES ('DQ1', 3, 1970, 'ALEX QUINN SAMPLE')")
        self.sql('INSERT INTO disqualifications (officer_id, "position", '
                 "disqualified_from) VALUES ('DQ1', 1, DATE '2025-01-01')")
        self.sql("INSERT INTO disqualification_matches (company_number) "
                 "VALUES ('TS000009')")
        self.load({"TS000001": page(officer())})
        self.assertEqual(
            self.sql("SELECT company_number, disqualified_officer_id, method "
                     "FROM disqualification_matches"),
            [("TS000001", "DQ1", "name_birth_month_year")])

    def test_database_is_closed_while_fetching(self):
        self.link("TS000001")

        def open_with_other_settings():  # refused while another connection is open
            duckdb.connect(str(self.db)).close()

        self.load({"TS000001": page()}, before=open_with_other_settings)

    # REQ-DISQ-012
    def test_a_failed_request_changes_nothing_and_does_not_purge(self):
        self.old_officer()
        self.link("TS000001", "TS000002")
        with mock.patch.object(ResponseCache, "purge") as purge:
            with self.assertRaises(LinksError):
                self.load({"TS000001": page(officer()),
                           "TS000002": LinksError("request failed with HTTP 500")})
        purge.assert_not_called()
        self.assertEqual(self.sql("SELECT name FROM officers"), [("OLD",)])
        self.assertEqual(self.sql("SELECT * FROM load_runs"), [])
        self.assertIsNotNone(self.cache().get("officers", "TS000001"))

    # REQ-DISQ-012
    def test_a_database_write_failure_rolls_back(self):
        self.old_officer()
        self.link("TS000001")
        self.sql("DROP TABLE load_runs")
        self.sql('CREATE TABLE load_runs (feed VARCHAR CHECK (feed <> \'officers\'), '
                 'source_file VARCHAR, snapshot_date DATE, "rows" BIGINT, '
                 "rejected_rows BIGINT, repaired_rows BIGINT, started_at TIMESTAMP, "
                 "finished_at TIMESTAMP, suppliers_without_id BIGINT)")
        self.sql("INSERT INTO disqualification_matches (company_number) "
                 "VALUES ('TS000009')")
        with mock.patch.object(ResponseCache, "purge") as purge:
            with self.assertRaises(duckdb.ConstraintException):
                self.load({"TS000001": page(officer())})
        purge.assert_not_called()
        self.assertEqual(self.sql("SELECT name FROM officers"), [("OLD",)])
        self.assertEqual(
            self.sql("SELECT company_number FROM disqualification_matches"),
            [("TS000009",)])

    # REQ-DISQ-049
    def test_purges_only_after_the_commit(self):
        self.link("TS000001")
        runs = []
        with mock.patch.object(
                ResponseCache, "purge",
                lambda cache: runs.extend(self.sql("SELECT feed FROM load_runs"))):
            self.load({"TS000001": page(officer())})
        self.assertEqual(runs, [("officers",)])

    # REQ-NFR-004
    def test_a_cached_load_sends_no_request(self):
        self.link("TS000001", "TS000002")
        first, _ = self.load({"TS000001": page(officer()), "TS000002": (404, None)})
        second, client = self.load({})
        self.assertEqual((second, client.requests), (first, []))


if __name__ == "__main__":
    unittest.main()
