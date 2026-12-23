"""Link awarded suppliers to companies (design 4.5).

DuckDB error messages can quote data rows. They propagate unchanged, and the CLI
prints only their class name.
"""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path

import duckdb

from links.db import connect, init_schema

# Companies are aggregated only for keys that occur among suppliers, to bound
# memory. Each joined relation has one row per key, so the result has exactly one
# row per supplier row. Null and empty keys are left out and so never match.
_INSERT_LINKS = """
    INSERT INTO supplier_company_links (
        ocid, award_id, supplier_id, company_number, method, confidence,
        unmatched_reason, companies_snapshot_date)
    WITH numbers AS (
        SELECT DISTINCT company_number
        FROM companies
        WHERE company_number IN (
            SELECT coh_number FROM contract_suppliers WHERE coh_number <> '')
    ),
    candidates AS MATERIALIZED (
        SELECT company_number, name_key, postcode_key, status
        FROM companies
        WHERE name_key IN (
            SELECT name_key FROM contract_suppliers WHERE name_key <> '')
    ),
    by_name_postcode AS (
        SELECT name_key, postcode_key, count(*) AS matches,
               min(company_number) AS company_number
        FROM candidates
        WHERE postcode_key <> ''
        GROUP BY name_key, postcode_key
    ),
    by_name AS (
        SELECT name_key, count(*) AS matches, min(company_number) AS company_number
        FROM candidates
        WHERE starts_with(status, 'Active')
        GROUP BY name_key
    ),
    matched AS (
        SELECT s.ocid, s.award_id, s.supplier_id, s.name_key,
               numbers.company_number AS by_number,
               np.company_number AS by_np, np.matches AS np_matches,
               n.company_number AS by_n, n.matches AS n_matches,
               CASE WHEN numbers.company_number IS NOT NULL THEN 'company_number'
                    WHEN np.matches = 1 THEN 'name_postcode'
                    WHEN np.matches > 1 THEN 'unmatched'
                    WHEN n.matches = 1 THEN 'name'
                    ELSE 'unmatched' END AS method
        FROM contract_suppliers s
        LEFT JOIN numbers ON numbers.company_number = s.coh_number
        LEFT JOIN by_name_postcode np
            ON np.name_key = s.name_key AND np.postcode_key = s.postcode_key
        LEFT JOIN by_name n ON n.name_key = s.name_key
    )
    SELECT ocid, award_id, supplier_id,
           CASE method WHEN 'company_number' THEN by_number
                       WHEN 'name_postcode' THEN by_np
                       WHEN 'name' THEN by_n END,
           method,
           CASE method WHEN 'company_number' THEN 1.0
                       WHEN 'name_postcode' THEN 0.8
                       WHEN 'name' THEN 0.5 END,
           CASE WHEN method <> 'unmatched' THEN NULL
                WHEN np_matches > 1 THEN 'ambiguous_name_postcode'
                WHEN coalesce(name_key, '') = '' THEN 'no_name'
                WHEN n_matches > 1 THEN 'ambiguous_name'
                ELSE 'no_match' END,
           (SELECT max(snapshot_date) FROM companies)
    FROM matched
"""


def rebuild_links(con: duckdb.DuckDBPyConnection) -> tuple[int, int]:
    """Replace all links; return (linked, unmatched). The caller owns the transaction."""
    con.execute("DELETE FROM supplier_company_links")
    con.execute(_INSERT_LINKS)
    return con.execute(
        "SELECT count(*) FILTER (method <> 'unmatched'), "
        "count(*) FILTER (method = 'unmatched') FROM supplier_company_links"
    ).fetchone()


def link_suppliers(db_path: Path) -> tuple[int, int]:
    """Rebuild all links in one transaction; return (linked, unmatched).

    On any failure the rows of every table stay exactly as they were.
    """
    con = connect(db_path)
    try:
        init_schema(con)
        con.execute("BEGIN")
        try:
            counts = rebuild_links(con)
            con.execute("COMMIT")
        except BaseException:
            with suppress(Exception):
                con.execute("ROLLBACK")
            raise
    finally:
        # After the commit the data is safe; before it, report the original error.
        with suppress(Exception):
            con.close()
    return counts
