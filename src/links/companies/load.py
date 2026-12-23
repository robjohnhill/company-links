"""Load a Companies House snapshot into `companies` (design 4.3, ADR-0003).

DuckDB error messages can quote data rows. They are never printed or put into a
`LinksError`: they propagate, and the CLI prints only their class name.
"""
from __future__ import annotations

from contextlib import suppress
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from links.companies.diagnose import first_bad_row
from links.companies.keys import name_key_sql, postcode_key_sql
from links.companies.snapshot import open_csv, read_header, snapshot_date
from links.db import connect, init_schema
from links.errors import LinksError

_FEED = "companies"

# Staging column -> CSV column, kept as text exactly as in the file.
_TEXT_COLUMNS = {
    "name": "CompanyName",
    "status": "CompanyStatus",
    "category": "CompanyCategory",
    "postcode": "RegAddress.PostCode",
}
_DATE_COLUMNS = {
    "incorporation_date": "IncorporationDate",
    "dissolution_date": "DissolutionDate",
}
_SIC_COLUMNS = tuple(f"SICCode.SicText_{i}" for i in range(1, 5))


def load_companies(db_path: Path, file: Path) -> tuple[int, int]:
    """Replace `companies` with the snapshot in `file`; return (rows, rejected).

    On any failure `companies` and `load_runs` stay exactly as they were.
    """
    started_at = _utc_now()
    snapshot = snapshot_date(file)
    con = connect(db_path)
    try:
        init_schema(con)
        _refuse_older(con, snapshot)
        with open_csv(file, db_path.parent) as csv_path:
            columns = read_header(csv_path)
            bad_row = first_bad_row(csv_path, columns)
            if bad_row:
                line, cause = bad_row
                raise LinksError(f"line {line}: {cause}")
            _stage(con, csv_path, columns)
        rows, rejected = _validate(con)
        _replace(con, snapshot, file.name, rows, rejected, started_at)
    finally:
        # After the commit the data is safe, so an error here is not a failed
        # load; before it, the original error is the one to report.
        with suppress(Exception):
            con.close()
    return rows, rejected


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _refuse_older(con: duckdb.DuckDBPyConnection, snapshot: date) -> None:
    current = con.execute("SELECT max(snapshot_date) FROM companies").fetchone()[0]
    if current is not None and snapshot < current:
        raise LinksError(f"snapshot {snapshot} is older than the loaded snapshot {current}")


def _stage(con: duckdb.DuckDBPyConnection, csv_path: Path, columns: list[str]) -> None:
    """Read the needed columns into the temporary table `staging`."""
    def source(name: str) -> str:
        # Fields are read by position: header names may repeat or be odd.
        return f"coalesce(c{columns.index(name)}, '')"

    number = f"upper(trim({source('CompanyNumber')}))"
    select = [
        # lpad truncates longer values, so only shorter ones are padded.
        f"CASE WHEN regexp_full_match({number}, '[0-9]{{1,7}}') "
        f"THEN lpad({number}, 8, '0') ELSE {number} END AS company_number",
        *(f"{source(name)} AS {column}" for column, name in _TEXT_COLUMNS.items()),
        # strptime raises on an invalid date.
        *(f"strptime(nullif(trim({source(name)}), ''), '%d/%m/%Y')::DATE AS {column}"
          for column, name in _DATE_COLUMNS.items()),
        "list_filter([" + ", ".join(
            f"regexp_extract(trim({source(name)}), '^[0-9]+')" for name in _SIC_COLUMNS
        ) + "], lambda code: code <> '') AS sic_codes",
    ]
    # DuckDB's parallel scan rejects some valid files that have a quoted line break.
    con.execute(
        f"""
        CREATE TEMP TABLE staging AS
        SELECT {', '.join(select)}
        FROM read_csv(?, columns = ?, auto_detect = false, header = true,
                      delim = ',', quote = '"', escape = '"', compression = 'none',
                      strict_mode = true, null_padding = false, ignore_errors = false,
                      parallel = false)
        """,
        [_literal_path(csv_path), {f"c{i}": "VARCHAR" for i in range(len(columns))}],
    )


def _literal_path(path: Path) -> str:
    """The path for `read_csv`, which would expand `*`, `?` and `[` as a glob."""
    return "".join(f"[{char}]" if char in "*?[" else char for char in str(path))


def _validate(con: duckdb.DuckDBPyConnection) -> tuple[int, int]:
    """Check the staged rows; return (loadable rows, rejected rows)."""
    rows, rejected = con.execute(
        "SELECT count(*) FILTER (company_number <> ''), "
        "count(*) FILTER (company_number = '') FROM staging"
    ).fetchone()
    if not rows:
        raise LinksError("no loadable rows")
    duplicate = con.execute(
        "SELECT company_number FROM staging WHERE company_number <> '' "
        "GROUP BY company_number HAVING count(*) > 1 ORDER BY company_number LIMIT 1"
    ).fetchone()
    if duplicate:
        raise LinksError(f"duplicate company number {duplicate[0]}")
    return rows, rejected


def _replace(con: duckdb.DuckDBPyConnection, snapshot: date, source_file: str,
             rows: int, rejected: int, started_at: datetime) -> None:
    """Swap in the staged rows and record the run, in one transaction."""
    con.execute("BEGIN")
    try:
        con.execute("DELETE FROM companies")
        con.execute(
            f"""
            INSERT INTO companies (
                company_number, name, status, category, incorporation_date,
                dissolution_date, postcode, sic_codes, snapshot_date, name_key,
                postcode_key)
            SELECT company_number, name, status, category, incorporation_date,
                   dissolution_date, nullif(postcode, ''), sic_codes, ?,
                   {name_key_sql('name')}, {postcode_key_sql('postcode')}
            FROM staging
            WHERE company_number <> ''
            """,
            [snapshot],
        )
        # max: the clock may have been set back during the load.
        finished_at = max(started_at, _utc_now())
        con.execute(
            'INSERT INTO load_runs (feed, source_file, snapshot_date, "rows", '
            "rejected_rows, started_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [_FEED, source_file, snapshot, rows, rejected, started_at, finished_at],
        )
        con.execute("COMMIT")
    except BaseException:
        with suppress(Exception):
            con.execute("ROLLBACK")
        raise
