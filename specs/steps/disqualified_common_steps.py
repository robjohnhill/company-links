"""Disqualification steps used by more than one step file, and the schema and
officer load scenarios (REQ-DISQ-001, 002, 006, 015, 017, 019, 028).

The Date and Quoted field types are registered in common_steps.py. Helpers are in
disqualified_support.py.
"""
from datetime import date, datetime, timezone

from behave import given, step, then, when

import disqualified_support as disq
import support


# The fixture case

@given("the fixture case")
def the_fixture_case(context):
    disq.fixture_case(context)


@given("the fixture case and a company TS000003 with no contracts")
def fixture_case_with_unlinked_company(context):
    api = disq.fixture_case(context, unlinked=[disq.NUMBER_3])
    # It has an officer, so loading it by mistake would change the counts.
    api.officers[disq.NUMBER_3] = [disq.officer_item("OFF3", "UNLINKED, Robin", born="1980-04")]


@given("the fixture case with officers loaded")
def fixture_case_officers_loaded(context):
    disq.fixture_case(context)
    disq.assert_succeeded(disq.load_officers(context))


@given("the fixture case with both loads run")
def fixture_case_both_loads(context):
    disq.fixture_case(context)
    disq.assert_succeeded(*disq.load_both(context))


@given("the fixture case with both loads run and the report written")
def fixture_case_both_loads_and_report(context):
    fixture_case_both_loads(context)
    context.report_result = disq.write_report(context)
    disq.assert_succeeded(context.report_result)


@given('the fixture case with disqualification from "{start:Quoted}" until "{end:Quoted}"')
def fixture_case_with_period(context, start, end):
    # An empty value means the field is missing.
    disq.fixture_case(context, disqualified_from=start or None, disqualified_until=end or None)


# Loads

@when("I load officers")
def load_officers(context):
    disq.load_officers(context)


@when("I load officers with --max-age {days:d}")
def load_officers_max_age(context, days):
    disq.load_officers(context, "--max-age", str(days))


@when("I load disqualifications")
def load_disqualifications(context):
    disq.load_disqualifications(context)


@when("I load disqualifications with --max-age {days:d}")
def load_disqualifications_max_age(context, days):
    disq.load_disqualifications(context, "--max-age", str(days))


@step("both loads are run")
def both_loads(context):
    disq.load_both(context)


@when("both loads are run and the report is written")
def both_loads_and_report(context):
    disq.load_both(context)
    context.report_result = disq.write_report(context)


# Outcomes

@then("each exit code is 0")
def each_exit_code_is_zero(context):
    disq.assert_succeeded(*context.load_results)


@then('the match has status "{status:Quoted}"')
def match_has_status(context, status):
    disq.assert_succeeded(*context.load_results)
    actual = [row[0] for row in
              support.query(context, "SELECT status FROM disqualification_matches")]
    assert actual == [status], f"match statuses {actual}, expected [{status!r}]"


@then("all database rows are unchanged")
def database_rows_unchanged(context):
    after = disq.all_rows(context)
    changed = sorted(table for table in {*context.rows_before, *after}
                     if context.rows_before.get(table) != after.get(table))
    assert not changed, f"changed tables: {changed}"


@then('every CSV row has {column:w} "{value:Quoted}"')
def every_csv_row_has(context, column, value):
    disq.assert_succeeded(context.report_result
                          if hasattr(context, "report_result") else context.result)
    rows = disq.csv_rows(context)
    assert rows, "the CSV has no rows"
    actual = [row.get(column) for row in rows]
    assert actual == [value] * len(rows), f"{column} is {actual}, expected {value!r}"


# Officer load (REQ-DISQ-002, 006, 015, 017, 019, 028)

@then("the fixture API received officer requests for TS000001 and TS000002 only, "
      "with items_per_page {size:d}")
def officer_requests_for_linked_companies(context, size):
    actual = sorted((request.kind, request.ident, request.items_per_page)
                    for request in context.api.requests)
    expected = [("officers", number, str(size)) for number in (disq.NUMBER_1, disq.NUMBER_2)]
    assert actual == expected, f"requests {actual}, expected {expected}"


@then('every request used HTTP Basic with user "{user:Quoted}" and an empty password')
def requests_used_basic_auth(context, user):
    assert user == disq.KEY, f"the scenarios pass the key {disq.KEY!r}, not {user!r}"
    assert context.api.requests, "the fixture API received no request"
    wrong = [request.path for request in context.api.requests
             if request.authorization != disq.BASIC]
    assert not wrong, f"requests without the expected Basic authorisation: {wrong}"


@then('the "officers" row for TS000001 has its officer_id, officer_role "{role:Quoted}", '
      'appointed_on {appointed:Date}, birth_month {month:d}, birth_year {year:d} and '
      'name_key "{key:Quoted}"')
def officers_row(context, role, appointed, month, year, key):
    actual = support.query(
        context,
        "SELECT officer_id, officer_role, appointed_on, birth_month, birth_year, name_key "
        "FROM officers WHERE company_number = ?", [disq.NUMBER_1])
    expected = [(disq.DIRECTOR_ID, role, date.fromisoformat(appointed), month, year, key)]
    assert actual == expected, f"officers rows {actual}, expected {expected}"


@then('the latest "load_runs" row has feed "{feed:Quoted}", rows {count:d}, '
      "today's snapshot_date and both times")
def latest_run_today(context, feed, count):
    rows = support.query(
        context,
        'SELECT feed, "rows", snapshot_date, started_at, finished_at FROM load_runs '
        "ORDER BY finished_at DESC NULLS FIRST LIMIT 1")
    assert rows, "load_runs is empty"
    actual_feed, actual_count, snapshot, started, finished = rows[0]
    assert (actual_feed, actual_count) == (feed, count), (
        f"latest run is {actual_feed!r} with {actual_count} rows")
    # The load may have crossed midnight (UTC).
    days = {context.load_day, datetime.now(timezone.utc).date()}
    assert snapshot in days, f"snapshot_date {snapshot}, expected today {context.load_day}"
    assert started is not None and finished is not None and started <= finished, (
        f"started_at {started}, finished_at {finished}")
