"""Linking, migration and stats steps of `links load tenders` (task T16,
REQ-FTS-022 to 028).

The fixture services and release builders are in tenders_support.py and
contracts_support.py.
"""
import duckdb
from behave import given, then, when

import contracts_support as contracts
import disqualified_support as disq
import support
import tenders_support as tenders

SNAPSHOT_DATE = "2026-12-01"
CONTRACT_TABLES = ("contracts", "contract_suppliers", "supplier_company_links")
SUPPLIER_KEY = "ocid, award_id, supplier_id"

# The schema before this feature: the DDL of src/links/db.py at commit ef42979.
EARLIER_SCHEMA = (
    "CREATE TABLE companies (company_number VARCHAR, name VARCHAR, status VARCHAR, "
    "category VARCHAR, incorporation_date DATE, dissolution_date DATE, postcode VARCHAR, "
    "sic_codes VARCHAR[], snapshot_date DATE, name_key VARCHAR, postcode_key VARCHAR)",
    'CREATE TABLE load_runs (feed VARCHAR, source_file VARCHAR, snapshot_date DATE, '
    '"rows" BIGINT, rejected_rows BIGINT, repaired_rows BIGINT DEFAULT 0, '
    "started_at TIMESTAMP, finished_at TIMESTAMP, suppliers_without_id BIGINT DEFAULT 0)",
    "CREATE TABLE contracts (ocid VARCHAR, award_id VARCHAR, release_id VARCHAR, "
    "release_date TIMESTAMP, title VARCHAR, buyer_name VARCHAR, status VARCHAR, "
    "award_date DATE, value_amount DECIMAL(18,2), value_currency VARCHAR)",
    "CREATE TABLE contract_suppliers (ocid VARCHAR, award_id VARCHAR, supplier_id VARCHAR, "
    "name VARCHAR, postcode VARCHAR, identifier_scheme VARCHAR, identifier_id VARCHAR, "
    "coh_number VARCHAR, name_key VARCHAR, postcode_key VARCHAR)",
    "CREATE TABLE supplier_company_links (ocid VARCHAR, award_id VARCHAR, "
    "supplier_id VARCHAR, company_number VARCHAR, method VARCHAR, confidence DOUBLE, "
    "unmatched_reason VARCHAR, companies_snapshot_date DATE)",
    "CREATE TABLE officers (company_number VARCHAR, officer_id VARCHAR, name VARCHAR, "
    "officer_role VARCHAR, appointed_on DATE, birth_month INTEGER, birth_year INTEGER, "
    "name_key VARCHAR, fetched_at TIMESTAMP)",
    "CREATE TABLE disqualified_officers (officer_id VARCHAR, name VARCHAR, "
    "birth_month INTEGER, birth_year INTEGER, name_key VARCHAR, fetched_at TIMESTAMP)",
    'CREATE TABLE disqualifications (officer_id VARCHAR, "position" INTEGER, '
    "case_identifier VARCHAR, disqualified_from DATE, disqualified_until DATE, "
    "disqualified_until_unreadable BOOLEAN, company_names VARCHAR[])",
    "CREATE TABLE permissions_to_act (officer_id VARCHAR, company_name VARCHAR, "
    "granted_on DATE, expires_on DATE, court_name VARCHAR)",
    "CREATE TABLE disqualification_matches (company_number VARCHAR, "
    "appointment_officer_id VARCHAR, officer_role VARCHAR, appointed_on DATE, "
    'disqualified_officer_id VARCHAR, "position" INTEGER, name_key VARCHAR, '
    "birth_month INTEGER, birth_year INTEGER, method VARCHAR, status VARCHAR)",
)


# A database of the earlier schema

