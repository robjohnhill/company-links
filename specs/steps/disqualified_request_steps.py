"""Failure, retry, cache and security steps of the disqualification scenarios
(REQ-DISQ-003 to 012, 014, 019, 027, 048 to 054, REQ-NFR-005).

The fixture API and the load commands are in disqualified_support.py. Everything
asserted comes from the API's request log, the CLI results, the database or the
files the CLI wrote. The @manual scenarios have no steps: they are run with the
project scripts.
"""
import os
import shutil
from collections import Counter

from behave import given, then, when

import disqualified_support as disq
import support

LOADS = ("officers", "disqualifications")


def _loaded_case(context):
    disq.fixture_case(context)
    disq.assert_succeeded(*disq.load_both(context))


def _files(root):
    return sorted(path for path in root.rglob("*") if path.is_file())


def _raw(context):
    return context.workdir / "data" / "raw"


def _outputs(results):
    return "".join(result.stdout + result.stderr for result in results)


def _files_containing(context, root, texts):
    """(file, text) pairs, ignoring letter case, for names and contents under root."""
    found = []
    for path in _files(root):
        name = str(path.relative_to(context.workdir)).lower().encode("utf-8")
        content = path.read_bytes().lower()
        for text in texts:
            needle = text.lower().encode("utf-8")
            if needle in name or needle in content:
                found.append((path.name, text))
    return found


# Incomplete responses (REQ-DISQ-050 to 054, 012)

PROBLEMS = {
    "{}": {"body": {}},
    "items that is not an array": {"body": {"total_results": 1, "items": "not-an-array"}},
    "items but no total_results": {"body": {"items": [disq.officer_item()]}},
    "no items before total_results is reached": {"body": {"total_results": 150, "items": []}},
    "HTTP 404": {"status": 404},
}

# request wording -> (kind, ident, start_index of the faulty answer)
REQUESTS = {
    "officer list": ("officers", disq.NUMBER_1, 0),
    "officer list page 2": ("officers", disq.NUMBER_1, 100),
    "name search": ("search", disq.DIRECTOR_KEY, 0),
    "name search page 2": ("search", disq.DIRECTOR_KEY, 100),
    "details": ("details", disq.DISQUALIFIED_ID, 0),
}


def _run_loads_against_fixture(context):
    """The scenario runs "links load <what>" without options; as for every load
    of the feature, give it the fixture API as base URL and the invented key."""
    run = context.run

    def run_against_fixture(*args, env=None, **options):
        if args[:1] == ("load",) and args[1] in LOADS and "--base-url" not in args:
            args = (*args, "--base-url", context.api.url)
            env = {**(env or {}), disq.KEY_VARIABLE: disq.KEY}
        return run(*args, env=env, **options)

    context.run = run_against_fixture


@given("a database with the fixture case loaded")
def database_with_fixture_case(context):
    _loaded_case(context)
    disq.remember_rows(context)


@given("the raw directory is then emptied")
def empty_raw_directory(context):
    assert _files(_raw(context)), "the loads cached nothing"
    shutil.rmtree(_raw(context))


@given("the fixture API's {request} answers {problem}")
def fixture_api_answers_problem(context, request, problem):
    kind, ident, start = REQUESTS[request]
    api = context.api
    if start and kind == "officers":
        api.officers[ident] += [
            disq.officer_item(f"PAGE{index}", f"PAGED{index}, Robin", born="1980-04")
            for index in range(149)]
    if start and kind == "search":
        api.searches[ident] += [
            disq.search_item(f"DQX{index}", born="1950-01-01") for index in range(149)]
    api.on(kind, disq.Reply(**PROBLEMS[problem]), ident=ident, start=start)
    context.faulty = (kind, ident, start)
    context.mark = len(api.requests)
    _run_loads_against_fixture(context)


@when('the problem is fixed and I run "{command:Quoted}" again')
def problem_fixed_run_again(context, command):
    program, *args = command.split()
    assert program == "links", f"not a links command: {command}"
    context.failed_requests = context.api.requests[context.mark:]
    context.api.clear_rules()
    context.mark = len(context.api.requests)
    support.run(context, *args)


@then("the failed list or details were requested again from the start")
def requested_again_from_start(context):
    kind, ident, start = context.faulty

    def starts(requests):
        return [r.start for r in requests if (r.kind, r.ident) == (kind, ident)]

    assert start in starts(context.failed_requests), (
        f"the failing run never received the faulty answer: {starts(context.failed_requests)}")
    again = starts(context.api.requests[context.mark:])
    expected = [0, 100] if start else [0]
    assert again == expected, f"{kind} requests after the fix {again}, expected {expected}"


# Failed load and resume (REQ-DISQ-010, 012, 014)

LIST_PROBLEMS = {
    "answers HTTP 401": {"status": 401},
    "is not JSON": {"body": b"<html>SAMPLE TS000003 not JSON</html>"},
    "is a JSON array": {"body": [disq.officer_item("OFF3", "THIRD, Robin")]},
}


