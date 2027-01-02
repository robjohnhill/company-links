"""CLI entry point: `python -m links <command>`.

Each handler imports its module when it runs, so one command never depends on
another's module.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from links import __version__
from links.config import db_path, raw_dir
from links.errors import LinksError

DEFAULT_BASE_URL = "https://download.companieshouse.gov.uk"
CONTRACTS_BASE_URL = "https://www.contractsfinder.service.gov.uk"
TENDERS_BASE_URL = "https://www.find-tender.service.gov.uk"
API_BASE_URL = "https://api.company-information.service.gov.uk"
KEY_VARIABLE = "COMPANIES_HOUSE_API_KEY"
MAX_AGE_LIMIT = 36500  # days; larger values mean this


def _db_init(args: argparse.Namespace) -> None:
    from links.db import connect, init_schema

    con = connect(db_path(args.db))
    try:
        init_schema(con)
    finally:
        con.close()
    print("database ready")


def _download_companies(args: argparse.Namespace) -> None:
    from links.loaders.companies_house import download_latest

    path, fetched = download_latest(args.base_url, raw_dir())
    print(f"{'downloaded' if fetched else 'already downloaded'} {path.name}")


def _load_companies(args: argparse.Namespace) -> None:
    from links.companies.load import load_companies

    rows, rejected, repaired = load_companies(db_path(args.db), Path(args.file))
    suffix = f", {repaired} repaired" if repaired else ""
    print(f"loaded {rows} rows, rejected {rejected} rows{suffix}")


def _date(option: str, value: str) -> date:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise LinksError(f"{option} is not a YYYY-MM-DD date")


def _base_url(value: str) -> str:
    """An http or https URL with a host, without any trailing slash."""
    try:
        parts = urlsplit(value)
        parts.port  # raises ValueError for a port that is not a valid number
        ok = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        ok = False
    if not ok:
        raise LinksError("--base-url is not an http or https URL")
    return value.rstrip("/")


def _date_range(args: argparse.Namespace) -> tuple[str, date, date]:
    """The base URL and dates of a load over a date range.

    All input is checked here, before the database is opened or a request is sent.
    """
    if args.date_from is None or args.date_to is None:
        raise LinksError("--from and --to are required")
    date_from = _date("--from", args.date_from)
    date_to = _date("--to", args.date_to)
    if date_from > date_to:
        raise LinksError("--from is later than --to")
    return _base_url(args.base_url), date_from, date_to


def _load_contracts(args: argparse.Namespace) -> None:
    base_url, date_from, date_to = _date_range(args)

    from links.contracts.load import load_contracts

    awards, suppliers, rejected = load_contracts(
        db_path(args.db), base_url, date_from, date_to)
    print(f"loaded {awards} awards, {suppliers} suppliers, rejected {rejected} awards")


def _load_tenders(args: argparse.Namespace) -> None:
    base_url, date_from, date_to = _date_range(args)

    from links.tenders.load import load_tenders

    awards, suppliers, rejected, republished = load_tenders(
        db_path(args.db), base_url, date_from, date_to)
    print(f"loaded {awards} awards, {suppliers} suppliers, "
          f"rejected {rejected} awards, republished {republished} awards")


def _max_age(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise LinksError("--max-age is not a whole number of days")
    digits = value.lstrip("0")
    # The length test keeps int() away from arbitrarily long input.
    return MAX_AGE_LIMIT if len(digits) > 5 else min(int(digits or 0), MAX_AGE_LIMIT)


def _api(args: argparse.Namespace):
    """The API client and response cache of a load.

    All input is checked here, before the database is opened or a request is sent.
    """
    from links.loaders.companies_house_api import Client, check_base_url

    base_url = check_base_url(args.base_url)
    max_age = _max_age(args.max_age)
    key = os.environ.get(KEY_VARIABLE)
    if not key:
        raise LinksError(f"{KEY_VARIABLE} is not set")

    from links.disqualified.cache import ResponseCache

    started_at = datetime.now(timezone.utc).replace(tzinfo=None)  # naive UTC
    return (Client(base_url, key),
            ResponseCache(raw_dir(), base_url, max_age, started_at))


def _load_officers(args: argparse.Namespace) -> None:
    client, cache = _api(args)

    from links.disqualified.load_officers import load_officers

    officers, companies, not_found = load_officers(db_path(args.db), client, cache)
    print(f"loaded {officers} officers for {companies} companies, "
          f"not found {not_found}")


def _load_disqualifications(args: argparse.Namespace) -> None:
    client, cache = _api(args)

    from links.disqualified.load_disqualifications import load_disqualifications

    searched, found, matches, truncated, not_found = load_disqualifications(
        db_path(args.db), client, cache)
    print(f"searched {searched} names, found {found} disqualified officers, "
          f"possible matches {matches}, truncated searches {truncated}, "
          f"not found {not_found}")


def _report_disqualified(args: argparse.Namespace) -> None:
    from links.disqualified.report import write_report

    matches, overlaps, permitted = write_report(db_path(args.db), Path(args.out))
    print(f"reported {matches} possible matches, {overlaps} overlaps, "
          f"{permitted} with permission to act")


def _link_suppliers(args: argparse.Namespace) -> None:
    from links.contracts.link import link_suppliers

    linked, unmatched = link_suppliers(db_path(args.db))
    print(f"linked {linked} suppliers, unmatched {unmatched}")


def _stats(args: argparse.Namespace) -> None:
    from links.stats import stats_lines

    for line in stats_lines(db_path(args.db)):
        print(line)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="links", description="Link UK public data feeds.")
    p.add_argument("--version", action="version", version=f"links {__version__}")
    p.add_argument("--db", metavar="PATH", help="database file (else LINKS_DB, "
                   "else data/links.duckdb)")
    p.set_defaults(handler=None, help_parser=p, status=0)

    # SUPPRESS: an absent --db after the command must not overwrite one before it.
    db_option = argparse.ArgumentParser(add_help=False)
    db_option.add_argument("--db", metavar="PATH", default=argparse.SUPPRESS,
                           help="database file")
    commands = p.add_subparsers(metavar="<command>")

    def group(name: str, summary: str) -> argparse._SubParsersAction:
        parser = commands.add_parser(name, help=summary, description=summary)
        parser.set_defaults(help_parser=parser, status=2)
        return parser.add_subparsers(metavar="<what>")

    init = group("db", "Manage the database.").add_parser(
        "init", parents=[db_option], help="create the database and schema")
    init.set_defaults(handler=_db_init, name="db init")

    download = group("download", "Download a data feed.").add_parser(
        "companies", help="download the newest company data zip")
    download.add_argument("--base-url", metavar="URL", default=DEFAULT_BASE_URL,
                          help="download site (default: %(default)s)")
    download.set_defaults(handler=_download_companies, name="download companies")

    loads = group("load", "Load a data feed.")
    load = loads.add_parser(
        "companies", parents=[db_option], help="load a company data snapshot")
    load.add_argument("--file", metavar="PATH", required=True,
                      help="snapshot CSV or zip")
    load.set_defaults(handler=_load_companies, name="load companies")

    contracts = loads.add_parser(
        "contracts", parents=[db_option], help="load contract awards")
    # Not required=True: the handler reports a missing date as an `error:` line.
    contracts.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD",
                           help="first publication date (required)")
    contracts.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD",
                           help="last publication date (required)")
    contracts.add_argument("--base-url", metavar="URL", default=CONTRACTS_BASE_URL,
                           help="search service (default: %(default)s)")
    contracts.set_defaults(handler=_load_contracts, name="load contracts")

    tenders = loads.add_parser(
        "tenders", parents=[db_option], help="load Find a Tender contract awards")
    tenders.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD",
                         help="first update date (required)")
    tenders.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD",
                         help="last update date (required)")
    tenders.add_argument("--base-url", metavar="URL", default=TENDERS_BASE_URL,
                         help="Find a Tender service (default: %(default)s)")
    tenders.set_defaults(handler=_load_tenders, name="load tenders")

    for what, handler, summary in (
        ("officers", _load_officers, "load the officers of linked companies"),
        ("disqualifications", _load_disqualifications,
         "load disqualifications matching officer names"),
    ):
        api_load = loads.add_parser(what, parents=[db_option], help=summary)
        api_load.add_argument("--base-url", metavar="URL", default=API_BASE_URL,
                              help="Companies House API (default: %(default)s)")
        # A string: the handler reports a bad value as an `error:` line.
        api_load.add_argument("--max-age", metavar="DAYS", default="30",
                              help="use cached responses up to this many days old "
                              "(default: %(default)s)")
        api_load.set_defaults(handler=handler, name=f"load {what}")

    report = group("report", "Write a report.").add_parser(
        "disqualified", parents=[db_option],
        help="report possible matches with disqualified officers")
    report.add_argument("--out", metavar="DIR", default="reports",
                        help="output directory (default: %(default)s)")
    report.set_defaults(handler=_report_disqualified, name="report disqualified")

    link = group("link", "Link loaded feeds.").add_parser(
        "suppliers", parents=[db_option], help="link awarded suppliers to companies")
    link.set_defaults(handler=_link_suppliers, name="link suppliers")

    stats = commands.add_parser("stats", parents=[db_option],
                                help="show counts for the loaded snapshot")
    stats.set_defaults(handler=_stats, name="stats")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.handler is None:
        args.help_parser.print_help()
        return args.status
    try:
        args.handler(args)
    except LinksError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt) as exc:
        # The exception text may quote a data row: print the class name only.
        print(f"error: {args.name} failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
