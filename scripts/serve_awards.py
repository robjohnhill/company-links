#!/usr/bin/env python3
"""Serve synthetic contract awards like the award services (REQ-NFR-003, REQ-NFR-007).

Usage: python3 scripts/serve_awards.py --awards N [--companies 5500000] [--port 8000]

Listens on 127.0.0.1, prints the base URL and serves until Ctrl-C. The path asked
for picks the format: the Contracts Finder search, or the Find a Tender release
packages. Each release holds one award with one supplier (Find a Tender: and one
contract, which carries the value and signing date), 100 releases to a page.

Suppliers are drawn from the companies of make_snapshot.py, in equal parts
linkable by company number, by name and postcode and by name, and not linkable.
Find a Tender has a fifth equal part: an id with no scheme, of company number
shape, that no company has. As in the real services, a postcode is given only at
the end of `address.streetAddress` (REQ-CON-042). The dates asked for are
ignored. Every value is invented, and the same arguments give the same pages.
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_snapshot import HEADER, MAX_ROWS, row  # noqa: E402

PAGE_SIZE = 100
SEARCH_PATH = "/Published/Notices/OCDS/Search"
TENDERS_PATH = "/api/1.0/ocdsReleasePackages"
_COLUMNS = {name.strip(): i for i, name in enumerate(HEADER)}
_STRIDE = 999_983  # a prime, to spread the suppliers over the whole snapshot


def _address(i: int, postcode: str) -> dict:
    return {"streetAddress": f"{i} Invented Street, Exampletown, {postcode}"}


def _party(i: int, method: int, companies: int) -> dict:
    """Supplier i: 1 company number, 2 name and postcode, 3 name, else unmatched."""
    n = i * _STRIDE % companies + 1
    values = row(n)
    if method == 3 and not values[_COLUMNS["CompanyStatus"]].startswith("Active"):
        # A name alone links to active companies only; a neighbour is active.
        n = n + 1 if n < companies else n - 1
        values = row(n)
    party: dict = {"id": f"S{i}", "name": values[_COLUMNS["CompanyName"]],
                   "roles": ["supplier"]}
    if method == 1:
        party["identifier"] = {"scheme": "GB-COH",
                               "id": values[_COLUMNS["CompanyNumber"]]}
    elif method == 2:
        party["address"] = _address(i, values[_COLUMNS["RegAddress.PostCode"]])
    elif method == 0:
        party["name"] = f"UNLISTED SUPPLIER {i} LIMITED"
        party["address"] = _address(i, "ZZ1 1ZZ")
    elif method == 4:
        party["name"] = f"UNLISTED SUPPLIER {i} LIMITED"
        # Two letters and six digits; snapshot numbers have only one letter.
        party["identifier"] = {"id": f"ZZ{i % 1_000_000:06d}"}
    return party


def release(i: int, companies: int) -> dict:
    """The i-th release (i starts at 1) against a snapshot of `companies` rows."""
    party = _party(i, i % 4, companies)
    return {
        "ocid": f"ocds-synthetic-{i}",
        "id": f"release-{i}",
        "date": "2026-01-15T12:00:00Z",
        "tag": ["award"],
        "tender": {"title": f"Invented contract {i}"},
        "buyer": {"name": f"Invented Buyer {i % 50}"},
        "parties": [party],
        "awards": [{
            "id": f"award-{i}",
            "status": "active",
            "date": "2026-01-14T00:00:00Z",
            "value": {"amount": 1000 + i, "currency": "GBP"},
            "suppliers": [{"id": party["id"], "name": party["name"]}],
        }],
    }


def tender_release(i: int, companies: int) -> dict:
    """The i-th Find a Tender release: one award, one contract, its own `ocid`."""
    party = _party(i, i % 5, companies)  # 4: an id without a scheme
    return {
        "ocid": f"ocds-synthetic-{i}",
        "id": f"release-{i}",
        "date": "2026-01-15T12:00:00Z",
        "tag": ["award", "contract"],
        "tender": {"title": f"Invented contract {i}"},
        "buyer": {"name": f"Invented Buyer {i % 50}"},
        "parties": [party],
        "awards": [{
            "id": f"award-{i}",
            "status": "active",
            "suppliers": [{"id": party["id"], "name": party["name"]}],
        }],
        "contracts": [{
            "id": f"contract-{i}",
            "awardID": f"award-{i}",
            "status": "active",
            "dateSigned": "2026-01-14T00:00:00Z",
            "value": {"amount": 1000 + i, "currency": "GBP"},
        }],
    }


_RELEASES = {SEARCH_PATH: release, TENDERS_PATH: tender_release}


def page_count(awards: int) -> int:
    """An empty result is still one page."""
    return max(1, -(-awards // PAGE_SIZE))


def page(number: int, awards: int, companies: int, path: str = SEARCH_PATH) -> dict:
    """The release package of page `number` (from 1) in the format of `path`."""
    first = (number - 1) * PAGE_SIZE + 1
    last = min(number * PAGE_SIZE, awards)
    package: dict = {"releases": [_RELEASES[path](i, companies) for i in range(first, last + 1)]}
    if number < page_count(awards):
        # Relative, so it stays on whatever host name the client used.
        package["links"] = {"next": f"{path}?cursor={number + 1}"}
    return package


def make_server(awards: int, companies: int, port: int = 0) -> ThreadingHTTPServer:
    """A server on 127.0.0.1 (port 0: any free port); the caller runs and closes it."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            cursor = parse_qs(url.query).get("cursor", ["1"])[0]
            number = int(cursor) if cursor.isascii() and cursor.isdigit() else 0
            if url.path not in _RELEASES or not 1 <= number <= page_count(awards):
                self.send_error(404)
                return
            body = json.dumps(page(number, awards, companies, url.path)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def base_url(server: ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve synthetic contract awards.")
    parser.add_argument("--awards", type=int, required=True)
    parser.add_argument("--companies", type=int, default=5_500_000)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    if args.awards < 0:
        parser.error("--awards must be 0 or more")
    if not 1 <= args.companies <= MAX_ROWS:
        parser.error(f"--companies must be from 1 to {MAX_ROWS}")
    if not 0 <= args.port <= 65535:
        parser.error("--port must be from 0 to 65535")
    with make_server(args.awards, args.companies, args.port) as server:
        print(base_url(server), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
