"""Counts about the loaded data; never names, numbers or postcodes."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb

from links.db import connect

_NOTHING_LOADED = "no snapshot loaded"
_LINKS_OLDER = "links are older than the companies snapshot: run `links link suppliers`"
_OFFICERS_NEWER = (
    "officers are newer than disqualifications: run `links load disqualifications`"
)
_OVERLAP = "appointment overlaps disqualification period: verify"
_PERMITTED = "permission to act granted"
_LINK_METHODS = ("company_number", "name_postcode", "name")


def stats_lines(db_path: Path) -> list[str]:
    """The lines `links stats` prints (features 001 to 003). Opens read-only, creates nothing."""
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
        lines += _officer_lines(con)
        lines += _disqualification_lines(con)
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


def _latest_load(con: duckdb.DuckDBPyConnection, feed: str) -> tuple | None:
    """(finished_at, rejected_rows) of the latest load of a feed, or None."""
    return con.execute(
        "SELECT finished_at, rejected_rows FROM load_runs "
        "WHERE feed = ? ORDER BY finished_at DESC LIMIT 1", [feed]
    ).fetchone()


def _officer_lines(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Officer counts; empty before the first officers load."""
    load = _latest_load(con, "officers")
    if load is None:
        return []
    officers, undated = con.execute(
        "SELECT count(*), count(*) FILTER "
        "(WHERE birth_month IS NULL OR birth_year IS NULL) FROM officers"
    ).fetchone()
    loaded, missing = con.execute(  # linked companies with and without officers
        "SELECT count(*) FILTER (WHERE has_officers), "
        "count(*) FILTER (WHERE NOT has_officers) FROM ("
        "SELECT company_number IN (SELECT company_number FROM officers "
        "WHERE company_number IS NOT NULL) AS has_officers FROM ("
        "SELECT DISTINCT company_number FROM supplier_company_links "
        "WHERE company_number IS NOT NULL))"
    ).fetchone()
    return [
        f"Officers: {officers}",
        f"Officers without a date of birth: {undated}",
        f"Companies with officers loaded: {loaded}",
        f"Linked companies without officers loaded: {missing}",
        f"Unreadable dates: {load[1]}",  # REQ-DISQ-062
    ]


def _disqualification_lines(con: duckdb.DuckDBPyConnection) -> list[str]:
    """Match counts, and whether officers have been reloaded since."""
    load = _latest_load(con, "disqualifications")
    if load is None:
        return []
    disqualified = con.execute("SELECT count(*) FROM disqualified_officers").fetchone()[0]
    matches, overlaps, permitted = con.execute(
        "SELECT count(*), count(*) FILTER (WHERE status = ?), "
        "count(*) FILTER (WHERE status = ?) FROM disqualification_matches",
        [_OVERLAP, _PERMITTED]
    ).fetchone()
    lines = [
        f"Disqualified officers: {disqualified}",
        f"Possible matches: {matches}",
        f"Appointments overlapping a disqualification: {overlaps}",
        f"Permission to act granted: {permitted}",
    ]
    officers = _latest_load(con, "officers")
    if officers is not None and officers[0] > load[0]:  # REQ-DISQ-047
        lines.append(_OFFICERS_NEWER)
    return lines
