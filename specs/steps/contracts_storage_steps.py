"""Stored fields, supplier ids, keys, re-runs, release order, rejected awards and
load recording (REQ-CON-010 to 018, 027, 029 to 033).

Releases are served by the fixture service of contracts_support.py and read back
from the tables. A Given may still change context.release after the service has
started, because the body is built on request.
"""
from datetime import date
from decimal import Decimal

from behave import given, then, when

import contracts_support as contracts
import support

OCID = "ocds-test-1"
AWARD_ID = "a1"
RELEASE_DATE = "2026-12-01T09:00:00Z"
DAY = "2026-12-01"
IDENTIFIER_COLUMNS = ("identifier_scheme", "identifier_id", "coh_number")


def serve(context, *releases):
    """A service holding these releases in one page; it becomes context.service."""
    context.release = releases[0]
    return contracts.start(context, [list(releases)])


def serve_award(context, suppliers, parties, ocid=OCID):
    serve(context, contracts.release(
        ocid, "rel-1", RELEASE_DATE, title="Invented works", parties=parties,
        awards=[contracts.award(AWARD_ID, amount=100, suppliers=suppliers)]))


def serve_supplier(context, name="Invented Widgets Ltd", **party):
    serve_award(context, [contracts.supplier("p1", name)],
                [contracts.party("p1", name, **party)])


def load_ok(context, date_from=DAY, date_to=DAY):
    """A load that the scenario depends on."""
    result = contracts.load_contracts(context, date_from, date_to)
    assert result.returncode == 0, (
        f"contracts load exited {result.returncode}: {result.stderr}{result.stdout}")


def rows(context, table, columns, where="true", params=None):
    """The matching rows as dicts of the named columns."""
    selected = ", ".join(f'"{column}"' for column in columns)
    found = support.query(context, f'SELECT {selected} FROM "{table}" WHERE {where}', params)
    return [dict(zip(columns, row)) for row in found]


def only_row(context, table, columns, where="true", params=None):
    found = rows(context, table, columns, where, params)
    assert len(found) == 1, (
        f'expected 1 "{table}" row, got {len(found)}; command: {context.result.stderr!r}')
    return found[0]


def assert_values(actual, **expected):
    assert actual == expected, f"row {actual}, expected {expected}"


def latest_run(context, *columns):
    found = rows(context, "load_runs", columns, "true ORDER BY started_at DESC LIMIT 1")
    assert found, '"load_runs" has no rows'
    return found[0]


# Stored fields

@given('a fixture search service with one release "{ocid:Quoted}" with id "{release_id:Quoted}" '
       'dated "{dated:Quoted}"')
def service_with_one_release(context, ocid, release_id, dated):
    serve(context, contracts.release(ocid, release_id, dated))


@given('its tender title is "{title:Quoted}" and its buyer is "{buyer:Quoted}"')
def release_title_and_buyer(context, title, buyer):
    context.release["tender"] = {"title": title}
    context.release["buyer"] = {"name": buyer}


@given('it has award "{award_id:Quoted}" with status "{status:Quoted}", date '
       '"{dated:Quoted}" and value {amount:g} "{currency:Quoted}"')
def release_has_award(context, award_id, status, dated, amount, currency):
    context.release["awards"].append(contracts.award(
        award_id, status=status, date=dated, amount=amount, currency=currency))


@given('award "{award_id:Quoted}" has supplier "{name:Quoted}" with postcode '
       '"{postcode:Quoted}" and identifier "{scheme:Quoted}" "{number:Quoted}"')
def award_has_supplier(context, award_id, name, postcode, scheme, number):
    [award] = [a for a in context.release["awards"] if a["id"] == award_id]
    award["suppliers"].append(contracts.supplier("p1", name))
    context.release["parties"].append(contracts.party(
        "p1", name, postcode=postcode, identifier={"scheme": scheme, "id": number}))


