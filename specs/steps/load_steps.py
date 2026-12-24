"""Load behaviour, failure and stats steps.

Shared steps and the {date:Date} and {value:Quoted} types are in common_steps.py.
"""
import csv
import io
import zipfile

from behave import given, then, when

import support

# Every failing file is newer than the snapshot already loaded (2026-11-01), so a
# load can only be refused for the problem under test, not for being older.
BAD_DATE = "2026-12-01"
BAD_DATE_VALUE = "31/02/2001"
SURPLUS_VALUE = "SURPLUS-OCELOT"


# Files with one thing wrong

def distinctive_row(number, animal):
    """A valid row whose values cannot turn up in output by chance (REQ-CH-029)."""
    return support.company(
        number,
        CompanyName=f"{animal}QUILL INVENTED LTD",
        CompanyStatus=f"Status-{animal}",
        CompanyCategory=f"Category-{animal}",
        **{"RegAddress.CareOf": f"CareOf-{animal}", "RegAddress.PostCode": "ZZ7 7QX"},
    )


def lines_of(rows):
    """Header line and one line per row, without line endings."""
    return support.csv_text(rows).split("\r\n")[:-1]


def bad_line(line, problem):
    """Damage one row's line in the named way; return it with the cause to expect."""
    if problem == "too few fields":
        return line.rsplit(",", 1)[0], "too few fields"
    if problem == "too many fields":
        return f'{line},"{SURPLUS_VALUE}"', "too many fields"
    if problem == "cut off":
        # Keep the name, number and part of the third field, leaving its quote open.
        kept = line[:line.index("CareOf-") + len("CareOf-AXO")]
        return kept, "unterminated quoted field"
    raise AssertionError(f"unknown damage {problem!r}")


def damaged_file(problem):
    """CSV text whose line 3 has the problem, the expected cause and the data values."""
    first = distinctive_row("TS900001", "NARWHAL")
    second = distinctive_row("TS900002", "AXOLOTL")
    third = distinctive_row("TS900003", "QUOKKA")
    values = [value for row in (first, second, third) for value in row.values()]
    if problem == f'has IncorporationDate "{BAD_DATE_VALUE}"':
        second["IncorporationDate"] = BAD_DATE_VALUE
        lines = lines_of([first, second, third])
        cause = "invalid date in IncorporationDate"
        values.append(BAD_DATE_VALUE)
    elif problem in ("has too few fields", "has too many fields"):
        lines = lines_of([first, second, third])
        lines[2], cause = bad_line(lines[2], problem.removeprefix("has "))
        values.append(SURPLUS_VALUE)
    elif problem == "is cut off inside a quoted field":
        # The cut-off row is the last thing in the file, with no line ending.
        lines = lines_of([first, second])
        lines[2], cause = bad_line(lines[2], "cut off")
        return "\r\n".join(lines), cause, [*values, "CareOf-AXO"]
    else:
        raise AssertionError(f"unknown problem {problem!r}")
    return "\r\n".join(lines) + "\r\n", cause, values


def write_bytes(context, name, data):
    (context.workdir / name).write_bytes(data)
    return name


def write_zip(context, name, member, text):
    with zipfile.ZipFile(context.workdir / name, "w") as archive:
        archive.writestr(member, text)
    return name


def write_failing_file(context, problem):
    """Create the file for a "load a snapshot file that <problem>" case; return its name."""
    rows = [distinctive_row("TS900001", "NARWHAL"), distinctive_row("TS900002", "AXOLOTL")]
    csv_name = support.snapshot_name(BAD_DATE)
    zip_name = support.snapshot_name(BAD_DATE, "zip")

    def write_text(text, name=csv_name):
        return write_bytes(context, name, text.encode("utf-8"))

    if problem == "does not exist":
        assert not (context.workdir / csv_name).exists()
        return csv_name
    if problem == "has no date in its name":
        return write_text(support.csv_text(rows), "BasicCompanyDataAsOneFile.csv")
    if problem == "is a corrupt zip":
        return write_bytes(context, zip_name, b"PK\x03\x04 this is not a zip archive")
    if problem == "is a zip with no CSV":
        return write_zip(context, zip_name, "readme.txt", "no snapshot here")
    if problem == "has no CompanyNumber column":
        # Drop the second field from the header and every row; all else stays valid.
        lines = [line.split(",") for line in lines_of(rows)]
        return write_text("".join(",".join([f[0], *f[2:]]) + "\r\n" for f in lines))
    if problem == f'has IncorporationDate "{BAD_DATE_VALUE}"':
        rows[1]["IncorporationDate"] = BAD_DATE_VALUE
        return write_text(support.csv_text(rows))
    last_row = {
        "has a last row with too few fields": "too few fields",
        "has a last row with too many fields": "too many fields",
        "is cut off inside a quoted field": "cut off",
    }
    if problem in last_row:
        lines = lines_of(rows)
        lines[-1], _ = bad_line(lines[-1], last_row[problem])
        ending = "" if last_row[problem] == "cut off" else "\r\n"
        return write_text("\r\n".join(lines) + ending)
    if problem == "has a header row and no data rows":
        return write_text(support.csv_text([]))
    if problem == "has rows that all lack a company number":
        return write_text(support.csv_text([{**row, "CompanyNumber": ""} for row in rows]))
    raise AssertionError(f"unknown problem {problem!r}")


