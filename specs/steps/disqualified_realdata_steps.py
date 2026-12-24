"""The real-data check (design 4.11, REQ-RDC-001) and the guard that keeps it out
of CI and environment runs (REQ-NFR-006).

The @realdata steps call the real services. Their output goes to a log, so they
never use a helper that echoes command output or values: they assert counts and
booleans with fixed messages, print nothing, and turn every other exception into
its class name.
"""
import base64
import csv
import functools
import json
import os
import re
import tomllib

from behave import given, then, when
from behave.parser import parse_file
from behave.tag_expression import make_tag_expression

import support

ROOT = support.__file__.rsplit(os.sep, 3)[0]
KEY_VARIABLE = "COMPANIES_HOUSE_API_KEY"
PERIOD = ("2026-11-02", "2026-11-08")
SAMPLE_SIZE = 20
COMPANY_NUMBER = re.compile(r"[0-9]{8}|[A-Z]{2}[0-9]{6}")
BLANK = {"LINKS_DB": "", "LINKS_DATA": ""}
OFFICERS_LINE = re.compile(r"loaded (\d+) officers for (\d+) companies, not found (\d+)\n?")
NAMES_LINE = re.compile(
    r"searched (\d+) names, found (\d+) disqualified officers, possible matches (\d+), "
    r"truncated searches (\d+), not found (\d+)\n?")
REPORT_LINE = re.compile(
    r"reported (\d+) possible matches, (\d+) overlaps, (\d+) with permission to act\n?")
MATCH_COLUMNS = ("company_number", "officer_id", "officer_role", "appointed_on",
                 "disqualified_officer_id", "case_identifier")


def without_values(step_function):
    """Let only our fixed assertion messages out; other errors become a class name."""
    @functools.wraps(step_function)
    def wrapper(context, *args, **kwargs):
        try:
            step_function(context, *args, **kwargs)
        except AssertionError:
            raise
        except Exception as error:
            raise AssertionError(f"step failed ({type(error).__name__})") from None
    return wrapper


def run(context, label, *args, timeout):
    """Run a CLI command and keep its result under `label`."""
    result = context.run(*args, env=BLANK, timeout=timeout)
    context.real_results[label] = result
    return result


def set_up(context, label, *args, timeout=300):
    code = run(context, label, *args, timeout=timeout).returncode
    assert code == 0, f"setup command '{label}' exited {code}"


def scalar(context, sql):
    return support.query(context, sql)[0][0]


def linked_companies(context):
    return scalar(context, "SELECT count(DISTINCT company_number) FROM supplier_company_links "
                           "WHERE company_number IS NOT NULL")


def counts(context, label, pattern):
    """The numbers of a successful command's one output line."""
    result = context.real_results.get(label)
    assert result is not None, f"'{label}' was not run"
    match = pattern.fullmatch(result.stdout)
    assert match, f"'{label}' did not print its count line (exit {result.returncode})"
    return [int(number) for number in match.groups()]


def report_result(context):
    result = getattr(context, "result", None)
    assert result is not None, "the report was not run"
    return result


