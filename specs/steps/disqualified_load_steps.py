"""Officer list, name search and candidate steps (REQ-DISQ-013, 016, 017, 018,
020 to 030, 050, 055, 057, 062).

Steps used by more than one step file are in disqualified_common_steps.py;
helpers are in disqualified_support.py. All data is invented.
"""
from datetime import date

from behave import given, then, when

import disqualified_support as disq
import support
from common_steps import table_has_rows


def _assert_rows(context, sql, expected, params=None):
    actual = support.query(context, sql, params)
    assert actual == expected, f"rows {actual}, expected {expected}"


# Officer lists (REQ-DISQ-016, 017, 018, 029, 055)

@given("a linked company with {total:d} officers, among them {resigned:d} resigned and "
       "{secretaries:d} current secretaries")
def company_with_many_officers(context, total, resigned, secretaries):
    api = disq.start(context)
    disq.link_companies(context, {disq.NUMBER_1: 1})
    # Resigned officers are spread over both pages; secretaries are at the end.
    gone = set(range(0, resigned * 7, 7))
    clerks = set(range(total - 1, total - 1 - secretaries * 2, -2))
    items = []
    for index in range(total):
        changes = {}
        if index in gone:
            changes["resigned_on"] = "2024-01-01"
        elif index in clerks:
            changes["role"] = "secretary"
        items.append(disq.officer_item(f"OFF{index}", f"INVENTED{index}, Sam", **changes))
    assert sum("resigned_on" in item for item in items) == resigned
    assert sum(item["officer_role"] == "secretary" for item in items) == secretaries
    api.officers[disq.NUMBER_1] = items


@then("the fixture API received requests with start_index {first:d} and {second:d}")
def requests_with_start_index(context, first, second):
    actual = [request.start for request in context.api.of_kind("officers")]
    assert actual == [first, second], f"start_index values {actual}, expected {[first, second]}"


# The Given form of the shared '"<table>" has N row', which is a Then step
@given('"{table:w}" has {count:d} row')
def given_table_has_row(context, table, count):
    table_has_rows(context, table, count)


@given("the fixture API now lists the director as resigned")
def director_now_resigned(context):
    context.api.officers[disq.NUMBER_1] = [disq.officer_item(resigned_on="2024-01-01")]


@given('the fixture case where the director has resigned_on "{value:Quoted}"')
def director_resigned_on(context, value):
    disq.fixture_case(context, resigned_on=value)


@then('the "load_runs" row with feed "{feed:Quoted}" has rejected_rows {count:d}')
def feed_rejected_rows(context, feed, count):
    _assert_rows(context, "SELECT rejected_rows FROM load_runs WHERE feed = ?", [(count,)],
                 [feed])


@given("the fixture case where the officer list of TS000002 answers HTTP 404")
def officer_list_not_found(context):
    api = disq.fixture_case(context)
    api.on("officers", disq.Reply(status=404), ident=disq.NUMBER_2)


# Name searches (REQ-DISQ-020 to 022, 027, 050, 057)

@then('the fixture API received one search, with q "{query:Quoted}" and items_per_page {size:d}')
def one_search(context, query, size):
    actual = [(request.ident, request.items_per_page)
              for request in context.api.of_kind("search")]
    assert actual == [(query, str(size))], f"searches {actual}"


@given('current officers "SAMPLE, Alex Quinn" at two linked companies, "EXAMPLE-TEST, Jo, Dr" '
       "born 4/1980, and one officer with no date of birth")
def officers_with_repeated_name(context):
    api = disq.start(context)
    disq.link_companies(context, {disq.NUMBER_1: 1, disq.NUMBER_2: 1})
    api.officers[disq.NUMBER_1] = [
        disq.officer_item(),
        disq.officer_item("OFF2", "EXAMPLE-TEST, Jo, Dr", born="1980-04")]
    api.officers[disq.NUMBER_2] = [
        disq.officer_item(),
        disq.officer_item("OFF3", "NOBIRTH, Casey", born=None)]


@given("officers are loaded")
def officers_are_loaded(context):
    disq.assert_succeeded(disq.load_officers(context))


@then('the fixture API received exactly {count:d} searches, with q "{first:Quoted}" and '
      '"{second:Quoted}"')
def exact_searches(context, count, first, second):
    actual = sorted(request.ident for request in context.api.of_kind("search"))
    assert len(actual) == count and actual == sorted([first, second]), f"searches {actual}"


@given("officers loaded and a fixture API whose search has {results:d} results")
def search_with_many_results(context, results):
    api = disq.fixture_case(context)
    # Another birth year: no result is a candidate, so only searches are made.
    api.searches[disq.DIRECTOR_KEY] = [
        disq.search_item(f"DQ{index}", born="1950-01-01") for index in range(results)]
    disq.assert_succeeded(disq.load_officers(context))