@given("a third linked company whose officer list {problem}")
def third_company_with_problem(context, problem):
    disq.add_linked_company(context)
    context.api.officers[disq.NUMBER_3] = [
        disq.officer_item("OFF3", "THIRD, Robin", born="1980-04")]
    context.api.on("officers", disq.Reply(**LIST_PROBLEMS[problem]), ident=disq.NUMBER_3)
    disq.remember_rows(context)


@then("the output contains no name or company number")
def output_names_nobody(context):
    output = _outputs([context.result]).lower()
    assert output.strip(), "the command printed nothing"
    numbers = (disq.NUMBER_1, disq.NUMBER_2, disq.NUMBER_3)
    forbidden = ["sample", "quinn", "third", "robin", *numbers,
                 *(disq.company_name(number) for number in numbers)]
    found = [text for text in forbidden if text.lower() in output]
    assert not found, f"the output contains {found}: {output!r}"


@when("the problem is fixed and I load officers again")
def problem_fixed_load_officers(context):
    context.api.clear_rules()
    context.mark = len(context.api.requests)
    disq.load_officers(context)


@then("only the third company's officer list is requested")
def only_third_company_requested(context):
    actual = [(r.kind, r.ident) for r in context.api.requests[context.mark:]]
    assert actual == [("officers", disq.NUMBER_3)], f"requests {actual}"


# Cache (REQ-DISQ-010, 011, 049)

@given('the fixture API now lists only a director "{name:Quoted}" at TS000001')
def only_another_director(context, name):
    # Without this the later "no file contains" check could pass vacuously.
    assert _files_containing(context, _raw(context), ["quinn"]), "the director was never cached"
    context.api.officers[disq.NUMBER_1] = [disq.officer_item("OFF9", name, born="1981-05")]


@then('no file under the raw directory contains "{text:Quoted}" in any letter case, '
      "in its name or content")
def raw_files_without(context, text):
    assert _files(_raw(context)), "the raw directory holds no file"
    found = _files_containing(context, _raw(context), [text])
    assert not found, f"files containing it: {found}"


def _run_again(context, *extra):
    if not hasattr(context, "first_run"):
        context.first_run = list(context.api.requests)
    context.mark = len(context.api.requests)
    disq.assert_succeeded(*disq.load_both(context, *extra))


@when("both loads are run again")
def both_loads_again(context):
    _run_again(context)


@when("both loads are run again with --max-age {days:d}")
def both_loads_again_max_age(context, days):
    _run_again(context, "--max-age", str(days))


@then("the fixture API received no new request")
def no_new_request(context):
    assert context.first_run, "the first run made no request"
    new = [r.target for r in context.api.requests[context.mark:]]
    assert not new, f"new requests: {new}"


@then("every request of the first run was made again")
def first_run_requested_again(context):
    first = Counter(r.target for r in context.first_run)
    assert first, "the first run made no request"
    missing = first - Counter(r.target for r in context.api.requests[context.mark:])
    assert not missing, f"not requested again: {sorted(missing)}"


# Base URL and key (REQ-DISQ-003, 004, 006, 048)

@then('the error names "{text:Quoted}"')
def error_names(context, text):
    errors = [line for line in context.result.stderr.splitlines() if line.startswith("error: ")]
    assert len(errors) == 1 and text in errors[0], (
        f"expected an error naming {text!r}, got: {context.result.stderr!r}")


@when('I load officers with the fixture API addressed as "localhost"')
def load_officers_via_localhost(context):
    disq.load_officers(context, base_url=context.api.localhost_url)
    # "the exit code is 0" alone would not show that the fixture API was used.
    assert context.api.requests, f"no request reached the fixture API: {context.result.stderr}"


@given("COMPANIES_HOUSE_API_KEY is {state:w}")
def key_state(context, state):
    assert state in ("unset", "empty"), f"unknown key state {state}"
    context.key_state = state


@when('I run "{command:Quoted}" against the fixture API')
def run_against_the_fixture_api(context, command):
    program, *args = command.split()
    assert program == "links", f"not a links command: {command}"
    saved = os.environ.pop(disq.KEY_VARIABLE, None)
    try:
        env = {disq.KEY_VARIABLE: ""} if context.key_state == "empty" else None
        support.run(context, *args, "--base-url", context.api.url, env=env)
    finally:
        if saved is not None:
            os.environ[disq.KEY_VARIABLE] = saved


@then("the fixture API received no request")
def fixture_api_no_request(context):
    actual = [r.target for r in context.api.requests]
    assert not actual, f"requests: {actual}"


@then('no output, database value, cache file or report contains "{key:Quoted}" '
      "or its Basic encoding")
