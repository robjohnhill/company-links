"""Contracts steps used by more than one contracts step file.

The Quoted field type is registered in common_steps.py. Helpers are in
contracts_support.py.
"""
from behave import given, then, when

import contracts_support as contracts


@given("a fixture search service with the fixture awards")
def service_with_fixture_awards(context):
    contracts.start(context, contracts.fixture_pages())


@given("a fixture search service with no releases")
def service_with_no_releases(context):
    contracts.start(context)


@given("a database with the fixture awards loaded")
@given("a database with only the fixture awards loaded")
def database_with_fixture_awards(context):
    contracts.load_fixture_awards(context)


@when('I load contracts from "{date_from:Quoted}" to "{date_to:Quoted}"')
def load_contracts(context, date_from, date_to):
    contracts.load_contracts(context, date_from, date_to)


@then("the output contains no title, name, postcode or identifier from any release")
def no_identifying_value_in_output(context):
    # Only used after a command that should succeed; an error line would pass vacuously.
    result = context.result
    assert result.returncode == 0, f"command exited {result.returncode}: {result.stderr}"
    contracts.assert_not_in_output(context, contracts.release_values(context))


@then("the output contains no value from any release")
def no_release_value_in_output(context):
    contracts.assert_not_in_output(
        context, contracts.release_values(context, contracts.ALL_VALUE_KEYS))