@then("the fixture API received {pages:d} search requests")
def search_request_count(context, pages):
    actual = [request.start for request in context.api.of_kind("search")]
    expected = [page * 100 for page in range(pages)]
    assert actual == expected, f"search start_index values {actual}, expected {expected}"


@then('the output contains "{text:Quoted}"')
def output_contains(context, text):
    output = context.result.stdout + context.result.stderr
    assert text in output, f"{text!r} not in output: {output!r}"


@given("the fixture case where every officer list and name search answers only total_results 0")
def lists_without_items(context):
    api = disq.fixture_case(context)
    for kind in ("officers", "search"):
        api.on(kind, disq.Reply(body={"total_results": 0}))


@given("the fixture case with officers loaded and a name search that answers HTTP 404")
def search_not_found(context):
    api = disq.fixture_case(context)
    disq.assert_succeeded(disq.load_officers(context))
    api.on("search", disq.Reply(status=404))


# Candidates, details and matches (REQ-DISQ-023 to 030)

@given("the search returns a {kind:w} result with date_of_birth {dob}")
def search_returns(context, kind, dob):
    assert kind in ("natural", "corporate"), f"unknown kind {kind}"
    context.api.searches[disq.DIRECTOR_KEY] = [
        disq.search_item(kind=kind, born=None if dob == "missing" else dob)]


@then("the number of detail requests is {count:d}")
def detail_request_count(context, count):
    disq.assert_succeeded(*context.load_results)
    assert context.api.of_kind("search"), "no search was made"
    actual = [request.path for request in context.api.requests
              if request.path.startswith("/disqualified-officers/")]
    assert len(actual) == count, f"detail requests {actual}, expected {count}"


@given('the disqualified officer\'s details have name "{name:Quoted}" and date_of_birth '
       '"{dob:Quoted}"')
def details_have_name_and_birth(context, name, dob):
    forename, *others, surname = name.split()
    context.api.details[disq.DISQUALIFIED_ID] = disq.details(
        forename=forename, other_forenames=" ".join(others) or None, surname=surname,
        born=dob or None)


@given("the fixture case with officers loaded and details that answer HTTP 404")
def details_not_found(context):
    api = disq.fixture_case(context)
    disq.assert_succeeded(disq.load_officers(context))
    api.on("details", disq.Reply(status=404))


@then('"disqualified_officers" has 1 row with birth_month {month:d} and birth_year {year:d}')
def disqualified_officer_birth(context, month, year):
    _assert_rows(context, "SELECT birth_month, birth_year FROM disqualified_officers",
                 [(month, year)])


@then('"disqualifications" has 1 row from {start:Date} until {end:Date}')
def disqualification_period(context, start, end):
    _assert_rows(context, "SELECT disqualified_from, disqualified_until FROM disqualifications",
                 [(date.fromisoformat(start), date.fromisoformat(end))])


@then('"disqualification_matches" has 1 row with method "{method:Quoted}" and status '
      '"{status:Quoted}"')
def match_method_and_status(context, method, status):
    _assert_rows(context, "SELECT method, status FROM disqualification_matches",
                 [(method, status)])


# Missing and unreadable fields (REQ-DISQ-013)

@given("a fixture API whose list items and disqualification details lack or garble optional "
       "fields other than resigned_on and disqualified_until")
def garbled_optional_fields(context):
    api = disq.fixture_case(context)
    garbled = {"name": {"text": "x"}, "officer_role": ["director"], "date_of_birth": "unknown",
               "links": "none"}  # and no appointed_on
    api.officers[disq.NUMBER_1] = [disq.officer_item(appointed_on="not-a-date"), garbled]
    body = disq.details()
    body["disqualifications"] = [{
        "case_identifier": {"id": 1}, "disqualified_from": "not-a-date",
        "disqualified_until": "2030-01-01", "company_names": "not a list"}]
    body["permissions_to_act"] = [{
        "company_names": [disq.company_name(disq.NUMBER_1)], "granted_on": "not-a-date",
        "court_name": []}]  # and no expires_on
    api.details[disq.DISQUALIFIED_ID] = body


@then("the affected columns are null")
def affected_columns_null(context):
    _assert_rows(
        context,
        "SELECT officer_id, name, officer_role, appointed_on, birth_month, birth_year, name_key "
        "FROM officers ORDER BY officer_id NULLS LAST",
        [(disq.DIRECTOR_ID, disq.DIRECTOR_NAME, "director", None, 3, 1970, disq.DIRECTOR_KEY),
         (None,) * 7])
    _assert_rows(
        context,
        "SELECT case_identifier, disqualified_from, company_names, disqualified_until, "
        "disqualified_until_unreadable FROM disqualifications",
        [(None, None, None, date(2030, 1, 1), False)])
    _assert_rows(
        context,
        "SELECT company_name, granted_on, expires_on, court_name FROM permissions_to_act",
        [(disq.company_name(disq.NUMBER_1), None, None, None)])
