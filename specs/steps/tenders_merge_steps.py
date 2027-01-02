"""Release rank and republication steps of `links load tenders`
(REQ-FTS-009, 010, 011, 019, 020, 022, 032, 033, 034).

A Given leaves the releases, older first, in context.releases; "the tender
releases are loaded <order>" serves them in that order. Helpers are in
tenders_support.py.
"""
import json

from behave import given, then, when

import support
import tenders_support as tenders

SOURCE = "Find a Tender"
OCID = "fx-merge"
OLDER = "2026-12-01T09:00:00Z"
NEWER = "2026-12-02T09:00:00Z"
ALPHA = "Alpha Test Limited"


def _release(release_id, date, *award_ids, name=ALPHA, lots=("1",), signed="2026-11-20T00:00:00Z",
             amount=45123.45, currency="GBP", with_contract=True, title=None, ocid=OCID):
    """One release whose awards are alike in everything but their ids."""
    party_id = "party-ft-alpha"
    return tenders.release(
        ocid, release_id, date, title=title, buyer=tenders.FIXTURE_BUYER,
        parties=[tenders.party(party_id, name, postcode="ZZ9 9TX")],
        awards=[tenders.award(award_id, lots=list(lots),
                              suppliers=[tenders.supplier(party_id, name)])
                for award_id in award_ids],
        contract_entries=[tenders.contract(f"contract-{award_id}", award_id, signed=signed,
                                           amount=amount, currency=currency)
                          for award_id in award_ids if with_contract])


def _run_load(context, date_from="2026-12-01", date_to="2026-12-02"):
    result = tenders.load_tenders(context, date_from, date_to)
    assert result.returncode == 0, (
        f"tenders load exited {result.returncode}: {result.stderr}{result.stdout}")


# Givens

@given('release "{release_id:Quoted}" of one ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" for lots "{lot:Quoted}"')
def first_release_for_lot(context, release_id, dated, award_id, lot):
    context.releases = [_release(release_id, dated, award_id, lots=[lot])]


@given('release "{release_id:Quoted}" of the same ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" for lots "{first:Quoted}" and "{second:Quoted}", with the same '
       'suppliers, date and value')
def second_release_for_lots(context, release_id, dated, award_id, first, second):
    context.releases.append(_release(release_id, dated, award_id, lots=[first, second]))


@given('release "{release_id:Quoted}" of one ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" to "{name:Quoted}" for lots "{first:Quoted}" and "{second:Quoted}"')
def first_release_to_supplier(context, release_id, dated, award_id, name, first, second):
    context.releases = [_release(release_id, dated, award_id, name=name, lots=[first, second])]


@given('release "{release_id:Quoted}" of the same ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" to "{name:Quoted}" for lots "{first:Quoted}" and "{second:Quoted}", '
       'with the same date, value and currency')
def second_release_to_supplier(context, release_id, dated, award_id, name, first, second):
    context.releases.append(
        _release(release_id, dated, award_id, name=name, lots=[first, second]))


@given("two releases of one ocid, each with one award of another id to the same supplier and "
       "lots, neither with a contract")
def releases_without_contracts(context):
    context.releases = [_release("rel-1", OLDER, "a1", with_contract=False),
                        _release("rel-2", NEWER, "a2", with_contract=False)]
    context.newer_award = ("a2", "rel-2")


DIFFERENCES = {
    "the supplier names": {"name": "Beta Test Limited"},
    "the lots": {"lots": ("2",)},
    "the award date": {"signed": "2026-11-21T00:00:00Z"},
    "the value": {"amount": 46234.56},
    "the currency": {"currency": "EUR"},
    "one having no value": {"amount": None},
}


@given("two releases of one ocid, each with one award of another id, alike except for "
       "{difference}")
def releases_that_differ(context, difference):
    context.releases = [_release("rel-1", OLDER, "a1"),
                        _release("rel-2", NEWER, "a2", **DIFFERENCES[difference])]


@given("a fixture tender service with one release holding two awards with the same suppliers, "
       "lots, date and value")
def release_with_identical_awards(context):
    tenders.start(context, [[_release("rel-1", OLDER, "a1", "a2")]])


@given('release "{release_id:Quoted}" of one ocid with award "{award_id:Quoted}"')
def undated_first_release(context, release_id, award_id):
    context.releases = [_release(release_id, OLDER, award_id)]


@given('a newer release "{release_id:Quoted}" of the same ocid with awards "{first:Quoted}" and '
       '"{second:Quoted}", all three alike in suppliers, lots, date and value')
def newer_release_with_two_awards(context, release_id, first, second):
    context.releases.append(_release(release_id, NEWER, first, second))


@given('release "{release_id:Quoted}" of one ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" titled "{title:Quoted}"')
def first_release_titled(context, release_id, dated, award_id, title):
    context.releases = [_release(release_id, dated, award_id, title=title)]


@given('release "{release_id:Quoted}" of the same ocid dated "{dated:Quoted}" with award '
       '"{award_id:Quoted}" titled "{title:Quoted}"')
def second_release_titled(context, release_id, dated, award_id, title):
    context.releases.append(_release(release_id, dated, award_id, title=title))


@given("a database with one Find a Tender award loaded")
def database_with_one_award(context):
    tenders.start(context, [[_release("rel-1", OLDER, "a1")]])
    _run_load(context, "2026-12-01", "2026-12-01")
    rows = support.query(context, "SELECT award_id FROM contracts WHERE source = ?", [SOURCE])
    assert rows == [("a1",)], f"setup left contracts {rows}"


