"""The snapshot file: its date and the checked CSV that DuckDB reads."""
from __future__ import annotations

import io
import lzma
import re
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator, TextIO

from links.companies.diagnose import RowCheck, check_rows
from links.errors import LinksError

REQUIRED_COLUMNS = (
    "CompanyName", "CompanyNumber", "CompanyStatus", "CompanyCategory",
    "RegAddress.PostCode", "IncorporationDate", "DissolutionDate",
    "SICCode.SicText_1", "SICCode.SicText_2", "SICCode.SicText_3",
    "SICCode.SicText_4",
)

_DATE = re.compile(r"(?=([0-9]{4}-[0-9]{2}-[0-9]{2}))")
_COPY_NAME = "snapshot.csv"
_BAD_ZIP = (zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError)
# Bytes are kept apart from the joins and the BOM (design 4.3).
_READ = {"encoding": "utf-8-sig", "errors": "surrogateescape", "newline": ""}
_WRITE = {"encoding": "utf-8", "errors": "surrogateescape", "newline": ""}


@dataclass(frozen=True)
class Prepared:
    csv_path: Path  # what DuckDB reads
    columns: list[str]
    header_line: int
    repaired: int


def snapshot_date(path: Path) -> date:
    """The last valid YYYY-MM-DD in the name of an existing file."""
    if not path.is_file():
        raise LinksError(f"file not found: {path}")
    for text in reversed(_DATE.findall(path.name)):
        try:
            return date.fromisoformat(text)
        except ValueError:
            continue
    raise LinksError(f"no YYYY-MM-DD date in file name: {path.name}")


def require_columns(names: list[str]) -> None:
    """Every required column must be among the stripped header names."""
    for column in REQUIRED_COLUMNS:
        if column not in names:
            raise LinksError(f"missing column {column}")


@contextmanager
def prepare_csv(path: Path, work_parent: Path) -> Iterator[Prepared]:
    """Check the header and every row; yield the CSV to load.

    That is `path` itself, unless it is a zip or has a split record: then a
    copy in a temporary directory under `work_parent`, under a fixed name
    (never the member's), removed on exit. `path` is only read.
    """
    is_zip = path.name.lower().endswith(".zip")
    if not is_zip:
        check = _check_file(path)
        if not check.repaired:
            yield _prepared(path, check)
            return
    with tempfile.TemporaryDirectory(prefix="links-load-", dir=work_parent) as work:
        target = Path(work) / _COPY_NAME
        with target.open("w", **_WRITE) as out:
            check = _check_zip(path, out) if is_zip else _check_file(path, out)
        yield _prepared(target, check)


def _prepared(csv_path: Path, check: RowCheck) -> Prepared:
    return Prepared(csv_path, check.columns, check.header_line, check.repaired)


def _check(lines: TextIO, out: TextIO | None) -> RowCheck:
    check = check_rows(lines, on_header=require_columns, out=out)
    if check.bad_row:
        line, cause = check.bad_row
        raise LinksError(f"line {line}: {cause}")
    return check


def _check_file(path: Path, out: TextIO | None = None) -> RowCheck:
    with path.open(**_READ) as lines:
        return _check(lines, out)


def _check_zip(path: Path, out: TextIO) -> RowCheck:
    """Stream the zip's one CSV through the row check into `out`, in one pass."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = [info for info in archive.infolist()
                       if info.filename.lower().endswith(".csv")]
            if not members:
                raise LinksError("zip holds no CSV")
            if len(members) > 1:
                raise LinksError("zip holds more than one CSV")
            with io.TextIOWrapper(archive.open(members[0]), **_READ) as lines:
                try:
                    return _check(lines, out)
                except LinksError:
                    # A damaged archive must be reported as such: read it all.
                    while lines.read(1024 * 1024):
                        pass
                    raise
    except _BAD_ZIP:
        raise LinksError("corrupt zip") from None