def turn_into_earlier_database(context):
    """Replace the database the CLI made with one of the earlier schema holding the
    same rows, and remember those rows in context.earlier."""
    path = context.workdir / support.DEFAULT_DB
    loaded = path.with_name("loaded.duckdb")
    path.rename(loaded)
    context.earlier, context.earlier_columns = {}, {}
    con = duckdb.connect(str(path))
    try:
        for statement in EARLIER_SCHEMA:
            con.execute(statement)
        con.execute(f"ATTACH '{loaded}' AS loaded (READ_ONLY)")
        tables = [row[0] for row in con.execute(
            "SELECT table_name FROM duckdb_tables() WHERE database_name = current_database()"
        ).fetchall()]
        for table in tables:
            columns = ", ".join(
                f'"{row[1]}"' for row in con.execute(f"PRAGMA table_info('{table}')").fetchall())
            con.execute(f"INSERT INTO {table} SELECT {columns} FROM loaded.{table}")
            context.earlier_columns[table] = columns
            context.earlier[table] = con.execute(
                f"SELECT {columns} FROM {table} ORDER BY ALL").fetchall()
        con.execute("DETACH loaded")
    finally:
        con.close()
    loaded.unlink()
    context.database_bytes = path.read_bytes()


@given("a database of the schema before this feature, holding companies, contract awards, "
       "suppliers, links and load runs")
def earlier_database_with_contracts(context):
    support.load_database(context, SNAPSHOT_DATE, contracts.fixture_companies())
    contracts.load_fixture_awards(context)
    turn_into_earlier_database(context)
    empty = [table for table in (*CONTRACT_TABLES, "companies", "load_runs")
             if not context.earlier[table]]
    assert not empty, f"the earlier database has no rows in {empty}"


@given("a database of the schema before this feature with contracts, officers and "
       "disqualifications loaded")
def earlier_database_with_disqualifications(context):
    disq.fixture_case(context, awards={disq.NUMBER_1: 2, disq.NUMBER_2: 1})
    disq.assert_succeeded(*disq.load_both(context))
    turn_into_earlier_database(context)
    empty = [table for table in ("contracts", "officers", "disqualifications",
                                 "disqualification_matches") if not context.earlier[table]]
    assert not empty, f"the earlier database has no rows in {empty}"


def kept_rows(context, table, where=""):
    return support.query(
        context, f"SELECT {context.earlier_columns[table]} FROM {table} {where} ORDER BY ALL")


def assert_kept_with_source(context, table):
    actual = kept_rows(context, table, "WHERE source = 'Contracts Finder'")
    assert actual == context.earlier[table], (
        f'"{table}" rows with source Contracts Finder are {actual}, '
        f"expected {context.earlier[table]}")


@then('every earlier row of "contracts", "contract_suppliers" and "supplier_company_links" '
      'is kept with source "Contracts Finder"')
def earlier_contract_rows_kept(context):
    for table in ("contracts", "contract_suppliers"):
        assert_kept_with_source(context, table)
    # Links may be rebuilt, so they are compared by key.
    sql = f"SELECT {SUPPLIER_KEY}, source FROM supplier_company_links ORDER BY ALL"
    keys = support.query(context, f"SELECT {SUPPLIER_KEY} FROM contract_suppliers ORDER BY ALL")
    expected = [(*key, "Contracts Finder") for key in keys]
    actual = support.query(context, sql)
    assert actual == expected, f"links {actual}, expected {expected}"
    for table in CONTRACT_TABLES:
        count = support.query(context, f"SELECT count(*) FROM {table}")[0][0]
        assert count == len(context.earlier[table]), f'"{table}" has {count} rows'


@then('every earlier row of "contracts" and "contract_suppliers" is kept with source '
      '"Contracts Finder"')
def earlier_rows_kept_after_tenders(context):
    for table in ("contracts", "contract_suppliers"):
        assert_kept_with_source(context, table)


@then('every earlier row of "companies" and "load_runs" is kept')
def earlier_rows_kept(context):
    for table in ("companies", "load_runs"):
        actual = kept_rows(context, table)
        assert actual == context.earlier[table], (
            f'"{table}" is {actual}, expected {context.earlier[table]}')


