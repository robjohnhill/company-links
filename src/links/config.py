"""Where the database and the download cache live."""
from __future__ import annotations

import os
from pathlib import Path


def db_path(cli_value: str | None) -> Path:
    """`--db`, else a non-empty `LINKS_DB`, else `data/links.duckdb`."""
    if cli_value is not None:
        return Path(cli_value)
    return Path(os.environ.get("LINKS_DB") or "data/links.duckdb")


def raw_dir() -> Path:
    """A non-empty `LINKS_DATA` (that directory itself), else `data/raw`."""
    return Path(os.environ.get("LINKS_DATA") or "data/raw")
