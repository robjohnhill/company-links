"""The report of possible matches, as Markdown and CSV (design 4.7).

Every entry is a lead to verify, never a finding. DuckDB error messages can quote
data rows; they propagate unchanged, and the CLI prints only their class name.
"""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, TextIO

import duckdb

from links.db import connect, sourced
from links.disqualified.match import (
    NO_OVERLAP, OVERLAP, PERMITTED, START_UNKNOWN, matches_sql)
from links.errors import LinksError

_NOT_LOADED = "load officers and disqualifications before writing the report"
_UNREADABLE = "end date unreadable: verify"  # REQ-DISQ-060
_NOT_KNOWN = "not known"
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")  # REQ-DISQ-041
_ORDER = (OVERLAP, START_UNKNOWN, NO_OVERLAP, PERMITTED)

# Each award of each source once per company, with its most confident link
# (REQ-DISQ-038). The tables are `sourced`, so an unmigrated database works.
_CONTRACTS = """
    SELECT l.company_number, c.source, c.ocid, c.award_id, c.title, c.buyer_name,
           c.status AS award_status, c.award_date, c.value_amount,
           c.value_currency, l.method AS link_method,
           l.confidence AS link_confidence
    FROM {links} l
    JOIN {contracts} c
        ON c.source = l.source AND c.ocid = l.ocid AND c.award_id = l.award_id
    WHERE l.company_number IN (SELECT company_number FROM report_matches)
    QUALIFY row_number() OVER (
        PARTITION BY l.company_number, c.source, c.ocid, c.award_id
        ORDER BY l.confidence DESC NULLS LAST, l.method NULLS LAST) = 1
    ORDER BY c.source, c.ocid, c.award_id
"""

_CSV_COLUMNS = (
    "match_label", "status", "match_method", "company_number", "company_name",
    "officer_id", "officer_name", "officer_role", "birth_month", "birth_year",
    "appointed_on", "disqualified_officer_id", "case_identifier",
    "disqualified_from", "disqualified_until", "disqualification_companies",
    "permission_companies", "permission_granted_on", "permission_expires_on",
    "permission_court", "officers_fetched_on", "disqualification_fetched_on",
    "ocid", "award_id", "title", "buyer_name", "award_status", "award_date",
    "value_amount", "value_currency", "link_method", "link_confidence", "source",
)

Row = dict[str, Any]


def write_report(db_path: Path, out_dir: Path) -> tuple[int, int, int]:
    """Write `disqualified.md` and `disqualified.csv` into `out_dir`.

    Return the numbers of possible matches, overlaps and matches with permission
    to act in the report. Without both loads, nothing is created (REQ-DISQ-044).
    """
    matches, contracts = _read(db_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Both files are complete before either replaces an earlier one.
    files = {out_dir / f"disqualified.{kind}": out_dir / f".disqualified.{kind}.tmp"
             for kind in ("md", "csv")}
    markdown, table = files.values()
    try:
        with markdown.open("w", encoding="utf-8", newline="\n") as out:
            _write_markdown(out, matches, contracts)
        with table.open("w", encoding="utf-8", newline="") as out:
            _write_csv(out, matches, contracts)
        for target, temporary in files.items():
            temporary.replace(target)
    finally:
        for temporary in files.values():
            temporary.unlink(missing_ok=True)
    statuses = [match["status"] for match in matches]
    return len(statuses), statuses.count(OVERLAP), statuses.count(PERMITTED)


def _read(db_path: Path) -> tuple[list[Row], dict[str, list[Row]]]:
    """The matches in report order, and the contracts of each company."""
    if not db_path.is_file() or db_path.stat().st_size == 0:
        raise LinksError(_NOT_LOADED)
    con = connect(db_path, read_only=True)
    try:
        if not _both_loaded(con):
            raise LinksError(_NOT_LOADED)
        # Temporary tables are not part of the (read-only) database file.
        con.execute(f"CREATE TEMP TABLE report_matches AS {matches_sql()}")
        contracts: dict[str, list[Row]] = defaultdict(list)
        query = _CONTRACTS.format(links=sourced(con, "supplier_company_links"),
                                  contracts=sourced(con, "contracts"))
        for row in _rows(con, query):
            contracts[row["company_number"]].append(row)
        matches = [
            row for row in _rows(con, """
                SELECT * FROM report_matches
                ORDER BY list_position(?, status), company_number,
                         appointment_officer_id NULLS LAST, disqualified_officer_id,
                         "position", appointed_on NULLS LAST,
                         officer_role NULLS LAST, officer_name NULLS LAST
            """, [list(_ORDER)])
            if row["company_number"] in contracts  # REQ-DISQ-036
        ]
    finally:
        con.close()
    return matches, contracts


def _both_loaded(con: duckdb.DuckDBPyConnection) -> bool:
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE "
                       "table_schema = 'main' AND table_name = 'load_runs'"
                       ).fetchone()[0]:
        return False
    return con.execute("SELECT count(DISTINCT feed) FROM load_runs WHERE feed IN "
                       "('officers', 'disqualifications')").fetchone()[0] == 2


