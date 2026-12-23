"""Load contract awards and re-link all suppliers (design 4.4, ADR-0005).

DuckDB error messages can quote data rows. They propagate unchanged, and the CLI
prints only their class name.
"""
from __future__ import annotations

from collections.abc import Sequence
from contextlib import suppress
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from links.companies.keys import name_key_sql, postcode_key_sql
from links.contracts.link import rebuild_links
from links.contracts.parse import Award, parse_release, rank
from links.db import connect, init_schema
from links.loaders.contracts_finder import fetch_releases

_FEED = "contracts"
_BATCH = 5_000  # rows per INSERT

_CONTRACT_TYPES = {
    "ocid": "VARCHAR",
    "award_id": "VARCHAR",
    "release_id": "VARCHAR",
    "release_date": "TIMESTAMP",
    "title": "VARCHAR",
    "buyer_name": "VARCHAR",
    "status": "VARCHAR",
    "award_date": "DATE",
    "value_amount": "DECIMAL(18,2)",
    "value_currency": "VARCHAR",
}
_SUPPLIER_TYPES = dict.fromkeys(
    ("ocid", "award_id", "supplier_id", "name", "postcode", "identifier_scheme",
     "identifier_id", "coh_number"), "VARCHAR")
_KEY_TYPES = {"ocid": "VARCHAR", "award_id": "VARCHAR"}


def load_contracts(db_path: Path, base_url: str, date_from: date,
                   date_to: date) -> tuple[int, int, int]:
    """Load the awards published in the range; return (awards, suppliers, rejected).

    `suppliers` counts the supplier rows written. On any failure the rows of every
    table stay exactly as they were.
    """
    started_at = _utc_now()
    # A bad database fails here, before any request. It is closed while fetching.
    con = connect(db_path)
    try:
        init_schema(con)
    finally:
        con.close()

    awards, rejected = _latest_awards(base_url, date_from, date_to)

    con = connect(db_path)
    try:
        con.execute("BEGIN")
        try:
            suppliers, without_id = _store(con, awards)
            rebuild_links(con)
            # max: the clock may have been set back during the load.
            finished_at = max(started_at, _utc_now())
            con.execute(
                'INSERT INTO load_runs (feed, source_file, snapshot_date, "rows", '
                "rejected_rows, repaired_rows, started_at, finished_at, "
                "suppliers_without_id) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
                [_FEED, f"{date_from.isoformat()}..{date_to.isoformat()}", date_to,
                 len(awards), rejected, started_at, finished_at, without_id],
            )
            con.execute("COMMIT")
        except BaseException:
            with suppress(Exception):
                con.execute("ROLLBACK")
            raise
    finally:
        # After the commit the data is safe; before it, report the original error.
        with suppress(Exception):
            con.close()
    return len(awards), suppliers, rejected


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _latest_awards(base_url: str, date_from: date,
                   date_to: date) -> tuple[list[Award], int]:
    """The highest-ranked release of each award in the result (REQ-CON-016), and
    the number of rejected awards. Only parsed fields are held in memory."""
    latest: dict[tuple[str, str], Award] = {}
    rejected = 0
    for release in fetch_releases(base_url, date_from, date_to):
        parsed, bad = parse_release(release)
        rejected += bad
        for award in parsed:
            key = (award.ocid, award.award_id)
            if key not in latest or _rank(award) > _rank(latest[key]):
                latest[key] = award
    return list(latest.values()), rejected


def _rank(award: Award) -> tuple:
    return rank(award.release_date, award.release_id)


def _store(con: duckdb.DuckDBPyConnection, awards: list[Award]) -> tuple[int, int]:
    """Write the awards that no stored release outranks, replacing their rows.

    Returns the supplier rows written and how many of them have a generated id.
    """
    con.execute("CREATE TEMP TABLE incoming (ocid VARCHAR, award_id VARCHAR)")
    _insert(con, "incoming", _KEY_TYPES, [(a.ocid, a.award_id) for a in awards])
    stored = {
        (ocid, award_id): rank(release_date, release_id)
        for ocid, award_id, release_date, release_id in con.execute(
            "SELECT ocid, award_id, release_date, release_id FROM contracts "
            "SEMI JOIN incoming USING (ocid, award_id)").fetchall()
    }
    # An equal rank is a copy of the same release and is written again.
    written = [a for a in awards
               if (key := (a.ocid, a.award_id)) not in stored or _rank(a) >= stored[key]]

    con.execute("CREATE TEMP TABLE written (ocid VARCHAR, award_id VARCHAR)")
    _insert(con, "written", _KEY_TYPES, [(a.ocid, a.award_id) for a in written])
    for table in ("contracts", "contract_suppliers"):
        con.execute(f"DELETE FROM {table} USING written w "
                    f"WHERE {table}.ocid = w.ocid AND {table}.award_id = w.award_id")

    _insert(con, "contracts", _CONTRACT_TYPES, [
        (a.ocid, a.award_id, a.release_id, a.release_date, a.title, a.buyer_name,
         a.status, a.award_date,
         # As text: a list of decimals would be given one common type.
         None if a.value_amount is None else format(a.value_amount, "f"),
         a.value_currency)
        for a in written])
    suppliers = [(a, s) for a in written for s in a.suppliers]
    _insert(con, "contract_suppliers", _SUPPLIER_TYPES, [
        (a.ocid, a.award_id, s.supplier_id, s.name, s.postcode, s.identifier_scheme,
         s.identifier_id, s.coh_number)
        for a, s in suppliers],
        # REQ-CON-014: the company rules.
        computed={"name_key": name_key_sql("name"),
                  "postcode_key": postcode_key_sql("postcode")})
    return len(suppliers), sum(s.generated for _, s in suppliers)


def _insert(con: duckdb.DuckDBPyConnection, table: str, types: dict[str, str],
            rows: Sequence[tuple], computed: dict[str, str] | None = None) -> None:
    """Insert the rows in batches, one list parameter per column.

    `types` gives the columns of a row in order; `computed` maps further columns to
    SQL expressions over them.
    """
    computed = computed or {}
    values = ", ".join(f"unnest(?::{sql_type}[]) AS {column}"
                       for column, sql_type in types.items())
    statement = (
        f"INSERT INTO {table} ({', '.join([*types, *computed])}) "
        f"SELECT {', '.join([*types, *computed.values()])} FROM (SELECT {values})")
    for start in range(0, len(rows), _BATCH):
        columns = zip(*rows[start:start + _BATCH])
        con.execute(statement, [list(column) for column in columns])
