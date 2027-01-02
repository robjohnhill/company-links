#!/usr/bin/env python3
"""Measure the time and memory of a contracts load and linking (REQ-NFR-003, REQ-NFR-007).

Usage: python3 scripts/measure_contracts.py --db PATH [--feed contracts|tenders] [--awards 10000]
(Linux only)

PATH is a database with a synthetic company snapshot loaded (make_snapshot.py).
It is copied to a temporary directory beside it, awards are served by
serve_awards.py and loaded into the copy (`load contracts`, or `load tenders` with
`--feed tenders`), and the copy is removed. Prints only
counts, seconds and peak resident memory: never the load's own output. The time
includes the local service's, so it is stricter than the requirement. Exits 1 if
the load fails, takes 120 s or more, or reaches 4 GB.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
from measure_load import run_load  # noqa: E402
from serve_awards import base_url, make_server  # noqa: E402

TIME_LIMIT_SECONDS = 120.0
MEMORY_LIMIT_BYTES = 4 * 10**9
_LINE = r"^loaded (\d+) awards, (\d+) suppliers, rejected (\d+) awards"
# The success line of each `load <feed>`, and what its counts are printed as.
_COUNTS = {
    "contracts": re.compile(_LINE + "$", re.MULTILINE),
    "tenders": re.compile(_LINE + r", republished (\d+) awards$", re.MULTILINE),
}
_LABELS = ("awards loaded", "suppliers loaded", "awards rejected", "awards republished")


def _count_companies(database: Path) -> int:
    con = duckdb.connect(str(database), read_only=True)
    try:
        return con.execute("SELECT count(*) FROM companies").fetchone()[0]
    finally:
        con.close()


def main(
    argv: list[str] | None = None,
    *,
    command: list[str] | None = None,
    time_limit: float = TIME_LIMIT_SECONDS,
    memory_limit: int = MEMORY_LIMIT_BYTES,
) -> int:
    """`command` replaces `python -m links` (for tests); load arguments follow it."""
    parser = argparse.ArgumentParser(description="Measure a contract awards load.")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--feed", choices=tuple(_COUNTS), default="contracts")
    parser.add_argument("--awards", type=int, default=10_000)
    args = parser.parse_args(argv)
    if args.awards < 1:
        parser.error("--awards must be 1 or more")
    if not args.db.is_file():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 1
    source = args.db.resolve()

    with tempfile.TemporaryDirectory(prefix="measure-contracts-",
                                     dir=source.parent) as work:
        copy = Path(work) / "links.duckdb"
        shutil.copyfile(source, copy)
        wal = source.with_name(source.name + ".wal")
        if wal.is_file():
            shutil.copyfile(wal, copy.with_name(copy.name + ".wal"))
        try:
            companies = _count_companies(copy)
        except duckdb.Error:
            companies = 0
        if not companies:
            print("error: the database has no companies loaded", file=sys.stderr)
            return 1
        with make_server(args.awards, companies) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                code, stdout, seconds, peak = run_load(
                    [*(command or [sys.executable, "-m", "links"]), "load", args.feed,
                     "--from", "2026-01-01", "--to", "2026-01-31",
                     "--base-url", base_url(server), "--db", str(copy)]
                )
            finally:
                server.shutdown()
                thread.join()

    counts = _COUNTS[args.feed].search(stdout)
    print(f"companies: {companies}")
    if counts:
        for label, count in zip(_LABELS, counts.groups()):
            print(f"{label}: {count}")
    print(f"seconds: {seconds:.1f}")
    print(f"peak resident memory: {peak / 10**6:.0f} MB")

    failures = []
    if code != 0:
        failures.append(f"load failed with exit code {code}")
    elif not counts:
        failures.append("load reported no counts")
    if seconds >= time_limit:
        failures.append(f"time limit of {time_limit:g} s reached")
    if peak >= memory_limit:
        failures.append(f"memory limit of {memory_limit / 10**6:.0f} MB reached")
    for failure in failures:
        print(f"error: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
