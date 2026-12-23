#!/usr/bin/env python3
"""Alerts: the only way the autopilot contacts a human (REQ-ALRT-001..005).

  alert.py open --key 002-reset/pr-checks --title "002-reset: PR checks failing" \
      --body-file body.md [--link URL ...]
  alert.py resolve --key 002-reset/pr-checks [--comment "Fixed in <run>"]
  alert.py resolve --prefix 002-reset/      close every open alert for a feature

An alert is a GitHub issue labelled `factory:alert` whose body starts with the
hidden marker `<!-- factory-alert: KEY -->`. Opening an alert whose key is
already open adds a comment instead. If FACTORY_ALERT_WEBHOOK is set, the title
and link are also POSTed as {"text": ...}; webhook errors only warn.
Needs `gh` with GH_TOKEN. Prints JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Callable

LABEL = "factory:alert"
MARKER = "<!-- factory-alert: {key} -->"
MARKER_RE = re.compile(r"<!-- factory-alert: (\S+) -->")

Runner = Callable[[list[str], str | None], str]


def gh_runner(args: list[str], stdin: str | None = None) -> str:
    r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {r.stderr.strip()}")
    return r.stdout


def open_alerts(gh: Runner) -> list[dict]:
    out = gh(["issue", "list", "--label", LABEL, "--state", "open", "--limit", "200",
              "--json", "number,title,body,url"], None)
    items = json.loads(out or "[]")
    for it in items:
        m = MARKER_RE.search(it.get("body") or "")
        it["key"] = m.group(1) if m else None
    return items


def post_webhook(url: str, text: str, opener=urllib.request.urlopen) -> str | None:
    try:
        req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with opener(req, timeout=10):
            pass
        return None
    except Exception as e:  # REQ-ALRT-004: never fail the pipeline
        return f"webhook failed: {e}"


def open_alert(gh: Runner, key: str, title: str, body: str, webhook: str | None = None,
               opener=urllib.request.urlopen) -> dict:
    title = title if title.startswith("[factory]") else f"[factory] {title}"
    existing = [a for a in open_alerts(gh) if a["key"] == key]
    if existing:
        a = existing[0]
        gh(["issue", "comment", str(a["number"]), "--body-file", "-"], f"**Happened again.**\n\n{body}")
        res = {"action": "commented", "number": a["number"], "url": a.get("url")}
    else:
        try:
            gh(["label", "create", LABEL, "--color", "d73a4a", "--force",
                "--description", "Software factory needs a human"], None)
        except RuntimeError:
            pass
        url = gh(["issue", "create", "--title", title, "--label", LABEL, "--body-file", "-"],
                 MARKER.format(key=key) + "\n\n" + body).strip()
        # GitHub silently drops labels on create when the token lacks push access; add it again.
        try:
            gh(["issue", "edit", url, "--add-label", LABEL], None)
        except RuntimeError as e:
            print(f"::warning::could not label the alert {url}: {e}", file=sys.stderr)
        res = {"action": "opened", "url": url}
    if webhook:
        warn = post_webhook(webhook, f"{title}\n{res.get('url') or ''}".strip(), opener)
        if warn:
            print(f"::warning::{warn}", file=sys.stderr)
            res["webhook"] = warn
        else:
            res["webhook"] = "sent"
    return res


def resolve(gh: Runner, comment: str, key: str | None = None, prefix: str | None = None) -> dict:
    closed = []
    for a in open_alerts(gh):
        k = a["key"]
        if k and ((key and k == key) or (prefix and k.startswith(prefix))):
            gh(["issue", "close", str(a["number"]), "--comment", comment], None)
            closed.append(a["number"])
    return {"action": "resolved", "closed": closed}


def render_body(what: str, evidence: str, tried: str, need: str, links: list[str]) -> str:
    """Standard alert body (design §13.6, REQ-ALRT-002)."""
    ev = evidence.strip().splitlines()
    if len(ev) > 60:
        ev = ev[-60:]
    return "\n".join([
        "### What failed", what.strip(), "",
        "### Evidence", "```", *ev, "```", "",
        "### Already tried", tried.strip() or "Nothing automatic applies.", "",
        "### What I need from you", need.strip(), "",
        "### Links", *[f"- {ln}" for ln in links if ln],
    ]) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("--key", required=True)
    o.add_argument("--title", required=True)
    o.add_argument("--body-file")
    o.add_argument("--what"); o.add_argument("--evidence-file"); o.add_argument("--tried", default="")
    o.add_argument("--need", default="")
    o.add_argument("--link", action="append", default=[])
    r = sub.add_parser("resolve")
    r.add_argument("--key"); r.add_argument("--prefix")
    r.add_argument("--comment", default="Resolved: a later run succeeded.")
    a = ap.parse_args(argv)

    if a.cmd == "open":
        if a.body_file:
            body = Path(a.body_file).read_text()
        else:
            ev = Path(a.evidence_file).read_text() if a.evidence_file and Path(a.evidence_file).exists() else ""
            body = render_body(a.what or a.title, ev, a.tried, a.need, a.link)
        out = open_alert(gh_runner, a.key, a.title, body, os.environ.get("FACTORY_ALERT_WEBHOOK") or None)
    else:
        if not (a.key or a.prefix):
            ap.error("resolve needs --key or --prefix")
        out = resolve(gh_runner, a.comment, a.key, a.prefix)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