@then('the contract "{ocid:Quoted}" award "{award_id:Quoted}" has release_id '
      '"{release_id:Quoted}", title "{title:Quoted}", buyer_name "{buyer:Quoted}" and '
      'status "{status:Quoted}"')
def contract_has_fields(context, ocid, award_id, release_id, title, buyer, status):
    context.contract_key = [ocid, award_id]
    actual = only_row(context, "contracts", ("release_id", "title", "buyer_name", "status"),
                      "ocid = ? AND award_id = ?", context.contract_key)
    assert_values(actual, release_id=release_id, title=title, buyer_name=buyer, status=status)


@then('it has award_date {awarded:Date}, value_amount {amount:g} and value_currency '
      '"{currency:Quoted}"')
def contract_has_date_and_value(context, awarded, amount, currency):
    actual = only_row(context, "contracts", ("award_date", "value_amount", "value_currency"),
                      "ocid = ? AND award_id = ?", context.contract_key)
    assert_values(actual, award_date=date.fromisoformat(awarded),
                  value_amount=Decimal(str(amount)), value_currency=currency)


@then('its supplier has name "{name:Quoted}", postcode "{postcode:Quoted}", '
      'identifier_scheme "{scheme:Quoted}" and identifier_id "{number:Quoted}"')
def contract_supplier_has_fields(context, name, postcode, scheme, number):
    actual = only_row(context, "contract_suppliers",
                      ("name", "postcode", "identifier_scheme", "identifier_id"),
                      "ocid = ? AND award_id = ?", context.contract_key)
    assert_values(actual, name=name, postcode=postcode, identifier_scheme=scheme,
                  identifier_id=number)


@then('the contract, its supplier and its link have source "{source:Quoted}"')
def contract_supplier_and_link_source(context, source):
    for table in ("contracts", "contract_suppliers", "supplier_company_links"):
        actual = only_row(context, table, ("source",), "ocid = ? AND award_id = ?",
                          context.contract_key)
        assert_values(actual, source=source)


# Fallbacks and missing fields

@given('a fixture search service with a release that has no tender title, no buyer object and '
       'an award with title "{title:Quoted}", no date and no value')
def service_with_sparse_release(context, title):
    serve(context, contracts.release(
        OCID, "rel-1", RELEASE_DATE, awards=[contracts.award(AWARD_ID, title=title)]))


@given('it has a party "{name:Quoted}" with the role "{role:Quoted}"')
def release_has_party(context, name, role):
    context.release["parties"].append(contracts.party("party-role", name, roles=(role,)))


@given("the award's supplier party has only a name and a street address")
def supplier_party_is_sparse(context):
    name = "Invented Widgets Ltd"
    context.release["awards"][0]["suppliers"].append(contracts.supplier("p1", name))
    context.release["parties"].append(
        contracts.party("p1", name, street="1 Invented Street"))


@then('the contract has title "{title:Quoted}" and buyer_name "{buyer:Quoted}"')
def contract_has_title_and_buyer(context, title, buyer):
    assert_values(only_row(context, "contracts", ("title", "buyer_name")),
                  title=title, buyer_name=buyer)


@then("it has null award_date, value_amount and value_currency")
def contract_has_null_date_and_value(context):
    actual = only_row(context, "contracts", ("award_date", "value_amount", "value_currency"))
    assert_values(actual, award_date=None, value_amount=None, value_currency=None)


@then("its supplier has null postcode, identifier_scheme, identifier_id, coh_number and "
      "postcode_key")
def supplier_has_null_fields(context):
    columns = ("postcode", *IDENTIFIER_COLUMNS, "postcode_key")
    actual = only_row(context, "contract_suppliers", columns)
    assert_values(actual, **dict.fromkeys(columns))


# Postcode from the street address (REQ-CON-042)

def serve_address(context, postcode, street):
    """A postcode of None leaves postalCode out; "" sends it empty."""
    serve_supplier(context, postcode=postcode, street=street)


@given('a fixture search service with a supplier whose postalCode is {state:w} and '
       'streetAddress is "{street:Quoted}"')