def column_names(context, table):
    return [row[0] for row in support.query(
        context, "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
        [table])]


@then('"load_runs" has the columns "{first:w}" and "{second:w}"')
def load_runs_has_columns(context, first, second):
    columns = column_names(context, "load_runs")
    assert {first, second} <= set(columns), f"load_runs columns: {columns}"


@then('"contracts" has the column "{column:w}"')
def contracts_has_column(context, column):
    columns = column_names(context, "contracts")
    assert column in columns, f"contracts columns: {columns}"


# A tenders load keeps Contracts Finder awards (REQ-FTS-022)

SHARED_OCID = "ocds-fx-ibis"
SHARED_AWARD = "award-fx-ibis"


@given("contract awards loaded from Contracts Finder before any company snapshot")
def awards_before_snapshot(context):
    contracts.load_fixture_awards(context)
    methods = {row[0] for row in
               support.query(context, "SELECT method FROM supplier_company_links")}
    assert methods == {"unmatched"}, f"link methods: {methods}"


@given("a fixture tender service with a release that has the same ocid and award id as one "
       "of those awards")
def service_with_shared_key(context):
    party_id, name = "party-ft-gannet", "Gannetquill Invented Ltd"
    # The ocid is that of the Contracts Finder award, without the tender prefix.
    release = contracts.release(
        SHARED_OCID, "release-ft-gannet", "2026-12-03T09:00:00Z",
        parties=[tenders.party(party_id, name, postcode="ZZ8 8TX")],
        awards=[tenders.award(SHARED_AWARD, lots=["1"],
                              suppliers=[tenders.supplier(party_id, name)])])
    release["contracts"] = [tenders.contract(
        "contract-ft-gannet", SHARED_AWARD, signed="2026-11-21T00:00:00Z", amount=43567.89)]
    tenders.start(context, [[release]])


@then('"contracts" holds both awards of that ocid and award id, one for each source')
def both_awards_held(context):
    actual = support.query(
        context, "SELECT source FROM contracts WHERE ocid = ? AND award_id = ? ORDER BY source",
        [SHARED_OCID, SHARED_AWARD])
    assert actual == [("Contracts Finder",), ("Find a Tender",)], f"sources: {actual}"


@then("that Contracts Finder supplier's link has a company_number")
def contracts_finder_supplier_linked(context):
    actual = support.query(
        context,
        "SELECT company_number FROM supplier_company_links "
        "WHERE source = 'Contracts Finder' AND supplier_id = ?", [context.matched_supplier])
    assert actual == [(context.matched_number,)], (
        f"link of the matching supplier: {actual}, expected {context.matched_number}")


@then('"supplier_company_links" has one row for each row of "contract_suppliers", with the '
      "same source")
def one_link_per_supplier_and_source(context):
    sql = "SELECT source, " + SUPPLIER_KEY + " FROM {} ORDER BY ALL"
    suppliers = support.query(context, sql.format("contract_suppliers"))
    links = support.query(context, sql.format("supplier_company_links"))
    assert {row[0] for row in suppliers} == {"Contracts Finder", "Find a Tender"}, (
        f"suppliers of one source only: {suppliers}")
    assert links == suppliers, f"links {links}, suppliers {suppliers}"


# The unlabelled-number rule (REQ-FTS-023, 024)

def service_with_unlabelled_supplier(context, name, postcode, identifier_id):
    party_id = "party-ft-skua"
    tenders.start(context, [[tenders.release(
        "fx-skua", "release-ft-skua", "2026-12-01T09:00:00Z",
        parties=[tenders.party(party_id, name, postcode=postcode or None,
                               identifier_id=identifier_id)],
        awards=[tenders.award("award-ft-skua", lots=["1"],
                              suppliers=[tenders.supplier(party_id, name)])])]])


@given('a fixture tender service with a supplier "{name:Quoted}" with postcode '
       '"{postcode:Quoted}" and identifier id "{identifier_id:Quoted}" with no scheme')
