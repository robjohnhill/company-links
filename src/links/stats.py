"""Counts about the loaded snapshot; never names, numbers or postcodes."""
from __future__ import annotations

from pathlib import Path

from links.db import connect

_NOTHING_LOADED = "no snapshot loaded"


def stats_lines(db_path: Path) -> list[str]:
    """The lines `links stats` prints (design 4.4). Opens read-only, creates nothing."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return [_NOTHING_LOADED]
    con = connect(db_path, read_only=True)
    try:
        has_schema = con.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_name IN ('companies', 'load_runs')"
        ).fetchone()[0] == 2
        if not has_schema:
            return [_NOTHING_LOADED]
        statuses = con.execute(
            "SELECT status, count(*) FROM companies GROUP BY status ORDER BY status"
        ).fetchall()
        if not statuses:
            return [_NOTHING_LOADED]
        snapshot = con.execute("SELECT max(snapshot_date) FROM companies").fetchone()[0]
        rejected, repaired = con.execute(
            "SELECT rejected_rows, repaired_rows FROM load_runs ORDER BY finished_at DESC LIMIT 1"
        ).fetchone()
    finally:
        con.close()
    return [
        *(f"{status or '(none)'}: {count}" for status, count in statuses),
        f"Latest snapshot: {snapshot.isoformat()}",
        f"Rejected rows: {rejected}",
        f"Repaired rows: {repaired}",
    ]
