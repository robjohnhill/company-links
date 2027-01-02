"""Load Find a Tender awards and re-link all suppliers (design 4.5, ADR-0007).

DuckDB error messages can quote data rows. They propagate unchanged, and the CLI
prints only their class name.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from contextlib import suppress
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from links.companies.keys import name_key_sql, postcode_key_sql
from links.contracts.link import rebuild_links
from links.contracts.parse import Award, rank
from links.db import connect, init_schema, insert_rows
from links.loaders.find_tender import fetch_releases
from links.tenders.merge import Copy, Plan, plan_load
from links.tenders.parse import parse_release

_FEED = "tenders"
_SOURCE = "Find a Tender"  # other sources share the tables (REQ-FTS-025)
_UNSUCCESSFUL = "unsuccessful"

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
    "source": "VARCHAR",
    "related_lots": "VARCHAR",
}
_SUPPLIER_TYPES = dict.fromkeys(
    ("ocid", "award_id", "supplier_id", "name", "postcode", "identifier_scheme",
     "identifier_id", "coh_number", "source"), "VARCHAR")
_KEY_TYPES = {"ocid": "VARCHAR", "award_id": "VARCHAR"}

_Key = tuple[str, str]  # (ocid, award_id)


def load_tenders(db_path: Path, base_url: str, date_from: date,
                 date_to: date) -> tuple[int, int, int, int]:
    """Load the awards updated in the range.

    Returns (awards, suppliers, rejected, republished); `suppliers` counts the
    supplier rows written. On any failure the rows of every table stay exactly as
    they were.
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
            plan, suppliers, without_id = _store(con, awards)
            rebuild_links(con)
            # max: the clock may have been set back during the load.
            finished_at = max(started_at, _utc_now())
            con.execute(
                'INSERT INTO load_runs (feed, source_file, snapshot_date, "rows", '
                "rejected_rows, repaired_rows, started_at, finished_at, "
                "suppliers_without_id, unsuccessful_awards, republished_awards) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)",
                [_FEED, f"{date_from.isoformat()}..{date_to.isoformat()}", date_to,
                 plan.rows, rejected, started_at, finished_at, without_id,
                 plan.unsuccessful, plan.republished],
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
    return plan.rows, suppliers, rejected, plan.republished


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _latest_awards(base_url: str, date_from: date,
                   date_to: date) -> tuple[dict[_Key, Award], int]:
    """The highest-ranked release of each award in the result (REQ-FTS-010), and
    the number of rejected awards. Only parsed fields are held in memory."""
    latest: dict[_Key, Award] = {}
    rejected = 0
    for release in fetch_releases(base_url, date_from, date_to):
        parsed, bad = parse_release(release)
        rejected += bad
        for award in parsed:
            key = (award.ocid, award.award_id)
            if key not in latest or _rank(award) > _rank(latest[key]):
                latest[key] = award
    return latest, rejected


def _rank(award: Award) -> tuple:
    return rank(award.release_date, award.release_id)


def _store(con: duckdb.DuckDBPyConnection,
           awards: dict[_Key, Award]) -> tuple[Plan, int, int]:
    """Merge the awards into the stored Find a Tender awards.

    Returns the plan applied, the supplier rows written and how many of them have
    a generated id.
    """
    con.execute("CREATE TEMP TABLE incoming_suppliers AS "
                "SELECT * FROM contract_suppliers LIMIT 0")
    insert_rows(con, "incoming_suppliers", _SUPPLIER_TYPES, [
        (a.ocid, a.award_id, s.supplier_id, s.name, s.postcode, s.identifier_scheme,
         s.identifier_id, s.coh_number, _SOURCE)
        for a in awards.values() for s in a.suppliers],
        # REQ-FTS-016: the company rules.
        computed={"name_key": name_key_sql("name"),
                  "postcode_key": postcode_key_sql("postcode")})

    plan = plan_load(_stored_copies(con, awards), _incoming_copies(con, awards))

    _insert_keys(con, "deleted", plan.delete)
    for table in ("contracts", "contract_suppliers"):
        con.execute(f"DELETE FROM {table} USING deleted d "
                    f"WHERE {table}.ocid = d.ocid AND {table}.award_id = d.award_id "
                    f"AND {table}.source = ?", [_SOURCE])

    written = [award for key, award in awards.items() if key in plan.write]
    insert_rows(con, "contracts", _CONTRACT_TYPES, [
        (a.ocid, a.award_id, a.release_id, a.release_date, a.title, a.buyer_name,
         a.status, a.award_date,
         # As text: a list of decimals would be given one common type.
         None if a.value_amount is None else format(a.value_amount, "f"),
         a.value_currency, _SOURCE, a.related_lots)
        for a in written])
    _insert_keys(con, "written", plan.write)
    con.execute("INSERT INTO contract_suppliers BY NAME SELECT * "
                "FROM incoming_suppliers SEMI JOIN written USING (ocid, award_id)")
    suppliers = [s for a in written for s in a.suppliers]
    return plan, len(suppliers), sum(s.generated for s in suppliers)


def _insert_keys(con: duckdb.DuckDBPyConnection, table: str,
                 keys: Iterable[_Key]) -> None:
    con.execute(f"CREATE TEMP TABLE {table} (ocid VARCHAR, award_id VARCHAR)")
    insert_rows(con, table, _KEY_TYPES, list(keys))


def _incoming_copies(con: duckdb.DuckDBPyConnection,
                     awards: dict[_Key, Award]) -> list[Copy]:
    names = _supplier_names(con.execute(
        "SELECT ocid, award_id, name_key, name FROM incoming_suppliers").fetchall())
    return [
        Copy(key, a.release_id, a.release_date, a.status == _UNSUCCESSFUL,
             (names[key], a.related_lots, a.award_date, a.value_amount,
              a.value_currency))
        for key, a in awards.items()]


def _stored_copies(con: duckdb.DuckDBPyConnection,
                   awards: dict[_Key, Award]) -> list[Copy]:
    """Every stored Find a Tender award of the incoming ocids."""
    con.execute("CREATE TEMP TABLE affected (ocid VARCHAR)")
    insert_rows(con, "affected", {"ocid": "VARCHAR"},
                [(ocid,) for ocid in {ocid for ocid, _ in awards}])
    names = _supplier_names(con.execute(
        "SELECT ocid, award_id, name_key, name FROM contract_suppliers "
        "SEMI JOIN affected USING (ocid) WHERE source = ?", [_SOURCE]).fetchall())
    return [
        Copy((ocid, award_id), release_id, release_date, False,
             (names[ocid, award_id], *content))
        for ocid, award_id, release_id, release_date, *content in con.execute(
            "SELECT ocid, award_id, release_id, release_date, related_lots, "
            "award_date, value_amount, value_currency FROM contracts "
            "SEMI JOIN affected USING (ocid) WHERE source = ?", [_SOURCE]).fetchall()]


def _supplier_names(rows: Iterable[tuple]) -> defaultdict[_Key, frozenset[str]]:
    """Each award's supplier names as compared for republication (design 4.4)."""
    found: defaultdict[_Key, set[str]] = defaultdict(set)
    for ocid, award_id, name_key, name in rows:
        found[ocid, award_id].add(name_key or name or "")
    return defaultdict(frozenset,
                       {key: frozenset(names) for key, names in found.items()})
