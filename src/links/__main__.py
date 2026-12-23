"""CLI entry point: `python -m links <command>`.

Each handler imports its module when it runs, so one command never depends on
another's module.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from links import __version__
from links.config import db_path, raw_dir
from links.errors import LinksError

DEFAULT_BASE_URL = "https://download.companieshouse.gov.uk"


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

    load = group("load", "Load a data feed.").add_parser(
        "companies", parents=[db_option], help="load a company data snapshot")
    load.add_argument("--file", metavar="PATH", required=True,
                      help="snapshot CSV or zip")
    load.set_defaults(handler=_load_companies, name="load companies")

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
