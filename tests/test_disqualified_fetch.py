"""Unit tests for reading through the cache. Invented data, fake client only."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from links.disqualified.cache import ResponseCache
from links.disqualified.fetch import (ListResult, read_details,
                                      read_officer_list, read_search)
from links.errors import LinksError

BASE = "http://127.0.0.1:9"
COMPANY = "TS000001"
NAME = "ALEX QUINN SAMPLE"
INCOMPLETE = "a list response is incomplete"
DETAILS = {"forename": "Alex", "surname": "SAMPLE", "nationality": "Invented",
           "disqualifications": [{"case_identifier": "CASE1"}]}


def page(total, count):
    return 200, {"total_results": total, "items": [{"name": "X"}] * count}


class FakeClient:
    """Gives the scripted answers in order; raises those that are exceptions."""

    def __init__(self, *answers, before=None):
        self.answers = list(answers)
        self.requests = []
        self.before = before

    def get(self, path, params=None):
        if self.before:
            self.before()
        self.requests.append((path, params))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def starts(self):
        return [params["start_index"] for _, params in self.requests]


class FetchTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.raw = Path(temporary.name)
        self.cache = self.new_cache()

    def new_cache(self, max_age=30):
        return ResponseCache(self.raw, BASE, max_age, datetime(2026, 12, 23))

    def files(self):
        return [p for p in self.raw.rglob("*") if p.is_file()]

    def assert_fails(self, message, read, client, ident):
        with self.assertRaises(LinksError) as caught:
            read(client, self.cache, ident)
        self.assertEqual(str(caught.exception), message)


class ListTest(FetchTest):
    # REQ-DISQ-016
    def test_officer_list_reads_every_page(self):
        client = FakeClient(page(150, 100), page(150, 50))
        result = read_officer_list(client, self.cache, COMPANY)
        self.assertEqual(client.requests, [
            ("/company/TS000001/officers",
             {"items_per_page": 100, "start_index": start}) for start in (0, 100)])
        self.assertEqual([len(p.body["items"]) for p in result.pages], [100, 50])
        self.assertTrue(result.found)
        self.assertFalse(result.truncated)

    # REQ-DISQ-016
    def test_small_pages_advance_by_items_received(self):
        client = FakeClient(page(80, 35), page(80, 35), page(80, 10))
        read_officer_list(client, self.cache, COMPANY)
        self.assertEqual(client.starts, [0, 35, 70])

    # REQ-DISQ-016
    def test_the_latest_total_decides_the_end(self):
        client = FakeClient(page(3, 2), page(5, 2), page(5, 1))
        read_officer_list(client, self.cache, COMPANY)
        self.assertEqual(client.starts, [0, 2, 4])

    # REQ-DISQ-016
    def test_officer_list_has_no_page_limit(self):
        client = FakeClient(*[page(700, 100)] * 7)
        result = read_officer_list(client, self.cache, COMPANY)
        self.assertEqual(len(result.pages), 7)
        self.assertFalse(result.truncated)

    def test_company_number_is_quoted(self):
        client = FakeClient(page(0, 0))
        read_officer_list(client, self.cache, "A/B ?")
        self.assertEqual(client.requests[0][0], "/company/A%2FB%20%3F/officers")

    # REQ-DISQ-021 REQ-DISQ-022
    def test_search_stops_after_five_pages(self):
        for total, sizes, truncated in ((150, (100, 50), False),
                                        (500, (100,) * 5, False),
                                        (501, (100,) * 5, True),
                                        (60, (10,) * 5, True)):
            with self.subTest(total=total):
                client = FakeClient(*[page(total, size) for size in sizes])
                result = read_search(client, self.cache, f"NAME {total}")
                self.assertEqual(len(client.requests), len(sizes))
                self.assertEqual(len(result.pages), len(sizes))
                self.assertIs(result.truncated, truncated)
                # The same answer from the cache
                self.assertEqual(
                    read_search(FakeClient(), self.cache, f"NAME {total}"), result)

    # REQ-DISQ-021
    def test_search_request(self):
        client = FakeClient(page(1, 1))
        read_search(client, self.cache, NAME)
        self.assertEqual(client.requests, [
            ("/search/disqualified-officers",
             {"q": NAME, "items_per_page": 100, "start_index": 0})])

    # REQ-DISQ-018 REQ-DISQ-057 REQ-DISQ-010
    def test_404_on_the_first_page_is_not_found_and_cached(self):
        for read, ident in ((read_officer_list, COMPANY), (read_search, NAME)):
            with self.subTest(read=read.__name__):
                expected = ListResult(found=False, pages=[], truncated=False)
                self.assertEqual(
                    read(FakeClient((404, None)), self.cache, ident), expected)
                self.assertEqual(read(FakeClient(), self.cache, ident), expected)

    # REQ-DISQ-050
    def test_no_results_needs_no_items(self):
        for body in ({"total_results": 0}, {"total_results": 0, "items": "x"},
                     {"total_results": 0, "items": []}):
            with self.subTest(body=body):
                result = read_search(FakeClient((200, body)), self.new_cache(0), NAME)
                self.assertTrue(result.found)
                self.assertEqual(len(result.pages), 1)
                self.assertFalse(result.pages[0].body["items"])

    # REQ-DISQ-050 REQ-DISQ-051 REQ-DISQ-053 REQ-DISQ-054
    def test_incomplete_list_fails_and_keeps_no_page(self):
        bad = {
            "empty object": (200, {}),
            "items not an array": (200, {"total_results": 3, "items": {}}),
            "items not objects": (200, {"total_results": 3, "items": [1]}),
            "no total": (200, {"items": [{}]}),
            "text total": (200, {"total_results": "3", "items": [{}]}),
            "boolean total": (200, {"total_results": True, "items": [{}]}),
            "fractional total": (200, {"total_results": 1.5, "items": [{}]}),
            "negative total": (200, {"total_results": -1, "items": [{}]}),
            "no items left": page(3, 0),
        }
        for read, ident in ((read_officer_list, COMPANY), (read_search, NAME)):
            for problem, answer in bad.items():
                with self.subTest(read=read.__name__, problem=problem, page=1):
                    self.assert_fails(INCOMPLETE, read, FakeClient(answer), ident)
                    self.assertEqual(self.files(), [])
            for problem, answer in {**bad, "404": (404, None)}.items():
                with self.subTest(read=read.__name__, problem=problem, page=2):
                    self.assert_fails(INCOMPLETE, read,
                                      FakeClient(page(3, 2), answer), ident)
                    self.assertEqual(self.files(), [])

    # REQ-DISQ-054
    def test_incomplete_list_leaves_other_lists_cached(self):
        read_officer_list(FakeClient(page(1, 1)), self.cache, "TS000002")
        self.assert_fails(INCOMPLETE, read_officer_list,
                          FakeClient((200, {})), COMPANY)
        read_officer_list(FakeClient(), self.cache, "TS000002")

    # REQ-DISQ-010 REQ-DISQ-012
    def test_other_failure_keeps_cached_pages(self):
        error = "request failed with HTTP 500"
        self.assert_fails(error, read_officer_list,
                          FakeClient(page(3, 2), LinksError(error)), COMPANY)
        resumed = FakeClient(page(3, 1))
        result = read_officer_list(resumed, self.cache, COMPANY)
        self.assertEqual(resumed.starts, [2])
        self.assertEqual(len(result.pages), 2)

    # REQ-DISQ-010
    def test_each_page_is_cached_before_the_next_request(self):
        cached = []
        client = FakeClient(page(3, 1), page(3, 1), page(3, 1),
                            before=lambda: cached.append(len(self.files())))
        read_officer_list(client, self.cache, COMPANY)
        self.assertEqual(cached, [0, 1, 2])

    # REQ-DISQ-010
    def test_pages_are_reduced(self):
        body = {"total_results": 1, "items": [{"name": "X", "address": "Y"}]}
        result = read_officer_list(FakeClient((200, body)), self.cache, COMPANY)
        self.assertNotIn("address", result.pages[0].body["items"][0])


class DetailsTest(FetchTest):
    # REQ-DISQ-010
    def test_details_are_reduced_and_cached(self):
        client = FakeClient((200, DETAILS))
        entry = read_details(client, self.cache, "DQ/1")
        self.assertEqual(client.requests,
                         [("/disqualified-officers/natural/DQ%2F1", None)])
        self.assertEqual(entry.status, 200)
        self.assertEqual(entry.body["forename"], "Alex")
        self.assertNotIn("nationality", entry.body)
        self.assertEqual(read_details(FakeClient(), self.new_cache(), "DQ/1"), entry)

    # REQ-DISQ-026
    def test_404_is_returned_and_cached(self):
        entry = read_details(FakeClient((404, None)), self.cache, "DQ1")
        self.assertEqual((entry.status, entry.body), (404, None))
        self.assertEqual(read_details(FakeClient(), self.new_cache(), "DQ1"), entry)

    # REQ-DISQ-052
    def test_missing_disqualifications_fail_and_are_not_cached(self):
        for body in ({}, {"disqualifications": {}}, {"disqualifications": [1]}):
            with self.subTest(body=body):
                self.assert_fails("details response has no disqualifications list",
                                  read_details, FakeClient((200, body)), "DQ1")
                self.assertEqual(self.files(), [])
        # A failed read is not remembered
        read_details(FakeClient((200, DETAILS)), self.cache, "DQ1")

    # REQ-DISQ-026 (design 4.3: read once per run, even with --max-age 0)
    def test_read_once_per_run_with_max_age_0(self):
        for answer in ((200, DETAILS), (404, None)):
            with self.subTest(status=answer[0]):
                run = self.new_cache(0)
                client = FakeClient(answer, answer)
                first = read_details(client, run, "DQ1")
                self.assertIs(read_details(client, run, "DQ1"), first)
                self.assertEqual(len(client.requests), 1)
                read_details(client, self.new_cache(0), "DQ1")  # the next run
                self.assertEqual(len(client.requests), 2)


if __name__ == "__main__":
    unittest.main()
