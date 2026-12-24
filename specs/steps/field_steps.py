"""Stored field values and matching keys (REQ-CH-010 to 012, 018 to 020, 023).

Each Given writes a snapshot holding one synthetic company; each Then reads that
company back from "companies". {value:Quoted} and {date:Date} are registered in
common_steps.py.
"""
from behave import given, then

import support

SNAPSHOT_DATE = "2026-12-01"
NUMBER = "TS000001"


def snapshot_with_company(context, number=NUMBER, **values):
    support.write_snapshot(context, SNAPSHOT_DATE, [support.company(number, **values)])


def stored(context, column):
    """The column of the only loaded company; fails if there is not exactly one."""
    rows = support.query(context, f'SELECT "{column}" FROM companies')
    assert len(rows) == 1, (
        f"expected 1 company, got {len(rows)}; load: {context.result.stderr!r}")
    return rows[0][0]


# Snapshots with one company

@given('a snapshot with a company numbered "{number:Quoted}"')
def company_numbered(context, number):
    snapshot_with_company(context, number)


@given('a snapshot with a company named "{name:Quoted}"')
def company_named(context, name):
    snapshot_with_company(context, CompanyName=name)


@given('a snapshot with a company with postcode "{postcode:Quoted}"')
def company_with_postcode(context, postcode):
    snapshot_with_company(context, **{"RegAddress.PostCode": postcode})


@given('a snapshot with a company with IncorporationDate "{incorporated:Quoted}" and '
       'DissolutionDate "{dissolved:Quoted}"')
def company_with_dates(context, incorporated, dissolved):
    snapshot_with_company(context, IncorporationDate=incorporated, DissolutionDate=dissolved)


def company_with_sic(context, *texts):
    snapshot_with_company(
        context, **{f"SICCode.SicText_{n}": text for n, text in enumerate(texts, 1)})


@given('a snapshot with a company with SIC texts "{first:Quoted}" and "{second:Quoted}"')
def company_with_two_sic_texts(context, first, second):
    company_with_sic(context, first, second)


@given('a snapshot with a company with SIC texts "{first:Quoted}", "{second:Quoted}", '
       '"{third:Quoted}" and "{fourth:Quoted}"')
def company_with_four_sic_texts(context, first, second, third, fourth):
    company_with_sic(context, first, second, third, fourth)


# Stored values

@then('the stored company number is "{number:Quoted}"')
def stored_number_is(context, number):
    actual = stored(context, "company_number")
    assert actual == number, f"company_number {actual!r}, expected {number!r}"


@then('its {column:w} is "{value:Quoted}"')
def stored_text_is(context, column, value):
    actual = stored(context, column)
    assert actual == value, f"{column} {actual!r}, expected {value!r}"


@then("its {column:w} is null")
def stored_value_is_null(context, column):
    actual = stored(context, column)
    assert actual is None, f"{column} {actual!r}, expected null"


@then("its {column:w} is {date:Date}")
def stored_date_is(context, column, date):
    actual = stored(context, column)
    assert actual is not None and actual.isoformat() == date, (
        f"{column} {actual!r}, expected {date}")


@then('its sic_codes are "{codes:Quoted}"')
def sic_codes_are(context, codes):
    actual = stored(context, "sic_codes")
    expected = codes.split(",") if codes else []
    assert actual == expected, f"sic_codes {actual!r}, expected {expected!r}"
