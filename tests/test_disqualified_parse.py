import json
import unittest
from datetime import date, datetime

from links.disqualified.parse import (
    Disqualification, OfficerRow, Permission, candidate_ids, disqualified_record,
    officer_rows, reduce_details, reduce_officers_page, reduce_search_page,
)

FETCHED = datetime(2026, 1, 2, 3, 4, 5)
GARBLED = (None, True, 7, 1.5, "", "x", [], ["x"], {}, {"x": "x"})
EXTRA = {"address": {"locality": "PRIVATE"}, "nationality": "PRIVATE",
         "occupation": "PRIVATE", "country_of_residence": "PRIVATE"}


def officer(**changes):
    item = {"name": "SAMPLE, Alex Quinn", "officer_role": "director",
            "appointed_on": "2020-01-01",
            "date_of_birth": {"month": 3, "year": 1970},
            "links": {"officer": {"appointments": "/officers/OFF1/appointments"}}}
    item.update(changes)
    return item


def rows_of(*items):
    page = reduce_officers_page({"total_results": len(items), "items": list(items)})
    return officer_rows("TS000001", page, FETCHED)


def result(link, born=None):
    item = {"links": {"self": link}}
    if born is not None:
        item["date_of_birth"] = born
    return item


def natural(officer_id, born=None):
    return result(f"/disqualified-officers/natural/{officer_id}", born)


def record(**body):
    return disqualified_record("DQ1", reduce_details(body), FETCHED)


class ReduceTest(unittest.TestCase):
    # REQ-NFR-005
    def test_no_unlisted_field_survives(self):
        nested = officer(**EXTRA, title="PRIVATE",
                         date_of_birth={"month": 3, "year": 1970, "day": "PRIVATE"},
                         links={"self": "PRIVATE", "officer": {
                             "appointments": "/officers/O/appointments",
                             "other": "PRIVATE"}})
        pages = [
            reduce_officers_page({**EXTRA, "total_results": 1, "items": [nested]}),
            reduce_search_page({**EXTRA, "total_results": 1, "items": [
                {**EXTRA, "title": "PRIVATE", "date_of_birth": "1970-03-15",
                 "links": {"self": "/a", "other": "PRIVATE"}}]}),
            reduce_details({**EXTRA, "title": "PRIVATE",
                            "date_of_birth": "1970-03-15",
                            "disqualifications": [{**EXTRA, "reason": "PRIVATE"}],
                            "permissions_to_act": [{**EXTRA}]}),
        ]
        text = json.dumps(pages)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("1970-03-15", text)

    # REQ-NFR-005
    def test_kept_fields(self):
        self.assertEqual(
            reduce_officers_page({"total_results": 1, "items": [officer()]}),
            {"total_results": 1,
             "items": [{**officer(), "resigned_on": None}]})
        self.assertEqual(
            reduce_search_page({"total_results": 1,
                                "items": [natural("DQ1", "1970-03-15")]}),
            {"total_results": 1, "items": [
                {"birth": "1970-03",
                 "links": {"self": "/disqualified-officers/natural/DQ1"}}]})

    # REQ-DISQ-050 REQ-DISQ-051
    def test_bad_list_fields_stay_null(self):
        for reduce in (reduce_officers_page, reduce_search_page):
            for body in ({}, {"total_results": "1", "items": {}},
                         {"total_results": True, "items": [1]},
                         {"total_results": 1.0, "items": [{}, "x"]}):
                self.assertEqual(reduce(body),
                                 {"total_results": None, "items": None})

    # REQ-DISQ-052
    def test_bad_disqualifications_stay_null(self):
        for value in (None, "x", {}, [1], [{}, None]):
            self.assertIsNone(
                reduce_details({"disqualifications": value})["disqualifications"])
        self.assertEqual(
            reduce_details({"disqualifications": []})["disqualifications"], [])


