"""The snapshot file: its date, the CSV inside a zip and the CSV header."""
from __future__ import annotations

import csv
import lzma
import re
import shutil
import tempfile
import zipfile
import zlib
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterator

from links.errors import LinksError

REQUIRED_COLUMNS = (
    "CompanyName", "CompanyNumber", "CompanyStatus", "CompanyCategory",
    "RegAddress.PostCode", "IncorporationDate", "DissolutionDate",
    "SICCode.SicText_1", "SICCode.SicText_2", "SICCode.SicText_3",
    "SICCode.SicText_4",
)

_DATE = re.compile(r"(?=([0-9]{4}-[0-9]{2}-[0-9]{2}))")
_EXTRACTED_NAME = "snapshot.csv"
_BAD_ZIP = (zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError)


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


@contextmanager
def open_csv(path: Path, work_parent: Path) -> Iterator[Path]:
    """Yield the CSV to read: `path` itself, or the one CSV extracted from a zip.

    A zip is extracted into a temporary directory under `work_parent`, under a
    fixed name (never the member's), and removed on exit.
    """
    if not path.name.lower().endswith(".zip"):
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="links-load-", dir=work_parent) as work:
        target = Path(work) / _EXTRACTED_NAME
        _extract_csv(path, target)
        yield target


def _extract_csv(path: Path, target: Path) -> None:
    try:
        with zipfile.ZipFile(path) as archive:
            members = [info for info in archive.infolist()
                       if info.filename.lower().endswith(".csv")]
            if not members:
                raise LinksError("zip holds no CSV")
            if len(members) > 1:
                raise LinksError("zip holds more than one CSV")
            with archive.open(members[0]) as source, target.open("wb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
    except _BAD_ZIP:
        raise LinksError("corrupt zip") from None


def read_header(csv_path: Path) -> list[str]:
    """The stripped column names; every required column must be among them."""
    # surrogateescape: the reader decodes ahead, so a bad byte in a data row
    # must not fail here (the load reports it with its line number).
    with csv_path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as handle:
        try:
            header = next((row for row in csv.reader(handle, strict=True) if row), [])
        except csv.Error as error:
            # csv's message only chooses the cause; it is never shown.
            if "unexpected end of data" in str(error):
                cause = "unterminated quoted field"
            elif "field limit" in str(error):
                cause = "field too large"
            else:
                cause = "malformed quoting"
            raise LinksError(f"line 1: {cause}") from None
    names = [name.strip() for name in header]
    if any("\udc80" <= char <= "\udcff" for name in names for char in name):
        raise LinksError("line 1: invalid UTF-8")
    for column in REQUIRED_COLUMNS:
        if column not in names:
            raise LinksError(f"missing column {column}")
    return names
