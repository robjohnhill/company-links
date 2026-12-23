#!/usr/bin/env python3
"""Measure the time and memory of both cached disqualification loads (REQ-NFR-004).

Usage: python3 scripts/measure_disqualified.py [--officers 100000]   (Linux only)

Makes a temporary directory under data/ (so on disk, not a memory-backed /tmp)
holding a database with 10,000 linked companies and a warm cache for that many
synthetic officers, each with a name of their own; every 100th name finds a
disqualified officer. Runs `load officers` and `load disqualifications` with a
dummy key and a base URL where nothing listens, so any request fails, then
removes the directory. Prints only counts, seconds and peak resident memory:
never the loads' own output. Exits 1 if a load fails, both together take 300 s
or more, or either reaches 4 GB.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from check_rate_limit import make_database  # noqa: E402
from measure_load import run_load  # noqa: E402

from links.db import connect  # noqa: E402
from links.disqualified.cache import ResponseCache  # noqa: E402
from links.disqualified.names import officer_name_key  # noqa: E402
from links.disqualified.parse import (  # noqa: E402
    reduce_details, reduce_officers_page, reduce_search_page)

TIME_LIMIT_SECONDS = 300.0
MEMORY_LIMIT_BYTES = 4 * 10**9
COMPANIES = 10_000
BASE_URL = "http://127.0.0.1:9"
PAGE_SIZE = 100
DISQUALIFIED_EVERY = 100
_LOADS = (
    ("officers", re.compile(
        r"^loaded (?P<officers_loaded>\d+) officers for (?P<companies_read>\d+)"
        r" companies, not found (?P<companies_not_found>\d+)$", re.MULTILINE)),
    ("disqualifications", re.compile(
        r"^searched (?P<names_searched>\d+) names, found"
        r" (?P<disqualified_officers>\d+) disqualified officers, possible matches"
        r" (?P<possible_matches>\d+), truncated searches"
        r" (?P<truncated_searches>\d+), not found (?P<details_not_found>\d+)$",
        re.MULTILINE)),
)


def make_companies(database: Path, companies: int) -> None:
    """A new database with `companies` companies, each linked to a supplier."""
    make_database(database, companies)
    con = connect(database)
    try:
        con.execute(
            "INSERT INTO companies (company_number, name, name_key)"
            " SELECT printf('TS%06d', i), 'TEST ' || i || ' LTD', 'TEST ' || i"
            " FROM range(1, ? + 1) AS t(i)",
            [companies],
        )
    finally:
        con.close()


def _officer(number: int) -> dict:
    """An invented officer as the API would list one."""
    return {
        "name": f"TESTER{number:07d}, Sample",
        "officer_role": "director",
        "appointed_on": "2020-01-01",
        "date_of_birth": {"month": 3, "year": 1970},
        "links": {"officer": {"appointments": f"/officers/OFF{number}/appointments"}},
    }


def _put_searches(cache: ResponseCache, number: int, name: str) -> None:
    """The name search of one officer, and the details where it finds someone."""
    disqualified = number % DISQUALIFIED_EVERY == 0
    identifier = f"DQ{number}"
    # Anyone else found has another birth date, so their details are not read.
    birth = "1970-03-15" if disqualified else "1950-01-15"
    cache.put("search", officer_name_key(name), 0, 200, reduce_search_page({
        "total_results": 1,
        "items": [{"date_of_birth": birth, "links": {
            "self": f"/disqualified-officers/natural/{identifier}"}}]}))
    if disqualified:
        cache.put("details", identifier, 0, 200, reduce_details({
            "forename": "Sample", "surname": name.split(",")[0],
            "date_of_birth": birth,
            "disqualifications": [{
                "case_identifier": f"CASE{number}",
                "disqualified_from": "2025-01-01",
                "disqualified_until": "2030-01-01",
                "company_names": ["TEST COMPANY LTD"]}]}))


def make_cache(raw: Path, officers: int, companies: int) -> None:
    """Cache every response that both loads need, shared out over the companies."""
    cache = ResponseCache(raw, BASE_URL, 30,
                          datetime.now(timezone.utc).replace(tzinfo=None))
    share, extra = divmod(officers, companies)
    number = 0
    for company in range(1, companies + 1):
        total = share + (company <= extra)
        # A company with no officers still has one, empty, page.
        for start in range(0, max(total, 1), PAGE_SIZE):
            items = [_officer(number + i + 1)
                     for i in range(start, min(start + PAGE_SIZE, total))]
            cache.put("officers", f"TS{company:06d}", start, 200,
                      reduce_officers_page({"total_results": total, "items": items}))
            for position, item in enumerate(items, start=number + start + 1):
                _put_searches(cache, position, item["name"])
        number += total


def _run_loads(command: list[str], database: Path, raw: Path):
    """Run both loads, stopping at a failure.

    Returns the counts, the seconds per load, the peak memory and the failures.
    """
    counts: dict[str, str] = {}
    seconds: dict[str, float] = {}
    peak = 0
    failures: list[str] = []
    saved = dict(os.environ)
    os.environ["LINKS_DATA"] = str(raw)
    os.environ["COMPANIES_HOUSE_API_KEY"] = "test-key-0000"  # never the real key
    try:
        for what, line in _LOADS:
            code, stdout, seconds[what], used = run_load(
                [*command, "load", what, "--base-url", BASE_URL,
                 "--db", str(database)])
            peak = max(peak, used)
            found = line.search(stdout)
            if code != 0:
                failures.append(f"load {what} failed with exit code {code}")
            elif not found:
                failures.append(f"load {what} reported no counts")
            else:
                counts.update(found.groupdict())
            if failures:
                break
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return counts, seconds, peak, failures


def main(
    argv: list[str] | None = None,
    *,
    command: list[str] | None = None,
    time_limit: float = TIME_LIMIT_SECONDS,
    memory_limit: int = MEMORY_LIMIT_BYTES,
    companies: int = COMPANIES,
    parent: Path = ROOT / "data",
) -> int:
    """`command` replaces `python -m links` (for tests); load arguments follow it."""
    parser = argparse.ArgumentParser(description="Measure the cached loads.")
    parser.add_argument("--officers", type=int, default=100_000)
    args = parser.parse_args(argv)
    if args.officers < 1:
        parser.error("--officers must be 1 or more")

    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="measure-disqualified-",
                                     dir=parent.resolve()) as work:
        database = Path(work) / "links.duckdb"
        raw = Path(work) / "raw"
        make_companies(database, companies)
        make_cache(raw, args.officers, companies)
        counts, seconds, peak, failures = _run_loads(
            command or [sys.executable, "-m", "links"], database, raw)

    total = sum(seconds.values())
    print(f"companies: {companies}")
    print(f"officers: {args.officers}")
    for name, value in counts.items():
        print(f"{name.replace('_', ' ')}: {value}")
    for what, value in seconds.items():
        print(f"seconds to load {what}: {value:.1f}")
    print(f"seconds in total: {total:.1f}")
    print(f"peak resident memory: {peak / 10**6:.0f} MB")

    if total >= time_limit:
        failures.append(f"time limit of {time_limit:g} s reached")
    if peak >= memory_limit:
        failures.append(f"memory limit of {memory_limit / 10**6:.0f} MB reached")
    for failure in failures:
        print(f"error: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
