#!/usr/bin/env python3
"""Propose the next semantic version from Conventional Commits (REQ-REL-001, REQ-REL-005).

  next_version.py [--since vX.Y.Z] [--override X.Y.Z] [--json]

Breaking change (`type!:` or `BREAKING CHANGE:`) -> major; `feat` -> minor;
anything else -> patch. No previous tag -> 0.1.0. Never returns a version
whose tag (or a --taken draft release) already exists.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402

SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def last_tag(root: Path) -> str | None:
    t = fl.git(root, "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*").strip()
    return t or None


def bump_kind(messages: list[str]) -> str:
    kind = "patch"
    for m in messages:
        subject = m.strip().splitlines()[0] if m.strip() else ""
        if re.match(r"^\w+(\([^)]*\))?!:", subject) or re.search(r"^BREAKING[ -]CHANGE:", m, re.M):
            return "major"
        if re.match(r"^feat(\([^)]*\))?:", subject):
            kind = "minor"
    return kind


def bump(version: str, kind: str) -> str:
    ma, mi, pa = (int(x) for x in SEMVER.match(version).groups())
    if kind == "major":
        return f"{ma + 1}.0.0"
    if kind == "minor":
        return f"{ma}.{mi + 1}.0"
    return f"{ma}.{mi}.{pa + 1}"


def propose(root: Path, since: str | None, override: str | None, taken: list[str] | None = None) -> dict:
    existing = set(fl.git(root, "tag", "--list", "v*").split()) | {("v" + t.lstrip("v")) for t in (taken or []) if t}
    tag = since or last_tag(root)
    if override:
        if not SEMVER.match(override):
            raise SystemExit(f"override '{override}' is not X.Y.Z")
        v = override.lstrip("v")
        if f"v{v}" in existing:
            raise SystemExit(f"tag v{v} already exists (REQ-REL-005)")
        return {"version": v, "since": tag, "kind": "override"}
    if not tag:
        v, kind = "0.1.0", "initial"
    else:
        log = fl.git(root, "log", "--format=%B%x00", f"{tag}..HEAD")
        kind = bump_kind([m for m in log.split("\x00") if m.strip()])
        v = bump(tag, kind)
    while f"v{v}" in existing:  # never reuse a version, e.g. after a rollback
        v = bump(v, "patch")
    return {"version": v, "since": tag, "kind": kind}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since")
    ap.add_argument("--override")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--taken", default="", help="comma-separated versions already used (e.g. draft releases)")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    res = propose(root, a.since, a.override or None, a.taken.split(","))
    print(json.dumps(res) if a.json else res["version"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
