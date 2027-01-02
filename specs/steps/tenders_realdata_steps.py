"""The real-data check of `links load tenders` (design 4.10, REQ-RDC-001).

The @realdata scenario calls the real service. Its output goes to a log, so these
steps print nothing, assert counts with fixed messages only, and turn every other
exception into its class name. The database is in the scenario directory.
"""
import functools
import re
import subprocess

from behave import then, when

import support

LOAD_LINE = re.compile(
    r"loaded (\d+) awards, (\d+) suppliers, rejected (\d+) awards, republished (\d+) awards\n?")
ERROR_LINE = re.compile(r"error: [^\n]*\n?")
BLANK = {"LINKS_DB": "", "LINKS_DATA": ""}
# Shorter values would match the counts of the output line by chance.
SHORTEST_VALUE = 4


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


def scalar(context, sql):
    return support.query(context, sql)[0][0]


def loaded_awards(context):
    """The award count of the load's one output line."""
    match = LOAD_LINE.fullmatch(context.real_load.stdout)
    assert match, f"the load did not print its count line (exit {context.real_load.returncode})"
    return int(match.group(1))


def assert_share(context, table, column, percent):
    total = scalar(context, f'SELECT count(*) FROM "{table}"')
    filled = scalar(context, f'SELECT count(*) FROM "{table}" '
                             f"WHERE coalesce(CAST({column} AS VARCHAR), '') <> ''")
    assert total and filled * 100 >= percent * total, (
        f"{filled} of {total} {table} rows ({filled * 100 // max(total, 1)}%) have a {column}, "
        f"expected at least {percent}%")


@when('I load tenders from "{date_from:Quoted}" to "{date_to:Quoted}" from the real service')
@without_values
def load_real_tenders(context, date_from, date_to):
    result = context.run("load", "tenders", "--from", date_from, "--to", date_to,
                         env=BLANK, timeout=600)
    context.real_load = result
    # The shared exit code step echoes context.result: give it only the fixed forms.
    context.result = subprocess.CompletedProcess(
        [], result.returncode,
        result.stdout if LOAD_LINE.fullmatch(result.stdout) else "",
        result.stderr if ERROR_LINE.fullmatch(result.stderr) else "")


@then("at least {count:d} award was loaded")
@without_values
def awards_were_loaded(context, count):
    loaded = loaded_awards(context)
    assert loaded >= count, f"{loaded} awards loaded, expected at least {count}"


@then('"contracts" has as many rows as the output and the "load_runs" row report')
@without_values
def contract_rows_match(context):
    rows = scalar(context, "SELECT count(*) FROM contracts")
    printed = loaded_awards(context)
    runs = support.query(context, "SELECT rows FROM load_runs WHERE feed = 'tenders'")
    assert len(runs) == 1, f"{len(runs)} tenders load_runs rows, expected 1"
    assert rows == printed == runs[0][0], (
        f"{rows} contracts rows, output reports {printed}, load_runs reports {runs[0][0]}")


@then('every "contracts" row has an ocid, an award_id and source "Find a Tender"')
@without_values
def contracts_have_keys(context):
    total = scalar(context, "SELECT count(*) FROM contracts")
    bad = scalar(context, "SELECT count(*) FROM contracts WHERE coalesce(ocid, '') = '' "
                          "OR coalesce(award_id, '') = '' "
                          "OR source IS DISTINCT FROM 'Find a Tender'")
    assert total and not bad, f"{bad} of {total} contracts lack an ocid, award_id or the source"


@then('at least {percent:d}% of "contracts" rows have an award_date')
@without_values
def contracts_have_dates(context, percent):
    assert_share(context, "contracts", "award_date", percent)


@then('at least {percent:d}% of "contracts" rows have a value_amount')
@without_values
def contracts_have_amounts(context, percent):
    assert_share(context, "contracts", "value_amount", percent)


@then('every "contract_suppliers" row has a supplier_id and a name')
@without_values
def suppliers_have_names(context):
    total = scalar(context, "SELECT count(*) FROM contract_suppliers")
    bad = scalar(context, "SELECT count(*) FROM contract_suppliers "
                          "WHERE coalesce(supplier_id, '') = '' OR coalesce(name, '') = ''")
    assert total and not bad, f"{bad} of {total} suppliers lack a supplier_id or a name"


@then('at least {percent:d}% of "contract_suppliers" rows have a postcode')
@without_values
def suppliers_have_postcodes(context, percent):
    assert_share(context, "contract_suppliers", "postcode", percent)


@then("the output contains no name, postcode or identifier from the database")
@without_values
def output_holds_no_database_value(context):
    rows = support.query(
        context,
        "SELECT name FROM contract_suppliers UNION SELECT name_key FROM contract_suppliers "
        "UNION SELECT buyer_name FROM contracts "
        "UNION SELECT postcode FROM contract_suppliers "
        "UNION SELECT postcode_key FROM contract_suppliers "
        "UNION SELECT supplier_id FROM contract_suppliers "
        "UNION SELECT identifier_id FROM contract_suppliers "
        "UNION SELECT coh_number FROM contract_suppliers "
        "UNION SELECT ocid FROM contracts UNION SELECT award_id FROM contracts "
        "UNION SELECT release_id FROM contracts")
    values = {str(row[0]).casefold() for row in rows
              if row[0] is not None and len(str(row[0])) >= SHORTEST_VALUE}
    assert values, "the database holds no value to look for"
    # The count line holds only digits and fixed words (a supplier called
    # "Awards" is not a leak): search everything printed besides it.
    result = context.real_load
    stdout = "" if LOAD_LINE.fullmatch(result.stdout) else result.stdout
    output = f"{stdout}\n{result.stderr}".casefold()
    found = sum(value in output for value in values)
    assert not found, f"{found} of {len(values)} database values appear in the load output"