def _rows(con: duckdb.DuckDBPyConnection, sql: str,
          parameters: list | None = None) -> list[Row]:
    result = con.execute(sql, parameters or [])
    names = [column[0] for column in result.description]
    return [dict(zip(names, row)) for row in result.fetchall()]


# Markdown

def _write_markdown(out: TextIO, matches: list[Row],
                    contracts: dict[str, list[Row]]) -> None:
    out.write("# Disqualified officers report\n\n"
              "Each entry is a possible match to be verified. "
              "It is not a finding of wrongdoing.\n\n"
              # REQ-FTS-029, REQ-FTS-035
              "A contract may appear in both Contracts Finder and Find a Tender. "
              "A corrected notice may appear as a second award.\n\n"
              "## Possible matches\n")
    if not matches or matches[0]["status"] == PERMITTED:
        out.write("\nNone.\n")
    permission_section = False
    for number, match in enumerate(matches, 1):
        # Permitted matches are sorted last, so their section is one block.
        if match["status"] == PERMITTED and not permission_section:
            out.write("\n## Permission to act granted\n")  # REQ-DISQ-058
            permission_section = True
        out.write(f"\n### Possible match {number}: {match['status']}\n")
        for line in _match_lines(match):
            out.write(f"- {line}\n")
        out.write("\nContracts:\n")
        for contract in contracts[match["company_number"]]:
            out.write(f"- {_contract_line(contract)}\n")


def _match_lines(match: Row) -> Iterator[str]:
    """The evidence of one match (REQ-DISQ-037, REQ-DISQ-059)."""
    permitted = match["status"] == PERMITTED
    if permitted:
        yield "Label: possible match"
    if match["disqualified_until_unreadable"]:
        until = _UNREADABLE
    else:
        until = _plain(match["disqualified_until"], "not given")
    yield f"Status: {match['status']}"
    yield f"Match method: {match['method']}"
    yield f"Company number: {_code(match['company_number'])}"
    yield f"Company name: {_code(match['company_name'])}"
    yield f"Officer name: {_code(match['officer_name'])}"
    yield f"Officer role: {_code(match['officer_role'])}"
    yield f"Officer ID: {_code(match['appointment_officer_id'])}"
    yield f"Birth month and year: {match['birth_month']}/{match['birth_year']}"
    yield f"Appointed on: {_plain(match['appointed_on'])}"
    yield f"Disqualified officer ID: {_code(match['disqualified_officer_id'])}"
    yield f"Case identifier: {_code(match['case_identifier'])}"
    yield f"Disqualified from: {_plain(match['disqualified_from'])}"
    yield f"Disqualified until: {until}"
    yield ("Companies named in the disqualification: "
           f"{_codes(match['disqualification_companies'])}")
    yield f"Officer record fetched on: {_plain(_day(match['officer_fetched_at']))}"
    yield ("Disqualification record fetched on: "
           f"{_plain(_day(match['disqualified_fetched_at']))}")
    if permitted:
        yield f"Permission companies: {_codes(match['permission_companies'])}"
        yield f"Permission granted on: {_plain(match['permission_granted_on'])}"
        yield f"Permission expires on: {_plain(match['permission_expires_on'])}"
        yield f"Permission court: {_code(match['permission_court'])}"


