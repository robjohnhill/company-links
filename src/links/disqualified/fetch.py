"""Read officer lists, name searches and details through the cache (design 4.3).

Each response is taken from the cache if fresh, else from the API, and is
cached, reduced, only once it is accepted and before the next request
(REQ-DISQ-010). An incomplete list fails the load and keeps none of its pages
(REQ-DISQ-054); any other failure leaves the pages already cached.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote
from weakref import WeakKeyDictionary

from links.disqualified.cache import Entry, ResponseCache
from links.disqualified.parse import (reduce_details, reduce_officers_page,
                                      reduce_search_page)
from links.errors import LinksError
from links.loaders.companies_house_api import Client

_PAGE_SIZE = 100
_SEARCH_PAGES = 5

_INCOMPLETE = "a list response is incomplete"
_NO_DISQUALIFICATIONS = "details response has no disqualifications list"

# Details already read, by the cache of the run: a run has one cache, and with
# a maximum age of 0 that cache never gives a response back.
_details_read: WeakKeyDictionary[ResponseCache, dict[str, Entry]] = WeakKeyDictionary()


@dataclass(frozen=True)
class ListResult:
    found: bool  # False if the API does not know the list (HTTP 404)
    pages: list[Entry]
    truncated: bool  # a name search with results beyond its fifth page


def read_officer_list(client: Client, cache: ResponseCache,
                      company_number: str) -> ListResult:
    """Every page of a company's officer list (REQ-DISQ-016, REQ-DISQ-018)."""
    path = f"/company/{quote(company_number, safe='')}/officers"
    return _read_list(client, cache, "officers", company_number, path, {},
                      reduce_officers_page)


def read_search(client: Client, cache: ResponseCache, name_key: str) -> ListResult:
    """Up to five pages of a name search (REQ-DISQ-021, REQ-DISQ-022).

    `found` is False for a 404, which means no results (REQ-DISQ-057).
    """
    return _read_list(client, cache, "search", name_key,
                      "/search/disqualified-officers", {"q": name_key},
                      reduce_search_page, max_pages=_SEARCH_PAGES)


def read_details(client: Client, cache: ResponseCache, officer_id: str) -> Entry:
    """A disqualified officer's details, or a 404 entry (REQ-DISQ-026).

    Each officer is read once per run, that is, per `cache` object.
    """
    read = _details_read.setdefault(cache, {})
    entry = read.get(officer_id) or cache.get("details", officer_id)
    if entry is None:
        status, body = client.get(
            f"/disqualified-officers/natural/{quote(officer_id, safe='')}")
        reduced = None if body is None else reduce_details(body)
        if reduced is not None and reduced["disqualifications"] is None:
            raise LinksError(_NO_DISQUALIFICATIONS)  # REQ-DISQ-052
        entry = cache.put("details", officer_id, 0, status, reduced)
    read[officer_id] = entry
    return entry


def _read_list(client: Client, cache: ResponseCache, kind: str, ident: str,
               path: str, params: dict[str, str | int],
               reduce: Callable[[dict], dict],
               max_pages: int | None = None) -> ListResult:
    pages: list[Entry] = []
    received = 0
    while True:
        start = received
        cached = cache.get(kind, ident, start)
        if cached is not None:
            status, body = cached.status, cached.body
        else:
            status, body = client.get(path, {
                **params, "items_per_page": _PAGE_SIZE, "start_index": start})
            body = None if body is None else reduce(body)
        if body is None:
            if pages:  # REQ-DISQ-053
                raise _incomplete(cache, kind, ident)
            if cached is None:
                cache.put(kind, ident, start, status, None)
            return ListResult(found=False, pages=[], truncated=False)

        total, items = body["total_results"], body["items"]
        if total is None or total < 0 or (items is None and total != 0):
            raise _incomplete(cache, kind, ident)  # REQ-DISQ-050, REQ-DISQ-051
        received += len(items or [])
        if not items and received < total:  # REQ-DISQ-051
            raise _incomplete(cache, kind, ident)
        pages.append(cached or cache.put(kind, ident, start, status, body))
        if received >= total or len(pages) == max_pages:
            return ListResult(found=True, pages=pages, truncated=received < total)


def _incomplete(cache: ResponseCache, kind: str, ident: str) -> LinksError:
    """The error to raise, after removing every page of the list (REQ-DISQ-054)."""
    cache.discard(kind, ident)
    return LinksError(_INCOMPLETE)
