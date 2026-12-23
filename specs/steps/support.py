"""Shared helpers for the step files: run the CLI, write synthetic snapshots, query the database.

Everything goes through the interfaces of the design: the CLI, the snapshot file
format and the DuckDB tables. All data is invented. Files are written into the
scenario directory and passed to the CLI by relative name (design 4.5).
"""
import csv
import io
import zipfile

import duckdb

DEFAULT_DB = "data/links.duckdb"

# The real "as one file" header, including its leading spaces.
HEADER = [
    "CompanyName", " CompanyNumber", "RegAddress.CareOf", "RegAddress.POBox",
    "RegAddress.AddressLine1", " RegAddress.AddressLine2", "RegAddress.PostTown",
    "RegAddress.County", "RegAddress.Country", "RegAddress.PostCode", "CompanyCategory",
    "CompanyStatus", "CountryOfOrigin", "DissolutionDate", "IncorporationDate",
    "Accounts.AccountRefDay", "Accounts.AccountRefMonth", "Accounts.NextDueDate",
    "Accounts.LastMadeUpDate", "Accounts.AccountCategory", "Returns.NextDueDate",
    "Returns.LastMadeUpDate", "Mortgages.NumMortCharges", "Mortgages.NumMortOutstanding",
    "Mortgages.NumMortPartSatisfied", "Mortgages.NumMortSatisfied", "SICCode.SicText_1",
    "SICCode.SicText_2", "SICCode.SicText_3", "SICCode.SicText_4",
    "LimitedPartnerships.NumGenPartners", "LimitedPartnerships.NumLimPartners", "URI",
    *[column for n in range(1, 11)
      for column in (f"PreviousName_{n}.CONDATE", f" PreviousName_{n}.CompanyName")],
    "ConfStmtNextDueDate", " ConfStmtLastMadeUpDate",
]
COLUMNS = [column.strip() for column in HEADER]


def run(context, *args, env=None):
    """Run the CLI and keep the result in context.result.

    LINKS_DB and LINKS_DATA are blanked (empty means default) unless given, so
    the caller's environment cannot redirect a scenario.
    """
    context.result = context.run(*args, env={"LINKS_DB": "", "LINKS_DATA": "", **(env or {})})
    return context.result


def run_ok(context, *args, env=None):
    """Run a command that a Given depends on."""
    result = run(context, *args, env=env)
    assert result.returncode == 0, (
        f"setup command {args} exited {result.returncode}: {result.stderr}{result.stdout}")
    return result


def company(number, **values):
    """A complete synthetic row; keys are column names without surrounding spaces."""
    return {
        "CompanyName": f"INVENTED TEST {number} LTD",
        "CompanyNumber": number,
        "CompanyStatus": "Active",
        "CompanyCategory": "Private Limited Company",
        "RegAddress.PostCode": "ZZ1 1ZZ",
        "IncorporationDate": "01/02/2003",
        **values,
    }


def table_rows(table):
    """The rows of a behave table as dicts; columns not shown stay empty."""
    return [dict(zip(table.headings, row.cells)) for row in table]


def csv_text(rows):
    """Header plus one all-quoted CRLF line per row, as Companies House writes it."""
    for row in rows:
        unknown = set(row) - set(COLUMNS)
        assert not unknown, f"not snapshot columns: {sorted(unknown)}"
    out = io.StringIO()
    out.write(",".join(HEADER) + "\r\n")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerows([row.get(column, "") for column in COLUMNS] for row in rows)
    return out.getvalue()


def snapshot_name(date, fmt="CSV"):
    return f"BasicCompanyDataAsOneFile-{date}.{fmt.lower()}"


def write_snapshot(context, date, rows, fmt="CSV"):
    """Write a CSV or zip snapshot into the scenario directory; return its relative name."""
    assert fmt in ("CSV", "zip"), f"unknown snapshot format {fmt!r}"
    name = snapshot_name(date, fmt)
    data = csv_text(rows).encode("utf-8")
    if fmt == "zip":
        with zipfile.ZipFile(context.workdir / name, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(snapshot_name(date), data)
    else:
        (context.workdir / name).write_bytes(data)
    context.snapshot_file = name
    context.snapshot_rows = rows
    return name


def load(context, name=None):
    """`links load companies` on the given file, by default the last one written."""
    return run(context, "load", "companies", "--file", name or context.snapshot_file)


def load_database(context, date, rows):
    """Given-state: a database with this snapshot loaded, remembered for later comparison."""
    write_snapshot(context, date, rows)
    run_ok(context, "load", "companies", "--file", context.snapshot_file)
    context.companies_before = companies(context)
    assert len(context.companies_before) == len(rows), (
        f"setup loaded {len(context.companies_before)} rows, expected {len(rows)}")


def query(context, sql, params=None, db=DEFAULT_DB):
    """Read the database after a command has exited, closing it again at once."""
    path = context.workdir / db
    assert path.is_file(), f"no database file {db}"
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute(sql, params or []).fetchall()
    finally:
        con.close()


def companies(context):
    """Every column of every company, in a stable order."""
    return query(context, "SELECT * FROM companies ORDER BY company_number")


def company_numbers(context):
    return [row[0] for row in
            query(context, "SELECT company_number FROM companies ORDER BY company_number")]
