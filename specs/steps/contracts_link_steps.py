"""Upgrade, database creation, linking, re-link and stats steps (tasks T13, T15).

Also the two contracts steps of feature 001's "A contracts load does not change
the company load counts". Shared contract steps are in
contracts_common_steps.py; the fixture service and awards are in
contracts_support.py.
"""
import re

import duckdb
from behave import given, then, when

import contracts_support as contracts
import support

NEWER_DATE = "2026-12-01"
SEARCH_DATE = "2026-12-01"

# The feature 001 schema, before contracts (design 4.7, "earlier schema").
EARLIER_SCHEMA = (
    "CREATE TABLE companies (company_number VARCHAR, name VARCHAR, status VARCHAR, "
    "category VARCHAR, incorporation_date DATE, dissolution_date DATE, postcode VARCHAR, "
    "sic_codes VARCHAR[], snapshot_date DATE, name_key VARCHAR, postcode_key VARCHAR)",
    'CREATE TABLE load_runs (feed VARCHAR, source_file VARCHAR, snapshot_date DATE, '
    '"rows" BIGINT, rejected_rows BIGINT, repaired_rows BIGINT DEFAULT 0, '
    "started_at TIMESTAMP, finished_at TIMESTAMP)",
)


# Database states

def create_earlier_database(context, companies):
    """A feature 001 database with `companies` companies and their one load run."""
    path = context.workdir / support.DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        for statement in EARLIER_SCHEMA:
            con.execute(statement)
        for n in range(1, companies + 1):
            con.execute(
                "INSERT INTO companies (company_number, name, status, snapshot_date) "
                "VALUES (?, ?, 'Active', DATE '2026-11-01')",
                [f"TS{n:06d}", f"INVENTED TEST {n} LTD"])
        con.execute(
            "INSERT INTO load_runs VALUES ('companies', "
            "'BasicCompanyDataAsOneFile-2026-11-01.csv', DATE '2026-11-01', ?, 0, 0, "
            "TIMESTAMP '2026-11-02 09:00:00', TIMESTAMP '2026-11-02 09:00:01')",
            [companies])
    finally:
        con.close()


def columns_of(context, table):
    return [row[0] for row in support.query(
        context, "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
        [table])]


@given('a database that has only the "companies" and "load_runs" tables, with a snapshot '
       'of {count:d} companies loaded')
def earlier_database_with_snapshot(context, count):
    create_earlier_database(context, count)


@given('its "load_runs" table has no "suppliers_without_id" column')
def no_suppliers_without_id_column(context):
    columns = columns_of(context, "load_runs")
    assert columns and "suppliers_without_id" not in columns, f"load_runs columns: {columns}"


@given('a database of the earlier schema, with {count:d} "load_runs" row and no '
       '"suppliers_without_id" column')
def earlier_database(context, count):
    assert count == 1, "the earlier database is built with exactly one load run"
    create_earlier_database(context, 1)
    no_suppliers_without_id_column(context)


@then('"load_runs" has the column "{column:w}"')
def load_runs_has_column(context, column):
    columns = columns_of(context, "load_runs")
    assert column in columns, f"load_runs columns: {columns}"


@given("the database file is not a DuckDB database")
def database_is_not_duckdb(context):
    path = context.workdir / support.DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    context.database_bytes = b"this is not a DuckDB database\n" * 500
    path.write_bytes(context.database_bytes)


@then("the database file is unchanged")
def database_file_unchanged(context):
    path = context.workdir / support.DEFAULT_DB
    assert path.is_file(), "the database file is gone"
    assert path.read_bytes() == context.database_bytes, "the database file changed"


# Snapshots and linking

@given("a loaded company snapshot:")
def loaded_company_snapshot(context):
    support.load_database(context, NEWER_DATE, support.table_rows(context.table))


@given('a fixture search service with a supplier named "{name:Quoted}" with postcode '
       '"{postcode:Quoted}" and GB-COH "{coh:Quoted}"')
def service_with_one_supplier(context, name, postcode, coh):
    party = contracts.party("party-link", name or None, postcode=postcode or None,
                            coh=coh or None)
    award = contracts.award("award-link",
                            suppliers=[contracts.supplier("party-link", name or None)])
    release = contracts.release("ocds-link-1", "release-link-1", "2026-12-01T09:00:00Z",
                                awards=[award], parties=[party])
    contracts.start(context, [[release]])


