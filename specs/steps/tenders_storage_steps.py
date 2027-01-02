"""Stored awards and suppliers of `links load tenders`: sources, values and dates
from contracts, unsuccessful and rejected awards, identifiers and what is not
stored (REQ-FTS-003, 009, 012 to 020).

Helpers are in tenders_support.py. The load, output and request-log steps are
those of tenders_common_steps.py and the contracts step files.
"""
from datetime import date
from decimal import Decimal

from behave import given, then

import support
import tenders_support as tenders

DAY = "2026-12-01"
RELEASE_DATE = "2026-12-01T09:00:00Z"
SOURCE = "Find a Tender"
SOURCED_TABLES = ("contracts", "contract_suppliers", "supplier_company_links")
PARTY_ID = "party-ft-wren"
SUPPLIER_NAME = "Wrenquill Invented Ltd"


def _release(ocid="fx-wren", award_id="award-ft-wren", *, contract_entries=(), **party):
    """One release with one award to one supplier; `party` is the supplier's details."""
    return tenders.release(
        ocid, "release-ft-wren", RELEASE_DATE, title="Invented wrenquill works",
        buyer=tenders.FIXTURE_BUYER,
        parties=[tenders.party(PARTY_ID, SUPPLIER_NAME, **party)],
        awards=[tenders.award(award_id, lots=["1"],
                              suppliers=[tenders.supplier(PARTY_ID, SUPPLIER_NAME)])],
        contract_entries=contract_entries)


def _rows(context, table, columns, suffix=""):
    """The rows as dicts of the named columns."""
    selected = ", ".join(f'"{column}"' for column in columns)
    found = support.query(context, f'SELECT {selected} FROM "{table}" {suffix}')
    return [dict(zip(columns, row)) for row in found]


def _only_row(context, table, columns):
    found = _rows(context, table, columns)
    assert len(found) == 1, (
        f'expected 1 "{table}" row, got {len(found)}; command: {context.result.stderr!r}')
    return found[0]


def _latest_run(context, *columns):
    found = _rows(context, "load_runs", columns, "ORDER BY started_at DESC LIMIT 1")
    assert found, '"load_runs" has no rows'
    return found[0]


def _assert_row(actual, **expected):
    assert actual == expected, f"row {actual}, expected {expected}"


# Sources (REQ-FTS-009)

@then('every row of those three tables has source "{source:Quoted}"')
def every_row_has_source(context, source):
    for table in SOURCED_TABLES:
        found = {row["source"] for row in _rows(context, table, ("source",))}
        assert found == {source}, f'"{table}" sources {found}, expected only {source!r}'


# Value and date from the contracts (REQ-FTS-012 to 014)

def _contract_entries(text):
    """"amount currency dateSigned; ..." with "-" for a missing field."""
    entries = []
    for number, spec in enumerate(filter(None, (part.strip() for part in text.split(";"))), 1):
        amount, currency, signed = (None if field == "-" else field for field in spec.split())
        entries.append(tenders.contract(
            f"contract-ft-{number}", "award-ft-wren", currency=currency,
            amount=None if amount is None else float(amount),
            signed=None if signed is None else f"{signed}T00:00:00Z"))
    return entries


@given('a fixture tender service with one award whose contracts are "{contracts:Quoted}"')
def award_with_contracts(context, contracts):
    tenders.start(context, [[_release(contract_entries=_contract_entries(contracts))]])


@then('the contract has value_amount "{amount:Quoted}", value_currency "{currency:Quoted}" '
      'and award_date "{awarded:Quoted}"')
def contract_value_and_date(context, amount, currency, awarded):
    actual = _only_row(context, "contracts", ("value_amount", "value_currency", "award_date"))
    _assert_row(actual, value_amount=Decimal(amount) if amount else None,
                value_currency=currency or None,
                award_date=date.fromisoformat(awarded) if awarded else None)


# Unsuccessful awards and the load record (REQ-FTS-015, 019)

@then('"contracts" has no row with status "{status:Quoted}"')
def no_row_with_status(context, status):
    statuses = [row["status"] for row in _rows(context, "contracts", ("status",))]
    assert statuses, '"contracts" has no rows'
    assert status not in statuses, f'"contracts" statuses {statuses}'


@then('the latest "load_runs" row has feed "{feed:Quoted}", source_file "{source_file:Quoted}", '
      'snapshot_date {snapshot:Date}, rows {count:d}, rejected_rows {rejected:d}, '
      'unsuccessful_awards {unsuccessful:d} and repaired_rows {repaired:d}')
