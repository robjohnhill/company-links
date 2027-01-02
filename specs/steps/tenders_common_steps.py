"""Tenders steps used by more than one tenders step file, and the request, retry,
failed load and date scenarios of `links load tenders` (REQ-FTS-001 to 008).

Helpers are in tenders_support.py. The request-log and unchanged-tables steps
are those of contracts_request_steps.py.
"""
import shlex

from behave import given, then, when

import contracts_support as contracts
import support
import tenders_support as tenders


def _release(name):
    """One invented release with one award, supplier and contract, distinct per name."""
    supplier_name = f"{name.title()}quill Invented Ltd"
    party_id = f"party-ft-{name}"
    return tenders.release(
        f"fx-{name}", f"release-ft-{name}", "2026-12-03T09:00:00Z",
        title=f"Invented {name}quill works", buyer=tenders.FIXTURE_BUYER,
        parties=[tenders.party(party_id, supplier_name, postcode="ZZ8 8TX",
                               street=f"1 {name.title()}quill Lane")],
        awards=[tenders.award(f"award-ft-{name}", lots=["1"],
                              suppliers=[tenders.supplier(party_id, supplier_name)])],
        contract_entries=[tenders.contract(
            f"contract-ft-{name}", f"award-ft-{name}", signed="2026-11-21T00:00:00Z",
            amount=42456.78)])


# Shared states and the load

@given("a fixture tender service with the fixture tenders")
def service_with_fixture_tenders(context):
    tenders.start(context, tenders.fixture_pages())


@given("a fixture tender service with no releases")
def service_with_no_releases(context):
    tenders.start(context)


@given("a database with the fixture tenders loaded")
def database_with_fixture_tenders(context):
    tenders.load_fixture_tenders(context)


@when('I load tenders from "{date_from:Quoted}" to "{date_to:Quoted}"')
def load_tenders(context, date_from, date_to):
    tenders.load_tenders(context, date_from, date_to)


# Request (REQ-FTS-001, 002)

@then('it has updatedFrom "{updated_from:Quoted}", updatedTo "{updated_to:Quoted}", '
      'stages "{stages:Quoted}" and limit "{limit:Quoted}"')
def first_request_query(context, updated_from, updated_to, stages, limit):
    assert context.service.requests, "the service received no request"
    expected = {"updatedFrom": updated_from, "updatedTo": updated_to, "stages": stages,
                "limit": limit}
    actual = context.service.requests[0].query
    assert actual == expected, f"query {actual}, expected {expected}"


# Paging, one at a time and retries (REQ-FTS-003 to 006)

@given("a fixture tender service whose first page has a links.next on a second fixture server")
def next_page_on_second_server(context):
    context.second_service = tenders.start(context, [[_release("shrew")]], current=False)
    tenders.start(context, [contracts.Reply(
        [_release("stoat")], next=context.second_service.page_url(1))])


@given("a fixture tender service with {count:d} pages, each answered after a short delay")
def delayed_pages(context, count):
    names = ["shrew", "stoat", "finch"]
    assert 2 <= count <= len(names), f"cannot build {count} pages"
    tenders.start(context, [contracts.Reply([_release(name)], delay=0.3)
                            for name in names[:count]])


@given("a fixture tender service that answers {failures} and then succeeds")
def failing_then_succeeding(context, failures):
    tenders.start(context, [[_release("shrew")]], script=contracts.failure_script(failures))


@given("a fixture tender service that always answers HTTP {status:d}")
def always_failing(context, status):
    tenders.start(context, always=contracts.Reply(status=status))


# Failed loads (REQ-FTS-007)

@given("a fixture tender service whose second page {problem}")
def second_page_fails(context, problem):
    # The first page is good and new, so a partial load would change the tables.
    tenders.start(context, [[_release("shrew")],
                            contracts.bad_page(_release("stoat"), problem)])
    context.tables_before = contracts.loaded_tables(context)
    empty = [table for table, rows in context.tables_before.items() if not rows]
    assert not empty, f"nothing to compare with in {empty}"


# Dates (REQ-FTS-008)

@when("I run load tenders with {arguments}")
def load_with_arguments(context, arguments):
    missing = {"no --from": ["--to", "2026-12-02"], "no --to": ["--from", "2026-12-01"]}
    args = missing.get(arguments) or shlex.split(arguments)
    support.run(context, "load", "tenders", *args, "--base-url", context.service.url)