def service_with_no_postal_code(context, state, street):
    assert state in ("missing", "empty"), f"unknown postalCode state {state!r}"
    serve_address(context, None if state == "missing" else "", street)


@given('a fixture search service with a supplier whose postalCode is "{postcode:Quoted}" and '
       'streetAddress is "{street:Quoted}"')
def service_with_postal_code_and_street(context, postcode, street):
    serve_address(context, postcode, street)


@then('the supplier row has postcode "{postcode:Quoted}" and postcode_key '
      '"{postcode_key:Quoted}"')
def supplier_row_postcode(context, postcode, postcode_key):
    actual = only_row(context, "contract_suppliers", ("postcode", "postcode_key"))
    assert_values(actual, postcode=postcode or None, postcode_key=postcode_key or None)


# Suppliers without a party or an id

@given('a fixture search service with an award whose supplier "{name:Quoted}" has no entry '
       'in parties')
def service_with_supplier_without_party(context, name):
    serve_award(context, [contracts.supplier("p-ghost", name)], [])


@then('the supplier row has name "{name:Quoted}" and null postcode and identifiers')
def supplier_row_has_only_name(context, name):
    columns = ("name", "postcode", *IDENTIFIER_COLUMNS)
    actual = only_row(context, "contract_suppliers", columns)
    assert_values(actual, **{**dict.fromkeys(columns), "name": name})


@given('a fixture search service with an award whose supplier "{name:Quoted}" has no id')
def service_with_supplier_without_id(context, name):
    serve_award(context, [contracts.supplier(name=name)], [])


@given('exactly one party "{name:Quoted}" has the role "{role:Quoted}", with id '
       '"{party_id:Quoted}" and postcode "{postcode:Quoted}"')
def one_party_of_the_name(context, name, role, party_id, postcode):
    context.release["parties"].append(
        contracts.party(party_id, name, roles=(role,), postcode=postcode))


@then('the supplier row has supplier_id "{supplier_id:Quoted}", name "{name:Quoted}" and '
      'postcode "{postcode:Quoted}"')
def supplier_row_has_id_name_postcode(context, supplier_id, name, postcode):
    actual = only_row(context, "contract_suppliers", ("supplier_id", "name", "postcode"))
    assert_values(actual, supplier_id=supplier_id, name=name, postcode=postcode)


@given('a fixture search service with an award "{award_id:Quoted}" of release ocid '
       '"{ocid:Quoted}" whose second supplier "{name:Quoted}" has no id')
def service_with_second_supplier_without_id(context, award_id, ocid, name):
    first = "Invented Gadgets Ltd"
    serve(context, contracts.release(
        ocid, "rel-1", RELEASE_DATE, parties=[contracts.party("p-first", first)],
        awards=[contracts.award(award_id, suppliers=[
            contracts.supplier("p-first", first), contracts.supplier(name=name)])]))


@given('no party is named "{name:Quoted}" with the role "{role:Quoted}"')
def no_party_of_the_name(context, name, role):
    assert all(party["name"] != name for party in context.release["parties"])


@given('two parties are named "{name:Quoted}" with the role "{role:Quoted}"')
def two_parties_of_the_name(context, name, role):
    # Each has details that would show in the row if it were picked.
    context.release["parties"].extend(
        contracts.party(f"p-same-{n}", name, roles=(role,), postcode=f"ZZ{n} {n}ZZ",
                        coh=f"TS00000{n}") for n in (1, 2))


@then('the second supplier row has supplier_id "{supplier_id:Quoted}", name "{name:Quoted}" '
      'and null postcode and identifiers')
def second_supplier_row(context, supplier_id, name):
    columns = ("supplier_id", "name", "postcode", *IDENTIFIER_COLUMNS)
    actual = only_row(context, "contract_suppliers", columns, "name = ?", [name])
    assert_values(actual, **{**dict.fromkeys(columns), "supplier_id": supplier_id, "name": name})