@given('a loaded company snapshot with "{name:Quoted}", number "{number:Quoted}", postcode '
       '"{postcode:Quoted}"')
def snapshot_with_one_company(context, name, number, postcode):
    support.load_database(context, NEWER_DATE, [support.company(
        number, CompanyName=name, **{"RegAddress.PostCode": postcode})])


@given('a fixture search service with a supplier "{name:Quoted}" with no postalCode, no GB-COH '
       'and streetAddress "{street:Quoted}"')
def service_with_street_only_supplier(context, name, street):
    party = contracts.party("party-street", name, street=street)
    award = contracts.award("award-street",
                            suppliers=[contracts.supplier("party-street", name)])
    contracts.start(context, [[contracts.release(
        "ocds-street-1", "release-street-1", "2026-12-01T09:00:00Z",
        awards=[award], parties=[party])]])


@then('its link has method "{method:Quoted}" and company_number "{number:Quoted}"')
def link_method_and_number(context, method, number):
    actual = support.query(context,
                           "SELECT method, company_number FROM supplier_company_links")
    assert actual == [(method, number)], f"links {actual}, expected {[(method, number)]}"


@given("a fixture search service with one award of {count:d} suppliers:")
def service_with_suppliers_by_address(context, count):
    addresses = list(context.table)
    assert len(addresses) == count, f"{len(addresses)} rows for {count} suppliers"
    suppliers, parties = [], []
    for n, row in enumerate(addresses, 1):
        supplier_id, name = f"party-address-{n}", f"Wrenquill Invented {n} Ltd"
        suppliers.append(contracts.supplier(supplier_id, name))
        # An empty cell leaves the key out.
        parties.append(contracts.party(supplier_id, name,
                                       postcode=row["postalCode"] or None,
                                       street=row["streetAddress"] or None))
    contracts.start(context, [[contracts.release(
        "ocds-address-1", "release-address-1", "2026-12-01T09:00:00Z", parties=parties,
        awards=[contracts.award("award-address", suppliers=suppliers)])]])


def optional(text):
    return text or None


@then('its link has method "{method:Quoted}", company_number "{number:Quoted}", confidence '
      '"{confidence:Quoted}" and unmatched_reason "{reason:Quoted}"')
def link_is(context, method, number, confidence, reason):
    actual = support.query(
        context,
        "SELECT method, company_number, confidence, unmatched_reason "
        "FROM supplier_company_links")
    expected = (method, optional(number), float(confidence) if confidence else None,
                optional(reason))
    assert actual == [expected], f"links {actual}, expected {[expected]}"


@given("contracts loaded before any company snapshot, with every supplier unmatched")
def contracts_before_snapshot(context):
    contracts.load_fixture_awards(context)
    assert support.query(context, "SELECT count(*) FROM companies")[0][0] == 0
    methods = [row[0] for row in
               support.query(context, "SELECT method FROM supplier_company_links")]
    assert methods and set(methods) == {"unmatched"}, f"link methods: {methods}"


def load_matching_snapshot(context, date):
    """Load a snapshot whose one company matches one fixture supplier by name and postcode."""
    row = contracts.fixture_companies()[1]
    context.matched_supplier = contracts.BY_NAME_POSTCODE["id"]
    context.matched_number = row["CompanyNumber"]
    support.load_database(context, date, [row])


@given("a company snapshot matching one of those suppliers is then loaded")
def matching_snapshot_loaded(context):
    load_matching_snapshot(context, NEWER_DATE)


@given("a company snapshot dated {date:Date} matching one of those suppliers is then loaded")
def dated_matching_snapshot_loaded(context, date):
    load_matching_snapshot(context, date)


@given("a company snapshot dated {date:Date} matching none of the fixture suppliers, "
       "and the fixture awards loaded")
def unmatched_snapshot_and_awards(context, date):
    support.load_database(context, date, [support.company(
        "TS000201", CompanyName="PUFFINQUILL INVENTED LTD",
        **{"RegAddress.PostCode": "ZZ8 6QX"})])
    contracts.load_fixture_awards(context)


@when("a company snapshot dated {date:Date} is loaded")
def snapshot_loaded(context, date):
    support.load_database(context, date, contracts.fixture_companies())


@given("a loaded company snapshot and the fixture awards loaded, with one supplier linked "
       "by each method and one unmatched")
