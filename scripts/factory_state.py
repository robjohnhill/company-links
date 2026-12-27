#!/usr/bin/env python3
"""Feature state for the /factory orchestrator. All output is JSON on stdout.

  factory_state.py new "<request title>"      create next specs/NNN-slug/ (REQ-ORCH-002)
  factory_state.py status specs/NNN-slug       next phase + parallel groups (REQ-ORCH-004/008)
  factory_state.py tick specs/NNN-slug T3      mark a task done
  factory_state.py approve specs/NNN-slug FILE USER   set status approved + approved_by
  factory_state.py set-status specs/NNN-slug STATUS   set status on all spec files
  factory_state.py mark-released --since TAG   set 'released' on features changed since TAG
  factory_state.py autogate specs/NNN-slug 1|2 [--labels L,..]
                                               autopilot gate (REQ-AUTO-004): exit 0 approved,
                                               exit 10 waiting for a human (phases/gate-wait.json)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402

SPEC_FILES = ("requirements.md", "acceptance.feature", "design.md", "tasks.md")


def resolve(root: Path, d: str) -> Path:
    p = Path(d)
    return (p if p.is_absolute() else root / p).resolve()


def cmd_new(root: Path, title: str, slug: str | None) -> dict:
    specs = root / "specs"
    specs.mkdir(exist_ok=True)
    nums = [int(fl.FEATURE_DIR_RE.match(p.name).group(1)) for p in fl.feature_dirs(root)]
    num = (max(nums) + 1) if nums else 1
    slug = slug or fl.slugify(title)
    fid = f"{num:03d}-{slug}"
    d = specs / fid
    (d / "phases").mkdir(parents=True)
    tpl = root / "templates"
    for name in ("requirements.md", "acceptance.feature"):
        src = tpl / name
        if src.exists():
            text = src.read_text().replace("{{id}}", fid).replace("{{title}}", title)
            (d / name).write_text(text)
    (d / "request.md").write_text(f"# Request\n\n{title}\n")
    return {"dir": str(d.relative_to(root)), "id": fid, "branch": f"factory/{fid}"}


def status_of(p: Path) -> str | None:
    if not p.exists():
        return None
    fm, _ = fl.parse_front_matter(p.read_text())
    return (fm or {}).get("status")


def summary_result(d: Path, phase: int) -> str | None:
    p = fl.phase_summaries(d).get(phase)
    if not p:
        return None
    fm, _ = fl.parse_front_matter(p.read_text())
    return (fm or {}).get("result")


def ready_groups(tasks: list[fl.Task]) -> dict[str, list[dict]]:
    """Greedy parallel groups: ready = unchecked with all deps checked;
    skip a task whose files overlap one already picked (any track)."""
    done = {t.id for t in tasks if t.done}
    picked: list[fl.Task] = []
    for t in tasks:
        if t.done or any(dep not in done for dep in t.depends):
            continue
        if any(fl.files_overlap(t.files, p.files) for p in picked):
            continue
        picked.append(t)
    out: dict[str, list[dict]] = {"dev": [], "test": []}
    for t in picked:
        out.setdefault(t.track or "dev", []).append(
            {"id": t.id, "title": t.title, "files": t.files, "complex": "complex" in t.flags})
    return out


def cmd_status(root: Path, d: Path) -> dict:
    req, des, tsk = d / "requirements.md", d / "design.md", d / "tasks.md"
    res: dict = {"dir": str(d.relative_to(root)), "branch": f"factory/{d.name}"}
    rs, ds = status_of(req), status_of(des)
    real = [r for r in fl.parse_requirements(req.read_text())] if rs is not None else []
    if not real and rs is not None:                 # a pure change of earlier behaviour (REQ-SPEC-010)
        real = fl.revised_requirements(root, d)
    if rs is None or not real or any(r.placeholder for r in real):
        res["next"] = "P1"
    elif rs == "draft":
        res["next"] = "GATE1"
    elif ds is None:
        res["next"] = "P2"
    elif ds == "draft":
        res["next"] = "GATE2"
    elif not tsk.exists() or ((reopened(d) or {"planner": True}).get("planner") is False):
        res["next"] = "P3"
    else:
        tasks = fl.parse_tasks(tsk.read_text())
        res["tasks"] = {"total": len(tasks), "done": sum(t.done for t in tasks),
                        "open": [t.id for t in tasks if not t.done]}
        if any(not t.done for t in tasks):
            groups = ready_groups(tasks)
            res["next"] = "P4P5"
            res["ready"] = groups
            if not groups["dev"] and not groups["test"]:
                res["next"] = "BLOCKED"
                res["reason"] = "open tasks have unmet dependencies (cycle or missing task)"
        elif summary_result(d, 4) != "PASS" or summary_result(d, 5) != "PASS":
            res["next"] = "SUITE"
        else:
            missing = [f"P{n}" for n in (6, 7) if summary_result(d, n) != "PASS"]
            res["next"] = "P6P7" if missing else "PR"
            if missing:
                res["reviews"] = missing
    res["status"] = {"requirements": rs, "design": ds}
    return res


def cmd_tick(d: Path, task: str) -> dict:
    p = d / "tasks.md"
    text = p.read_text()
    new, n = re.subn(rf"^- \[ \] \*\*{re.escape(task)}\s*:", f"- [x] **{task}:", text, flags=re.M)
    if n == 0:
        raise SystemExit(json.dumps({"error": f"open task {task} not found"}))
    p.write_text(new)
    return {"ticked": task}


def cmd_approve(d: Path, name: str, user: str) -> dict:
    p = d / name
    qs = fl.owner_questions(p.read_text())
    if qs:  # REQ-AUTO-019: answer first, then approve
        raise SystemExit(json.dumps({"error": f"{name} has {len(qs)} unanswered owner question(s); answer them "
                                              f"and move them under Decisions first", "questions": qs}))
    p.write_text(fl.set_front_matter(p.read_text(), {"status": "approved", "approved_by": user}))
    return {"approved": name, "by": user}


def cmd_set_status(d: Path, status: str) -> dict:
    if status not in fl.STATUSES:
        raise SystemExit(json.dumps({"error": f"bad status {status}"}))
    changed = []
    for name in SPEC_FILES:
        p = d / name
        if p.exists():
            p.write_text(fl.set_front_matter(p.read_text(), {"status": status}))
            changed.append(name)
    return {"dir": d.name, "status": status, "files": changed}


REOPENED = "reopened.json"


def cmd_reopen(d: Path, reason: str) -> dict:
    """Reopen a feature that passed P7 (REQ-ORCH-010): back through both gates, then new tasks and P4-P7."""
    import datetime as dt
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with (d / "request.md").open("a") as f:
        f.write(f"\n## Change after the feature passed P7 ({stamp})\n\n{reason.strip()}\n")
    for name in ("requirements.md", "acceptance.feature", "design.md"):
        p = d / name
        if p.exists():
            p.write_text(fl.set_front_matter(p.read_text(), {"status": "draft", "approved_by": ""}))
    removed = []
    for n in (4, 5, 6, 7):
        for p in (d / "phases").glob(f"P{n:02d}-*.md"):
            p.unlink()
            removed.append(p.name)
    (d / "phases").mkdir(exist_ok=True)
    (d / "phases" / REOPENED).write_text(json.dumps(
        {"reason": reason.strip(), "at": stamp, "analyst": False, "architect": False, "planner": False},
        indent=2) + "\n")
    return {"dir": d.name, "reopened": True, "removed": removed}


def reopened(d: Path) -> dict | None:
    p = d / "phases" / REOPENED
    return json.loads(p.read_text()) if p.exists() else None


def features_since(root: Path, tag: str | None) -> list[Path]:
    rng = f"{tag}..HEAD" if tag else "HEAD"
    out = fl.git(root, "log", "--format=", "--name-only", rng, "--", "specs/")
    names = {m.group(1) for m in re.finditer(r"^specs/(\d{3}-[^/]+)/", out, re.M)}
    return [root / "specs" / n for n in sorted(names) if (root / "specs" / n).is_dir()]


def cmd_mark_released(root: Path, tag: str | None) -> dict:
    done = []
    for d in features_since(root, tag):
        if status_of(d / "requirements.md") in ("implemented", "approved"):
            cmd_set_status(d, "released")
            done.append(d.name)
    return {"released": done}


GATE_FILES = {1: ("requirements.md", "acceptance.feature"), 2: ("design.md",)}
AUTOPILOT_USER = "autopilot"
WAIT_EXIT = 10


def lint_problems(root: Path, d: Path) -> list[str]:
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "spec_lint.py"),
                        "--root", str(root), "--feature", str(d)], capture_output=True, text=True)
    if r.returncode == 0:
        return []
    return [ln for ln in r.stdout.splitlines() if ln.strip()] or [r.stderr.strip() or "spec lint failed"]


def draft_adrs(root: Path) -> list[Path]:
    adr = root / "docs" / "architecture" / "adr"
    return [p for p in sorted(adr.glob("*.md")) if status_of(p) == "draft"] if adr.is_dir() else []


def related_drafts(root: Path, d: Path) -> list[Path]:
    """Earlier features' spec files this feature edited in place (REQ-SPEC-008): draft and
    marked `revised: ... by <this feature>`. They are approved with this feature's Gate 1."""
    out = []
    for other in fl.feature_dirs(root):
        if other.resolve() == d.resolve():
            continue
        for name in ("requirements.md", "acceptance.feature"):
            p = other / name
            if not p.exists():
                continue
            fm, _ = fl.parse_front_matter(p.read_text())
            fm = fm or {}
            if fm.get("status") == "draft" and d.name in str(fm.get("revised", "")):
                out.append(p)
    return out


