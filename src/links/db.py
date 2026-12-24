"""The DuckDB database: connection settings and schema."""
from __future__ import annotations

import os
from pathlib import Path

import duckdb

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS companies (
        company_number VARCHAR,
        name VARCHAR,
        status VARCHAR,
        category VARCHAR,
        incorporation_date DATE,
        dissolution_date DATE,
        postcode VARCHAR,
        sic_codes VARCHAR[],
        snapshot_date DATE,
        name_key VARCHAR,
        postcode_key VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS load_runs (
        feed VARCHAR,
        source_file VARCHAR,
        snapshot_date DATE,
        "rows" BIGINT,
        rejected_rows BIGINT,
        repaired_rows BIGINT DEFAULT 0,
        started_at TIMESTAMP,
        finished_at TIMESTAMP,
        suppliers_without_id BIGINT DEFAULT 0
    )
    """,
    # Upgrades a database made before contracts were loaded (ADR-0005).
    "ALTER TABLE load_runs ADD COLUMN IF NOT EXISTS suppliers_without_id BIGINT DEFAULT 0",
    """
    CREATE TABLE IF NOT EXISTS contracts (
        ocid VARCHAR,
        award_id VARCHAR,
        release_id VARCHAR,
        release_date TIMESTAMP,
        title VARCHAR,
        buyer_name VARCHAR,
        status VARCHAR,
        award_date DATE,
        value_amount DECIMAL(18,2),
        value_currency VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS contract_suppliers (
        ocid VARCHAR,
        award_id VARCHAR,
        supplier_id VARCHAR,
        name VARCHAR,
        postcode VARCHAR,
        identifier_scheme VARCHAR,
        identifier_id VARCHAR,
        coh_number VARCHAR,
        name_key VARCHAR,
        postcode_key VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS supplier_company_links (
        ocid VARCHAR,
        award_id VARCHAR,
        supplier_id VARCHAR,
        company_number VARCHAR,
        method VARCHAR,
        confidence DOUBLE,
        unmatched_reason VARCHAR,
        companies_snapshot_date DATE
    )
    """,
    # Disqualification tables (feature 003): the latest load only, no keys.
    """
    CREATE TABLE IF NOT EXISTS officers (
        company_number VARCHAR,
        officer_id VARCHAR,
        name VARCHAR,
        officer_role VARCHAR,
        appointed_on DATE,
        birth_month INTEGER,
        birth_year INTEGER,
        name_key VARCHAR,
        fetched_at TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS disqualified_officers (
        officer_id VARCHAR,
        name VARCHAR,
        birth_month INTEGER,
        birth_year INTEGER,
        name_key VARCHAR,
        fetched_at TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS disqualifications (
        officer_id VARCHAR,
        "position" INTEGER,
        case_identifier VARCHAR,
        disqualified_from DATE,
        disqualified_until DATE,
        disqualified_until_unreadable BOOLEAN,
        company_names VARCHAR[]
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS permissions_to_act (
        officer_id VARCHAR,
        company_name VARCHAR,
        granted_on DATE,
        expires_on DATE,
        court_name VARCHAR
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS disqualification_matches (
        company_number VARCHAR,
        appointment_officer_id VARCHAR,
        officer_role VARCHAR,
        appointed_on DATE,
        disqualified_officer_id VARCHAR,
        "position" INTEGER,
        name_key VARCHAR,
        birth_month INTEGER,
        birth_year INTEGER,
        method VARCHAR,
        status VARCHAR
    )
    """,
)


def connect(path: Path, *, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open the database. Unless read-only, create it and its parent directories.

    A zero-byte file counts as missing when writing (DuckDB cannot open one).
    """
    if not read_only:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size == 0:
            path.unlink()
    return duckdb.connect(
        str(path),
        read_only=read_only,
        config={
            "memory_limit": "2GB",
            "threads": min(4, os.cpu_count() or 1),
            "preserve_insertion_order": False,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
        },
    )


def init_schema(con: duckdb.DuckDBPyConnection) -> None:
    """Create any missing tables and columns; existing rows are kept."""
    for statement in _SCHEMA:
        con.execute(statement)
