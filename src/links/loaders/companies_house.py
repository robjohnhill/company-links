"""Download the newest Companies House "as one file" basic company zip."""
from __future__ import annotations

import os
import re
import zipfile
from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen

from links.errors import LinksError

_TIMEOUT = 60
_CHUNK = 1024 * 1024
_NAME = re.compile(r"BasicCompanyDataAsOneFile-([0-9]{4}-[0-9]{2}-[0-9]{2})\.zip")


class _Hrefs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.hrefs.extend(v for k, v in attrs if k == "href" and v)


def _newest(page_url: str, html: str) -> tuple[str, str] | None:
    """(file name, absolute URL) of the latest dated "as one file" link."""
    parser = _Hrefs()
    parser.feed(html)
    parser.close()
    best: tuple[date, str, str] | None = None
    for href in parser.hrefs:
        try:
            url = urljoin(page_url, href.strip())
            parts = urlsplit(url)
            name = parts.path.rsplit("/", 1)[-1]
            match = _NAME.fullmatch(name)
            if parts.scheme not in ("http", "https") or match is None:
                continue
            day = date.fromisoformat(match.group(1))
        except ValueError:
            continue
        if best is None or day > best[0]:
            best = (day, name, url)
    return None if best is None else best[1:]


def _fetch(url: str, part: Path) -> None:
    """Stream `url` to `part`; raise unless the whole zip arrived."""
    with urlopen(url, timeout=_TIMEOUT) as response, part.open("wb") as out:
        expected = response.headers.get("Content-Length")
        written = 0
        while chunk := response.read(_CHUNK):
            out.write(chunk)
            written += len(chunk)
    # read(n) returns b"" on a dropped connection, so the length must be checked.
    if expected is not None and written != int(expected):
        raise LinksError("incomplete download")
    with zipfile.ZipFile(part):
        pass


def download_latest(base_url: str, raw_dir: Path) -> tuple[Path, bool]:
    """Return the newest zip's path in `raw_dir` and whether it was fetched now."""
    try:
        with urlopen(base_url.rstrip("/") + "/en_output.html", timeout=_TIMEOUT) as page:
            found = _newest(page.geturl(), page.read().decode("utf-8", errors="replace"))
    except (OSError, HTTPException, ValueError) as exc:
        raise LinksError("cannot fetch the download page") from exc
    if found is None:
        raise LinksError('the download page links no "as one file" zip')

    name, url = found
    target = raw_dir / name
    if target.exists():
        return target, False

    raw_dir.mkdir(parents=True, exist_ok=True)
    part = raw_dir / (name + ".part")
    try:
        _fetch(url, part)
        os.replace(part, target)
    except (OSError, HTTPException, ValueError, zipfile.BadZipFile) as exc:
        raise LinksError(f"could not download {name} completely") from exc
    finally:
        part.unlink(missing_ok=True)
    return target, True
