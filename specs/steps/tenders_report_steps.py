"""Report sources and notes, and the refresh script's argument check
(REQ-FTS-029, 031, 035).
"""
import os
import subprocess
from pathlib import Path

from behave import given, then, when

import disqualified_support as disq
import tenders_support as tenders

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "refresh_tenders.sh"
USAGE = "usage: bash scripts/refresh_tenders.sh YYYY-MM-DD YYYY-MM-DD"
BOTH_SERVICES = "A contract may appear in both Contracts Finder and Find a Tender."
CORRECTED = "A corrected notice may appear as a second award."


def _text(context, path):
    target = context.workdir / path
    assert target.is_file(), f"no file {path}"
    return target.read_text(encoding="utf-8")


@given("the disqualified fixture case where one company has a contract from each service, "
       "with both officer loads run")
def case_with_both_services(context):
    api = disq.fixture_case(context)
    [finder] = [a for a in context.awards if a["company_number"] == disq.NUMBER_1]
    name = disq.company_name(disq.NUMBER_1)
    tenders.start(context, [[tenders.release(
        "dq-1", "release-ft-dq", "2026-12-01T09:00:00Z", title="Invented tender works",
        buyer=tenders.FIXTURE_BUYER,
        parties=[tenders.party("party-ft-dq", name, scheme="GB-COH",
                               identifier_id=disq.NUMBER_1)],
        awards=[tenders.award("award-ft-dq", lots=["1"],
                              suppliers=[tenders.supplier("party-ft-dq", name)])],
        contract_entries=[tenders.contract("contract-ft-dq", "award-ft-dq",
                                           signed="2026-11-20T00:00:00Z", amount=5000)])]])
    disq.assert_succeeded(tenders.load_tenders(context, "2026-12-01", "2026-12-02"))
    context.service = api
    context.contract_sources = {
        (finder["ocid"], finder["award_id"]): "Contracts Finder",
        (f"{tenders.OCID_PREFIX}dq-1", "award-ft-dq"): "Find a Tender",
    }
    disq.assert_succeeded(*disq.load_both(context))
    context.report_dir = disq.REPORT_DIR


@then('"{path:Quoted}" states that a contract may appear in both Contracts Finder and '
      'Find a Tender')
def states_both_services(context, path):
    text = _text(context, path)
    assert BOTH_SERVICES in text, f"{path} lacks {BOTH_SERVICES!r}:\n{text}"


@then('"{path:Quoted}" states that a corrected notice may appear as a second award')
def states_corrected_notice(context, path):
    text = _text(context, path)
    assert CORRECTED in text, f"{path} lacks {CORRECTED!r}:\n{text}"


@then('it lists both contracts, one with source "{first:Quoted}" and one with source '
      '"{second:Quoted}"')
def lists_both_contracts(context, first, second):
    assert sorted(context.contract_sources.values()) == sorted([first, second])
    text = _text(context, f"{context.report_dir}/disqualified.md").replace("`", "")
    lines = [line for line in text.splitlines() if line.startswith("- Source: ")]
    assert len(lines) == 2, f"{len(lines)} contract lines, expected 2:\n{text}"
    for (ocid, award_id), source in context.contract_sources.items():
        prefix = f"- Source: {source}; OCID: {ocid}; Award ID: {award_id};"
        assert any(line.startswith(prefix) for line in lines), f"no line {prefix!r}: {lines}"


@then('"{path:Quoted}" has one row for each of the {count:d} contracts with its source')
def csv_row_per_contract(context, path, count):
    context.report_dir = path.rsplit("/", 1)[0]
    rows = disq.csv_rows(context)
    actual = sorted((row["ocid"], row["award_id"], row.get("source")) for row in rows)
    expected = sorted((*key, source) for key, source in context.contract_sources.items())
    assert len(expected) == count and actual == expected, f"rows {actual}, expected {expected}"


# Refresh script (design 4.9: run on the host in the scenario directory)

@when("I run the refresh tenders script with {count:d} arguments")
def run_refresh_script(context, count):
    env = {**os.environ, "LINKS_DB": "refresh.duckdb"}
    context.result = subprocess.run(
        ["bash", str(SCRIPT), *["2026-12-01"] * count], cwd=context.workdir, env=env,
        capture_output=True, text=True, timeout=60)


@then("a usage line is printed")
def usage_line_printed(context):
    lines = (context.result.stdout + context.result.stderr).splitlines()
    assert lines == [USAGE], f"output {lines}, expected the usage line"


@then("no database is created")
def no_database_created(context):
    found = [str(p) for p in context.workdir.rglob("*.duckdb*")]
    assert not found, f"database files {found}"