@when("I load a snapshot file that {problem}")
def load_failing_file(context, problem):
    support.load(context, write_failing_file(context, problem))


@given("a snapshot file dated {date:Date} whose line 3 {problem}")
def snapshot_with_bad_line(context, date, problem):
    text, context.expected_cause, context.data_values = damaged_file(problem)
    context.snapshot_file = write_bytes(
        context, support.snapshot_name(date), text.encode("utf-8"))


# Error output

def output(context):
    return context.result.stdout + context.result.stderr


def assert_not_in_output(context, values):
    values = {value for value in values if value}
    assert values, "no data values to look for"
    text = output(context).casefold()
    leaked = sorted(value for value in values if value.casefold() in text)
    assert not leaked, f"data values {leaked} in output: {output(context)!r}"


@then("the error message gives line {line:d} and the cause")
def error_gives_line_and_cause(context, line):
    expected = f"error: line {line}: {context.expected_cause}"
    lines = context.result.stderr.splitlines()
    assert lines == [expected], f"stderr {context.result.stderr!r}, expected {expected!r}"


@then('the error message names "{number:Quoted}"')
def error_names(context, number):
    errors = [line for line in context.result.stderr.splitlines() if line.startswith("error: ")]
    assert len(errors) == 1 and number in errors[0], (
        f"no error naming {number!r}: {context.result.stderr!r}")


@then("the output contains no value from any data row of the snapshot")
def no_data_value_in_output(context):
    assert_not_in_output(context, context.data_values)


@then("the output contains no company name from the snapshot")
def no_company_name_in_output(context):
    assert_not_in_output(context, [row["CompanyName"] for row in context.snapshot_rows])


@then("the output contains no company name, number or postcode from the snapshot")
def no_company_detail_in_output(context):
    assert_not_in_output(context, [
        row.get(column) for row in context.snapshot_rows
        for column in ("CompanyName", "CompanyNumber", "RegAddress.PostCode")])


# Table contents

@then('"companies" contains exactly:')
def companies_contains_exactly(context):
    columns = context.table.headings
    selected = ", ".join(f'"{column}"' for column in columns)
    actual = [
        ["" if value is None else str(value) for value in row]
        for row in support.query(context, f"SELECT {selected} FROM companies")]
    expected = [list(row.cells) for row in context.table]
    assert sorted(actual) == sorted(expected), f"companies holds {actual}, expected {expected}"


@then("every row has snapshot_date {date:Date}")
def every_company_has_date(context, date):
    dates = [str(row[0]) for row in support.query(context, "SELECT snapshot_date FROM companies")]
    assert dates and set(dates) == {date}, f"snapshot dates: {dates}"


def load_runs(context, columns):
    rows = support.query(context, f"SELECT {columns} FROM load_runs ORDER BY finished_at")
    assert rows, '"load_runs" is empty'
    return rows


@then('each row has feed "{feed:Quoted}", the snapshot file name, '
      'snapshot_date {date:Date} and rows {count:d}')
def each_run_records_load(context, feed, date, count):
    actual = [(f, name, str(day), rows) for f, name, day, rows in load_runs(
        context, 'feed, source_file, snapshot_date, "rows"')]
    expected = (feed, context.snapshot_file, date, count)
    assert all(row == expected for row in actual), f"load_runs {actual}, expected {expected}"


@then("each row has rejected_rows {count:d}")
def each_run_rejected(context, count):
    actual = [row[0] for row in load_runs(context, "rejected_rows")]
    assert all(value == count for value in actual), f"rejected_rows: {actual}"


@then("each row has a started_at that is not after its finished_at")
def each_run_times_ordered(context):
    for started, finished in load_runs(context, "started_at, finished_at"):
        assert started is not None and finished is not None, (started, finished)
        assert started <= finished, f"started {started} after finished {finished}"


@then('the latest "load_runs" row has rows {count:d} and rejected_rows {rejected:d}')
def latest_run_counts(context, count, rejected):
    actual = load_runs(context, '"rows", rejected_rows')[-1]
    assert actual == (count, rejected), (
        f"latest rows, rejected_rows: {actual}, expected {(count, rejected)}")


# Split records and empty lines (REQ-CH-030, 031)

def fields_of(line):
    return next(csv.reader([line]))


def quoted(fields):
    """Fields as one all-quoted CSV line, without a line ending."""
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="").writerow(fields)
    return out.getvalue()


def split_line(line, first, second):
    """Break a record after `first` fields (design 4.5).

    The second line starts with the comma, so it has `second` fields, the first
    empty. Where that is not the record's remainder, fields are dropped or added.
    """
    fields = fields_of(line)
    head, rest = fields[:first], fields[first:]
    assert len(head) == first and rest, f"cannot split {len(fields)} fields after {first}"
    tail = (rest + [SURPLUS_VALUE] * second)[:second - 1]
    halves = [quoted(head), "," + quoted(tail)]
    assert [len(fields_of(half)) for half in halves] == [first, second], halves
    return halves