def gate_files(root: Path, d: Path, gate: int) -> list[Path]:
    files = [d / n for n in GATE_FILES[gate] if (d / n).exists()]
    if gate == 1:
        files += related_drafts(root, d)
    return files


def open_questions(root: Path, d: Path, gate: int) -> list[str]:
    """Owner questions the gate's authors left open (REQ-ANL-005, REQ-ARC-006, REQ-DSP-006)."""
    files = [("analyst", d / "requirements.md")] if gate == 1 else [("architect", d / "design.md")]
    if gate == 2 and status_of(root / fl.DEPLOYMENT_SPEC) == "draft":
        files.append(("architect", root / fl.DEPLOYMENT_SPEC))
    return [f"{who} question ({p.name}): {q}" for who, p in files if p.exists()
            for q in fl.owner_questions(p.read_text())]


def gate_decision(root: Path, d: Path, gate: int, labels: list[str], lint: list[str] | None = None) -> dict:
    """Pure decision for REQ-AUTO-004/008/009: lint clean + critic PASS + no risk."""
    import risk_check  # local import: same directory
    reasons: list[str] = []
    if lint is None:
        lint = lint_problems(root, d)
        for other in {p.parent for p in related_drafts(root, d)} if gate == 1 else ():
            lint += lint_problems(root, other)
    if lint:
        reasons.append(f"spec lint: {len(lint)} problem(s)")
    rp = d / "review-spec.md"
    rv = fl.parse_critic(rp.read_text(), gate) if rp.exists() else None
    questions: list[str] = []
    if rv is None:
        reasons.append(f"no Spec Critic review for Gate {gate}")
    elif rv.verdict != "PASS":
        reasons.append(f"Spec Critic verdict {rv.verdict or 'missing'}")
        questions = rv.questions + [f"(blocking) {b}" for b in rv.blocking]
    asked = open_questions(root, d, gate)       # REQ-AUTO-019: the owner answers before the gate passes
    reasons += asked
    questions = asked + questions
    files: list[str] = []
    if gate == 2 and status_of(root / fl.DEPLOYMENT_SPEC) == "draft":
        files.append(str(fl.DEPLOYMENT_SPEC))
    risk = risk_check.check(files, fl.load_config(root), d, labels)
    for r in risk["reasons"]:
        reasons.append(f"risk {r['rule']}: {r['detail']}")
    return {"gate": gate, "approved": not reasons, "reasons": reasons, "questions": questions,
            "risky": risk["risky"], "lint": lint[:20]}


