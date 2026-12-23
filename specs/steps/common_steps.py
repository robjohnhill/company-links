"""Steps shared by the features' scenarios, plus the schema and database location steps.

Custom types for other step files: {date:Date} (YYYY-MM-DD) and {value:Quoted}
(text between double quotes, may be empty).
"""
import shlex

import parse
from behave import given, register_type, then, when

import support


@parse.with_pattern(r"\d{4}-\d{2}-\d{2}")
def parse_date(text):
    return text


@parse.with_pattern(r'[^"]*')
def parse_quoted(text):
    return text


register_type(Date=parse_date, Quoted=parse_quoted)


# Running commands

@when('I run "{command:Quoted}"')
def run_command(context, command):
    program, *args = shlex.split(command)
    assert program == "links", f"not a links command: {command}"
    support.run(context, *args)


@then("the exit code is {code:d}")
def exit_code_is(context, code):
    result = context.result
    assert result.returncode == code, (
        f"exit code {result.returncode}, expected {code}: {result.stderr}{result.stdout}")


@then("the exit code is not 0")
def exit_code_is_not_zero(context):
    assert context.result.returncode != 0, f"command succeeded: {context.result.stdout}"


@then("an error message is printed")
def error_message_is_printed(context):
    stderr = context.result.stderr
    assert "Traceback" not in stderr, stderr
    errors = [line for line in stderr.splitlines() if line.startswith("error: ")]
    assert len(errors) == 1 and errors[0][len("error: "):].strip(), (
        f"expected one 'error: <message>' line on stderr, got: {stderr!r}")


@then('the output has the line "{line:Quoted}"')
def output_has_line(context, line):
    assert line in context.result.stdout.splitlines(), (
        f"no line {line!r} in output: {context.result.stdout!r}")


# Database states

@given("there is no database file")
def no_database_file(context):
    assert not (context.workdir / support.DEFAULT_DB).exists()


@given("an empty database file")
def empty_database_file(context):
    path = context.workdir / support.DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


@given("an initialised database")
def initialised_database(context):
    support.run_ok(context, "db", "init")


@given("a database with the snapshot dated {date:Date} of {count:d} companies loaded")
def database_with_count_loaded(context, date, count):
    rows = [support.company(f"TS{n:06d}") for n in range(1, count + 1)]
    support.load_database(context, date, rows)


@given('a database with a snapshot dated {date:Date} of companies "{first:Quoted}" and '
       '"{second:Quoted}" loaded')
def database_with_numbers_loaded(context, date, first, second):
    support.load_database(context, date, [support.company(first), support.company(second)])


@given("a database with a snapshot dated {date:Date} loaded containing:")
def database_with_table_loaded(context, date):
    support.load_database(context, date, support.table_rows(context.table))


# Snapshot files

@given("a snapshot {fmt:w} file dated {date:Date} with companies:")
def snapshot_in_format(context, fmt, date):
    support.write_snapshot(context, date, support.table_rows(context.table), fmt)


@given("a snapshot file dated {date:Date} with companies:")
def snapshot_with_table(context, date):
    support.write_snapshot(context, date, support.table_rows(context.table))


@given('a snapshot file dated {date:Date} of companies "{first:Quoted}" and "{second:Quoted}"')
def snapshot_of_numbers(context, date, first, second):
    support.write_snapshot(context, date, [support.company(first), support.company(second)])


# Loading

@when("I load the snapshot file")
def load_snapshot_file(context):
    support.load(context)


@when("I load the same snapshot file again")
def load_same_file_again(context):
    assert (context.workdir / context.snapshot_file).is_file()
    support.load(context)


# Table contents

@then('"{table:w}" has {count:d} row')
@then('"{table:w}" has {count:d} rows')
def table_has_rows(context, table, count):
    actual = support.query(context, f'SELECT count(*) FROM "{table}"')[0][0]
    assert actual == count, f'"{table}" has {actual} rows, expected {count}'


@then('"companies" is unchanged')
def companies_unchanged(context):
    assert context.companies_before, "nothing was loaded to compare with"
    after = support.companies(context)
    assert after == context.companies_before, (
        f"companies changed: {context.companies_before} -> {after}")


@then('"companies" holds only the company number "{number:Quoted}"')
def companies_holds_one(context, number):
    actual = support.company_numbers(context)
    assert actual == [number], f"company numbers: {actual}"


@then('"companies" holds only the company numbers "{first:Quoted}" and "{second:Quoted}"')
def companies_holds_two(context, first, second):
    actual = support.company_numbers(context)
    assert actual == sorted([first, second]), f"company numbers: {actual}"


# Schema (REQ-CH-001)

@then('the table "{table:w}" has the columns "{columns:Quoted}"')
def table_has_columns(context, table, columns):
    actual = [row[0] for row in support.query(
        context,
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = ? ORDER BY ordinal_position",
        [table])]
    expected = [column.strip() for column in columns.split(",")]
    assert actual == expected, f'"{table}" columns {actual}, expected {expected}'


# Database location (REQ-CH-003)

@when("I run db init with the database chosen by neither --db nor LINKS_DB")
def init_default_location(context):
    support.run(context, "db", "init")


@when('I run db init with the database chosen by LINKS_DB "{env_path:Quoted}"')
def init_env_location(context, env_path):
    support.run(context, "db", "init", env={"LINKS_DB": env_path})


@when('I run db init with the database chosen by LINKS_DB "{env_path:Quoted}" and '
      '--db "{option_path:Quoted}"')
def init_option_location(context, env_path, option_path):
    support.run(context, "db", "init", "--db", option_path, env={"LINKS_DB": env_path})


@then('the database file "{path:Quoted}" exists')
def database_file_exists(context, path):
    tables = {row[0] for row in support.query(
        context, "SELECT table_name FROM information_schema.tables", db=path)}
    assert {"companies", "load_runs"} <= tables, f"{path} holds tables {sorted(tables)}"
