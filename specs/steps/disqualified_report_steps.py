"""Report and stats scenarios (REQ-DISQ-035 to 047, 058, 059, 061, 062).

The report is read only through its two files (design 4.7).
"""
import csv
import re
from datetime import datetime, timezone

from behave import given, then, when

import contracts_support as contracts
import disqualified_support as disq
import support

HEADER = (
    "match_label,status,match_method,company_number,company_name,officer_id,officer_name,"
    "officer_role,birth_month,birth_year,appointed_on,disqualified_officer_id,case_identifier,"
    "disqualified_from,disqualified_until,disqualification_companies,permission_companies,"
    "permission_granted_on,permission_expires_on,permission_court,officers_fetched_on,"
    "disqualification_fetched_on,ocid,award_id,title,buyer_name,award_status,award_date,"
    "value_amount,value_currency,link_method,link_confidence,source").split(",")
OVERLAP = "appointment overlaps disqualification period: verify"
NO_OVERLAP = "no overlap"
PERMISSION_SECTION = "Permission to act granted"
PERMISSION_COLUMNS = ("permission_companies", "permission_granted_on",
                      "permission_expires_on", "permission_court")
PRIOR_COMPANY = "INVENTED PRIOR VENTURE LTD"  # disq.disqualification's default
STALE = "stale-content-of-an-earlier-report"
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


# Helpers

def _text(context, path):
    target = context.workdir / path
    assert target.is_file(), f"no file {path}"
    return target.read_text(encoding="utf-8")


def _markdown(context):
    return _text(context, f"{context.report_dir}/disqualified.md")


def _sections(markdown):
    """"## " heading -> the text under it."""
    parts = re.split(r"^## (.*)$", markdown, flags=re.MULTILINE)
    return {name.strip(): body for name, body in zip(parts[1::2], parts[2::2])}


def _entries(markdown):
    return re.split(r"^### Possible match ", markdown, flags=re.MULTILINE)[1:]


def _rows(context):
    disq.assert_succeeded(context.result)
    rows = disq.csv_rows(context)
    assert rows, "the CSV has no rows"
    return rows


def _fetch_days():
    """Today (UTC), and yesterday's date if the loads may have crossed midnight."""
    now = datetime.now(timezone.utc)
    return {now.date().isoformat(),
            datetime.fromtimestamp(now.timestamp() - 600, timezone.utc).date().isoformat()}


def _fixture_awards(context):
    awards = [a for a in context.awards if a["company_number"] == disq.NUMBER_1]
    assert awards, "no fixture award for TS000001"
    return awards


def _permission_company():
    return disq.company_name(disq.NUMBER_1).replace(" LTD", " LIMITED")


def _run_report(context, out):
    context.report_result = disq.write_report(context, out)
    disq.assert_succeeded(context.report_result)


# Given

@given("the fixture case where TS000001 has {count:d} contract awards, with both loads run")
def fixture_case_with_awards(context, count):
    disq.fixture_case(context, awards={disq.NUMBER_1: count, disq.NUMBER_2: 1})
    disq.assert_succeeded(*disq.load_both(context))
    context.report_dir = disq.REPORT_DIR


@given('the fixture case with a permission to act for TS000001\'s company granted on '
       '"{granted:Quoted}" expiring on "{expires:Quoted}" by "{court:Quoted}"')
def fixture_case_with_permission(context, granted, expires, court):
    context.permission = (_permission_company(), granted, expires, court)
    # link_companies has not run yet; company_name() is the snapshot name it will use.
    disq.fixture_case(context, permissions=[disq.permission(
        context.permission[0], granted, expires, court)])
    context.report_dir = disq.REPORT_DIR


@given('possible matches with statuses "{first:Quoted}" and "{second:Quoted}"')
def two_statuses(context, first, second):
    assert {first, second} == {NO_OVERLAP, OVERLAP}, f"no data for {first!r}, {second!r}"
    api = disq.fixture_case(context)
    # The non-overlapping period has the earlier position, so only status order
    # can put the overlap first.
    api.details[disq.DISQUALIFIED_ID] = disq.details(disqualifications=[
        disq.disqualification("2015-01-01", "2019-12-31", case_identifier="CASE0"),
        disq.disqualification(case_identifier="CASE1")])
    disq.assert_succeeded(*disq.load_both(context))