def cmd_autogate(root: Path, d: Path, gate: int, labels: list[str]) -> tuple[dict, int]:
    res = gate_decision(root, d, gate, labels)
    wait = d / "phases" / "gate-wait.json"
    if not res["approved"]:
        wait.parent.mkdir(parents=True, exist_ok=True)
        wait.write_text(json.dumps(res, indent=2) + "\n")
        return res, WAIT_EXIT
    approved = []
    for p in gate_files(root, d, gate):
        cmd_approve(p.parent, p.name, AUTOPILOT_USER)
        approved.append(str(p.relative_to(root)))
    if gate == 2:
        for p in draft_adrs(root):
            p.write_text(fl.set_front_matter(p.read_text(), {"status": "approved", "approved_by": AUTOPILOT_USER}))
            approved.append(str(p.relative_to(root)))
    if wait.exists():
        wait.unlink()
    res["files"] = approved
    return res, 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new"); n.add_argument("title"); n.add_argument("--slug")
    s = sub.add_parser("status"); s.add_argument("dir")
    t = sub.add_parser("tick"); t.add_argument("dir"); t.add_argument("task")
    a = sub.add_parser("approve"); a.add_argument("dir"); a.add_argument("file"); a.add_argument("user")
    ss = sub.add_parser("set-status"); ss.add_argument("dir"); ss.add_argument("status")
    ro = sub.add_parser("reopen"); ro.add_argument("dir"); ro.add_argument("--reason", required=True,
                                                                         help="text, or @FILE")
    m = sub.add_parser("mark-released"); m.add_argument("--since")
    g = sub.add_parser("autogate"); g.add_argument("dir"); g.add_argument("gate", type=int, choices=(1, 2))
    g.add_argument("--labels", default="")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else fl.repo_root()

    if args.cmd == "new":
        out = cmd_new(root, args.title, args.slug)
    elif args.cmd == "status":
        out = cmd_status(root, resolve(root, args.dir))
    elif args.cmd == "tick":
        out = cmd_tick(resolve(root, args.dir), args.task)
    elif args.cmd == "approve":
        out = cmd_approve(resolve(root, args.dir), args.file, args.user)
    elif args.cmd == "reopen":
        reason = Path(args.reason[1:]).read_text() if args.reason.startswith("@") else args.reason
        out = cmd_reopen(resolve(root, args.dir), reason)
    elif args.cmd == "set-status":
        out = cmd_set_status(resolve(root, args.dir), args.status)
    elif args.cmd == "autogate":
        labels = [x.strip() for x in args.labels.split(",") if x.strip()]
        out, code = cmd_autogate(root, resolve(root, args.dir), args.gate, labels)
        print(json.dumps(out, indent=2))
        return code
    else:
        out = cmd_mark_released(root, args.since)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
