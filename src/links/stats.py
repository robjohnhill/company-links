"""Counts about the loaded data; never names, numbers or postcodes."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb

from links.db import connect

_NOTHING_LOADED = "no snapshot loaded"
_LINKS_OLDER = "links are older than the companies snapshot: run `links link suppliers`"
_LINK_METHODS = ("company_number", "name_postcode", "name")


def stats_lines(db_path: Path) -> list[str]:
    """The lines `links stats` prints (design 4.6). Opens read-only, creates nothing."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return [_NOTHING_LOADED]
    con = connect(db_path, read_only=True)
    try:
        tables = {name for (name,) in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main'"
        ).fetchall()}
        if not {"companies", "load_runs"} <= tables:
            return [_NOTHING_LOADED]
        snapshot = con.execute("SELECT max(snapshot_date) FROM companies").fetchone()[0]
        lines = _company_lines(con, snapshot) or [_NOTHING_LOADED]
        contracts_loaded = con.execute(
            "SELECT count(*) FROM load_runs WHERE feed = 'contracts'"
        ).fetchone()[0]
        if contracts_loaded:
            lines += _contract_lines(con, snapshot)
    finally:
        con.close()
    return lines


def _company_lines(con: duckdb.DuckDBPyConnection, snapshot: date | None) -> list[str]:
    """The company snapshot block; empty if no companies are loaded."""
    statuses = con.execute(
        "SELECT status, count(*) FROM companies GROUP BY status ORDER BY status"
    ).fetchall()
    if not statuses:
        return []
    rejected, repaired = con.execute(
        "SELECT rejected_rows, repaired_rows FROM load_runs "
        "WHERE feed = 'companies' ORDER BY finished_at DESC LIMIT 1"
    ).fetchone()
    return [
        *(f"{status or '(none)'}: {count}" for status, count in statuses),
        f"Latest snapshot: {snapshot.isoformat()}",
        f"Rejected rows: {rejected}",
        f"Repaired rows: {repaired}",
    ]


def _contract_lines(con: duckdb.DuckDBPyConnection, snapshot: date | None) -> list[str]:
    """Contract counts, link coverage and the age of the links."""
    contracts = con.execute("SELECT count(*) FROM contracts").fetchone()[0]
    suppliers = con.execute("SELECT count(*) FROM contract_suppliers").fetchone()[0]
    with_postcode = con.execute(  # REQ-CON-043
        "SELECT count(*) FROM contract_suppliers WHERE postcode <> ''"
    ).fetchone()[0]
    methods = dict(con.execute(
        "SELECT method, count(*) FROM supplier_company_links GROUP BY method"
    ).fetchall())
    links, undated, oldest = con.execute(
        "SELECT count(*), count(*) - count(companies_snapshot_date), "
        "min(companies_snapshot_date) FROM supplier_company_links"
    ).fetchone()
    made_against = "none" if not links or undated else oldest.isoformat()
    lines = [
        f"Contracts: {contracts}",
        f"Awarded suppliers: {suppliers}",
        f"Suppliers with a postcode: {with_postcode}",
        *(f"Linked by {method}: {methods.get(method, 0)}" for method in _LINK_METHODS),
        f"Unmatched: {methods.get('unmatched', 0)}",
        f"Links made against snapshot: {made_against}",
    ]
    if snapshot is not None and (undated or (links and oldest < snapshot)):
        lines.append(_LINKS_OLDER)
    return lines