@given('a report already written to "{out:Quoted}"')
def report_already_written(context, out):
    _run_report(context, out)
    # Mark both files, so that the next run has to replace them.
    for name in ("disqualified.md", "disqualified.csv"):
        path = context.workdir / out / name
        assert path.is_file(), f"no report file {out}/{name}"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{STALE}\n")


@given('a matched company whose contract title is "{title:Quoted}"')
def matched_company_with_title(context, title):
    context.title = title
    disq.fixture_case(context, titles={f"ocds-dq-{disq.NUMBER_1}-1": title})
    disq.assert_succeeded(*disq.load_both(context))


@given("a database with only contracts loaded")
def only_contracts_loaded(context):
    disq.link_companies(context, {disq.NUMBER_1: 1, disq.NUMBER_2: 1})


@given("a database with only officers loaded")
def only_officers_loaded(context):
    disq.fixture_case(context)
    disq.assert_succeeded(disq.load_officers(context))


# When

@when("I write the report")
def write_the_report(context):
    _run_report(context, disq.REPORT_DIR)


# Then: the Markdown

@then('"{path:Quoted}" contains "{first:Quoted}" and "{second:Quoted}"')
def file_contains_both(context, path, first, second):
    text = _text(context, path)
    context.report_dir = path.rsplit("/", 1)[0]
    missing = [value for value in (first, second) if value not in text]
    assert not missing, f"{path} lacks {missing}:\n{text}"


@then("it contains every evidence item of the match and both contracts with their "
      "values and link method")
def markdown_has_all_evidence(context):
    markdown = _markdown(context)
    entries = _entries(markdown)
    assert len(entries) == 1, f"{len(entries)} match entries, expected 1:\n{markdown}"
    # Code span fences are presentation; compare the values.
    lines = entries[0].replace("`", "").splitlines()
    expected = [
        f"- Status: {OVERLAP}",
        "- Match method: name_birth_month_year",
        f"- Company number: {disq.NUMBER_1}",
        f"- Company name: {disq.company_name(disq.NUMBER_1)}",
        f"- Officer name: {disq.DIRECTOR_NAME}",
        "- Officer role: director",
        f"- Officer ID: {disq.DIRECTOR_ID}",
        "- Birth month and year: 3/1970",
        "- Appointed on: 2020-01-01",
        f"- Disqualified officer ID: {disq.DISQUALIFIED_ID}",
        "- Case identifier: CASE1",
        "- Disqualified from: 2025-01-01",
        "- Disqualified until: 2030-01-01",
        f"- Companies named in the disqualification: {PRIOR_COMPANY}",
    ]
    missing = [line for line in expected if line not in lines]
    assert not missing, f"missing evidence lines {missing}:\n{entries[0]}"
    for label in ("Officer record fetched on", "Disqualification record fetched on"):
        allowed = {f"- {label}: {day}" for day in _fetch_days()}
        assert allowed & set(lines), f"no line '{label}' with today's date:\n{entries[0]}"

    awards = _fixture_awards(context)
    assert len(awards) == 2, f"{len(awards)} fixture awards, expected 2"
    contract_lines = [line for line in lines if line.startswith("- Source: ")]
    wanted = [
        f"- Source: Contracts Finder; OCID: {a['ocid']}; Award ID: {a['award_id']}; Title: {a['title']}; "
        f"Buyer: {a['buyer']}; Award status: active; Award date: {a['date']}; "
        f"Value: {a['value']} GBP; Link method: company_number; Link confidence: 1.0"
        for a in sorted(awards, key=lambda a: (a["ocid"], a["award_id"]))]
    assert contract_lines == wanted, f"contract lines {contract_lines}, expected {wanted}"


@then('it shows each of the {count:d} contracts with the source "{source:Quoted}"')
def contracts_show_source(context, count, source):
    lines = _markdown(context).replace("`", "").splitlines()
    contract_lines = [line for line in lines if "OCID: " in line]
    assert len(contract_lines) == count, f"contract lines {contract_lines}, expected {count}"
    wrong = [line for line in contract_lines
             if not line.startswith(f"- Source: {source}; OCID: ")]
    assert not wrong, f"lines without source {source!r}: {wrong}"


