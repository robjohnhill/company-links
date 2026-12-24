#!/usr/bin/env python3
"""Check the Companies House request rate of `links load officers` (REQ-DISQ-007).

Usage: python3 scripts/check_rate_limit.py [--companies 700]

Makes a temporary database with that many linked companies (invented numbers,
TS000001 up), serves them from its own local fixture server (never the real
service, with a dummy key) and runs `load officers`. Prints only counts: the
requests, the most in any 300 s and how many arrived while another was being
answered. Never prints the load's own output. Exits 1 if the load fails, sends
fewer requests than there are companies, sends more than 600 in any 300 s or
overlaps two requests. More than 600 companies takes over 5 minutes.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))
from links.db import connect, init_schema  # noqa: E402

REQUEST_LIMIT = 600
WINDOW_SECONDS = 300.0
ANSWER_DELAY_SECONDS = 0.005  # long enough for a concurrent request to be seen
_BODY = json.dumps({"total_results": 0, "items": []}).encode()


class FixtureServer(ThreadingHTTPServer):
    """Answers every request with an empty officer list and records it."""

    def __init__(self, *, delay: float = ANSWER_DELAY_SECONDS):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.delay = delay
        self.lock = threading.Lock()
        self.arrivals: list[float] = []
        self.in_flight = 0
        self.overlaps = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        with server.lock:
            server.arrivals.append(time.monotonic())
            server.overlaps += server.in_flight > 0
            server.in_flight += 1
        time.sleep(server.delay)
        # Done before answering: the client may send its next request as soon as
        # it has the body, before this thread runs again.
        with server.lock:
            server.in_flight -= 1
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(_BODY)))
        self.end_headers()
        self.wfile.write(_BODY)

    def log_message(self, format: str, *args: object) -> None:
        pass


def most_in_window(times: list[float], window: float) -> int:
    """The most of `times` in any half-open period of `window` seconds."""
    ordered = sorted(times)
    most = first = 0
    for last, moment in enumerate(ordered):
        while moment - ordered[first] >= window:
            first += 1
        most = max(most, last - first + 1)
    return most


def make_database(path: Path, companies: int) -> None:
    """A new database whose suppliers are linked to `companies` companies."""
    con = connect(path)
    try:
        init_schema(con)
        con.execute(
            "INSERT INTO supplier_company_links (ocid, award_id, supplier_id,"
            " company_number, method, confidence)"
            " SELECT 'ocds-test-' || i, '1', 'S' || i, printf('TS%06d', i),"
            " 'identifier', 1.0 FROM range(1, ? + 1) AS t(i)",
            [companies],
        )
    finally:
        con.close()


def main(
    argv: list[str] | None = None,
    *,
    command: list[str] | None = None,
    limit: int = REQUEST_LIMIT,
    window: float = WINDOW_SECONDS,
    delay: float = ANSWER_DELAY_SECONDS,
) -> int:
    """`command` replaces `python -m links` (for tests); load arguments follow it."""
    parser = argparse.ArgumentParser(description="Check the API request rate.")
    parser.add_argument("--companies", type=int, default=700)
    args = parser.parse_args(argv)
    if args.companies < 1:
        parser.error("--companies must be 1 or more")

    with tempfile.TemporaryDirectory(prefix="check-rate-limit-") as work:
        database = Path(work) / "links.duckdb"
        make_database(database, args.companies)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(SRC), env.get("PYTHONPATH")]))
        env["LINKS_DATA"] = str(Path(work) / "raw")  # an empty cache
        env["COMPANIES_HOUSE_API_KEY"] = "test-key-0000"  # never the real key
        with FixtureServer(delay=delay) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                code = subprocess.run(
                    [*(command or [sys.executable, "-m", "links"]), "load", "officers",
                     "--base-url", server.url, "--db", str(database)],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ).returncode
            finally:
                server.shutdown()
                thread.join()

    requests = len(server.arrivals)
    most = most_in_window(server.arrivals, window)
    print(f"companies: {args.companies}")
    print(f"requests: {requests}")
    print(f"most requests in any {window:g} s: {most}")
    print(f"overlapping requests: {server.overlaps}")

    failures = []
    if code != 0:
        failures.append(f"load failed with exit code {code}")
    elif requests < args.companies:
        failures.append("fewer requests than companies")
    if most > limit:
        failures.append(f"more than {limit} requests in {window:g} s")
    if server.overlaps:
        failures.append("requests overlapped")
    for failure in failures:
        print(f"error: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
