"""Load the current officers of the linked companies (design 4.5).

Everything is fetched first, with the database closed; then one transaction
replaces `officers`, rebuilds the matches and records the run. DuckDB error
messages can quote data rows: they propagate unchanged, and the CLI prints only
their class name.
"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import astuple, fields
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from links.db import connect, init_schema
from links.disqualified.cache import ResponseCache
from links.disqualified.fetch import read_officer_list
from links.disqualified.match import rebuild_matches
from links.disqualified.parse import OfficerRow, officer_rows
from links.loaders.companies_house_api import Client

_FEED = "officers"
_BATCH = 5_000  # rows per INSERT

# In the order of the fields of OfficerRow, which are the columns of the table.
_TYPES = ("VARCHAR", "VARCHAR", "VARCHAR", "VARCHAR", "DATE", "INTEGER",
          "INTEGER", "VARCHAR", "TIMESTAMP")


def load_officers(db_path: Path, client: Client,
                  cache: ResponseCache) -> tuple[int, int, int]:
    """Replace all officers; return (officers, companies, not found).

    `companies` counts the linked companies whose list was found. On any failure
    the rows of every table stay exactly as they were (REQ-DISQ-012).
    """
    started_at = _utc_now()
    numbers = _linked_companies(db_path)

    rows: list[OfficerRow] = []
    unreadable = found = not_found = 0
    for number in numbers:
        result = read_officer_list(client, cache, number)
        if not result.found:  # REQ-DISQ-018
            not_found += 1
            continue
        found += 1
        for page in result.pages:
            current, left_out = officer_rows(number, page.body, page.cached_at)
            rows += current
            unreadable += left_out

    _store(db_path, rows, unreadable, started_at)
    cache.purge()  # REQ-DISQ-049: only after the commit
    return len(rows), found, not_found


def _linked_companies(db_path: Path) -> list[str]:
    """The company numbers to read (REQ-DISQ-015). A bad database fails here."""
    con = connect(db_path)
    try:
        init_schema(con)
        return [number for (number,) in con.execute(
            "SELECT DISTINCT company_number FROM supplier_company_links "
            "WHERE company_number IS NOT NULL ORDER BY company_number").fetchall()]
    finally:
        con.close()


def _store(db_path: Path, rows: list[OfficerRow], unreadable: int,
           started_at: datetime) -> None:
    con = connect(db_path)
    try:
        con.execute("BEGIN")
        try:
            con.execute("DELETE FROM officers")
            _insert(con, rows)
            rebuild_matches(con)  # REQ-DISQ-029
            # max: the clock may have been set back during the load.
            finished_at = max(started_at, _utc_now())
            con.execute(  # REQ-DISQ-028
                'INSERT INTO load_runs (feed, source_file, snapshot_date, "rows", '
                "rejected_rows, repaired_rows, started_at, finished_at, "
                "suppliers_without_id) VALUES (?, NULL, ?, ?, ?, 0, ?, ?, 0)",
                [_FEED, started_at.date(), len(rows), unreadable, started_at,
                 finished_at])
            con.execute("COMMIT")
        except BaseException:
            with suppress(Exception):
                con.execute("ROLLBACK")
            raise
    finally:
        # After the commit the data is safe; before it, report the original error.
        with suppress(Exception):
            con.close()


def _insert(con: duckdb.DuckDBPyConnection, rows: list[OfficerRow]) -> None:
    """Insert the rows in batches, one list parameter per column."""
    names = [field.name for field in fields(OfficerRow)]
    values = ", ".join(f"unnest(?::{sql_type}[])" for sql_type in _TYPES)
    statement = f"INSERT INTO officers ({', '.join(names)}) SELECT {values}"
    for start in range(0, len(rows), _BATCH):
        columns = zip(*map(astuple, rows[start:start + _BATCH]))
        con.execute(statement, [list(column) for column in columns])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