def service_with_no_scheme_supplier(context, name, postcode, identifier_id):
    service_with_unlabelled_supplier(context, name, postcode, identifier_id)


@then('its link has method "{method:Quoted}", company_number "{number:Quoted}" and confidence '
      '"{confidence:Quoted}"')
def link_method_number_confidence(context, method, number, confidence):
    actual = support.query(
        context, "SELECT method, company_number, confidence FROM supplier_company_links")
    expected = (method, number or None, float(confidence) if confidence else None)
    assert actual == [expected], f"links {actual}, expected {[expected]}"


# Officer loading (REQ-FTS-022, 023)

@given('a company linked only through a Find a Tender award by "{method:Quoted}"')
def company_linked_through_tender(context, method):
    context.linked_number = "99000001"
    name = "ALPHA TEST LTD"
    support.load_database(context, SNAPSHOT_DATE,
                          [support.company(context.linked_number, CompanyName=name)])
    service_with_unlabelled_supplier(context, name, None, context.linked_number)
    tenders.load_tenders(context, "2026-12-01", "2026-12-01")
    disq.assert_succeeded(context.result)
    actual = support.query(
        context, "SELECT source, method, company_number FROM supplier_company_links")
    assert actual == [("Find a Tender", method, context.linked_number)], f"links: {actual}"


@when("I load officers from a fixture Companies House API")
def load_officers_from_fixture(context):
    disq.start(context)
    disq.load_officers(context)


@then("the fixture API received an officer request for that company")
def officer_request_for_company(context):
    actual = [request.ident for request in context.api.of_kind("officers")]
    assert actual == [context.linked_number], f"officer requests for {actual}"


# Stats per source (REQ-FTS-027, 028)

OTHER_NAME_NUMBER = "99000299"


@given("a loaded company snapshot, the Contracts Finder fixture awards and the fixture "
       "tenders loaded")
def snapshot_and_both_sources(context):
    # The supplier with no identifier gets the unlabelled number of a company with
    # another name; the counts of the fixture tenders stay.
    other = support.company(OTHER_NAME_NUMBER, CompanyName="SHEARWATERQUILL INVENTED LTD",
                            **{"RegAddress.PostCode": "ZZ9 7TX"})
    support.load_database(context, SNAPSHOT_DATE, [
        *contracts.fixture_companies(), *tenders.fixture_companies(), other])
    contracts.load_fixture_awards(context)
    tenders.start(context, tenders.fixture_pages(
        no_id={**tenders.NO_ID, "identifier_id": OTHER_NAME_NUMBER}))
    tenders.load_tenders(context, tenders.FIXTURE_FROM, tenders.FIXTURE_TO)
    disq.assert_succeeded(context.result)


@given('one tender supplier is linked by "{method:Quoted}" and one has an unlabelled number '
       "of a company with a different name")
def unlabelled_cases_present(context, method):
    linked = support.query(
        context,
        "SELECT count(*) FROM supplier_company_links "
        "WHERE source = 'Find a Tender' AND method = ?", [method])
    assert linked == [(1,)], f"links by {method}: {linked}"
    different = support.query(
        context,
        "SELECT s.identifier_id FROM contract_suppliers s JOIN companies c "
        "ON c.company_number = s.identifier_id "
        "WHERE s.source = 'Find a Tender' AND s.identifier_scheme IS NULL "
        "AND c.name_key <> s.name_key")
    assert different == [(OTHER_NAME_NUMBER,)], f"different-name suppliers: {different}"


@then('the output has no line starting "{first:Quoted}" or "{second:Quoted}"')
def no_line_starting_either(context, first, second):
    assert context.result.returncode == 0, f"command failed: {context.result.stderr}"
    lines = context.result.stdout.splitlines()
    assert lines, "the command printed nothing"
    found = [line for line in lines if line.startswith((first, second))]
    assert not found, f"lines starting {first!r} or {second!r}: {found}"
