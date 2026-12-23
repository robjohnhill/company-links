"""Companies House API client: one request at a time, throttled and retried.

Error messages are fixed text: never a URL, the key, response or exception text,
and no chained exception (REQ-DISQ-004, REQ-DISQ-014).
"""
from __future__ import annotations

import json
import re
import time
from base64 import b64encode
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPErrorProcessor, ProxyHandler, Request, build_opener

from links.errors import LinksError

_TIMEOUT = 60
_LIMIT = 600  # attempts, retries included ...
_PERIOD = 300  # ... in any period of this many seconds
_THROTTLED_WAITS = (10, 20, 40, 80, 160)  # HTTP 429: 6 attempts
_FAILED_WAITS = (1, 2, 4, 8)  # HTTP 5xx or connection failure: 5 attempts

_BAD_BASE_URL = "--base-url must be https, or http to localhost or 127.0.0.1"
_UNREADABLE = "cannot read from the Companies House API"
_NOT_OBJECT = "response is not a JSON object"


def check_base_url(value: str) -> str:
    """The base URL without a trailing slash, if the key may be sent to it."""
    url = None
    try:
        parts = urlsplit(value)
        parts.port  # raises ValueError if it is not a valid port
        allowed = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")
        )
        if (
            allowed
            and parts.hostname
            and "@" not in parts.netloc
            and not parts.query
            and not parts.fragment
        ):
            # The URL as parsed, so that what was checked is what is requested.
            url = parts.geturl().rstrip("/")
    except ValueError:
        pass
    # Raised outside the handler so that no exception is chained.
    if url is None:
        raise LinksError(_BAD_BASE_URL)
    return url


class _AnyStatus(HTTPErrorProcessor):
    """Return every response as it is, so that no redirect is followed."""

    def http_response(self, request, response):
        return response

    https_response = http_response


def _retry_after(value: str | None) -> float | None:
    """Seconds asked for by a Retry-After header; None if absent or unreadable."""
    text = (value or "").strip()
    try:
        if re.fullmatch(r"-?[0-9]+", text):
            return max(0, int(text))
        when = parsedate_to_datetime(text)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0, (when - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def _json_object(body: bytes) -> dict:
    try:
        value = json.loads(body)
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        raise LinksError(_NOT_OBJECT)
    return value


class Client:
    """Reads the API at `base_url`; the rate limit holds per client."""

    def __init__(
        self,
        base_url: str,
        key: str,
        *,
        sleep: Callable[[float], object] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base_url = check_base_url(base_url)
        credentials = b64encode(key.encode() + b":").decode("ascii")
        self._headers = {"Authorization": f"Basic {credentials}"}
        self._sleep = sleep
        self._clock = clock
        self._completed: deque[float] = deque(maxlen=_LIMIT)
        handlers = [_AnyStatus()]
        if urlsplit(self._base_url).scheme == "http":
            handlers.append(ProxyHandler(dict()))  # no proxy may see the key
        self._opener = build_opener(*handlers)

    def get(
        self, path: str, params: dict[str, str | int] | None = None
    ) -> tuple[int, dict | None]:
        """`(200, object)` or `(404, None)`; any other outcome is a LinksError.

        `path` starts with a slash and its segments are already percent-encoded.
        """
        url = self._base_url + path
        if params:
            url += "?" + urlencode(params)
        attempt = 0
        while True:
            attempt += 1
            status, retry_after, body = self._attempt(url)
            if body is not None and status == 200:
                return 200, _json_object(body)
            if body is not None and status == 404:
                return 404, None
            if status == 429:
                waits = _THROTTLED_WAITS
            elif status in (None, 200, 404) or 500 <= status < 600:
                waits = _FAILED_WAITS
            else:
                waits = ()
            if attempt > len(waits):
                break
            wait = _retry_after(retry_after) if status == 429 else None
            self._sleep(waits[attempt - 1] if wait is None else wait)
        if status in (None, 200, 404):  # no response, or its body was cut off
            raise LinksError(_UNREADABLE)
        raise LinksError(f"request failed with HTTP {status}")

    def _attempt(self, url: str) -> tuple[int | None, str | None, bytes | None]:
        """Status, Retry-After and whole body of one request; None if not received."""
        if len(self._completed) == _LIMIT:
            remaining = _PERIOD - (self._clock() - self._completed[0])
            if remaining > 0:
                self._sleep(remaining)
        status = retry_after = body = None
        try:
            request = Request(url, headers=self._headers)
            with self._opener.open(request, timeout=_TIMEOUT) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After")
                # Raises IncompleteRead if shorter than its Content-Length.
                body = response.read()
        except (OSError, HTTPException, ValueError):
            pass
        self._completed.append(self._clock())
        return status, retry_after, body
