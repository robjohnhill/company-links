"""Reduce Companies House responses and parse the reduced form. No I/O.

The reducers are allow-lists: only the fields named here survive, so that no
other personal data is ever stored (REQ-NFR-005). A field that is missing or
unreadable becomes None, never an error (REQ-DISQ-013); a field whose parent is
not the expected object or list is left out. The other functions take reduced
bodies only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from links.disqualified.names import disqualified_name_key, officer_name_key

_UNREADABLE = "unreadable"
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_APPOINTMENTS = re.compile(r"/officers/([^/]+)/appointments")
_NATURAL = re.compile(r"/disqualified-officers/natural/([^/?#]+)")


@dataclass(frozen=True)
class OfficerRow:
    company_number: str
    officer_id: str | None
    name: str | None
    officer_role: str | None
    appointed_on: date | None
    birth_month: int | None
    birth_year: int | None
    name_key: str | None
    fetched_at: datetime


@dataclass(frozen=True)
class Disqualification:
    officer_id: str
    position: int
    case_identifier: str | None
    disqualified_from: date | None
    disqualified_until: date | None
    disqualified_until_unreadable: bool
    company_names: list[str] | None


@dataclass(frozen=True)
class Permission:
    officer_id: str
    company_name: str
    granted_on: date | None
    expires_on: date | None
    court_name: str | None


@dataclass(frozen=True)
class Disqualified:
    officer_id: str
    name: str | None
    birth_month: int | None
    birth_year: int | None
    name_key: str | None
    fetched_at: datetime
    disqualifications: list[Disqualification]
    permissions: list[Permission]


def _text(value: object) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if not isinstance(value, str) or not value:
        return None
    try:
        value.encode("utf-8")  # a lone surrogate cannot be stored
    except UnicodeEncodeError:
        return None
    return value


def _date(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and _DAY.fullmatch(value):
        try:
            date.fromisoformat(value)
            return value
        except ValueError:
            pass
    return _UNREADABLE


def _integer(value: object, low: int, high: int) -> int | None:
    return value if type(value) is int and low <= value <= high else None


def _birth(value: object) -> str | None:
    day = _date(value)
    return None if day is None or day == _UNREADABLE else day[:7]


def _objects(value: object) -> list[dict] | None:
    if isinstance(value, list) and all(isinstance(item, dict) for item in value):
        return value
    return None


def _names(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return [name for name in map(_text, value) if name is not None]


def _reduce_page(body: dict, reduce_item) -> dict:
    total = body.get("total_results")
    items = _objects(body.get("items"))
    return {"total_results": total if type(total) is int else None,
            "items": None if items is None else [reduce_item(item) for item in items]}


def _reduce_officer(item: dict) -> dict:
    kept: dict = {"name": _text(item.get("name")),
                  "officer_role": _text(item.get("officer_role")),
                  "appointed_on": _date(item.get("appointed_on")),
                  "resigned_on": _date(item.get("resigned_on"))}
    birth = item.get("date_of_birth")
    if isinstance(birth, dict):
        kept["date_of_birth"] = {"month": _integer(birth.get("month"), 1, 12),
                                 "year": _integer(birth.get("year"), 1, 9999)}
    links = item.get("links")
    officer = links.get("officer") if isinstance(links, dict) else None
    if isinstance(officer, dict):
        kept["links"] = {"officer": {
            "appointments": _text(officer.get("appointments"))}}
    return kept


def _reduce_result(item: dict) -> dict:
    kept: dict = {"birth": _birth(item.get("date_of_birth"))}
    links = item.get("links")
    if isinstance(links, dict):
        kept["links"] = {"self": _text(links.get("self"))}
    return kept


def reduce_officers_page(body: dict) -> dict:
    """The kept fields of a company's officer list page (design 4.4)."""
    return _reduce_page(body, _reduce_officer)


def reduce_search_page(body: dict) -> dict:
    """The kept fields of a disqualified officer search page (design 4.4)."""
    return _reduce_page(body, _reduce_result)


