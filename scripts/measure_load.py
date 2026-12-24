#!/usr/bin/env python3
"""Measure the time and memory of loading a snapshot (REQ-NFR-001, REQ-NFR-002).

Usage: python3 scripts/measure_load.py --file PATH      (Linux only)

Loads PATH into a new temporary database beside it (so on the same disk, not a
memory-backed /tmp), then removes the database. Prints only row counts, seconds
and peak resident memory: never the load's own output. Exits 1 if the load fails,
takes 600 s or more, or reaches 4 GB.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TIME_LIMIT_SECONDS = 600.0
MEMORY_LIMIT_BYTES = 4 * 10**9
SRC = Path(__file__).resolve().parent.parent / "src"
_COUNTS = re.compile(r"^loaded (\d+) rows, rejected (\d+) rows"
                     r"(?:, (\d+) repaired)?$", re.MULTILINE)


def run_load(command: list[str]) -> tuple[int, str, float, int]:
    """Run `command`; return (exit code, stdout, seconds, peak resident bytes)."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(SRC), env.get("PYTHONPATH")]))
    with tempfile.TemporaryFile() as out:
        start = time.monotonic()
        process = subprocess.Popen(command, stdout=out, stderr=subprocess.DEVNULL, env=env)
        # wait4 gives the resource use of this one child.
        _, status, usage = os.wait4(process.pid, 0)
        seconds = time.monotonic() - start
        process.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        stdout = out.read().decode("utf-8", errors="replace")
    return process.returncode, stdout, seconds, usage.ru_maxrss * 1024  # KiB on Linux


def main(
    argv: list[str] | None = None,
    *,
    command: list[str] | None = None,
    time_limit: float = TIME_LIMIT_SECONDS,
    memory_limit: int = MEMORY_LIMIT_BYTES,
) -> int:
    """`command` replaces `python -m links` (for tests); load arguments follow it."""
    parser = argparse.ArgumentParser(description="Measure a snapshot load.")
    parser.add_argument("--file", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.file.is_file():
        print(f"error: file not found: {args.file}", file=sys.stderr)
        return 1
    file = args.file.resolve()

    with tempfile.TemporaryDirectory(prefix="measure-load-", dir=file.parent) as work:
        code, stdout, seconds, peak = run_load(
            [*(command or [sys.executable, "-m", "links"]), "load", "companies",
             "--file", str(file), "--db", str(Path(work) / "links.duckdb")]
        )

    counts = _COUNTS.search(stdout)
    if counts:
        print(f"rows loaded: {counts[1]}")
        print(f"rows rejected: {counts[2]}")
        if counts[3]:
            print(f"rows repaired: {counts[3]}")
    print(f"seconds: {seconds:.1f}")
    print(f"peak resident memory: {peak / 10**6:.0f} MB")

    failures = []
    if code != 0:
        failures.append(f"load failed with exit code {code}")
    elif not counts:
        failures.append("load reported no row counts")
    if seconds >= time_limit:
        failures.append(f"time limit of {time_limit:g} s reached")
    if peak >= memory_limit:
        failures.append(f"memory limit of {memory_limit / 10**6:.0f} MB reached")
    for failure in failures:
        print(f"error: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
