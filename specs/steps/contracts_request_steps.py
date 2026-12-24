"""Request, paging, retry, failed load and date steps for `links load contracts`
(REQ-CON-002 to 009). The fixture service and its request log are in
contracts_support.py; everything asserted comes from that log, the CLI result or
the database.
"""
import json
import shlex

from behave import given, then, when

import contracts_support as contracts
import support


def _release(name):
    """One invented release with one award and one supplier, distinct per name."""
    supplier_name = f"{name.title()}quill Invented Ltd"
    return contracts.release(
        f"ocds-fx-{name}", f"release-fx-{name}", "2026-12-03T09:00:00Z",
        title=f"Invented {name}quill works", buyer=contracts.FIXTURE_BUYER,
        parties=[contracts.party(f"party-fx-{name}", supplier_name, postcode="ZZ8 6QX",
                                 street=f"1 {name.title()}quill Lane")],
        awards=[contracts.award(
            f"award-fx-{name}", date="2026-11-21T00:00:00Z", amount=72456.78,
            suppliers=[contracts.supplier(f"party-fx-{name}", supplier_name)])])


# Request and paging (REQ-CON-002 to 004)

@then('the first request is for "{path:Quoted}"')
def first_request_path(context, path):
    requests = context.service.requests
    assert requests, "the service received no request"
    assert requests[0].path == path, f"first request was for {requests[0].path!r}"


@then('it has publishedFrom "{published_from:Quoted}", publishedTo "{published_to:Quoted}" '
      'and stages "{stages:Quoted}"')
def first_request_query(context, published_from, published_to, stages):
    assert context.service.requests, "the service received no request"
    expected = {"publishedFrom": published_from, "publishedTo": published_to, "stages": stages}
    actual = context.service.requests[0].query
    assert actual == expected, f"query {actual}, expected {expected}"


@then("the service received one request for each of the {count:d} pages")
def one_request_per_page(context, count):
    actual = [(request.path, request.page) for request in context.service.requests]
    expected = [(contracts.SEARCH_PATH, page) for page in range(1, count + 1)]
    assert actual == expected, f"requests {actual}, expected {expected}"


@then("the service received {count:d} requests")
def request_count(context, count):
    actual = len(context.service.requests)
    assert actual == count, f"the service received {actual} requests, expected {count}"


@then("the service received no request")
def no_request(context):
    actual = len(context.service.requests)
    assert actual == 0, f"the service received {actual} requests"


# Another server (REQ-CON-005)

@given("a fixture search service whose first page has a links.next on a second fixture server")
def next_page_on_second_server(context):
    context.second_service = contracts.start(context, [[_release("shrew")]], current=False)
    contracts.start(context, [contracts.Reply(
        [_release("stoat")], next=context.second_service.page_url(1))])


@then("the second fixture server received no request")
def second_server_not_called(context):
    # Without a request to the first server the check would pass vacuously.
    assert context.service.requests, "the first server received no request"
    actual = len(context.second_service.requests)
    assert actual == 0, f"the second server received {actual} requests"


# One at a time (REQ-CON-006)

@given("a fixture search service with {count:d} pages, each answered after a short delay")
def delayed_pages(context, count):
    names = ["shrew", "stoat", "finch"]
    assert 2 <= count <= len(names), f"cannot build {count} pages"
    contracts.start(context, [contracts.Reply([_release(name)], delay=0.3)
                              for name in names[:count]])


@then("no two requests overlapped")
def no_overlap(context):
    requests = sorted(context.service.requests, key=lambda request: request.arrived)
    # The contracts service has one request per page; the fixture API of the
    # disqualification scenarios has no pages, but needs two requests to compare.
    pages = getattr(context.service, "pages", None)
    if pages is not None:
        assert len(requests) == len(pages), f"{len(requests)} requests for {len(pages)} pages"
    else:
        assert len(requests) >= 2, f"only {len(requests)} requests to compare"
    for earlier, later in zip(requests, requests[1:]):
        assert later.arrived >= earlier.finished, (
            f"{later.path} {later.query} was requested before "
            f"{earlier.path} {earlier.query} was answered")


# Retries (REQ-CON-007)

FAILURES = {
    "HTTP 429 twice": (2, 429, {}),
    "HTTP 503 once": (1, 503, {}),
    'HTTP 429 with "Retry-After: 3" once': (1, 429, {"Retry-After": "3"}),
}


@given("a fixture search service that answers {failures} and then succeeds")
def failing_then_succeeding(context, failures):
    times, status, headers = FAILURES[failures]
    script = [contracts.Reply(status=status, headers=headers) for _ in range(times)]
    contracts.start(context, [[_release("shrew")]], script=script)


@given("a fixture search service that always answers HTTP {status:d}")
def always_failing(context, status):
    contracts.start(context, always=contracts.Reply(status=status))


@then("the gaps between the attempts were at least {gaps} seconds")
def gaps_between_attempts(context, gaps):
    minimums = [float(gap) for gap in gaps.split(",")]
    arrivals = [request.arrived for request in context.service.requests]
    actual = [later - earlier for earlier, later in zip(arrivals, arrivals[1:])]
    assert len(actual) == len(minimums), (
        f"{len(arrivals)} attempts, expected {len(minimums) + 1}")
    assert all(gap >= minimum for gap, minimum in zip(actual, minimums)), (
        f"gaps {actual}, expected at least {minimums}")


# Failed loads (REQ-CON-008, 028)

def _bad_page(problem):
    """A second page with this problem; its content must not reach the output."""
    bad = _release("stoat")
    replies = {
        "returns HTTP 404": dict(status=404, body=json.dumps(bad).encode("utf-8")),
        "is not JSON": dict(body=f"<html>{json.dumps(bad)}</html>".encode("utf-8")),
        "has no releases array": dict(body=json.dumps({"notices": [bad]}).encode("utf-8")),
        "closes the connection halfway": dict(cut=True),
    }
    return contracts.Reply([bad], **replies[problem])


def _tables(context):
    tables = ("contracts", "contract_suppliers", "supplier_company_links", "load_runs")
    return {table: support.query(context, f'SELECT * FROM "{table}" ORDER BY ALL')
            for table in tables}


@given("a fixture search service whose second page {problem}")
def second_page_fails(context, problem):
    # The first page is good and new, so a partial load would change the tables.
    contracts.start(context, [[_release("shrew")], _bad_page(problem)])
    context.tables_before = _tables(context)
    empty = [table for table, rows in context.tables_before.items() if not rows]
    assert not empty, f"nothing to compare with in {empty}"


@then('"contracts", "contract_suppliers", "supplier_company_links" and "load_runs" are unchanged')
def tables_unchanged(context):
    pages = [request.page for request in context.service.requests]
    assert 2 in pages, f"the failing page was never requested: pages {pages}"
    after = _tables(context)
    changed = [table for table, rows in context.tables_before.items() if after[table] != rows]
    assert not changed, f"changed tables: {changed}"


# Dates (REQ-CON-009)

@when("I run load contracts with {arguments}")
def load_with_arguments(context, arguments):
    missing = {"no --from": ["--to", "2026-12-02"], "no --to": ["--from", "2026-12-01"]}
    args = missing.get(arguments) or shlex.split(arguments)
    support.run(context, "load", "contracts", *args, "--base-url", context.service.url)
