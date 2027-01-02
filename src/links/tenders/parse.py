"""Parse Find a Tender OCDS releases into awards and suppliers. No I/O.

The rules for text, dates, amounts, buyers and suppliers are those of Contracts
Finder (`contracts.parse`). The status comes from the award; its date and value
come from the release's contracts, not from the award. Of a party only the fields
of a supplier row are read, so no contact point or street address is kept
(REQ-FTS-017).
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from links.contracts.parse import (Award, as_list, as_object, as_objects,
                                   read_amount, read_buyer_name, read_day,
                                   read_suppliers, read_text, read_timestamp)

_AMOUNT_LIMIT = Decimal(10) ** 16  # value_amount is DECIMAL(18,2)


def parse_release(release: dict) -> tuple[list[Award], int]:
    """The release's awards, and the number of awards rejected (REQ-FTS-018).

    Unsuccessful awards are returned too: the load counts them and removes
    stored copies.
    """
    ocid = read_text(release.get("ocid"))
    release_id = read_text(release.get("id"))
    release_date = read_timestamp(release.get("date"))
    tender_title = read_text(as_object(release.get("tender")).get("title"))
    parties = as_objects(release.get("parties"))
    buyer_name = read_buyer_name(release, parties)
    contracts = _contracts_by_award(release.get("contracts"))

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
        own = contracts.get(award_id, [])
        amount, currency = _value(own)
        awards[award_id] = Award(
            ocid=ocid,
            award_id=award_id,
            release_id=release_id,
            release_date=release_date,
            title=tender_title or read_text(award.get("title")),
            buyer_name=buyer_name,
            status=read_text(award.get("status")),
            award_date=_signed(own),
            value_amount=amount,
            value_currency=currency,
            suppliers=read_suppliers(award.get("suppliers"), parties,
                                     f"{ocid}/{award_id}"),
            related_lots=_lots(award.get("relatedLots")),
        )
    return list(awards.values()), rejected


def _contracts_by_award(value: object) -> dict[str, list[dict]]:
    """The release's contracts by `awardID`, whatever their status."""
    found: dict[str, list[dict]] = {}
    for contract in as_objects(value):
        award_id = read_text(contract.get("awardID"))
        if award_id is not None:
            found.setdefault(award_id, []).append(contract)
    return found


def _signed(contracts: list[dict]) -> date | None:
    """The earliest readable `dateSigned` (REQ-FTS-012)."""
    days = (read_day(contract.get("dateSigned")) for contract in contracts)
    return min((day for day in days if day is not None), default=None)


def _value(contracts: list[dict]) -> tuple[Decimal | None, str | None]:
    """The contracts' total and currency (REQ-FTS-013, REQ-FTS-014).

    Both are null unless every contract has an amount and the same currency, so
    that a partial sum is never shown. A total too large to store is null.
    """
    amounts: list[Decimal] = []
    currencies: set[str] = set()
    for contract in contracts:
        value = as_object(contract.get("value"))
        amount = read_amount(value.get("amount"))
        currency = read_text(value.get("currency"))
        if amount is None or currency is None:
            return None, None
        amounts.append(amount)
        currencies.add(currency)
    if len(currencies) != 1:
        return None, None
    total = sum(amounts, Decimal(0))
    if total.copy_abs() >= _AMOUNT_LIMIT:
        total = None
    return total, currencies.pop()


def _lots(value: object) -> str:
    """The distinct `relatedLots`, sorted as strings, as JSON (REQ-FTS-034)."""
    lots = {read_text(lot) for lot in as_list(value)} - {None}
    return json.dumps(sorted(lots), separators=(",", ":"))
