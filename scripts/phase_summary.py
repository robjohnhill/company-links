#!/usr/bin/env python3
"""Phase summaries (REQ-SUM-001..005). Facts come from scripts, narrative from agents.

  phase_summary.py facts  --out DIR --phase P10 --name "Pre-prod deploy (staging)" \
                          --scope "release v1.4.0" --owner deploy --result PASS \
                          [--started ISO] [--finished ISO] [--input SHA|DIGEST] [--gate auto] [--link URL] \
                          [--metric key=value ...]
        writes DIR/facts.json (CI: one directory per phase under .factory/out/)
  phase_summary.py render DIR [--auto-narrative]
                                         writes DIR/summary.md from DIR/facts.json; with --auto-narrative the
                                         Summary and Issues are generated from the facts (REQ-SCR-005),
                                         otherwise they are placeholders for the owner agent
  phase_summary.py new    --feature specs/NNN-slug --phase P4 --name ... (same flags as facts)
        writes specs/NNN-slug/phases/P04-<name>.md directly (local phases)
  phase_summary.py check-feature DIR...  exit 1 unless P1..P7 summaries exist, PASS, no placeholders
  phase_summary.py result FILE           print the result field
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402

LOCAL_PHASES = range(1, 8)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_link() -> str:
    s, r, i = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    return f"{s}/{r}/actions/runs/{i}" if s and r and i else ""


def facts_from_args(a) -> dict:
    n = fl.phase_num(a.phase)
    if a.result not in fl.SUMMARY_RESULTS:
        raise SystemExit(f"result must be one of {fl.SUMMARY_RESULTS}")
    metrics = {}
    for m in a.metric or []:
        k, _, v = m.partition("=")
        metrics[k.strip()] = v.strip()
    return {
        "phase": f"P{n}", "name": a.name, "scope": a.scope, "owner": a.owner,
        "result": a.result, "started": a.started or now(), "finished": a.finished or now(),
        "input": a.input or os.environ.get("GITHUB_SHA", ""), "gate": a.gate,
        "link": a.link or default_link(), "metrics": metrics,
    }


RESULT_WORDS = {"PASS": "passed", "FAIL": "failed", "SKIPPED": "was skipped", "ROLLED_BACK": "was rolled back"}


def auto_narrative(facts: dict) -> tuple[str, str]:
    """Summary and issues written by script from the facts (REQ-SCR-005)."""
    m = facts.get("metrics", {})
    gate = facts.get("gate", "auto")
    parts = [f"{facts['phase']} {facts['name']} for {facts['scope']} {RESULT_WORDS.get(facts['result'], facts['result'])}."]
    if gate.startswith("approved:"):
        parts.append(f"Gate approved by {gate.split(':', 1)[1]}.")
    elif gate.startswith("rejected:"):
        parts.append(f"Gate rejected by {gate.split(':', 1)[1]}.")
    if m:
        parts.append("Key figures: " + ", ".join(f"{k} {v}" for k, v in m.items()) + ".")
    if facts.get("input"):
        parts.append(f"Input: `{facts['input']}`.")
    issues = m.get("issues") or ("none" if facts["result"] in ("PASS", "SKIPPED") else "see the log")
    return " ".join(parts), f"- {issues}"


def render(facts: dict, auto: bool = False) -> str:
    fm = "\n".join(f"{k}: {facts.get(k, '')}" for k in fl.SUMMARY_KEYS)
    ph = f"{fl.PLACEHOLDER} {facts['owner']}_"
    metrics = "\n".join(f"- {k}: {v}" for k, v in facts.get("metrics", {}).items()) or ("- none" if auto else ph)
    summary, issues = auto_narrative(facts) if auto else (ph, ph)
    return (f"---\n{fm}\n---\n"
            f"## Summary\n{summary}\n\n"
            f"## Metrics\n{metrics}\n\n"
            f"## Issues and follow-ups\n{issues}\n")


def file_name(facts: dict) -> str:
    return f"P{fl.phase_num(facts['phase']):02d}-{fl.slugify(facts['name'], 4)}.md"


def check_feature(d: Path) -> list[str]:
    msgs = []
    found = fl.phase_summaries(d)
    for n in LOCAL_PHASES:
        p = found.get(n)
        if not p:
            msgs.append(f"{d.name}: P{n} summary missing")
            continue
        text = p.read_text()
        fm, _ = fl.parse_front_matter(text)
        if (fm or {}).get("result") != "PASS":
            msgs.append(f"{d.name}: P{n} result is {(fm or {}).get('result')}, not PASS")
        if fl.PLACEHOLDER in text:
            msgs.append(f"{d.name}: P{n} summary narrative not written")
    return msgs


def add_fact_flags(p):
    p.add_argument("--phase", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--owner", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--started")
    p.add_argument("--finished")
    p.add_argument("--input")
    p.add_argument("--gate", default="auto")
    p.add_argument("--link")
    p.add_argument("--metric", action="append")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("facts"); f.add_argument("--out", required=True); add_fact_flags(f)
    r = sub.add_parser("render"); r.add_argument("dir"); r.add_argument("--auto-narrative", action="store_true")
    n = sub.add_parser("new"); n.add_argument("--feature", required=True); add_fact_flags(n)
    n.add_argument("--auto-narrative", action="store_true")
    c = sub.add_parser("check-feature"); c.add_argument("dirs", nargs="+")
    g = sub.add_parser("result"); g.add_argument("file")
    a = ap.parse_args(argv)

    if a.cmd == "facts":
        out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
        (out / "facts.json").write_text(json.dumps(facts_from_args(a), indent=2))
        print(out / "facts.json")
    elif a.cmd == "render":
        d = Path(a.dir)
        facts = json.loads((d / "facts.json").read_text())
        target = d / "summary.md"
        if not target.exists():
            target.write_text(render(facts, a.auto_narrative))
        print(target)
    elif a.cmd == "new":
        facts = facts_from_args(a)
        d = Path(a.feature) / "phases"; d.mkdir(parents=True, exist_ok=True)
        for old in d.glob(f"P{fl.phase_num(a.phase):02d}-*.md"):
            old.unlink()  # one summary per phase; re-runs replace it
        target = d / file_name(facts)
        target.write_text(render(facts, a.auto_narrative))
        print(target)
    elif a.cmd == "check-feature":
        msgs = [m for d in a.dirs for m in check_feature(Path(d))]
        for m in msgs:
            print(m)
        return 1 if msgs else 0
    elif a.cmd == "result":
        fm, _ = fl.parse_front_matter(Path(a.file).read_text())
        print((fm or {}).get("result", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
