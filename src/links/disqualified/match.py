"""Possible matches of officers to disqualifications (design 4.6).

A match is a lead to verify, never a finding. DuckDB error messages can quote
data rows; they propagate unchanged, and the CLI prints only their class name.
"""
from __future__ import annotations

import duckdb

from links.companies.keys import name_key_sql

METHOD = "name_birth_month_year"
OVERLAP = "appointment overlaps disqualification period: verify"
PERMITTED = "permission to act granted"
START_UNKNOWN = "start date unknown: verify"
NO_OVERLAP = "no overlap"

# The columns of `disqualification_matches`, in table order.
_MATCH_COLUMNS = """
    company_number, appointment_officer_id, officer_role, appointed_on,
    disqualified_officer_id, "position", name_key, birth_month, birth_year,
    method, status"""

# `pairs` has one row per possible match, so identical officer rows each keep
# their own. Everything joined to it afterwards has at most one row per join key.
# shared_from and shared_to are the first and last day that both periods share;
# they are the wrong way round where there is none, and shared_from is null where
# the disqualification has no start date.
_MATCHES = f"""
    WITH pairs AS (
        SELECT o.company_number, o.officer_id AS appointment_officer_id,
               o.officer_role, o.appointed_on,
               d.officer_id AS disqualified_officer_id, q."position",
               o.name_key, o.birth_month, o.birth_year,
               o.name AS officer_name, o.fetched_at AS officer_fetched_at,
               q.disqualified_from, q.disqualified_until,
               q.disqualified_until_unreadable, q.case_identifier,
               q.company_names AS disqualification_companies,
               d.fetched_at AS disqualified_fetched_at,
               CASE WHEN q.disqualified_from IS NOT NULL
                    THEN greatest(coalesce(o.appointed_on, q.disqualified_from),
                                  q.disqualified_from) END AS shared_from,
               least(CAST(o.fetched_at AS DATE),
                     coalesce(q.disqualified_until, DATE 'infinity')) AS shared_to
        FROM officers o
        JOIN disqualified_officers d
            ON d.name_key = o.name_key AND d.birth_month = o.birth_month
            AND d.birth_year = o.birth_year
        JOIN disqualifications q ON q.officer_id = d.officer_id
        WHERE o.name_key <> ''
    ),
    company AS (
        SELECT company_number, name, name_key
        FROM companies
        WHERE company_number IN (SELECT company_number FROM pairs)
        QUALIFY row_number() OVER (
            PARTITION BY company_number
            ORDER BY name NULLS LAST, name_key NULLS LAST) = 1
    ),
    permissions AS (
        SELECT officer_id, granted_on, expires_on, court_name,
               list_sort(list_distinct(list(company_name))) AS company_names,
               list(company_key) AS company_keys
        FROM (SELECT *, {name_key_sql("company_name")} AS company_key
              FROM permissions_to_act
              WHERE granted_on IS NOT NULL AND expires_on IS NOT NULL)
        GROUP BY officer_id, granted_on, expires_on, court_name
    ),
    covering AS (
        SELECT s.*, p.granted_on, p.expires_on, p.court_name, p.company_names
        FROM (SELECT DISTINCT pairs.disqualified_officer_id, company.company_number,
                     company.name_key AS company_key, shared_from, shared_to
              FROM pairs JOIN company ON company.company_number = pairs.company_number
              WHERE company.name_key <> '' AND shared_from <= shared_to) s
        JOIN permissions p
            ON p.officer_id = s.disqualified_officer_id
            AND p.granted_on <= s.shared_from AND p.expires_on >= s.shared_to
            AND list_contains(p.company_keys, s.company_key)
        QUALIFY row_number() OVER (
            PARTITION BY s.disqualified_officer_id, s.company_number,
                         s.shared_from, s.shared_to
            ORDER BY p.granted_on, p.expires_on, p.court_name NULLS LAST) = 1
    )
    SELECT m.company_number, m.appointment_officer_id, m.officer_role,
           m.appointed_on, m.disqualified_officer_id, m."position", m.name_key,
           m.birth_month, m.birth_year,
           '{METHOD}' AS method,
           CASE WHEN m.disqualified_from IS NULL THEN '{START_UNKNOWN}'
                WHEN m.shared_from > m.shared_to THEN '{NO_OVERLAP}'
                WHEN c.granted_on IS NOT NULL THEN '{PERMITTED}'
                ELSE '{OVERLAP}' END AS status,
           m.officer_name, m.officer_fetched_at, company.name AS company_name,
           m.disqualified_from, m.disqualified_until,
           m.disqualified_until_unreadable, m.case_identifier,
           m.disqualification_companies, m.disqualified_fetched_at,
           c.company_names AS permission_companies,
           c.granted_on AS permission_granted_on,
           c.expires_on AS permission_expires_on,
           c.court_name AS permission_court
    FROM pairs m
    LEFT JOIN company ON company.company_number = m.company_number
    LEFT JOIN covering c
        ON c.disqualified_officer_id = m.disqualified_officer_id
        AND c.company_number = m.company_number
        AND c.shared_from = m.shared_from AND c.shared_to = m.shared_to
"""


def matches_sql() -> str:
    """One SELECT with a row per possible match, usable as a subquery.

    The eleven columns of `disqualification_matches` come first, then the
    evidence: `officer_name`, `officer_fetched_at`, `company_name`,
    `disqualified_from`, `disqualified_until`, `disqualified_until_unreadable`,
    `case_identifier`, `disqualification_companies` (list),
    `disqualified_fetched_at`, and `permission_companies` (list),
    `permission_granted_on`, `permission_expires_on`, `permission_court`, which
    are null unless the status is `permission to act granted` (REQ-DISQ-059).
    """
    return _MATCHES


def rebuild_matches(con: duckdb.DuckDBPyConnection) -> int:
    """Replace all matches; return their number. The caller owns the transaction."""
    con.execute("DELETE FROM disqualification_matches")
    con.execute(f"INSERT INTO disqualification_matches ({_MATCH_COLUMNS}) "
                f"SELECT {_MATCH_COLUMNS} FROM ({matches_sql()})")
    return con.execute("SELECT count(*) FROM disqualification_matches").fetchone()[0]