def snapshot_and_awards_all_methods(context):
    support.load_database(context, NEWER_DATE, contracts.fixture_companies())
    contracts.load_fixture_awards(context)


@then("that supplier's link has a company_number")
def matched_supplier_is_linked(context):
    actual = support.query(
        context, "SELECT company_number FROM supplier_company_links WHERE supplier_id = ?",
        [context.matched_supplier])
    assert actual == [(context.matched_number,)], (
        f"link of the matching supplier: {actual}, expected {context.matched_number}")


@then('"supplier_company_links" has one row for each row of "contract_suppliers"')
def one_link_per_supplier(context):
    sql = "SELECT ocid, award_id, supplier_id FROM {} ORDER BY ALL"
    suppliers = support.query(context, sql.format("contract_suppliers"))
    links = support.query(context, sql.format("supplier_company_links"))
    assert suppliers, '"contract_suppliers" is empty'
    # Counts only: the @realdata scenarios use this step too.
    assert links == suppliers, (
        f"{len(links)} links and {len(suppliers)} suppliers, not one link for each supplier")


@then('"supplier_company_links" has {count:d} rows, all with companies_snapshot_date '
      '{date:Date}')
def links_made_against(context, count, date):
    dates = [str(row[0]) for row in support.query(
        context, "SELECT companies_snapshot_date FROM supplier_company_links")]
    assert dates == [date] * count, f"companies_snapshot_date of the links: {dates}"


# Output

@then('the output is the line "{line:Quoted}"')
def output_is_line(context, line):
    actual = context.result.stdout.splitlines()
    assert actual == [line], (
        f"output {context.result.stdout!r}, expected the one line {line!r}; "
        f"stderr: {context.result.stderr!r}")


@then('the output has no line starting "{prefix:Quoted}"')
def no_line_starting(context, prefix):
    result = context.result
    assert result.returncode == 0, f"command exited {result.returncode}: {result.stderr}"
    lines = result.stdout.splitlines()
    assert lines, "the command printed nothing"
    found = [line for line in lines if line.startswith(prefix)]
    assert not found, f"lines starting {prefix!r}: {found}"


@then("the output contains no name, number or postcode from the snapshot or the releases")
def no_detail_in_output(context):
    result = context.result
    assert result.returncode == 0, f"command exited {result.returncode}: {result.stderr}"
    snapshot = {row[column] for row in contracts.fixture_companies()
                for column in ("CompanyName", "CompanyNumber", "RegAddress.PostCode")}
    contracts.assert_not_in_output(context, snapshot | contracts.release_values(context))


@then("the output contains no name or postcode from the releases")
def no_name_or_postcode_in_output(context):
    result = context.result
    assert result.returncode == 0, f"command exited {result.returncode}: {result.stderr}"
    values = contracts.release_values(context, {"name", "postalCode", "streetAddress"})
    # Every fixture postcode is in the ZZ test area, also those inside a street address.
    values |= {found for value in values
               for found in re.findall(r"ZZ[0-9] [0-9]ZZ", value)}
    contracts.assert_not_in_output(context, values)


# Feature 001: "A contracts load does not change the company load counts" (REQ-CH-021)

@given("a database with a snapshot dated {date:Date} loaded with {count:d} company and "
       "{rejected:d} rejected rows")
def database_with_rejected_rows(context, date, count, rejected):
    good = [support.company(f"TS{n:06d}") for n in range(1, count + 1)]
    bad = [support.company("", CompanyName=f"INVENTED NUMBERLESS {n} LTD")
           for n in range(1, rejected + 1)]
    support.write_snapshot(context, date, good + bad)
    support.run_ok(context, "load", "companies", "--file", context.snapshot_file)
    actual = support.query(context, 'SELECT "rows", rejected_rows FROM load_runs')
    assert actual == [(count, rejected)], f"setup load_runs: {actual}"


@given("a later successful contracts load from a local fixture search service with no releases")
def later_empty_contracts_load(context):
    contracts.start(context)
    result = contracts.load_contracts(context, SEARCH_DATE, SEARCH_DATE)
    assert result.returncode == 0, (
        f"setup contracts load exited {result.returncode}: {result.stderr}{result.stdout}")
    feeds = [row[0] for row in
             support.query(context, "SELECT feed FROM load_runs ORDER BY finished_at")]
    assert feeds == ["companies", "contracts"], f"load_runs feeds: {feeds}"