def tender_run_record(context, feed, source_file, snapshot, count, rejected, unsuccessful,
                      repaired):
    actual = _latest_run(context, "feed", "source_file", "snapshot_date", "rows",
                         "rejected_rows", "unsuccessful_awards", "repaired_rows")
    _assert_row(actual, feed=feed, source_file=source_file,
                snapshot_date=date.fromisoformat(snapshot), rows=count, rejected_rows=rejected,
                unsuccessful_awards=unsuccessful, repaired_rows=repaired)


@then("its suppliers_without_id is {count:d} and its started_at is not after its finished_at")
def run_suppliers_and_times(context, count):
    run = _latest_run(context, "suppliers_without_id", "started_at", "finished_at")
    assert run["suppliers_without_id"] == count, f"row {run}"
    assert None not in run.values() and run["started_at"] <= run["finished_at"], f"row {run}"


# Supplier identifiers (REQ-FTS-016)

@given('a fixture tender service with a supplier whose identifier has scheme "{scheme:Quoted}" '
       'and id "{identifier_id:Quoted}"')
def supplier_with_identifier(context, scheme, identifier_id):
    tenders.start(context, [[_release(scheme=scheme or None,
                                      identifier_id=identifier_id or None)]])


@then('the supplier row has identifier_scheme "{scheme:Quoted}", identifier_id '
      '"{identifier_id:Quoted}" and coh_number "{number:Quoted}"')
def supplier_identifiers(context, scheme, identifier_id, number):
    actual = _only_row(context, "contract_suppliers",
                       ("identifier_scheme", "identifier_id", "coh_number"))
    _assert_row(actual, identifier_scheme=scheme or None, identifier_id=identifier_id or None,
                coh_number=number or None)


# Contact points and street addresses (REQ-FTS-017)

def _contact(word):
    return {"name": f"{word}quill Contactperson", "email": f"{word}quill@example.invalid",
            "telephone": f"+44 0000 {word}quill", "url": f"https://{word}quill.example.invalid/"}


@given("a fixture tender service whose parties have contactPoint values and street addresses")
def parties_with_contacts(context):
    buyer = tenders.party("party-ft-buyer", tenders.FIXTURE_BUYER, roles=("buyer",),
                          postcode="ZZ2 9TX", street="4 Curlewquill Crescent",
                          contact=_contact("curlew"))
    # One supplier has a postalCode; the other only a postcode inside its street.
    first = tenders.party(PARTY_ID, SUPPLIER_NAME, postcode="ZZ3 9TX",
                          street="5 Avocetquill Avenue", contact=_contact("avocet"))
    second_name = "Dipperquill Invented Ltd"
    second = tenders.party("party-ft-dipper", second_name,
                           street="6 Dipperquill Drive, ZZ4 9TX", contact=_contact("dipper"))
    built = tenders.release(
        "fx-wren", "release-ft-wren", RELEASE_DATE, title="Invented wrenquill works",
        buyer=tenders.FIXTURE_BUYER, parties=[buyer, first, second],
        awards=[tenders.award("award-ft-wren", lots=["1"], suppliers=[
            tenders.supplier(PARTY_ID, SUPPLIER_NAME),
            tenders.supplier("party-ft-dipper", second_name)])])
    tenders.start(context, [[built]])
    parties = (buyer, first, second)
    context.private_values = [
        *(value for party in parties for value in party["contactPoint"].values()),
        "4 Curlewquill Crescent", "5 Avocetquill Avenue", "6 Dipperquill Drive"]


@then("no database value or file in the working directory contains a contactPoint or "
      "streetAddress value")
def private_values_not_stored(context):
    result = context.result
    assert result.returncode == 0, f"load exited {result.returncode}: {result.stderr}"
    # Without stored suppliers there would be nothing to leak from.
    assert len(_rows(context, "contract_suppliers", ("name",))) == 2, "suppliers not stored"
    wanted = [value.casefold() for value in context.private_values]
    leaked = set()
    tables = support.query(context, "SELECT table_name FROM information_schema.tables")
    for (table,) in tables:
        for row in support.query(context, f'SELECT * FROM "{table}"'):
            for value in row:
                leaked.update(w for w in wanted if w in str(value).casefold())
    for path in context.workdir.rglob("*"):
        if path.is_file():
            data = path.read_bytes().lower()
            leaked.update(w for w in wanted if w.encode("utf-8") in data)
    assert not leaked, f"stored values: {sorted(leaked)}"


# Rejected awards (REQ-FTS-018, 019)

@given("a fixture tender service with 1 good award, 1 award with no id and 1 award in a "
       "release with no ocid")
def rejected_awards(context):
    tenders.start(context, [[_release(), _release("fx-avocet", None),
                             _release(None, "award-ft-dipper")]])