@given("a later release of the same ocid with no awards")
def later_release_without_awards(context):
    tenders.start(context, [[_release("rel-2", NEWER)]])


# Loads

ORDERS = {
    # order: one list per run, of indexes into context.releases
    "in one result, older first": [[0, 1]],
    "in one result, newer first": [[1, 0]],
    "by two runs, the older loaded first": [[0], [1]],
    "by two runs, the older loaded last": [[1], [0]],
}


@when("the tender releases are loaded {order}")
def load_in_order(context, order):
    assert len(context.releases) == 2, f"built {len(context.releases)} releases"
    for run in ORDERS[order]:
        tenders.start(context, [[context.releases[index] for index in run]])
        _run_load(context)


@when("I load the same tender range again")
def load_same_range_again(context):
    tenders.load_tenders(context, *context.loaded_range)


# Rows

def _contracts(context):
    """(award_id, release_id) of every stored award, all of them Find a Tender's."""
    rows = support.query(
        context, "SELECT award_id, release_id, source FROM contracts ORDER BY award_id")
    assert all(source == SOURCE for _, _, source in rows), f"contracts sources: {rows}"
    return [(award_id, release_id) for award_id, release_id, _ in rows]


def _assert_supplier_rows(context, *award_ids):
    """Exactly one supplier row and one link row for each of these awards."""
    for table in ("contract_suppliers", "supplier_company_links"):
        rows = support.query(
            context, f"SELECT award_id FROM {table} WHERE source = ? ORDER BY award_id", [SOURCE])
        actual = [row[0] for row in rows]
        assert actual == sorted(award_ids), f"{table} has awards {actual}, not {list(award_ids)}"


@then('"contracts" has 2 rows: award "{first:Quoted}" with release_id "{first_release:Quoted}" '
      'and award "{second:Quoted}" with release_id "{second_release:Quoted}"')
def two_awards_with_releases(context, first, first_release, second, second_release):
    actual = _contracts(context)
    expected = sorted([(first, first_release), (second, second_release)])
    assert actual == expected, f"contracts {actual}, expected {expected}"


@then("their related_lots are the JSON arrays '{first}' and '{second}'")
def related_lots_are(context, first, second):
    rows = support.query(context, "SELECT related_lots FROM contracts ORDER BY award_id")
    actual = [None if lots is None else json.loads(lots) for (lots,) in rows]
    expected = [json.loads(first), json.loads(second)]
    assert actual == expected, f"related_lots {actual}, expected {expected}"


@then('"contract_suppliers" and "supplier_company_links" have rows for both awards')
def supplier_rows_for_both(context):
    _assert_supplier_rows(context, "a1", "a2")


@then('"contract_suppliers" and "supplier_company_links" have rows for award '
      '"{award_id:Quoted}" only')
def supplier_rows_for_one(context, award_id):
    _assert_supplier_rows(context, award_id)


@then('"contract_suppliers" and "supplier_company_links" have 1 row')
def one_supplier_row(context):
    _assert_supplier_rows(context, "a1")


@then('"contracts" has 1 row, for award "{award_id:Quoted}" with release_id '
      '"{release_id:Quoted}"')
def one_award_with_release(context, award_id, release_id):
    actual = _contracts(context)
    assert actual == [(award_id, release_id)], f"contracts {actual}"


@then('"contracts" has 1 row, for the award of the newer release')
def one_award_of_newer_release(context):
    actual = _contracts(context)
    assert actual == [context.newer_award], f"contracts {actual}"


@then('"contracts" has 2 rows, for awards "{first:Quoted}" and "{second:Quoted}"')
def two_awards(context, first, second):
    actual = [award_id for award_id, _ in _contracts(context)]
    assert actual == sorted([first, second]), f"contracts has awards {actual}"


@then('"load_runs" has {count:d} rows with feed "{feed:Quoted}"')
def load_runs_of_feed(context, count, feed):
    rows = support.query(context, "SELECT count(*) FROM load_runs WHERE feed = ?", [feed])
    assert rows[0][0] == count, f"{rows[0][0]} load_runs rows with feed {feed}, not {count}"


# Load record and output

def _latest_run(context):
    rows = support.query(
        context, 'SELECT feed, "rows", republished_awards FROM load_runs '
                 'ORDER BY started_at DESC LIMIT 1')
    assert rows, "load_runs is empty"
    feed, loaded, republished = rows[0]
    assert feed == "tenders", f"the latest load_runs row has feed {feed}"
    return loaded, republished


@then('the last "load_runs" row has rows {loaded:d} and republished_awards {republished:d}')
def last_run_rows_and_republished(context, loaded, republished):
    actual = _latest_run(context)
    assert actual == (loaded, republished), f"(rows, republished_awards) = {actual}"


@then('the last "load_runs" row has republished_awards {republished:d}')
@then('the latest "load_runs" row has republished_awards {republished:d}')
def latest_run_republished(context, republished):
    actual = _latest_run(context)[1]
    assert actual == republished, f"republished_awards {actual}, expected {republished}"


@then('the last output is the line "{line:Quoted}"')
def last_output_is_line(context, line):
    actual = context.result.stdout.splitlines()
    assert actual == [line], f"output {actual}, expected {[line]}"