class OfficerRowsTest(unittest.TestCase):
    # REQ-DISQ-017
    def test_row(self):
        self.assertEqual(rows_of(officer()), ([OfficerRow(
            "TS000001", "OFF1", "SAMPLE, Alex Quinn", "director",
            date(2020, 1, 1), 3, 1970, "ALEX QUINN SAMPLE", FETCHED)], 0))

    # REQ-DISQ-017 REQ-DISQ-055
    def test_only_current_non_secretaries(self):
        rows, unreadable = rows_of(
            officer(officer_role="corporate-Secretary", resigned_on="bad"),
            officer(officer_role="secretary"),
            officer(resigned_on="2021-01-01"),
            officer(resigned_on="2021-02-30"),
            officer(resigned_on=""),
            officer(resigned_on=20210101),
            officer(resigned_on=None))
        self.assertEqual((len(rows), unreadable), (1, 3))

    # REQ-DISQ-013
    def test_garbled_fields_do_not_stop_the_row(self):
        for field in ("name", "officer_role", "appointed_on", "date_of_birth",
                      "links"):
            for value in GARBLED:
                with self.subTest(field=field, value=value):
                    rows, unreadable = rows_of(officer(**{field: value}))
                    self.assertEqual((len(rows), unreadable), (1, 0))
        rows, _ = rows_of({})
        self.assertEqual(rows, [OfficerRow(
            "TS000001", None, None, None, None, None, None, None, FETCHED)])

    # REQ-DISQ-013
    def test_values_out_of_range_or_shape(self):
        rows, _ = rows_of(officer(
            appointed_on="20200101", name=12, officer_role="\ud800",
            date_of_birth={"month": 13, "year": True},
            links={"officer": {"appointments": "/officers/a/b/appointments"}}))
        row = rows[0]
        self.assertEqual(
            (row.appointed_on, row.name, row.officer_role, row.birth_month,
             row.birth_year, row.officer_id),
            (None, "12", None, None, None, None))

    # REQ-DISQ-050
    def test_page_without_items(self):
        page = reduce_officers_page({"total_results": 0})
        self.assertEqual(officer_rows("TS000002", page, FETCHED), ([], 0))


class CandidateTest(unittest.TestCase):
    def ids(self, *items):
        page = reduce_search_page(
            {"total_results": len(items), "items": list(items)})
        return candidate_ids(page, {(3, 1970)})

    # REQ-DISQ-023
    def test_matching_or_unknown_birth(self):
        self.assertEqual(self.ids(
            natural("A", "1970-03-15"), natural("B"), natural("C", "bad"),
            natural("D", 1970), natural("A", "1970-03-01")),
            ["A", "B", "C", "D"])

    # REQ-DISQ-024
    def test_no_other_result(self):
        self.assertEqual(self.ids(
            natural("A", "1970-04-15"), natural("B", "1971-03-15"),
            result("/disqualified-officers/corporate/C"),
            natural("D/more"), natural("E?q=1"), natural("."), natural(".."),
            natural(""), result(None), result(["x"]), {}, {"links": "x"}), [])


class DisqualifiedRecordTest(unittest.TestCase):
    # REQ-DISQ-025 REQ-DISQ-056
    def test_record(self):
        found = record(
            forename="Alex", other_forenames="Quinn", surname="SAMPLE",
            date_of_birth="1970-03-15",
            disqualifications=[
                {"case_identifier": "CASE1", "disqualified_from": "2025-01-01",
                 "disqualified_until": "2030-01-01",
                 "company_names": ["ONE LTD", None, "", 5]},
                {"disqualified_from": "bad", "disqualified_until": "bad"}],
            permissions_to_act=[
                {"company_names": ["ONE LTD", "TWO LTD"],
                 "granted_on": "2025-02-01", "expires_on": "bad",
                 "court_name": "Invented Court"},
                {"company_names": "x"}, "x"])
        self.assertEqual(
            (found.officer_id, found.name, found.birth_month, found.birth_year,
             found.name_key, found.fetched_at),
            ("DQ1", "Alex Quinn SAMPLE", 3, 1970, "ALEX QUINN SAMPLE", FETCHED))
        self.assertEqual(found.disqualifications, [
            Disqualification("DQ1", 1, "CASE1", date(2025, 1, 1),
                             date(2030, 1, 1), False, ["ONE LTD", "5"]),
            Disqualification("DQ1", 2, None, None, None, True, None)])
        self.assertEqual(found.permissions, [
            Permission("DQ1", name, date(2025, 2, 1), None, "Invented Court")
            for name in ("ONE LTD", "TWO LTD")])

    # REQ-DISQ-013
    def test_garbled_fields_are_null(self):
        for field in ("forename", "other_forenames", "surname", "date_of_birth",
                      "permissions_to_act"):
            for value in GARBLED:
                with self.subTest(field=field, value=value):
                    record(disqualifications=[{}], **{field: value})
        for field in ("case_identifier", "disqualified_from",
                      "disqualified_until", "company_names"):
            for value in GARBLED:
                with self.subTest(field=field, value=value):
                    record(disqualifications=[{field: value}])
        empty = record(disqualifications=[{}])
        self.assertEqual(
            (empty.name, empty.name_key, empty.birth_month, empty.birth_year,
             empty.permissions), (None, None, None, None, []))
        self.assertFalse(empty.disqualifications[0].disqualified_until_unreadable)


if __name__ == "__main__":
    unittest.main()
