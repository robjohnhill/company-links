"""Matching status, permission and unreadable end date steps (REQ-DISQ-025, 031,
032, 033, 034, 056, 060).

The Quoted field type is registered in common_steps.py. Helpers are in
disqualified_support.py.
"""
from behave import given, then

import disqualified_support as disq
import support


@given('a possible match appointed on "{appointed:Quoted}" with disqualification '
       'from "{start:Quoted}" until "{end:Quoted}"')
def possible_match(context, appointed, start, end):
    # An empty value means the field is missing.
    disq.fixture_case(context, appointed_on=appointed or None,
                      disqualified_from=start or None, disqualified_until=end or None)


@given('the fixture case with a permission to act for "{company:Quoted}" granted on '
       '"{granted:Quoted}" expiring on "{expires:Quoted}"')
def fixture_case_with_permission(context, company, granted, expires):
    name = disq.company_name(disq.NUMBER_1)
    assert name.endswith(" LTD"), f"the snapshot name {name!r} does not end in LTD"
    names = {
        "same company": name.removesuffix("LTD") + "Limited",
        "other company": "Invented Other Holdings Limited",
    }
    disq.fixture_case(context, permissions=[disq.permission(
        names[company], granted_on=granted or None, expires_on=expires or None)])


@then('"disqualifications" has a null disqualified_until and '
      'disqualified_until_unreadable true')
def disqualification_end_is_unreadable(context):
    actual = support.query(
        context,
        "SELECT disqualified_until, disqualified_until_unreadable FROM disqualifications")
    assert actual == [(None, True)], f"disqualifications end dates {actual}"


@then('"{path:Quoted}" contains "{text:Quoted}"')
def file_contains(context, path, text):
    file = context.workdir / path
    assert file.is_file(), f"no file {path}"
    # The content is not echoed: reports hold names.
    assert text in file.read_text(encoding="utf-8"), f"{path} does not contain {text!r}"
