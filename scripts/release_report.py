#!/usr/bin/env python3
"""Assemble the release report and GitHub release body (REQ-RPT-001..005).

  release_report.py --version 1.4.0 --outcome PUBLISHED|ROLLED_BACK|FAILED \
      [--facts .factory/out] [--since v1.3.0] [--notes notes.md] [--repo owner/name] \
      [--dest .factory/release]

Reads:
  - P1..P7 summaries committed in specs/<feature>/phases/ for every feature changed since --since
  - P8..P16 summaries in <facts>/<phase-dir>/summary.md (or facts.json if no summary was written)
  - Cucumber JSON reports in <facts>/<phase-dir>/cucumber*.json   (traceability results)
  - Issues opened during the release in <facts>/<phase-dir>/issues.json  ([{"title","url"}])
  - P8 merge facts from GitHub (PR, approvers) when --repo is given and gh is available
Writes <dest>/release-report.md and <dest>/release-body.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402
from factory_state import features_since  # noqa: E402

BODY_LIMIT = 120_000  # margin under GitHub's release body limit
RELEASE_PHASES = {9: "Build & package", 10: "Pre-prod deploy", 11: "Pre-prod test execution",
                  12: "Promote artifact", 13: "Git tag + draft release notes", 14: "Prod deploy",
                  15: "Prod smoke test", 16: "Publish release / rollback"}
FEATURE_PHASES = {1: "Requirements spec", 2: "Design spec", 3: "Task plan", 4: "Develop + unit tests",
                  5: "Acceptance tests", 6: "Code review", 7: "Test review", 8: "Merge"}


def read_summary(p: Path) -> tuple[dict, str]:
    text = p.read_text()
    fm, start = fl.parse_front_matter(text)
    body = "\n".join(text.splitlines()[start:]).strip()
    return fm or {}, body


def duration(fm: dict) -> str:
    try:
        a = dt.datetime.fromisoformat(fm["started"].replace("Z", "+00:00"))
        b = dt.datetime.fromisoformat(fm["finished"].replace("Z", "+00:00"))
        s = int((b - a).total_seconds())
        return f"{s // 60}m {s % 60:02d}s"
    except (KeyError, ValueError, AttributeError):
        return "—"


def ci_entries(facts_dir: Path) -> list[dict]:
    out = []
    if not facts_dir.is_dir():
        return out
    for d in sorted(p for p in facts_dir.iterdir() if p.is_dir()):
        summ, facts = d / "summary.md", d / "facts.json"
        if summ.exists():
            fm, body = read_summary(summ)
        elif facts.exists():
            fm = json.loads(facts.read_text())
            body = "_No narrative summary was produced for this phase._"
        else:
            continue
        try:
            n = fl.phase_num(str(fm.get("phase", "")))
        except ValueError:
            continue
        out.append({"n": n, "dir": d, "fm": fm, "body": body})
    return sorted(out, key=lambda e: (e["n"], e["dir"].name))


def gh_json(*args: str):
    try:
        r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None
    except (FileNotFoundError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def p8_entry(root: Path, d: Path, repo: str | None) -> dict:
    fm = {"phase": "P8", "name": "Merge", "scope": f"feature {d.name}", "owner": "human",
          "result": "SKIPPED", "gate": "unknown", "link": "", "started": "", "finished": ""}
    body = "_Merge facts unavailable (no --repo or gh not authenticated)._"
    sha = fl.git(root, "log", "-1", "--format=%H", "--", str(d.relative_to(root))).strip()
    if repo and sha:
        prs = gh_json(f"repos/{repo}/commits/{sha}/pulls") or []
        pr = next((p for p in prs if p.get("merged_at")), None)
        if pr:
            reviews = gh_json(f"repos/{repo}/pulls/{pr['number']}/reviews") or []
            approvers = sorted({r["user"]["login"] for r in reviews if r.get("state") == "APPROVED"})
            fm.update(result="PASS", gate=f"approved:{','.join(approvers) or 'none'}",
                      link=pr.get("html_url", ""), started=pr.get("created_at", ""),
                      finished=pr.get("merged_at", ""), input=sha)
            body = (f"## Summary\nPR #{pr['number']} *{pr.get('title', '')}* merged "
                    f"{pr.get('merged_at', '')}; approved by {', '.join(approvers) or 'nobody'}.")
    return {"n": 8, "fm": fm, "body": body}


def feature_entries(root: Path, d: Path, repo: str | None) -> list[dict]:
    out = []
    for n, p in sorted(fl.phase_summaries(d).items()):
        if n <= 7:
            fm, body = read_summary(p)
            out.append({"n": n, "fm": fm, "body": body})
    have = {e["n"] for e in out}
    for n in range(1, 8):
        if n not in have:
            out.append({"n": n, "fm": {"phase": f"P{n}", "result": "MISSING", "owner": "—"},
                        "body": "_No summary was committed for this phase._"})
    out.append(p8_entry(root, d, repo))
    return sorted(out, key=lambda e: e["n"])


def _tag(t) -> str:
    """cucumber-js writes {"name": "@tag"}; behave writes "tag"."""
    return t.get("name", "") if isinstance(t, dict) else str(t)


def cucumber_results(facts_dir: Path) -> dict[str, dict[str, str]]:
    """REQ-ID -> {phase-dir: PASS|FAIL}."""
    res: dict[str, dict[str, str]] = {}
    for f in sorted(facts_dir.glob("*/cucumber*.json")) if facts_dir.is_dir() else []:
        try:
            data = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        where = f.parent.name
        for feat in data if isinstance(data, list) else []:
            ftags = [_tag(t) for t in feat.get("tags", [])]
            for el in feat.get("elements", []):
                if el.get("type") == "background":
                    continue
                tags = ftags + [_tag(t) for t in el.get("tags", [])]
                steps = el.get("steps", []) + el.get("before", []) + el.get("after", [])
                ok = all(s.get("result", {}).get("status") in ("passed", "skipped") for s in steps) and steps
                for t in tags:
                    rid = t.lstrip("@")
                    if fl.REQ_ID_RE.fullmatch(rid):
                        cur = res.setdefault(rid, {})
                        if cur.get(where) != "FAIL":
                            cur[where] = "PASS" if ok else "FAIL"
    return res


def issues(facts_dir: Path) -> list[dict]:
    out = []
    for f in sorted(facts_dir.glob("*/issues.json")) if facts_dir.is_dir() else []:
        try:
            out += json.loads(f.read_text())
        except json.JSONDecodeError:
            pass
    return out


def row(e: dict, scope: str) -> str:
    fm = e["fm"]
    n = e["n"]
    name = fm.get("name") or FEATURE_PHASES.get(n) or RELEASE_PHASES.get(n, "")
    link = f"[run]({fm['link']})" if fm.get("link") else "—"
    return (f"| P{n} | {name} | {scope} | **{fm.get('result', '—')}** | {fm.get('owner', '—')} | "
            f"{duration(fm)} | {fm.get('gate', '—') or '—'} | {link} |")


def build(root: Path, version: str, outcome: str, facts_dir: Path, since: str | None, repo: str | None):
    feats = features_since(root, since)
    ci = ci_entries(facts_dir)
    fe = {d.name: feature_entries(root, d, repo) for d in feats}
    digest = next((e["fm"].get("input") for e in ci if e["n"] == 9 and e["fm"].get("input")), "—")
    envs = []
    dep = root / fl.DEPLOYMENT_SPEC
    if dep.exists():
        try:
            envs = [e["name"] for e in fl.load_deployment(dep).get("environments", [])]
        except Exception:  # report must still be produced (REQ-RPT-005)
            envs = []
    today = dt.date.today().isoformat()

    table = ["| Phase | Name | Scope | Result | Owner | Duration | Gate | Link |",
             "|---|---|---|---|---|---|---|---|"]
    for name, entries in fe.items():
        table += [row(e, name) for e in entries]
    seen = {e["n"] for e in ci}
    rel = ci + [{"n": n, "fm": {"result": "NOT RUN", "owner": "—"}} for n in RELEASE_PHASES if n not in seen]
    for e in sorted(rel, key=lambda e: e["n"]):
        table.append(row(e, f"v{version}"))

    parts = [f"# Release report: v{version}", "",
             f"- **Outcome:** {outcome.replace('_', ' ')}",
             f"- **Date:** {today}",
             f"- **Artifact digest:** `{digest}`",
             f"- **Environments:** {', '.join(envs) or '—'}",
             f"- **Features:** {', '.join(fe) or 'none'}",
             f"- **Previous release:** {since or '—'}", "",
             "## Phases", "", *table, ""]

    for name, entries in fe.items():
        req = root / "specs" / name / "requirements.md"
        rfm, _ = fl.parse_front_matter(req.read_text()) if req.exists() else ({}, 0)
        nreq = len(fl.parse_requirements(req.read_text())) if req.exists() else 0
        parts += [f"## Feature {name}: {(rfm or {}).get('title', '')}", "",
                  f"Spec: `specs/{name}/` · {nreq} requirements", ""]
        for e in entries:
            parts += [f"### P{e['n']} {e['fm'].get('name') or FEATURE_PHASES.get(e['n'], '')}"
                      f" ({e['fm'].get('result', '—')})", "", e["body"], ""]

    parts += ["## Release phases", ""]
    for e in ci:
        parts += [f"### P{e['n']} {e['fm'].get('name', '')} ({e['fm'].get('result', '—')})", "", e["body"], ""]

    results = cucumber_results(facts_dir)
    parts += ["## Traceability", "", "| REQ-ID | Feature | Scenarios | Test results |", "|---|---|---|---|"]
    for name in fe:
        d = root / "specs" / name
        if not (d / "requirements.md").exists():
            continue
        scen = fl.parse_feature((d / "acceptance.feature").read_text()) if (d / "acceptance.feature").exists() else []
        for r in fl.parse_requirements((d / "requirements.md").read_text()):
            n = sum(1 for s in scen if r.id in s.req_ids)
            rs = results.get(r.id, {})
            cell = ", ".join(f"{k}: {v}" for k, v in sorted(rs.items())) or ("—" if not r.functional else "no results")
            parts.append(f"| {r.id} | {name} | {n} | {cell} |")
    parts += ["", "## Known issues", ""]
    iss = issues(facts_dir)
    parts += [f"- [{i.get('title', i.get('url'))}]({i.get('url', '')})" for i in iss] or ["- none"]
    report = "\n".join(parts) + "\n"
    return report, "\n".join(["| Phase | Name | Scope | Result | Owner | Duration | Gate | Link |",
                              "|---|---|---|---|---|---|---|---|", *table[2:]])


def body(notes: str, report: str, table: str, version: str) -> str:
    full = (f"{notes.strip()}\n\n---\n\n<details>\n<summary>Release report: v{version}</summary>\n\n"
            f"{report}\n</details>\n")
    if len(full) <= BODY_LIMIT:
        return full
    return (f"{notes.strip()[:BODY_LIMIT // 2]}\n\n---\n\n## Release report (summary)\n\n{table}\n\n"
            "The full report is attached as **release-report.md** (it exceeds the release body limit).\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", required=True)
    ap.add_argument("--outcome", required=True, choices=["PUBLISHED", "ROLLED_BACK", "FAILED"])
    ap.add_argument("--facts", default=".factory/out")
    ap.add_argument("--since")
    ap.add_argument("--notes")
    ap.add_argument("--repo")
    ap.add_argument("--dest", default=".factory/release")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    facts = Path(a.facts) if Path(a.facts).is_absolute() else root / a.facts
    version = a.version.lstrip("v")
    report, table = build(root, version, a.outcome, facts, a.since or None, a.repo)
    notes = Path(a.notes).read_text() if a.notes and Path(a.notes).exists() else \
        f"## v{version}\n\n_Release notes were not produced._"
    dest = Path(a.dest) if Path(a.dest).is_absolute() else root / a.dest
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "release-report.md").write_text(report)
    (dest / "release-body.md").write_text(body(notes, report, table, version))
    print(json.dumps({"report": str(dest / "release-report.md"), "body": str(dest / "release-body.md")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