def report_rows(context):
    path = context.workdir / "reports" / "disqualified.csv"
    assert path.is_file(), "no disqualified.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def csv_cell(value):
    """A database value as the CSV writes it (REQ-DISQ-041 prefix)."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


# Setup

@given("the real sample's awards are loaded and linked to its stand-in company snapshot")
@without_values
def real_sample(context):
    assert os.environ.get(KEY_VARIABLE), f"{KEY_VARIABLE} is not set"
    context.real_results = {}
    set_up(context, "load contracts", "load", "contracts",
           "--from", PERIOD[0], "--to", PERIOD[1], timeout=900)
    values = [row[0] for row in support.query(
        context, "SELECT DISTINCT coh_number FROM contract_suppliers "
                 "WHERE coh_number IS NOT NULL")]
    numbers = sorted(v for v in values if COMPANY_NUMBER.fullmatch(v))[:SAMPLE_SIZE]
    assert numbers, "the awards give no company number for the sample"
    support.write_snapshot(context, PERIOD[1], [support.company(n) for n in numbers])
    set_up(context, "load companies", "load", "companies", "--file", context.snapshot_file)
    set_up(context, "link suppliers", "link", "suppliers")


@given("there are between {low:d} and {high:d} linked companies")
@without_values
def linked_company_count(context, low, high):
    count = linked_companies(context)
    assert low <= count <= high, f"{count} linked companies"


# Loads

@when("I load officers from the real API")
@without_values
def load_real_officers(context):
    run(context, "load officers", "load", "officers", timeout=1500)


@when("I load disqualifications from the real API")
@without_values
def load_real_disqualifications(context):
    run(context, "load disqualifications", "load", "disqualifications", timeout=1500)


# Outcomes

@then("every command exited 0")
@without_values
def every_command_exited_zero(context):
    results = {**context.real_results, "report disqualified": report_result(context)}
    assert len(results) == 6, f"{len(results)} commands were run, expected 6"
    failed = {label: r.returncode for label, r in results.items() if r.returncode != 0}
    assert not failed, f"commands that failed, with exit codes: {failed}"


@then("the officer load's companies found and not found add up to the linked companies")
@without_values
def companies_add_up(context):
    _, found, not_found = counts(context, "load officers", OFFICERS_LINE)
    linked = linked_companies(context)
    assert found + not_found == linked, (
        f"found {found} + not found {not_found} is not {linked} linked companies")


@then("not found is at most {percent:d}% of the linked companies")
@without_values
def not_found_share(context, percent):
    _, _, not_found = counts(context, "load officers", OFFICERS_LINE)
    linked = linked_companies(context)
    assert linked and not_found * 100 <= percent * linked, (
        f"{not_found} of {linked} linked companies not found")


@then("the officer load's officers are at least its companies found")
@without_values
def officers_at_least_companies(context):
    officers, found, _ = counts(context, "load officers", OFFICERS_LINE)
    assert officers >= found, f"{officers} officers for {found} companies"


@then('"officers" has as many rows as the officer load reported')
@without_values
def officer_rows_match(context):
    officers, _, _ = counts(context, "load officers", OFFICERS_LINE)
    rows = scalar(context, "SELECT count(*) FROM officers")
    assert rows == officers, f"{rows} officers rows, the load reported {officers}"


@then('every "officers" row has an officer_id and a name_key')
@without_values
def officers_have_keys(context):
    total = scalar(context, "SELECT count(*) FROM officers")
    missing = scalar(context, "SELECT count(*) FROM officers WHERE coalesce(officer_id, '') = '' "
                              "OR coalesce(name_key, '') = ''")
    assert total and not missing, f"{missing} of {total} officers lack an officer_id or name_key"


@then('at least {percent:d}% of "officers" rows have a birth month and year')
@without_values
def officers_have_births(context, percent):
    total = scalar(context, "SELECT count(*) FROM officers")
    born = scalar(context, "SELECT count(*) FROM officers "
                           "WHERE birth_month IS NOT NULL AND birth_year IS NOT NULL")
    assert total and born * 100 >= percent * total, (
        f"{born} of {total} officers have a birth month and year")


@then("the names searched equal the distinct name keys of officers with a birth month and year")
@without_values
def names_searched(context):
    searched = counts(context, "load disqualifications", NAMES_LINE)[0]
    keys = scalar(context, "SELECT count(DISTINCT name_key) FROM officers "
                           "WHERE birth_month IS NOT NULL AND birth_year IS NOT NULL")
    assert searched == keys, f"searched {searched} names, officers have {keys} name keys"


@then('the report\'s possible matches equal the "disqualification_matches" rows')
@without_values
def report_matches_table(context):
    match = REPORT_LINE.fullmatch(report_result(context).stdout)
    assert match, "the report did not print its count line"
    reported = int(match.group(1))
    in_report = {tuple(row[column] for column in MATCH_COLUMNS) for row in report_rows(context)}
    rows = support.query(
        context,
        "SELECT m.company_number, m.appointment_officer_id, m.officer_role, m.appointed_on, "
        "m.disqualified_officer_id, d.case_identifier FROM disqualification_matches m "
        'LEFT JOIN disqualifications d ON d.officer_id = m.disqualified_officer_id '
        'AND d."position" = m."position"')
    in_table = {tuple(csv_cell(value) for value in row) for row in rows}
    total = scalar(context, "SELECT count(*) FROM disqualification_matches")
    assert reported == total == len(in_report), (
        f"report line {reported}, CSV {len(in_report)}, table {total} possible matches")
    assert in_report == in_table, (
        f"{len(in_report ^ in_table)} possible matches differ between the CSV and the table")


@then('every possible match in the report has a row in "disqualifications"')
@without_values
def report_matches_have_disqualifications(context):
    stored = {(csv_cell(officer), csv_cell(case)) for officer, case in support.query(
        context, "SELECT officer_id, case_identifier FROM disqualifications")}
    rows = report_rows(context)
    missing = sum((row["disqualified_officer_id"], row["case_identifier"]) not in stored
                  for row in rows)
    assert not missing, f"{missing} of {len(rows)} report rows have no disqualifications row"


@then("no load output contains an officer name, company number or officer ID from the database")
@without_values
def load_outputs_hold_no_values(context):
    values = {str(row[0]) for row in support.query(
        context,
        "SELECT name FROM officers UNION SELECT name_key FROM officers "
        "UNION SELECT officer_id FROM officers UNION SELECT company_number FROM officers "
        "UNION SELECT company_number FROM supplier_company_links "
        "UNION SELECT name FROM disqualified_officers "
        "UNION SELECT officer_id FROM disqualified_officers") if row[0]}
    assert values, "the database holds no value to look for"
    outputs = []
    for label in ("load officers", "load disqualifications"):
        result = context.real_results[label]
        outputs += [result.stdout, result.stderr]
    found = sum(any(value in output for output in outputs) for value in values)
    assert not found, f"{found} database values appear in the load output"


@then("no output, database value, cache file or report contains the key or its Basic encoding")
@without_values
def key_is_nowhere(context):
    key = os.environ.get(KEY_VARIABLE)
    assert key, f"{KEY_VARIABLE} is not set"
    secrets = (key, base64.b64encode(f"{key}:".encode()).decode("ascii"))

    def holds_key(text):
        return any(secret in text for secret in secrets)

    results = [*context.real_results.values(), report_result(context)]
    in_output = sum(holds_key(r.stdout) or holds_key(r.stderr) for r in results)
    assert not in_output, f"the key is in the output of {in_output} commands"

    tables = [row[0] for row in support.query(
        context, "SELECT table_name FROM information_schema.tables")]
    in_database = sum(holds_key(str(value))
                      for table in tables
                      for row in support.query(context, f'SELECT * FROM "{table}"')
                      for value in row)
    assert not in_database, f"the key is in {in_database} database values"

    cache = [p for p in (context.workdir / "data" / "raw").rglob("*") if p.is_file()]
    assert any("companies-house" in p.parts for p in cache), "no cache file to check"
    reports = [context.workdir / "reports" / name
               for name in ("disqualified.md", "disqualified.csv")]
    in_files = sum(holds_key(str(p.relative_to(context.workdir)))
                   or holds_key(p.read_bytes().decode("utf-8", "replace"))
                   for p in [*cache, *reports])
    assert not in_files, f"the key is in {in_files} cache or report files"


# No CI or environment run selects real-data scenarios (REQ-NFR-006)

@given('the cucumber command in "{config:Quoted}" and the staging tests and production smoke '
       'commands in "{spec:Quoted}"')
def ci_and_environment_commands(context, config, spec):
    with open(os.path.join(ROOT, config), encoding="utf-8") as handle:
        cucumber = json.load(handle)["commands"]["cucumber"]
    with open(os.path.join(ROOT, spec), encoding="utf-8") as handle:
        block = re.search(r"^```toml\n(.*?)^```", handle.read(), re.M | re.S)
    assert block, f"no TOML block in {spec}"
    environments = {e["name"]: e for e in tomllib.loads(block.group(1))["environments"]}
    context.commands = {
        "cucumber": cucumber,
        "staging tests": environments["staging"]["tests"],
        "production smoke": environments["production"]["smoke"],
    }


@when("the scenarios each command's tag expression selects are listed")
def list_selected_scenarios(context):
    specs = os.path.join(ROOT, "specs")
    paths = sorted(os.path.join(specs, name, "acceptance.feature") for name in os.listdir(specs))
    context.all_scenarios = [scenario for path in paths if os.path.isfile(path)
                             for scenario in parse_file(path).walk_scenarios()]
    context.selected = {}
    for label, command in context.commands.items():
        runs = len(re.findall(r"\bbehave\s+specs\b", command))
        assert runs == 1, f"the {label} command runs behave {runs} times, expected once"
        tags = [single or double or bare for single, double, bare in re.findall(
            r"""--tags[= ](?:'([^']*)'|"([^"]*)"|(\S+))""", command)]
        assert tags, f"the {label} command has no --tags"
        expression = make_tag_expression(tags)
        context.selected[label] = [s for s in context.all_scenarios
                                   if expression.check(s.effective_tags)]


@then('none of them is tagged "@{tag:w}"')
def none_is_tagged(context, tag):
    assert any(tag in s.effective_tags for s in context.all_scenarios), (
        f"no scenario is tagged @{tag}, so the check proves nothing")
    for label, scenarios in context.selected.items():
        assert scenarios, f"the {label} command selects no scenario"
        wrong = [s.name for s in scenarios if tag in s.effective_tags]
        assert not wrong, f"the {label} command selects @{tag} scenarios: {wrong}"
