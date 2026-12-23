#!/usr/bin/env python3
"""Write a synthetic Companies House basic company snapshot (REQ-NFR-001, REQ-NFR-002).

Usage: python3 scripts/make_snapshot.py --rows N --out PATH(.csv|.zip)

Every value is invented: company numbers run from T0000001 and postcodes are in
the unused ZZ area. Rows are streamed, and the same arguments give the same bytes.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import sys
import zipfile
from pathlib import Path

MAX_ROWS = 9_999_999  # "T" plus seven digits

# The real header layout, including the leading spaces some names carry.
HEADER = [
    "CompanyName", " CompanyNumber", "RegAddress.CareOf", "RegAddress.POBox",
    "RegAddress.AddressLine1", " RegAddress.AddressLine2", "RegAddress.PostTown",
    "RegAddress.County", "RegAddress.Country", "RegAddress.PostCode", "CompanyCategory",
    "CompanyStatus", "CountryOfOrigin", "DissolutionDate", "IncorporationDate",
    "Accounts.AccountRefDay", "Accounts.AccountRefMonth", "Accounts.NextDueDate",
    "Accounts.LastMadeUpDate", "Accounts.AccountCategory", "Returns.NextDueDate",
    "Returns.LastMadeUpDate", "Mortgages.NumMortCharges", "Mortgages.NumMortOutstanding",
    "Mortgages.NumMortPartSatisfied", "Mortgages.NumMortSatisfied", "SICCode.SicText_1",
    "SICCode.SicText_2", "SICCode.SicText_3", "SICCode.SicText_4",
    "LimitedPartnerships.NumGenPartners", "LimitedPartnerships.NumLimPartners", "URI",
    *(
        name
        for i in range(1, 11)
        for name in (f"PreviousName_{i}.CONDATE", f" PreviousName_{i}.CompanyName")
    ),
    "ConfStmtNextDueDate", " ConfStmtLastMadeUpDate",
]

_WORDS = ("WIDGET", "GADGET", "SPROCKET", "LANTERN", "PEBBLE", "THISTLE", "MARMALADE")
_SUFFIXES = ("LIMITED", "LTD", "PLC", "LLP", "CYFYNGEDIG", "C.I.C.")
_STATUSES = ("Active",) * 8 + ("Liquidation", "Active - Proposal to Strike off")
_SIC = (
    "62012 - Invented software trade", "70229 - Invented consultancy",
    "47110 - Invented retail", "01110 - Invented growing",
)
_INDEX = {name.strip(): i for i, name in enumerate(HEADER)}


def row(n: int) -> list[str]:
    """The nth synthetic data row (n starts at 1)."""
    values = [""] * len(HEADER)

    def put(column: str, value: str) -> None:
        values[_INDEX[column]] = value

    number = f"T{n:07d}"
    put("CompanyName", f"INVENTED {_WORDS[n % len(_WORDS)]} & SONS {n} {_SUFFIXES[n % len(_SUFFIXES)]}")
    put("CompanyNumber", number)
    put("RegAddress.AddressLine1", f"{n % 200 + 1} IMAGINARY STREET")
    put("RegAddress.PostTown", "NOWHERETON")
    put("RegAddress.PostCode", f"ZZ{n % 99 + 1} {n % 10}ZZ")
    put("CompanyCategory", "Private Limited Company")
    put("CompanyStatus", _STATUSES[n % len(_STATUSES)])
    put("CountryOfOrigin", "United Kingdom")
    put("IncorporationDate", f"{n % 28 + 1:02d}/{n % 12 + 1:02d}/{1980 + n % 45}")
    put("Accounts.AccountRefDay", "31")
    put("Accounts.AccountRefMonth", "3")
    put("Accounts.AccountCategory", "MICRO ENTITY")
    for column in ("NumMortCharges", "NumMortOutstanding", "NumMortPartSatisfied", "NumMortSatisfied"):
        put(f"Mortgages.{column}", "0")
    for i in range(n % 4 + 1):
        put(f"SICCode.SicText_{i + 1}", _SIC[(n + i) % len(_SIC)])
    put("LimitedPartnerships.NumGenPartners", "0")
    put("LimitedPartnerships.NumLimPartners", "0")
    put("URI", f"http://example.invalid/id/company/{number}")
    return values


def _write_csv(binary, rows: int) -> None:
    with io.TextIOWrapper(binary, encoding="utf-8", newline="") as text:
        text.write(",".join(HEADER) + "\r\n")
        writer = csv.writer(text, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
        writer.writerows(row(n) for n in range(1, rows + 1))


def write_snapshot(out: Path, rows: int) -> None:
    """Write `rows` data rows to `out`; a .zip holds one CSV of the same base name."""
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    try:
        if out.suffix.lower() == ".zip":
            # A fixed member date keeps the zip bytes repeatable.
            info = zipfile.ZipInfo(out.stem + ".csv", date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            with zipfile.ZipFile(part, "w") as archive:
                with archive.open(info, "w", force_zip64=True) as member:
                    _write_csv(member, rows)
        else:
            with open(part, "wb") as handle:
                _write_csv(handle, rows)
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a synthetic company snapshot.")
    parser.add_argument("--rows", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 0 <= args.rows <= MAX_ROWS:
        parser.error(f"--rows must be from 0 to {MAX_ROWS}")
    if args.out.suffix.lower() not in (".csv", ".zip"):
        parser.error("--out must end in .csv or .zip")
    write_snapshot(args.out, args.rows)
    print(f"wrote {args.rows} rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
