#!/usr/bin/env python3
"""Feature report: one overall report per feature, updated as each stage reports (REQ-FRP-001..004).

  feature_report.py render specs/NNN-slug [--print]     write specs/NNN-slug/report.md from its phase summaries
  feature_report.py check  specs/NNN-slug ...           exit 1 if report.md is missing or its stage results are stale
  feature_report.py release --version V [--facts .factory/out] [--since TAG] [--repo owner/name]
        for each feature in the release: commit P8 (merge) and the release's P9..P16 summaries into the
        feature's phases/ folder, then re-render its report. Used by the "mark released" step.

Script only, no model (R12). Every stage P1..P16 is a row: its result once its summary exists,
otherwise "pending". Costs come from phases/cost.json (runs named "<agent>:P<n>").
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402
import release_report as rr  # noqa: E402

STAGES = {**rr.FEATURE_PHASES, **rr.RELEASE_PHASES}
REPORT = "report.md"
ROW_RE = re.compile(r"^\| P(\d+) \| [^|]+ \| (\w+) \|", re.M)


AGENT_STAGE = {"analyst": 1, "architect": 2, "planner": 3, "developer": 4, "test-engineer": 5,
               "code-reviewer": 6, "test-reviewer": 7}


def stages_of(agent: str, phase: str) -> list[int]:
    """Stages an agent run belongs to: GATE1/GATE2 critic runs count to P1/P2; P4P5 to its agent's stage."""
    m = re.fullmatch(r"GATE([12])", phase)
    if m:
        return [int(m.group(1))]
    nums = [int(x) for x in re.findall(r"P(\d+)", phase)]
    if len(nums) == 1:
        return nums
    return [AGENT_STAGE[agent]] if agent in AGENT_STAGE else nums[:1]


def stage_costs(d: Path) -> dict[int, float]:
    p = d / "phases" / "cost.json"
    out: dict[int, float] = {}
    if not p.exists():
        return out
    for r in json.loads(p.read_text()).get("runs", []):
        agent, _, phase = str(r.get("run", "")).partition(":")
        for n in stages_of(agent, phase.split()[0] if phase else "")[:1]:
            out[n] = out.get(n, 0.0) + float(r.get("usd", 0))
    return out