@then('the latest "load_runs" row has suppliers_without_id {count:d}')
def latest_run_suppliers_without_id(context, count):
    assert_values(latest_run(context, "suppliers_without_id"), suppliers_without_id=count)


# Companies House number and matching keys

@given('a fixture search service with a supplier whose {field:w} has scheme "{scheme:Quoted}" '
       'and id "{number:Quoted}"')
def service_with_identifier(context, field, scheme, number):
    identifier = {"scheme": scheme, "id": number}
    if field == "identifier":
        serve_supplier(context, identifier=identifier)
    else:
        assert field == "additionalIdentifiers", f"unknown party field {field!r}"
        serve_supplier(context, additional=[identifier])


@then('the supplier row has coh_number "{number:Quoted}"')
def supplier_row_coh_number(context, number):
    assert_values(only_row(context, "contract_suppliers", ("coh_number",)),
                  coh_number=number or None)


@given('a fixture search service with a supplier named "{name:Quoted}" with postcode '
       '"{postcode:Quoted}"')
def service_with_named_supplier(context, name, postcode):
    serve_supplier(context, name, postcode=postcode)


@then('the supplier row has name_key "{name_key:Quoted}" and postcode_key '
      '"{postcode_key:Quoted}"')
def supplier_row_keys(context, name_key, postcode_key):
    actual = only_row(context, "contract_suppliers", ("name_key", "postcode_key"))
    assert_values(actual, name_key=name_key, postcode_key=postcode_key)


# Re-runs and other ranges

@when("I load the same range again")
def load_same_range_again(context):
    contracts.load_contracts(context, *context.loaded_range)


@then('"{table:w}" has {count:d} rows with feed "{feed:Quoted}"')
def table_has_rows_with_feed(context, table, count, feed):
    actual = len(rows(context, table, ("feed",), "feed = ?", [feed]))
    assert actual == count, f'"{table}" has {actual} rows with feed {feed!r}, expected {count}'


@given("a fixture search service with 1 other award")
def service_with_other_award(context):
    serve_supplier(context)


# A newer release replaces the award

def award_release(release_id, dated, amount, *numbers):
    """A release of the one award, with a supplier for each of the numbers."""
    names = [f"Invented Supplier {number} Ltd" for number in numbers]
    return contracts.release(
        OCID, release_id, dated,
        parties=[contracts.party(f"p{number}", name, coh=number)
                 for number, name in zip(numbers, names)],
        awards=[contracts.award(AWARD_ID, amount=amount, suppliers=[
            contracts.supplier(f"p{number}", name) for number, name in zip(numbers, names)])])


@given('a loaded company snapshot and an award with value {amount:d} and two linked '
       'suppliers, loaded from a release dated "{dated:Quoted}"')
def award_with_two_linked_suppliers(context, amount, dated):
    context.numbers = ["TS000001", "TS000002"]
    support.load_database(context, DAY, [support.company(n) for n in context.numbers])
    serve(context, award_release("rel-1", dated, amount, *context.numbers))
    load_ok(context)
    linked = rows(context, "supplier_company_links", ("company_number",))
    assert sorted(str(row["company_number"]) for row in linked) == context.numbers, (
        f"setup links: {linked}")


@given('a fixture search service with a release of that award dated "{dated:Quoted}" with '
       'value {amount:d} and only the first supplier')
def newer_release_with_first_supplier(context, dated, amount):
    serve(context, award_release("rel-2", dated, amount, context.numbers[0]))


@then('"{table:w}" has {count:d} row, for the first supplier')
def table_holds_first_supplier(context, table, count):
    actual = rows(context, table, ("supplier_id",))
    assert actual == [{"supplier_id": f"p{context.numbers[0]}"}] * count, (
        f'"{table}" rows {actual}')


# Release order

def valued_release(release_id, dated, amount):
    """A release of the one award; an empty date leaves the date out."""
    return contracts.release(OCID, release_id, dated or None,
                             awards=[contracts.award(AWARD_ID, amount=amount)])