def key_never_written(context, key):
    assert key == disq.KEY, f"the scenarios pass the key {disq.KEY!r}, not {key!r}"
    # The key was in use, and there is something to search.
    assert any(r.authorization == disq.BASIC for r in context.api.requests), "key never sent"
    assert _files(_raw(context)), "nothing was cached"
    assert disq.csv_rows(context), "the report is empty"
    encoded = disq.BASIC.split()[1]
    text = _outputs([*context.load_results, context.report_result]) + repr(disq.all_rows(context))
    assert key not in text and encoded not in text, "the key is in an output or database value"
    found = _files_containing(context, context.workdir, [key, encoded])
    assert not found, f"files containing the key: {found}"


# Redirects (REQ-DISQ-005)

@given("the fixture case with a fixture API that redirects to a second server")
def redirecting_api(context):
    api = disq.fixture_case(context)
    context.second_server = disq.start(context, current=False)
    context.second_server.officers = api.officers
    for number in (disq.NUMBER_1, disq.NUMBER_2):
        location = (f"{context.second_server.url}/company/{number}/officers"
                    "?items_per_page=100&start_index=0")
        api.on("officers", disq.Reply(status=302, headers={"Location": location}),
               ident=number)


@then("the second server received no request")
def second_server_no_request(context):
    assert context.api.requests, "the first server received no request"
    actual = [r.target for r in context.second_server.requests]
    assert not actual, f"the second server received {actual}"


# One at a time and retries (REQ-DISQ-007 to 009)

@given("the fixture case with a fixture API that answers after a short delay")
def delayed_api(context):
    disq.fixture_case(context).delay = 0.3


FAILURES = {
    'HTTP 429 with "Retry-After: 2" once': [{"status": 429, "headers": {"Retry-After": "2"}}],
    "HTTP 429 without Retry-After once": [{"status": 429}],
    "HTTP 503 twice": [{"status": 503}] * 2,
    "a closed connection once": [{"close": True}],
}


class Attempts:
    """The attempts at the first request made: what the shared gap step reads
    from context.service. Other requests of the load are not attempts."""

    def __init__(self, api):
        self.api = api

    @property
    def requests(self):
        return [r for r in self.api.requests if r.target == self.api.requests[0].target]


@given("the fixture case with a fixture API that answers {failures} and then succeeds")
def failing_api(context, failures):
    api = disq.fixture_case(context)
    api.script = [disq.Reply(**reply) for reply in FAILURES[failures]]
    context.service = Attempts(api)


ALWAYS = {
    'HTTP 429 with "Retry-After: 0"': {"status": 429, "headers": {"Retry-After": "0"}},
    "HTTP 503": {"status": 503},
}


@given("the fixture case with a fixture API that always answers {answer}")
def always_failing_api(context, answer):
    disq.fixture_case(context).always = disq.Reply(**ALWAYS[answer])


# Counts only and unused personal details (REQ-DISQ-014, 019, 027, REQ-NFR-005)

@then("the outputs contain no name, date of birth, company number or officer ID")
def outputs_are_counts_only(context):
    disq.assert_succeeded(*context.load_results)
    output = _outputs(context.load_results).lower()
    assert output.strip(), "the loads printed nothing"
    forbidden = ["sample", "alex", "quinn", "1970", disq.NUMBER_1, disq.NUMBER_2,
                 disq.DIRECTOR_ID, disq.DISQUALIFIED_ID,
                 disq.company_name(disq.NUMBER_1), disq.company_name(disq.NUMBER_2)]
    found = [text for text in forbidden if text.lower() in output]
    assert not found, f"the outputs contain {found}: {output!r}"


UNUSED = {
    "address": {"address_line_1": "1 Zzaddress Lane", "postal_code": "ZZ7 7ZZ"},
    "nationality": "Zznationality",
    "occupation": "Zzoccupation",
    "country_of_residence": "Zzresidence",
}
UNUSED_VALUES = ["Zzaddress", "ZZ7 7ZZ", "Zznationality", "Zzoccupation", "Zzresidence"]


@given("the fixture case whose responses include addresses, nationality, occupation and "
       "country of residence")
def responses_with_unused_details(context):
    api = disq.fixture_case(context)
    api.officers[disq.NUMBER_1][0].update(UNUSED)
    api.searches[disq.DIRECTOR_KEY][0].update(UNUSED, address_snippet="1 Zzaddress Lane")
    api.details[disq.DISQUALIFIED_ID].update(UNUSED)
    api.details[disq.DISQUALIFIED_ID]["disqualifications"][0].update(UNUSED)


@then("no database value, cache file or report contains any of them")
def unused_details_not_stored(context):
    disq.assert_succeeded(*context.load_results, context.report_result)
    # All three kinds of response were read and cached, and the report has the match.
    assert {r.kind for r in context.api.requests} == {"officers", "search", "details"}
    assert _files(_raw(context)), "nothing was cached"
    assert disq.csv_rows(context), "the report is empty"
    values = repr(disq.all_rows(context)).lower()
    stored = [text for text in UNUSED_VALUES if text.lower() in values]
    assert not stored, f"database values contain {stored}"
    found = _files_containing(context, context.workdir, UNUSED_VALUES)
    assert not found, f"files containing unused details: {found}"