def issues_of(body: str) -> list[str]:
    m = re.search(r"^## Issues and follow-ups\s*\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    if not m:
        return []
    items = [ln.strip()[2:].strip() for ln in m.group(1).splitlines() if ln.strip().startswith("- ")]
    return [i for i in items if i.lower().rstrip(".") not in ("none", "n/a", "")]


def results(d: Path) -> dict[int, str]:
    return {n: str((fl.parse_front_matter(p.read_text())[0] or {}).get("result", "?"))
            for n, p in fl.phase_summaries(d).items()}


def realdata(summaries: dict[int, Path]) -> str:
    """The P5 `realdata` metric (REQ-RDC-003), or `pending` before P5."""
    if 5 not in summaries:
        return "pending"
    m = re.search(r"^- realdata: (.+)$", summaries[5].read_text(), re.M)
    return m.group(1).strip() if m else "none"


def render(d: Path) -> str:
    rq = d / "requirements.md"
    fm = fl.parse_front_matter(rq.read_text())[0] or {} if rq.exists() else {}
    title = re.sub(r":\s*Requirements$", "", str(fm.get("title", d.name)))
    req_fm = fl.parse_front_matter((d / "request.md").read_text())[0] or {} if (d / "request.md").exists() else {}
    issue = str(req_fm.get("issue", "")).strip()
    summaries = fl.phase_summaries(d)
    costs = stage_costs(d)
    rows, issues, version = [], [], ""
    done = 0
    for n, name in STAGES.items():
        if n in summaries:
            sfm, body = rr.read_summary(summaries[n])
            res = str(sfm.get("result", "?"))
            done += res == "PASS"
            link = sfm.get("link") or ""
            cost = f"{costs[n]:.2f}" if n in costs else "—"
            rows.append(f"| P{n} | {sfm.get('name') or name} | {res} | {sfm.get('owner', '—')} | "
                        f"{sfm.get('finished') or '—'} | {rr.duration(sfm)} | {cost} | "
                        f"{f'[log]({link})' if link else '—'} |")
            issues += [f"P{n}: {i}" for i in issues_of(body)]
            m = re.search(r"\brelease v(\S+)", str(sfm.get("scope", "")))
            version = version or (m.group(1) if m else "")
        else:
            rows.append(f"| P{n} | {name} | pending | — | — | — | {f'{costs[n]:.2f}' if n in costs else '—'} | — |")
    nxt = next((f"P{n} {STAGES[n]}" for n in STAGES if n not in summaries), "complete")
    reqs = fl.parse_requirements(rq.read_text()) if rq.exists() else []
    revised = fl.revised_requirements(d.parents[1], d) if d.parent.name == "specs" else []
    cited = {m.group(0) for m in fl.REQ_ID_RE.finditer((d / "tasks.md").read_text())} if (d / "tasks.md").exists() else set()
    revised = [r for r in revised if r.id in cited]
    af = d / "acceptance.feature"
    scen = fl.parse_feature(af.read_text()) if af.exists() else []
    tp = d / "tasks.md"
    tasks = fl.parse_tasks(tp.read_text()) if tp.exists() else []
    lines = [
        f"# Feature report: {title}", "",
        "_Generated by `scripts/feature_report.py` from the phase summaries; do not edit._", "",
        f"- **Feature:** `{d.name}`" + (f" (issue {issue})" if issue else ""),
        f"- **Spec status:** {fm.get('status', '—')}" + (f", released in v{version}" if version else ""),
        f"- **Progress:** {done}/{len(STAGES)} stages passed; next: {nxt}",
        f"- **Scope:** {sum(r.functional for r in reqs)} functional requirements, {len(scen)} scenarios"
        + (f", {len(revised)} earlier requirements in scope (edited in place)" if revised else "")
        + f", tasks {sum(t.done for t in tasks)}/{len(tasks)} done",
        f"- **Real-data check:** {realdata(summaries)}",
        f"- **Model cost:** {sum(costs.values()):.2f} USD (API-equivalent estimate)", "",
        "## Stages", "",
        "| Stage | Name | Result | Owner | Finished | Duration | Cost (USD) | Log |",
        "|---|---|---|---|---|---|---|---|", *rows, "",
        "## Issues and follow-ups", "",
        *([f"- {i}" for i in issues] or ["- none"]), "",
    ]
    return "\n".join(lines)


def write(d: Path) -> Path:
    p = d / REPORT
    p.write_text(render(d))
    return p


def stale(d: Path) -> list[str]:
    p = d / REPORT
    if not p.exists():
        return [f"{p}: missing; run scripts/feature_report.py render {d}"]
    have = {int(n): r for n, r in ROW_RE.findall(p.read_text())}
    want = {n: results(d).get(n, "pending") for n in STAGES}
    bad = [f"P{n} says {have.get(n)} but its summary says {r}" for n, r in want.items() if have.get(n) != r]
    return [f"{p}: stale ({'; '.join(bad)}); re-render it"] if bad else []


def release(root: Path, version: str, facts: Path, since: str | None, repo: str | None) -> list[str]:
    import factory_state as fs
    entries = [e for e in rr.ci_entries(facts) if 9 <= e["n"] <= 16]
    done = []
    for d in fs.features_since(root, since):
        pdir = d / "phases"
        pdir.mkdir(parents=True, exist_ok=True)
        p8 = rr.p8_entry(root, d, repo)
        if not fl.phase_summaries(d).get(8):
            (pdir / "P08-merge.md").write_text(_summary_text(p8["fm"], p8["body"]))
        for e in entries:
            for old in pdir.glob(f"P{e['n']:02d}-*.md"):
                old.unlink()
            src = e["dir"] / "summary.md"
            dst = pdir / f"P{e['n']:02d}-{fl.slugify(str(e['fm'].get('name', STAGES[e['n']])), 4)}.md"
            if src.exists():
                shutil.copyfile(src, dst)
            else:
                dst.write_text(_summary_text(e["fm"], e["body"]))
        write(d)
        done.append(d.name)
    return done


def _summary_text(fm: dict, body: str) -> str:
    keys = [k for k in fl.SUMMARY_KEYS if k in fm]
    return "---\n" + "".join(f"{k}: {fm[k]}\n" for k in keys) + "---\n" + body.strip() + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render"); r.add_argument("dir"); r.add_argument("--print", action="store_true")
    c = sub.add_parser("check"); c.add_argument("dirs", nargs="+")
    rel = sub.add_parser("release")
    rel.add_argument("--version", required=True); rel.add_argument("--facts", default=".factory/out")
    rel.add_argument("--since"); rel.add_argument("--repo"); rel.add_argument("--root")
    a = ap.parse_args(argv)
    if a.cmd == "render":
        d = Path(a.dir)
        print(render(d) if a.print else write(d))
        return 0
    if a.cmd == "check":
        msgs = [m for d in a.dirs for m in stale(Path(d))]
        for m in msgs:
            print(m)
        return 1 if msgs else 0
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    print(json.dumps({"reported": release(root, a.version, root / a.facts, a.since, a.repo)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
