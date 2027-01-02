"""Parse OCDS releases into awards and suppliers, and rank releases. No I/O.

A field that is absent or of an unexpected type becomes None, never an error.
The public helpers are shared with the Find a Tender parser (`tenders.parse`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?"
    r"(Z|[+-][0-9]{2}(:?[0-9]{2})?)?")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NUMBER = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
_SHORT_NUMBER = re.compile(r"[0-9]{1,7}")
_AMOUNT_LIMIT = Decimal(10) ** 16  # value_amount is DECIMAL(18,2)
_PENNY = Decimal("0.01")
# REQ-CON-042. Explicit letter classes: re.IGNORECASE also matches non-ASCII
# letters. The lookarounds reject a match touching any letter or digit.
_STREET_POSTCODE = re.compile(
    r"(?<![^\W_])[A-Za-z]{1,2}[0-9][A-Za-z0-9]? ?[0-9][A-Za-z]{2}(?![^\W_])")


@dataclass(frozen=True)
class Supplier:
    supplier_id: str
    name: str | None
    postcode: str | None
    identifier_scheme: str | None
    identifier_id: str | None
    coh_number: str | None
    generated: bool


@dataclass(frozen=True)
class Award:
    ocid: str
    award_id: str
    release_id: str | None
    release_date: datetime | None  # UTC, naive
    title: str | None
    buyer_name: str | None
    status: str | None
    award_date: date | None
    value_amount: Decimal | None
    value_currency: str | None
    suppliers: tuple[Supplier, ...]
    related_lots: str | None = None  # JSON text; Find a Tender only (REQ-FTS-034)


def rank(release_date: datetime | None, release_id: str | None) -> tuple:
    """Sort key of a release; the greater one wins (REQ-CON-016, 032, 033)."""
    return (release_date is not None, release_date or datetime.min,
            release_id is not None, release_id or "")


def parse_release(release: dict) -> tuple[list[Award], int]:
    """The release's awards, and the number of awards rejected (REQ-CON-017)."""
    ocid = read_text(release.get("ocid"))
    release_id = read_text(release.get("id"))
    release_date = read_timestamp(release.get("date"))
    tender_title = read_text(as_object(release.get("tender")).get("title"))
    parties = as_objects(release.get("parties"))
    buyer_name = read_buyer_name(release, parties)

    awards: dict[str, Award] = {}
    rejected = 0
    for entry in as_list(release.get("awards")):
        award = as_object(entry)
        award_id = read_text(award.get("id"))
        if ocid is None or award_id is None:
            rejected += 1
            continue
        if award_id in awards:  # the first entry is kept
            continue
        value = as_object(award.get("value"))
        awards[award_id] = Award(
            ocid=ocid,
            award_id=award_id,
            release_id=release_id,
            release_date=release_date,
            title=tender_title or read_text(award.get("title")),
            buyer_name=buyer_name,
            status=read_text(award.get("status")),
            award_date=read_day(award.get("date")),
            value_amount=read_amount(value.get("amount")),
            value_currency=read_text(value.get("currency")),
            suppliers=read_suppliers(award.get("suppliers"), parties,
                                     f"{ocid}/{award_id}"),
        )
    return list(awards.values()), rejected


def as_object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def as_objects(value: object) -> list[dict]:
    return [item for item in as_list(value) if isinstance(item, dict)]


def read_text(value: object) -> str | None:
    """A non-empty string as it is, a number as a string, otherwise None."""
    if isinstance(value, str):
        return value or None
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return str(value)
    return None


def read_timestamp(value: object) -> datetime | None:
    """A date with a time, as naive UTC; no zone means UTC (REQ-CON-032)."""
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        return None
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is not None:
            moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError):
        return None
    return moment


