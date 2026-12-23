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
        finished_at TIMESTAMP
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
    """Create any missing tables; existing rows are kept."""
    for statement in _SCHEMA:
        con.execute(statement)