@then('it does not contain the words "{first:Quoted}" or "{second:Quoted}"')
def markdown_lacks_words(context, first, second):
    markdown = _markdown(context)
    assert _entries(markdown), "the report has no entry to check"
    found = [word for word in (first, second) if word.lower() in markdown.lower()]
    assert not found, f"the report contains {found}"


@then('"{path:Quoted}" shows the match only in the section "{section:Quoted}"')
def match_only_in_section(context, path, section):
    context.report_dir = path.rsplit("/", 1)[0]
    markdown = _text(context, path)
    sections = _sections(markdown)
    assert section in sections, f"no section {section!r}:\n{markdown}"
    counts = {name: len(_entries(body)) for name, body in sections.items()}
    assert len(_entries(markdown)) == 1 and counts[section] == 1, (
        f"entries per section {counts}:\n{markdown}")
    others = [name for name, body in sections.items()
              if name != section and disq.DIRECTOR_ID in body]
    assert not others, f"the match also appears in {others}"
    context.section = sections[section]


@then('that section contains "{label:Quoted}", the permission\'s company name, '
      '"{granted:Quoted}", "{expires:Quoted}" and "{court:Quoted}"')
def section_has_permission(context, label, granted, expires, court):
    body = context.section.replace("`", "")
    assert label.lower() in body.lower(), f"the section lacks {label!r}:\n{body}"
    expected = [f"- Permission companies: {context.permission[0]}",
                f"- Permission granted on: {granted}",
                f"- Permission expires on: {expires}",
                f"- Permission court: {court}"]
    missing = [line for line in expected if line not in body.splitlines()]
    assert not missing, f"the section lacks {missing}:\n{body}"


@then("the Markdown shows the title as text, adding no table cell, link or HTML")
def markdown_title_is_text(context):
    markdown = _markdown(context)
    spans = [match.group(2) for line in markdown.splitlines()
             for match in CODE_SPAN.finditer(line)]
    assert context.title in spans, f"the title is not one code span:\n{markdown}"
    outside = "\n".join(CODE_SPAN.sub("", line) for line in markdown.splitlines())
    found = [mark for mark in ("|", "<", "](", "[y]", "invalid.test", "=1+1")
             if mark in outside]
    assert not found, f"markup from the title outside a code span: {found}\n{markdown}"


# Then: the CSV

@then('"{path:Quoted}" has the header of REQ-DISQ-039 and {count:d} rows with the '
      "fixture values")
def csv_header_and_rows(context, path, count):
    context.report_dir = path.rsplit("/", 1)[0]
    disq.assert_succeeded(context.result)
    raw = (context.workdir / path)
    assert raw.is_file(), f"no file {path}"
    assert not raw.read_bytes().startswith(b"\xef\xbb\xbf"), "the CSV has a BOM"
    with raw.open(encoding="utf-8", newline="") as handle:
        table = list(csv.reader(handle))
    assert table and table[0] == HEADER, f"header {table[:1]}, expected {HEADER}"
    rows = [dict(zip(HEADER, row)) for row in table[1:]]
    assert len(rows) == count and all(len(row) == len(HEADER) for row in table[1:]), (
        f"{len(rows)} rows, expected {count}: {table[1:]}")

    awards = sorted(_fixture_awards(context), key=lambda a: (a["ocid"], a["award_id"]))
    assert len(awards) == count, f"{len(awards)} fixture awards, expected {count}"
    days = _fetch_days()
    for row, award in zip(rows, awards):
        expected = {
            "match_label": f"possible match: {OVERLAP}", "status": OVERLAP,
            "match_method": "name_birth_month_year", "company_number": disq.NUMBER_1,
            "company_name": disq.company_name(disq.NUMBER_1),
            "officer_id": disq.DIRECTOR_ID, "officer_name": disq.DIRECTOR_NAME,
            "officer_role": "director", "birth_month": "3", "birth_year": "1970",
            "appointed_on": "2020-01-01",
            "disqualified_officer_id": disq.DISQUALIFIED_ID, "case_identifier": "CASE1",
            "disqualified_from": "2025-01-01", "disqualified_until": "2030-01-01",
            "disqualification_companies": PRIOR_COMPANY,
            **dict.fromkeys(PERMISSION_COLUMNS, ""),
            "ocid": award["ocid"], "award_id": award["award_id"], "title": award["title"],
            "buyer_name": award["buyer"], "award_status": "active",
            "award_date": award["date"], "value_amount": award["value"],
            "value_currency": "GBP", "link_method": "company_number",
            "link_confidence": "1.0", "source": "Contracts Finder",
        }
        wrong = {column: (row[column], value) for column, value in expected.items()
                 if row[column] != value}
        assert not wrong, f"columns (actual, expected): {wrong}"
        for column in ("officers_fetched_on", "disqualification_fetched_on"):
            assert row[column] in days, f"{column} is {row[column]!r}, expected today"