def read_day(value: object) -> date | None:
    """The date as written, with no time zone conversion."""
    if not isinstance(value, str) or not _DAY.fullmatch(value[:10]):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def read_amount(value: object) -> Decimal | None:
    """A JSON number or numeric string, rounded half up to 2 places."""
    if isinstance(value, str):
        if not _NUMBER.fullmatch(value.strip()):
            return None
    elif isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        # A float goes through its shortest text, not its binary value.
        number = Decimal(str(value).strip())
        if not number.is_finite() or number.copy_abs() >= _AMOUNT_LIMIT:
            return None
        number = number.quantize(_PENNY, rounding=ROUND_HALF_UP)
    except ArithmeticError:
        return None
    # Rounding can reach the limit.
    return number if number.copy_abs() < _AMOUNT_LIMIT else None


def read_buyer_name(release: dict, parties: list[dict]) -> str | None:
    """`buyer.name`, else the name of the first buyer party (REQ-CON-010)."""
    name = read_text(as_object(release.get("buyer")).get("name"))
    if name is not None:
        return name
    for party in parties:
        if "buyer" in as_list(party.get("roles")):
            return read_text(party.get("name"))
    return None


def read_suppliers(entries: object, parties: list[dict],
                   award_key: str) -> tuple[Supplier, ...]:
    """One supplier per distinct id; the first is kept (REQ-CON-011).

    `position` counts every entry of `suppliers[]`, from 1.
    """
    suppliers: dict[str, Supplier] = {}
    for position, entry in enumerate(as_list(entries), start=1):
        if not isinstance(entry, dict):
            continue
        name = read_text(entry.get("name"))
        supplier_id = read_text(entry.get("id"))
        party = None
        if supplier_id is not None:
            party = next((p for p in parties
                          if read_text(p.get("id")) == supplier_id), None)
        elif name is not None:  # REQ-CON-029
            same = [p for p in parties
                    if "supplier" in as_list(p.get("roles"))
                    and read_text(p.get("name")) == name]
            if len(same) == 1:
                supplier_id = read_text(same[0].get("id"))
                party = same[0] if supplier_id is not None else None
        generated = supplier_id is None
        if generated:  # REQ-CON-030
            supplier_id = f"{award_key}/{position}"
        if supplier_id not in suppliers:
            suppliers[supplier_id] = _supplier(supplier_id, name, party, generated)
    return tuple(suppliers.values())


def _supplier(supplier_id: str, entry_name: str | None, party: dict | None,
              generated: bool) -> Supplier:
    """Details come from the party; without one only the name (REQ-CON-012)."""
    if party is None:
        return Supplier(supplier_id, entry_name, None, None, None, None, generated)
    identifier = as_object(party.get("identifier"))
    return Supplier(
        supplier_id=supplier_id,
        name=read_text(party.get("name")),
        postcode=_postcode(as_object(party.get("address"))),
        identifier_scheme=read_text(identifier.get("scheme")),
        identifier_id=read_text(identifier.get("id")),
        coh_number=_coh_number(party),
        generated=generated,
    )


def _postcode(address: dict) -> str | None:
    """`postalCode`, else the last postcode in `streetAddress` (REQ-CON-042)."""
    postcode = read_text(address.get("postalCode"))
    if postcode is not None:
        return postcode
    street = address.get("streetAddress")
    if not isinstance(street, str):
        return None
    found = _STREET_POSTCODE.findall(street)
    return found[-1] if found else None


def _coh_number(party: dict) -> str | None:
    """The first usable GB-COH id, as a company number (REQ-CON-013)."""
    for identifier in [party.get("identifier"),
                       *as_list(party.get("additionalIdentifiers"))]:
        identifier = as_object(identifier)
        if identifier.get("scheme") != "GB-COH":
            continue
        text = read_text(identifier.get("id")) or ""
        number = text.strip().upper().removeprefix("GB-COH-").strip()
        if number:
            # The company rule: pad short all-digit numbers, never truncate.
            return number.zfill(8) if _SHORT_NUMBER.fullmatch(number) else number
    return None
