"""Fetch every release of a Contracts Finder award search, one page at a time.

Error messages are fixed text: never a response URL, body or exception text, and
no chained exception (REQ-CON-028).
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from datetime import date, datetime, timezone
from decimal import Decimal
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urldefrag, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from links.errors import LinksError

_PATH = "/Published/Notices/OCDS/Search"
_TIMEOUT = 60
_WAITS = (1, 2, 4, 8)  # before each retry, so 5 attempts per page
_PORTS = {"http": 80, "https": 443}

_UNREADABLE = "cannot read from the search service"
_NOT_PACKAGE = "response is not a release package"
_OTHER_SERVER = "next page is on another server"


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the 3xx is then raised as an HTTPError


def _retry_after(value: str | None) -> float:
    """Seconds asked for by a Retry-After header; 0 if absent or unreadable."""
    text = (value or "").strip()
    try:
        if text.isascii() and text.isdigit():
            return int(text)
        when = parsedate_to_datetime(text)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return (when - datetime.now(timezone.utc)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return 0


def _get(opener, url: str, sleep: Callable[[float], object]) -> bytes:
    """The whole body of a 200 response, retrying HTTP 429 and 5xx."""
    for wait in (*_WAITS, None):
        status = retry_after = body = None
        try:
            with opener.open(url, timeout=_TIMEOUT) as response:
                status = response.status
                if status == 200:
                    expected = response.headers.get("Content-Length")
                    body = response.read()
                    if expected is not None and len(body) != int(expected):
                        body = None
        except HTTPError as exc:
            status, retry_after = exc.code, exc.headers.get("Retry-After")
            exc.close()
        except (OSError, HTTPException, ValueError):
            body = status = None
        # Raised outside the handlers so that no exception is chained.
        if body is not None:
            return body
        if status is None or status == 200:
            raise LinksError(_UNREADABLE)
        if wait is None or not (status == 429 or 500 <= status < 600):
            break
        sleep(max(wait, _retry_after(retry_after)))
    raise LinksError(f"request failed with HTTP {status}")


def _package(body: bytes) -> tuple[list[dict], str | None]:
    """The page's releases and its `links.next`, if any."""
    try:
        # Decimal, so that award amounts never pass through float.
        page = json.loads(body, parse_float=Decimal)
    except (ValueError, RecursionError):
        page = None
    releases = page.get("releases") if isinstance(page, dict) else None
    if not isinstance(releases, list) or not all(
        isinstance(release, dict) for release in releases
    ):
        raise LinksError(_NOT_PACKAGE)
    links = page.get("links")
    following = links.get("next") if isinstance(links, dict) else None
    if following is not None and not isinstance(following, str):
        raise LinksError(_NOT_PACKAGE)
    return releases, following or None


def _origin(url: str) -> tuple[str, str | None, int | None]:
    parts = urlsplit(url)
    port = parts.port
    return parts.scheme, parts.hostname, _PORTS.get(parts.scheme) if port is None else port


def _next_url(current: str, following: str, base_url: str) -> str:
    """`following` made absolute, only if it is on the base URL's server."""
    try:
        url = urldefrag(urljoin(current, following)).url
        same = _origin(url) == _origin(base_url)
    except ValueError:
        same = False
    if not same:
        raise LinksError(_OTHER_SERVER)
    return url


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
            "publishedFrom": f"{date_from.isoformat()}T00:00:00",
            "publishedTo": f"{date_to.isoformat()}T23:59:59",
            "stages": "award",
        }
    )
    url: str | None = f"{base_url}{_PATH}?{query}"
    opener = build_opener(_NoRedirects)
    requested: set[str] = set()
    while url is not None:
        requested.add(url)
        releases, following = _package(_get(opener, url, sleep))
        yield from releases
        url = None if following is None else _next_url(url, following, base_url)
        if url in requested:
            raise LinksError("next page repeats an earlier page")
