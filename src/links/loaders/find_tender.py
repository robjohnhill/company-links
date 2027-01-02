"""Fetch every release of a Find a Tender award search (paging and errors: `ocds`)."""
from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from datetime import date
from urllib.parse import urlencode

from links.loaders.ocds import fetch_pages

_PATH = "/api/1.0/ocdsReleasePackages"
_PAGE_SIZE = 100


def fetch_releases(
    base_url: str,
    date_from: date,
    date_to: date,
    *,
    sleep: Callable[[float], object] = time.sleep,
) -> Iterator[dict]:
    """Yield the releases of all pages of the award search for the date range."""
    base_url = base_url.rstrip("/")
    query = urlencode(
        {
            "updatedFrom": f"{date_from.isoformat()}T00:00:00",
            "updatedTo": f"{date_to.isoformat()}T23:59:59",
            "stages": "award",
            "limit": _PAGE_SIZE,
        }
    )
    return fetch_pages(f"{base_url}{_PATH}?{query}", base_url, sleep=sleep)