def write_lines(context, name, lines):
    data = "".join(f"{line}\r\n" for line in lines).encode("utf-8")
    context.snapshot_file = write_bytes(context, name, data)


@given('a snapshot file dated {date:Date} of companies "{first:Quoted}", "{second:Quoted}" '
       'and "{third:Quoted}"')
def snapshot_of_three_numbers(context, date, first, second, third):
    # Every stored column has a value, so a value lost in a repair would show.
    support.write_snapshot(context, date, [
        support.company(number, DissolutionDate="05/06/2020",
                        **{"SICCode.SicText_1": "62012 - Invented trade"})
        for number in (first, second, third)])


@given('the record of "{number:Quoted}" is split into a line of {first:d} fields '
       'and a line of {second:d} fields')
def split_record_of(context, number, first, second):
    lines = lines_of(context.snapshot_rows)
    index = 1 + [row["CompanyNumber"] for row in context.snapshot_rows].index(number)
    context.unsplit_data = (context.workdir / context.snapshot_file).read_bytes()
    lines[index:index + 1] = split_line(lines[index], first, second)
    write_lines(context, context.snapshot_file, lines)


@given("a snapshot file dated {date:Date} whose record starting on line 3 is split into "
       "a line of {first:d} fields and a line of {second:d} fields")
def snapshot_with_unrepairable_split(context, date, first, second):
    rows = [distinctive_row("TS900001", "NARWHAL"), distinctive_row("TS900002", "AXOLOTL"),
            distinctive_row("TS900003", "QUOKKA")]
    lines = lines_of(rows)
    lines[2:3] = split_line(lines[2], first, second)
    write_lines(context, support.snapshot_name(date), lines)
    context.expected_cause = "too few fields"
    context.data_values = [value for row in rows for value in row.values()] + [SURPLUS_VALUE]


@given("a snapshot file dated {date:Date} with an empty line 2, a split record on "
       "lines 3 and 4, and a row with too few fields on line 5")
def snapshot_with_counted_lines(context, date):
    lines = lines_of([distinctive_row("TS900001", "NARWHAL"),
                      distinctive_row("TS900002", "AXOLOTL")])
    short, context.expected_cause = bad_line(lines[2], "too few fields")
    write_lines(context, support.snapshot_name(date),
                [lines[0], "", *split_line(lines[1], 52, 4), short])


@given("the file has an empty line between the two data rows and another at the end")
def add_empty_lines(context):
    header, first, second = lines_of(context.snapshot_rows)
    write_lines(context, context.snapshot_file, [header, first, "", second, ""])


@given("a snapshot with a company whose quoted CompanyName contains a line break "
       "followed by a comma")
def company_with_break_in_name(context):
    context.company_name = "INVENTED BROKEN\r\n,NAME LTD"
    support.write_snapshot(
        context, BAD_DATE, [support.company("TS000001", CompanyName=context.company_name)])
    data = (context.workdir / context.snapshot_file).read_bytes()
    assert b'\r\n,NAME LTD"' in data, "no physical line starts with the comma"


@then("its name keeps the line break and the comma")
def name_keeps_break(context):
    actual = [row[0] for row in support.query(context, "SELECT name FROM companies")]
    assert actual == [context.company_name], f"names {actual!r}, expected {context.company_name!r}"


@then('every column of "{number:Quoted}" holds the same value as if its record had not '
      'been split')
def columns_as_unsplit(context, number):
    # Load the file as it was before the split into a second database and compare.
    name = f"unsplit/{context.snapshot_file}"
    (context.workdir / "unsplit").mkdir()
    write_bytes(context, name, context.unsplit_data)
    result = context.result
    support.run_ok(context, "load", "companies", "--file", name, "--db", "unsplit/links.duckdb")
    context.result = result
    sql = "SELECT * FROM companies WHERE company_number = ?"
    expected = support.query(context, sql, [number], db="unsplit/links.duckdb")
    actual = support.query(context, sql, [number])
    assert len(expected) == 1, f"the unsplit file holds {len(expected)} rows for {number}"
    assert actual == expected, f"{number} is {actual}, expected {expected}"


@then('"companies" holds only the company numbers "{first:Quoted}", "{second:Quoted}" '
      'and "{third:Quoted}"')
def companies_holds_three(context, first, second, third):
    actual = support.company_numbers(context)
    assert actual == sorted([first, second, third]), f"company numbers: {actual}"


@then('the latest "load_runs" row has rows {count:d}, rejected_rows {rejected:d} '
      'and repaired_rows {repaired:d}')
def latest_run_counts_with_repairs(context, count, rejected, repaired):
    actual = load_runs(context, '"rows", rejected_rows, repaired_rows')[-1]
    expected = (count, rejected, repaired)
    assert actual == expected, f"latest rows, rejected, repaired: {actual}, expected {expected}"


@then("each row has repaired_rows {count:d}")
def each_run_repaired(context, count):
    actual = [row[0] for row in load_runs(context, "repaired_rows")]
    assert all(value == count for value in actual), f"repaired_rows: {actual}"