@then('every row has match_label "{label:Quoted}"')
def every_row_has_label(context, label):
    actual = [row["match_label"] for row in _rows(context)]
    assert actual == [label] * len(actual), f"match_label is {actual}, expected {label!r}"


@then('every row has source "{source:Quoted}" in the last column')
def every_row_has_source(context, source):
    for row in _rows(context):
        column, value = list(row.items())[-1]
        assert (column, value) == ("source", source), f"last column is {column}={value!r}"


@then("every row has empty permission_companies, permission_granted_on, "
      "permission_expires_on and permission_court")
def every_row_has_no_permission(context):
    for row in _rows(context):
        actual = [row[column] for column in PERMISSION_COLUMNS]
        assert actual == [""] * len(PERMISSION_COLUMNS), f"permission columns {actual}"


@then("every CSV row has the permission's company name, granted date, expiry date and "
      "court in the permission columns")
def every_row_has_permission(context):
    for row in _rows(context):
        actual = tuple(row[column] for column in PERMISSION_COLUMNS)
        assert actual == context.permission, (
            f"permission columns {actual}, expected {context.permission}")


@then('the CSV title starts with "{prefix:Quoted}"')
def csv_title_prefix(context, prefix):
    titles = [row["title"] for row in disq.csv_rows(context)
              if row["company_number"] == disq.NUMBER_1]
    assert titles == ["'" + context.title], f"titles {titles}"
    assert titles[0].startswith(prefix), f"{titles[0]!r} does not start with {prefix!r}"


# Then: both files

@then("both files list the overlap first, with no repeated entries")
def overlap_first(context):
    disq.assert_succeeded(context.result)
    markdown = _markdown(context)
    rows = disq.csv_rows(context)
    csv_text = _text(context, f"{context.report_dir}/disqualified.csv")
    assert STALE not in markdown and STALE not in csv_text, "an earlier file was not replaced"
    actual = [(row["status"], row["case_identifier"]) for row in rows]
    assert actual == [(OVERLAP, "CASE1"), (NO_OVERLAP, "CASE0")], f"CSV rows {actual}"
    cases = [re.findall(r"^- Case identifier: `?(\w+)`?$", entry, flags=re.MULTILINE)
             for entry in _entries(markdown)]
    assert cases == [["CASE1"], ["CASE0"]], f"Markdown entries {cases}:\n{markdown}"


@then('"{directory:Quoted}" holds no file')
def directory_holds_no_file(context, directory):
    path = context.workdir / directory
    found = [p.name for p in path.rglob("*") if not p.is_dir()] if path.is_dir() else []
    assert not path.is_file() and not found, f"{directory} holds {found or 'a file'}"


# Then: stats

@then("the output contains no name, number or date of birth")
def stats_name_nobody(context):
    output = (context.result.stdout + context.result.stderr).lower()
    assert output.strip(), "there is no output to check"
    values = ["sample", "alex", "quinn", "invented", contracts.FIXTURE_BUYER, "TS000",
              disq.DIRECTOR_ID, disq.DISQUALIFIED_ID, "CASE1", "1970"]
    found = [value for value in values if value.lower() in output]
    assert not found, f"the output contains {found}"
