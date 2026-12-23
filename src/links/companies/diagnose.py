"""Find the first bad row of a snapshot CSV, after a load has failed.

Only a line number and one of a fixed set of causes is returned, never anything
read from the file (REQ-CH-029).
"""
from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

_DATE_COLUMNS = ("IncorporationDate", "DissolutionDate")
_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
# DuckDB's default max_line_size; Python's own field limit (128 KiB) is lower
# than what the load accepts.
_FIELD_LIMIT = 2 * 1024 * 1024


def first_bad_row(csv_path: Path, columns: list[str]) -> tuple[int, str] | None:
    """Return (line on which the row starts, cause), or None if no row is bad.

    `columns` are the stripped header names. The header is line 1.
    """
    dates = [(columns.index(name), name) for name in _DATE_COLUMNS if name in columns]
    previous_limit = csv.field_size_limit(_FIELD_LIMIT)
    try:
        with open(csv_path, newline="", encoding="utf-8-sig",
                  errors="surrogateescape") as handle:
            reader = csv.reader(handle, strict=True)
            start = 1
            try:
                for row in reader:
                    # Wholly empty lines are ignored; line 1 is the header.
                    if start > 1 and row:
                        cause = _row_cause(row, len(columns), dates)
                        if cause:
                            return start, cause
                    start = reader.line_num + 1
            except csv.Error as error:
                return start, _csv_cause(str(error))
    finally:
        csv.field_size_limit(previous_limit)
    return None


def _csv_cause(message: str) -> str:
    """Map a csv module message to a cause; the message is never passed on."""
    if message.startswith("unexpected end of data"):
        return "unterminated quoted field"
    if message.startswith("field larger than field limit"):
        return "field too large"
    return "malformed quoting"


def _row_cause(row: list[str], width: int, dates: list[tuple[int, str]]) -> str | None:
    if len(row) < width:
        return "too few fields"
    if len(row) > width:
        return "too many fields"
    try:
        for field in row:
            field.encode("utf-8")  # fails on an escaped undecodable byte
    except UnicodeEncodeError:
        return "invalid UTF-8"
    for index, name in dates:
        if not _is_date_or_empty(row[index].strip(" ")):
            return f"invalid date in {name}"
    return None


def _is_date_or_empty(value: str) -> bool:
    if not value:
        return True
    match = _DATE.fullmatch(value)
    if not match:
        return False
    day, month, year = map(int, match.groups())
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True