def reduce_details(body: dict) -> dict:
    """The kept fields of a disqualified officer's details (design 4.4).

    `disqualifications` is None where the response has no array of objects, so
    the caller can fail the load (REQ-DISQ-052).
    """
    disqualifications = _objects(body.get("disqualifications"))
    if disqualifications is not None:
        disqualifications = [
            {"case_identifier": _text(item.get("case_identifier")),
             "disqualified_from": _date(item.get("disqualified_from")),
             "disqualified_until": _date(item.get("disqualified_until")),
             "company_names": _names(item.get("company_names"))}
            for item in disqualifications]
    permissions = body.get("permissions_to_act")
    if not isinstance(permissions, list):
        permissions = []
    return {
        "forename": _text(body.get("forename")),
        "other_forenames": _text(body.get("other_forenames")),
        "surname": _text(body.get("surname")),
        "birth": _birth(body.get("date_of_birth")),
        "disqualifications": disqualifications,
        "permissions_to_act": [
            {"company_names": _names(item.get("company_names")),
             "granted_on": _date(item.get("granted_on")),
             "expires_on": _date(item.get("expires_on")),
             "court_name": _text(item.get("court_name"))}
            for item in permissions if isinstance(item, dict)],
    }


def _day(value: str | None) -> date | None:
    return None if value is None or value == _UNREADABLE else date.fromisoformat(value)


def _month_year(birth: str | None) -> tuple[int | None, int | None]:
    if birth is None:
        return None, None
    year, month = birth.split("-")
    return int(month), int(year)


def officer_rows(company_number: str, page: dict,
                 fetched_at: datetime) -> tuple[list[OfficerRow], int]:
    """Current officers of a reduced page, and the number left out unreadable.

    Secretaries are never counted; an unreadable resignation date means not
    current (REQ-DISQ-055).
    """
    rows: list[OfficerRow] = []
    unreadable = 0
    for item in page.get("items") or []:
        role = item.get("officer_role")
        if role is not None and "secretary" in role.lower():
            continue
        resigned = item.get("resigned_on")
        if resigned is not None:
            unreadable += resigned == _UNREADABLE
            continue
        birth = item.get("date_of_birth", {})
        link = item.get("links", {}).get("officer", {}).get("appointments")
        match = _APPOINTMENTS.fullmatch(link or "")
        rows.append(OfficerRow(
            company_number=company_number,
            officer_id=match.group(1) if match else None,
            name=item.get("name"),
            officer_role=role,
            appointed_on=_day(item.get("appointed_on")),
            birth_month=birth.get("month"),
            birth_year=birth.get("year"),
            name_key=officer_name_key(item.get("name")),
            fetched_at=fetched_at))
    return rows, unreadable


def candidate_ids(page: dict, births: set[tuple[int, int]]) -> list[str]:
    """IDs of the natural persons on a reduced search page to read details of.

    `births` holds (month, year) of the officers with the searched name. A
    result with no readable birth date is a candidate (REQ-DISQ-023); nothing
    else is (REQ-DISQ-024). Each ID is listed once, in page order.
    """
    found: dict[str, None] = {}
    for item in page.get("items") or []:
        match = _NATURAL.fullmatch(item.get("links", {}).get("self") or "")
        if not match or match.group(1) in (".", ".."):
            continue
        birth = item.get("birth")
        if birth is None or _month_year(birth) in births:
            found[match.group(1)] = None
    return list(found)


def disqualified_record(officer_id: str, body: dict,
                        fetched_at: datetime) -> Disqualified:
    """A disqualified officer from reduced details (REQ-DISQ-025).

    Disqualifications are numbered from 1 in response order; there is one
    permission per company named in a permission.
    """
    parts = (body.get("forename"), body.get("other_forenames"), body.get("surname"))
    month, year = _month_year(body.get("birth"))
    disqualifications = [
        Disqualification(
            officer_id=officer_id,
            position=position,
            case_identifier=item.get("case_identifier"),
            disqualified_from=_day(item.get("disqualified_from")),
            disqualified_until=_day(item.get("disqualified_until")),
            # REQ-DISQ-056
            disqualified_until_unreadable=item.get("disqualified_until") == _UNREADABLE,
            company_names=item.get("company_names"))
        for position, item in enumerate(body.get("disqualifications") or [], start=1)]
    permissions = [
        Permission(
            officer_id=officer_id,
            company_name=company_name,
            granted_on=_day(item.get("granted_on")),
            expires_on=_day(item.get("expires_on")),
            court_name=item.get("court_name"))
        for item in body.get("permissions_to_act") or []
        for company_name in item.get("company_names") or []]
    return Disqualified(
        officer_id=officer_id,
        name=" ".join(part for part in parts if part is not None) or None,
        birth_month=month,
        birth_year=year,
        name_key=disqualified_name_key(*parts),
        fetched_at=fetched_at,
        disqualifications=disqualifications,
        permissions=permissions)
