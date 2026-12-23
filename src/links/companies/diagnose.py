"""Check every row of a snapshot CSV and join records split over two lines.

Only line numbers, counts, header names and a fixed set of causes are returned,
never anything read from a data row (REQ-CH-029). Nothing is read whole.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Iterator, TextIO

_DATE_COLUMNS = ("IncorporationDate", "DissolutionDate")
_DATE = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
# DuckDB's default max_line_size; Python's own field limit (128 KiB) is lower
# than what the load accepts.
_FIELD_LIMIT = 2 * 1024 * 1024
_TOO_FEW = "too few fields"


@dataclass(frozen=True)
class RowCheck:
    columns: list[str]  # stripped header names
    header_line: int
    bad_row: tuple[int, str] | None  # (line on which the row starts, cause)
    repaired: int  # records joined from two lines


def check_rows(
    lines: Iterable[str],
    *,
    on_header: Callable[[list[str]], None],
    out: TextIO | None = None,
) -> RowCheck:
    """Check `lines` (with their line endings), stopping at the first bad row.

    The header is the first non-empty line. `on_header` gets its stripped names
    ([] if there is none) and may raise. The checked text, with split records
    joined, is written to `out`.
    """
    consumed: list[str] = []  # the raw text of the row being read

    def keep_text() -> Iterator[str]:
        for text in lines:
            consumed.append(text)
            yield text

    columns: list[str] | None = None
    header_line = 1
    dates: list[tuple[int, str]] = []
    held: tuple[list[str], str, int] | None = None  # short row: fields, text, line
    repaired = 0
    start = 1  # physical line on which the next row starts

    def result(bad_row: tuple[int, str] | None = None) -> RowCheck:
        return RowCheck(columns or [], header_line, bad_row, repaired)

    previous_limit = csv.field_size_limit(_FIELD_LIMIT)
    try:
        reader = csv.reader(keep_text(), strict=True)
        try:
            for row in reader:
                text = "".join(consumed)
                consumed.clear()
                line, start = start, reader.line_num + 1
                if not row:  # an empty line is not a row (REQ-CH-031)
                    # Those inside a split record are dropped by the join.
                    if out is not None and held is None:
                        out.write(text)
                    continue
                if columns is None:
                    header_line = line
                    if not _is_utf8(row):
                        return result((line, "invalid UTF-8"))
                    columns = [name.strip() for name in row]
                    on_header(columns)
                    dates = [(columns.index(name), name)
                             for name in _DATE_COLUMNS if name in columns]
                else:
                    if held is not None:
                        # REQ-CH-030: the only repair.
                        fields, first, first_line = held
                        if not (text.startswith(",")
                                and len(fields) + len(row) - 1 == len(columns)):
                            return result((first_line, _TOO_FEW))
                        row = fields + row[1:]
                        text = first.rstrip("\r\n") + text
                        line = first_line
                        held = None
                        repaired += 1
                    if len(row) < len(columns):
                        held = row, text, line  # not judged until the next row
                        continue
                    cause = _row_cause(row, len(columns), dates)
                    if cause:
                        return result((line, cause))
                if out is not None:
                    out.write(text)
        except csv.Error as error:
            if held is not None:
                return result((held[2], _TOO_FEW))
            if columns is None:
                header_line = start
            return result((start, _csv_cause(str(error))))
    finally:
        csv.field_size_limit(previous_limit)
    if held is not None:
        return result((held[2], _TOO_FEW))
    if columns is None:
        on_header([])
    return result()


def _csv_cause(message: str) -> str:
    """Map a csv module message to a cause; the message is never passed on."""
    if message.startswith("unexpected end of data"):
        return "unterminated quoted field"
    if message.startswith("field larger than field limit"):
        return "field too large"
    return "malformed quoting"


def _is_utf8(row: list[str]) -> bool:
    try:
        "".join(row).encode("utf-8")  # fails on an escaped undecodable byte
    except UnicodeEncodeError:
        return False
    return True


def _row_cause(row: list[str], width: int, dates: list[tuple[int, str]]) -> str | None:
    """The cause for a complete row, which is never shorter than the header."""
    if len(row) > width:
        return "too many fields"
    if not _is_utf8(row):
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
