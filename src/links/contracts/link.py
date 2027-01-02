"""Link awarded suppliers of both sources to companies (design 4.5).

DuckDB error messages can quote data rows. They propagate unchanged, and the CLI
prints only their class name.
"""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path

import duckdb

from links.db import connect, init_schema

# Unicode white space; RE2's \s alone is ASCII only.
_SPACE = r"[\s\x{0B}\x{85}\p{Z}]*"


def unlabelled_number_sql(identifier_scheme: str, identifier_id: str) -> str:
    """SQL for a supplier row's unlabelled number, else null (REQ-FTS-023).

    Takes two SQL expressions, usually columns. The number counts only on Find a
    Tender rows: the caller must restrict `source`.
    """
    number = (f"regexp_extract(upper({identifier_id}), "
              rf"'\A{_SPACE}([0-9]{{8}}|[A-Z]{{2}}[0-9]{{6}}){_SPACE}\z', 1)")
    return f"CASE WHEN {identifier_scheme} IS NULL THEN nullif({number}, '') END"


# Companies are aggregated only for keys that occur among suppliers, to bound
# memory. Each joined relation has one row per key, so the result has exactly one
# row per supplier row. Null and empty keys are left out and so never match.
_INSERT_LINKS = f"""
    INSERT INTO supplier_company_links (
        ocid, award_id, supplier_id, company_number, method, confidence,
        unmatched_reason, companies_snapshot_date, source)
    WITH suppliers AS MATERIALIZED (
        SELECT ocid, award_id, supplier_id, coh_number, name_key, postcode_key, source,
               CASE WHEN source = 'Find a Tender'
                    THEN {unlabelled_number_sql('identifier_scheme', 'identifier_id')}
                    END AS unlabelled_number
        FROM contract_suppliers
    ),
    numbers AS (
        SELECT DISTINCT company_number
        FROM companies
        WHERE company_number IN (
            SELECT coh_number FROM suppliers WHERE coh_number <> '')
    ),
    candidates AS MATERIALIZED (
        SELECT company_number, name_key, postcode_key, status
        FROM companies
        WHERE name_key IN (
            SELECT name_key FROM suppliers WHERE name_key <> '')
    ),
    by_unlabelled AS (
        SELECT DISTINCT company_number, name_key
        FROM candidates
        WHERE company_number IN (
            SELECT unlabelled_number FROM suppliers
            WHERE unlabelled_number IS NOT NULL)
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
        SELECT s.ocid, s.award_id, s.supplier_id, s.name_key, s.source,
               numbers.company_number AS by_number,
               u.company_number AS by_unlabelled,
               np.company_number AS by_np, np.matches AS np_matches,
               n.company_number AS by_n, n.matches AS n_matches,
               CASE WHEN numbers.company_number IS NOT NULL THEN 'company_number'
                    WHEN u.company_number IS NOT NULL THEN 'unlabelled_number'
                    WHEN np.matches = 1 THEN 'name_postcode'
                    WHEN np.matches > 1 THEN 'unmatched'
                    WHEN n.matches = 1 THEN 'name'
                    ELSE 'unmatched' END AS method
        FROM suppliers s
        LEFT JOIN numbers ON numbers.company_number = s.coh_number
        LEFT JOIN by_unlabelled u
            ON u.company_number = s.unlabelled_number AND u.name_key = s.name_key
        LEFT JOIN by_name_postcode np
            ON np.name_key = s.name_key AND np.postcode_key = s.postcode_key
        LEFT JOIN by_name n ON n.name_key = s.name_key
    )
    SELECT ocid, award_id, supplier_id,
           CASE method WHEN 'company_number' THEN by_number
                       WHEN 'unlabelled_number' THEN by_unlabelled
                       WHEN 'name_postcode' THEN by_np
                       WHEN 'name' THEN by_n END,
           method,
           CASE method WHEN 'company_number' THEN 1.0
                       WHEN 'unlabelled_number' THEN 0.9
                       WHEN 'name_postcode' THEN 0.8
                       WHEN 'name' THEN 0.5 END,
           CASE WHEN method <> 'unmatched' THEN NULL
                WHEN np_matches > 1 THEN 'ambiguous_name_postcode'
                WHEN coalesce(name_key, '') = '' THEN 'no_name'
                WHEN n_matches > 1 THEN 'ambiguous_name'
                ELSE 'no_match' END,
           (SELECT max(snapshot_date) FROM companies),
           source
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