def _contract_line(contract: Row) -> str:
    """One award and its link to the company (REQ-DISQ-038)."""
    currency = (_code(contract["value_currency"]) if contract["value_currency"]
                else "(currency not known)")
    return "; ".join((
        f"Source: {_plain(contract['source'])}",
        f"OCID: {_code(contract['ocid'])}",
        f"Award ID: {_code(contract['award_id'])}",
        f"Title: {_code(contract['title'])}",
        f"Buyer: {_code(contract['buyer_name'])}",
        f"Award status: {_code(contract['award_status'])}",
        f"Award date: {_plain(contract['award_date'])}",
        f"Value: {_plain(contract['value_amount'])} {currency}",
        f"Link method: {_plain(contract['link_method'])}",
        f"Link confidence: {_plain(contract['link_confidence'])}",
    ))


def _plain(value: Any, missing: str = _NOT_KNOWN) -> str:
    """A date, number or fixed text; never a string from a data source."""
    return _text(value) or missing


def _code(value: str | None) -> str:
    """A string from a data source as an inline code span (REQ-DISQ-042).

    Line breaks and control characters become spaces and the fence is longer than
    any run of backticks inside, so the value cannot end the span.
    """
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
                   for c in value or "")
    if not text.strip():
        return _NOT_KNOWN
    fence = "`" * (1 + max(map(len, re.findall("`+", text)), default=0))
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _codes(values: list[str | None] | None) -> str:
    return "; ".join(_code(value) for value in values or () if value) or _NOT_KNOWN


# CSV

def _write_csv(out: TextIO, matches: list[Row],
               contracts: dict[str, list[Row]]) -> None:
    writer = csv.writer(out)
    writer.writerow(_CSV_COLUMNS)
    for match in matches:
        evidence = _csv_evidence(match)
        for contract in contracts[match["company_number"]]:
            row = {**contract, **evidence}
            writer.writerow([_cell(row[column]) for column in _CSV_COLUMNS])


def _csv_evidence(match: Row) -> Row:
    """The CSV columns of a match, except those of its contract."""
    return {
        **match,  # columns with the same name in the query and the CSV
        "match_label": _label(match["status"]),
        "match_method": match["method"],
        "officer_id": match["appointment_officer_id"],
        "disqualified_until": (_UNREADABLE if match["disqualified_until_unreadable"]
                               else match["disqualified_until"]),
        "disqualification_companies": _joined(match["disqualification_companies"]),
        "permission_companies": _joined(match["permission_companies"]),
        "officers_fetched_on": _day(match["officer_fetched_at"]),
        "disqualification_fetched_on": _day(match["disqualified_fetched_at"]),
    }


def _label(status: str) -> str:
    """REQ-DISQ-061."""
    return (f"possible match: {status}" if status in (OVERLAP, PERMITTED)
            else "possible match")


def _joined(values: list[str | None] | None) -> str:
    return "; ".join(value for value in values or () if value)


def _cell(value: Any) -> str:
    text = _text(value)
    return f"'{text}" if text.startswith(_FORMULA_STARTS) else text


# Both files

def _day(moment: datetime | None) -> date | None:
    return moment.date() if moment is not None else None


def _text(value: Any) -> str:
    """Dates as YYYY-MM-DD, amounts with 2 decimals, null as an empty string."""
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    return str(value)