@given('an award released with value {first:d} on "{first_date:Quoted}" and with value '
       '{second:d} on "{second_date:Quoted}"')
def award_released_twice(context, first, first_date, second, second_date):
    context.releases = {first: valued_release("rel-1", f"{first_date}T09:00:00Z", first),
                        second: valued_release("rel-2", f"{second_date}T09:00:00Z", second)}
    context.older, context.newer = (
        (first, second) if first_date < second_date else (second, first))


@given('an award released by release "{release_id:Quoted}" dated "{dated:Quoted}" with value '
       '{amount:d}')
def award_released_by(context, release_id, dated, amount):
    context.releases = {amount: valued_release(release_id, dated, amount)}


@given('the same award released by release "{release_id:Quoted}" dated "{dated:Quoted}" with '
       'value {amount:d}')
def same_award_released_by(context, release_id, dated, amount):
    context.releases[amount] = valued_release(release_id, dated, amount)


def received_order(context, order):
    """(runs, values in the order received) for one "<order>" of the scenarios."""
    orders = {
        "in one result, older first": lambda: (1, [context.older, context.newer]),
        "in one result, newer first": lambda: (1, [context.newer, context.older]),
        "by two runs, the older release loaded last": lambda: (2, [context.newer, context.older]),
        "in one result, value 100 first": lambda: (1, [100, 200]),
        "in one result, value 200 first": lambda: (1, [200, 100]),
        "by two runs, value 100 last": lambda: (2, [200, 100]),
        "by two runs, value 200 last": lambda: (2, [100, 200]),
    }
    assert order in orders, f"unknown order {order!r}"
    return orders[order]()


@when("the releases are loaded {order}")
def load_releases_in_order(context, order):
    runs, values = received_order(context, order)
    releases = [context.releases[value] for value in values]
    for batch in ([releases] if runs == 1 else [[release] for release in releases]):
        serve(context, *batch)
        load_ok(context)


@then('"contracts" has {count:d} row with value_amount {amount:d}')
def contracts_with_value(context, count, amount):
    actual = [row["value_amount"] for row in rows(context, "contracts", ("value_amount",))]
    assert actual == [Decimal(amount)] * count, (
        f'"contracts" value_amount {actual}; load: {context.result.stderr!r}')


# Rejected awards and the load record

@given("a fixture search service with 1 good award, 1 award with no id and 1 award in a "
       "release with no ocid")
def service_with_rejected_awards(context):
    def release(ocid, award_id):
        return contracts.release(
            ocid, "rel-1", RELEASE_DATE, parties=[contracts.party("p1", "Invented Widgets Ltd")],
            awards=[contracts.award(award_id, suppliers=[
                contracts.supplier("p1", "Invented Widgets Ltd")])])

    serve(context, release(OCID, AWARD_ID), release("ocds-test-2", None), release(None, "a3"))


@then('the latest "load_runs" row has feed "{feed:Quoted}", source_file "{source:Quoted}", '
      'snapshot_date {snapshot:Date}, rows {count:d}, rejected_rows {rejected:d} and '
      'repaired_rows {repaired:d}')
def latest_run_record(context, feed, source, snapshot, count, rejected, repaired):
    actual = latest_run(context, "feed", "source_file", "snapshot_date", "rows",
                        "rejected_rows", "repaired_rows")
    assert_values(actual, feed=feed, source_file=source,
                  snapshot_date=date.fromisoformat(snapshot), rows=count,
                  rejected_rows=rejected, repaired_rows=repaired)


@then("its started_at is not after its finished_at")
def latest_run_times_ordered(context):
    run = latest_run(context, "started_at", "finished_at")
    assert None not in run.values() and run["started_at"] <= run["finished_at"], run


@then('the latest "load_runs" row has feed "{feed:Quoted}" and rows {count:d}')
def latest_run_feed_and_rows(context, feed, count):
    assert_values(latest_run(context, "feed", "rows"), feed=feed, rows=count)
