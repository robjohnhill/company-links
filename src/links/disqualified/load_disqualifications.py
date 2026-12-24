"""Load the disqualifications that may belong to stored officers (design 4.5).

Everything is fetched first, with the database closed; one transaction then
replaces the rows. DuckDB error messages can quote data rows. They propagate
unchanged, and the CLI prints only their class name.
"""
from __future__ import annotations

from collections.abc import Sequence
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from links.db import connect, init_schema
from links.disqualified.cache import ResponseCache
from links.disqualified.fetch import read_details, read_search
from links.disqualified.match import rebuild_matches
from links.disqualified.parse import (Disqualified, candidate_ids,
                                      disqualified_record)
from links.loaders.companies_house_api import Client

_FEED = "disqualifications"
_BATCH = 5_000  # rows per INSERT

# Officers that can be searched for and matched.
_SEARCHABLE = ("SELECT DISTINCT name_key, birth_month, birth_year FROM officers "
               "WHERE name_key <> '' AND birth_month IS NOT NULL "
               "AND birth_year IS NOT NULL")

# The columns of each replaced table, in table order (design section 3).
_OFFICER_TYPES = {
    "officer_id": "VARCHAR",
    "name": "VARCHAR",
    "birth_month": "INTEGER",
    "birth_year": "INTEGER",
    "name_key": "VARCHAR",
    "fetched_at": "TIMESTAMP",
}
_DISQUALIFICATION_TYPES = {
    "officer_id": "VARCHAR",
    '"position"': "INTEGER",
    "case_identifier": "VARCHAR",
    "disqualified_from": "DATE",
    "disqualified_until": "DATE",
    "disqualified_until_unreadable": "BOOLEAN",
    "company_names": "VARCHAR[]",
}
_PERMISSION_TYPES = {
    "officer_id": "VARCHAR",
    "company_name": "VARCHAR",
    "granted_on": "DATE",
    "expires_on": "DATE",
    "court_name": "VARCHAR",
}


def load_disqualifications(db_path: Path, client: Client,
                           cache: ResponseCache) -> tuple[int, int, int, int, int]:
    """Search every officer name and replace the disqualification tables.

    Returns the names searched, disqualified officers stored, possible matches,
    truncated searches and details not found. On any failure the rows of every
    table stay exactly as they were (REQ-DISQ-012).
    """
    started_at = _utc_now()
    # A bad database fails here, before any request. It is closed while fetching.
    con = connect(db_path)
    try:
        init_schema(con)
        births = _searches(con)
    finally:
        con.close()

    records, truncated, not_found = _fetch(client, cache, births)

    con = connect(db_path)
    try:
        con.execute("BEGIN")
        try:
            found = _store(con, records)
            matches = rebuild_matches(con)
            # max: the clock may have been set back during the load.
            finished_at = max(started_at, _utc_now())
            con.execute(
                'INSERT INTO load_runs (feed, source_file, snapshot_date, "rows", '
                "rejected_rows, repaired_rows, started_at, finished_at, "
                "suppliers_without_id) VALUES (?, NULL, ?, ?, 0, 0, ?, ?, 0)",
                [_FEED, started_at.date(), found, started_at, finished_at])
            con.execute("COMMIT")
        except BaseException:
            with suppress(Exception):
                con.execute("ROLLBACK")
            raise
    finally:
        # After the commit the data is safe; before it, report the original error.
        with suppress(Exception):
            con.close()
    cache.purge()  # REQ-DISQ-049: only after the commit
    return len(births), found, matches, truncated, not_found


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _searches(con: duckdb.DuckDBPyConnection) -> dict[str, set[tuple[int, int]]]:
    """The names to search, in order, each with the (month, year) births of the
    officers of that name (REQ-DISQ-020)."""
    births: dict[str, set[tuple[int, int]]] = {}
    for name_key, month, year in con.execute(f"{_SEARCHABLE} ORDER BY ALL").fetchall():
        births.setdefault(name_key, set()).add((month, year))
    return births


def _fetch(client: Client, cache: ResponseCache,
           births: dict[str, set[tuple[int, int]]]
           ) -> tuple[list[Disqualified], int, int]:
    """The candidates of every name search, each officer once.

    Also returns the number of truncated searches and of officers whose details
    are not found.
    """
    # None marks an officer whose details are not found (REQ-DISQ-026).
    records: dict[str, Disqualified | None] = {}
    truncated = 0
    for name_key, born in births.items():
        result = read_search(client, cache, name_key)
        truncated += result.truncated  # REQ-DISQ-022
        for page in result.pages:
            for officer_id in candidate_ids(page.body, born):
                if officer_id in records:
                    continue
                entry = read_details(client, cache, officer_id)
                records[officer_id] = None if entry.body is None else (
                    disqualified_record(officer_id, entry.body, entry.cached_at))
    found = [record for record in records.values() if record is not None]
    return found, truncated, len(records) - len(found)


def _store(con: duckdb.DuckDBPyConnection, records: list[Disqualified]) -> int:
    """Replace the three tables with the records that equal an officer in name
    key, birth month and birth year (REQ-DISQ-025); return how many do."""
    officers = set(con.execute(_SEARCHABLE).fetchall())
    kept = [r for r in records
            if (r.name_key, r.birth_month, r.birth_year) in officers]

    for table in ("disqualified_officers", "disqualifications", "permissions_to_act"):
        con.execute(f"DELETE FROM {table}")
    _insert(con, "disqualified_officers", _OFFICER_TYPES, [
        (r.officer_id, r.name, r.birth_month, r.birth_year, r.name_key, r.fetched_at)
        for r in kept])
    _insert(con, "disqualifications", _DISQUALIFICATION_TYPES, [
        (d.officer_id, d.position, d.case_identifier, d.disqualified_from,
         d.disqualified_until, d.disqualified_until_unreadable, d.company_names)
        for r in kept for d in r.disqualifications])
    _insert(con, "permissions_to_act", _PERMISSION_TYPES, [
        (p.officer_id, p.company_name, p.granted_on, p.expires_on, p.court_name)
        for r in kept for p in r.permissions])
    return len(kept)


def _insert(con: duckdb.DuckDBPyConnection, table: str, types: dict[str, str],
            rows: Sequence[tuple]) -> None:
    """Insert the rows in batches, one list parameter per column.

    `types` gives the columns of a row in order.
    """
    values = ", ".join(f"unnest(?::{sql_type}[]) AS {column}"
                       for column, sql_type in types.items())
    statement = f"INSERT INTO {table} ({', '.join(types)}) SELECT {values}"
    for start in range(0, len(rows), _BATCH):
        columns = zip(*rows[start:start + _BATCH])
        con.execute(statement, [list(column) for column in columns])
