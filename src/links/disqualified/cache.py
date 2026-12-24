"""Expiring file cache of reduced Companies House responses (ADR-0006).

The caller passes bodies already reduced to the fields that are used
(REQ-NFR-005). Company numbers, names, officer IDs and the base URL appear in
paths only as hashes, and the cache never sees the API key (REQ-DISQ-004).
"""

import hashlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

KINDS = ("officers", "search", "details")


@dataclass(frozen=True)
class Entry:
    status: int
    body: dict | None
    cached_at: datetime  # naive UTC


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _now() -> datetime:
    return _naive_utc(datetime.now(timezone.utc))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _read(path: Path) -> Entry | None:
    """The entry at `path`, or None where it is missing or unreadable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        status, body = data["status"], data["body"]
        cached_at = _naive_utc(datetime.fromisoformat(data["cached_at"]))
    except (OSError, ValueError, TypeError, KeyError, OverflowError,
            RecursionError):
        return None
    if status == 200 and isinstance(body, dict):
        return Entry(200, body, cached_at)
    if status == 404 and body is None:
        return Entry(404, None, cached_at)
    return None


class ResponseCache:
    def __init__(self, raw: Path, base_url: str, max_age_days: int,
                 started_at: datetime):
        self._root = Path(raw) / "companies-house"
        self._base = self._root / "v1" / _sha256(base_url.rstrip("/"))
        self._max_age_days = max_age_days
        self._started_at = _naive_utc(started_at)

    def _location(self, kind: str, ident: str) -> tuple[Path, str]:
        """The directory and file name stem of the entries for `ident`."""
        if kind not in KINDS:
            raise ValueError("unknown cache kind")
        digest = _sha256(ident)
        return self._base / kind / digest[:2], digest

    def get(self, kind: str, ident: str, start: int = 0) -> Entry | None:
        """The cached page if it is fresh enough (REQ-DISQ-011), else None."""
        directory, digest = self._location(kind, ident)
        if self._max_age_days <= 0:
            return None
        entry = _read(directory / f"{digest}-{int(start)}.json")
        oldest = _now() - timedelta(days=self._max_age_days)
        if entry is None or entry.cached_at < oldest:
            return None
        return entry

    def put(self, kind: str, ident: str, start: int, status: int,
            body: dict | None) -> Entry:
        """Cache an accepted response atomically (REQ-DISQ-010)."""
        directory, digest = self._location(kind, ident)
        entry = Entry(status, body, _now())
        directory.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump({"cached_at": entry.cached_at.isoformat(),
                           "status": status, "body": body}, out)
            os.replace(temporary, directory / f"{digest}-{int(start)}.json")
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return entry

    def discard(self, kind: str, ident: str) -> None:
        """Remove every page of one list (REQ-DISQ-054)."""
        directory, digest = self._location(kind, ident)
        for path in directory.glob(f"{digest}-*.json"):
            path.unlink(missing_ok=True)

    def purge(self) -> None:
        """Delete expired and unreadable entries of every base URL.

        Call only after a successful commit (REQ-DISQ-049). A failure to
        delete is a warning, not an error. Links are not followed, and nothing
        outside `<raw>/companies-house/` is touched.
        """
        oldest = self._started_at - timedelta(days=self._max_age_days)
        failures: list[OSError] = []

        def failed(error: OSError) -> None:
            if not isinstance(error, FileNotFoundError):
                failures.append(error)

        for directory, _, names in os.walk(self._root, topdown=False,
                                           onerror=failed):
            for name in names:
                path = Path(directory, name)
                if name.endswith(".json"):
                    entry = _read(path)
                    if entry is not None and entry.cached_at >= oldest:
                        continue
                elif not name.endswith(".tmp"):
                    continue
                try:
                    path.unlink()
                except OSError as error:
                    failed(error)
            if Path(directory) == self._root:
                continue
            try:
                with os.scandir(directory) as remaining:
                    empty = next(remaining, None) is None
                if empty:
                    os.rmdir(directory)
            except OSError as error:
                failed(error)
        if failures:
            print("warning: cannot delete old cache entries", file=sys.stderr)
