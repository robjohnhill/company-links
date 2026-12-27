#!/usr/bin/env python3
"""Deterministic P1-P7 driver (REQ-SCR-001..004, 008; ADR-0007).

A script runs the pipeline; models are called only for phase agents:

  factory_run.py "<feature request>"            new feature (creates folder + branch), local
  factory_run.py specs/NNN-slug                 resume from the files
      [--autopilot]                             automatic gates (Spec Critic + autogate)
      [--feedback-file F]                       human answer for the waiting gate
      [--labels L,..]                           issue/PR labels for the risk check
      [--budget USD]                            spend limit for this run (default: from factory.json)
      [--fix-ci LOG]                            fix a failed PR check, then stop
      [--interactive]                           ask at human gates on the terminal
      [--realdata]                              rerun only the real-data check (REQ-RDC-004)
      [--on BRANCH]                             new feature only: stack it on BRANCH (REQ-ORCH-011)

Exit codes: 0 done (PR files written) | 10 waiting at a gate | 20 stopped | 3 budget exhausted.
Every agent run: claude -p "<prompt>" --agent <name> [--model M] --permission-mode acceptEdits
--allowedTools ... --disallowedTools ... --max-budget-usd <remaining> --output-format json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402
import factory_state as fs  # noqa: E402
import cost_ledger  # noqa: E402
import phase_summary  # noqa: E402
import feature_report  # noqa: E402
import risk_check  # noqa: E402

EXIT_DONE, EXIT_WAIT, EXIT_STOP, EXIT_BUDGET = 0, 10, 20, 3
SUITE_ROUNDS = 2
CHECKS = ("unit", "lint", "typecheck", "cucumber")
REALDATA_SKIP = 77  # exit code of commands.realdata when a prerequisite is missing (REQ-RDC-002)

DEFAULT_ALLOWED = ",".join([
    "Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "TodoWrite",
    "Bash(python3:*)", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
    "Bash(git add:*)", "Bash(git commit:*)", "Bash(git rev-parse:*)", "Bash(ls:*)", "Bash(cat:*)",
    "Bash(mkdir:*)", "Bash(cd:*)"])
# Phase agents never spawn sub-agents, push or reach the network (token use and safety).
DEFAULT_DENIED = "Agent,Task,Bash(git push:*),Bash(gh:*),Bash(curl:*),Bash(wget:*),WebFetch,WebSearch"


class Stop(Exception):
    def __init__(self, code: int, phase: str, reason: str, detail: str = ""):
        super().__init__(reason)
        self.code, self.phase, self.reason, self.detail = code, phase, reason, detail


@dataclass
class AgentResult:
    ok: bool
    text: str
    cost: float
    error: str = ""


Runner = Callable[[str, str, Path, "str | None", float], AgentResult]


# ---------------------------------------------------------------- agent runner (the only model calls)

def claude_runner(agent: str, prompt: str, cwd: Path, model: str | None, budget_usd: float) -> AgentResult:
    allowed = os.environ.get("CLAUDE_ALLOWED_TOOLS") or DEFAULT_ALLOWED
    denied = os.environ.get("CLAUDE_DISALLOWED_TOOLS") or DEFAULT_DENIED
    if "Agent" not in denied.split(","):
        denied += ",Agent,Task"
    cmd = ["claude", "-p", prompt, "--agent", agent, "--permission-mode", "acceptEdits",
           "--allowedTools", allowed, "--disallowedTools", denied,
           "--max-budget-usd", f"{max(budget_usd, 0.01):.2f}", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    data: dict = {}
    for line in reversed(r.stdout.strip().splitlines() or [""]):
        try:
            data = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    ok = r.returncode == 0 and not data.get("is_error")
    err = "" if ok else (str(data.get("result") or r.stderr or "no output")[:2000])
    return AgentResult(ok, str(data.get("result", "")), float(data.get("total_cost_usd") or 0.0), err)


# ---------------------------------------------------------------- pure rules (unit-tested)

def route_failure(check: str, output: str, steps_dir: str) -> str:
    """REQ-SCR-004: which agent fixes a failed check."""
    if check != "cucumber":
        return "developer"
    low = output.lower()
    steps = steps_dir.rstrip("/") + "/"
    if ("undefined" in low and "step" in low) or "notimplementederror" in low \
            or re.search(r"File \"[^\"]*" + re.escape(steps), output) or f"{steps}" in output and "Error" in output:
        return "test-engineer"
    return "developer"


def critic_sections(text: str, gate: int) -> int:
    return sum(1 for m in fl.CRITIC_HEAD_RE.finditer(text) if int(m.group(1)) == gate)


SPEC_GAP_RE = re.compile(r"^[\s>*_-]*SPEC GAP:[*_\s]*(.*)$", re.M)


def spec_gap(text: str) -> str | None:
    """The first real `SPEC GAP: <gap>` line (REQ-SCR-014); `SPEC GAP: none` and
    prose such as "SPEC GAP — none" don't count."""
    for m in SPEC_GAP_RE.finditer(text):
        gap = m.group(1).strip().strip("*_ .").strip()
        if gap and gap.lower() not in ("none", "n/a", "no", "nothing"):
            return gap
    return None


def may_rework(review_text: str, gate: int) -> bool:
    """REQ-SCR-003: one author rework per gate round, i.e. only after the first critic section of the
    round. A round starts at the first section or after a PASS (the spec was reopened later)."""
    heads = list(fl.CRITIC_HEAD_RE.finditer(review_text))
    since_pass = 0
    for i, m in enumerate(heads):
        if int(m.group(1)) != gate:
            continue
        body = review_text[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(review_text)]
        since_pass = 0 if re.search(r"^VERDICT:\s*PASS\b", body, re.M) else since_pass + 1
    return since_pass <= 1


def review_attempts(text: str) -> int:
    return len(re.findall(r"^## Attempt \d+", text, re.M))


def last_verdict(text: str) -> str | None:
    v = re.findall(r"^VERDICT: (\S+)\s*$", text, re.M)
    return v[-1] if v else None


def parse_counts(check: str, output: str) -> str:
    if check == "unit":
        m = re.search(r"Ran (\d+) tests?", output)
        bad = re.search(r"FAILED \((?:failures|errors)=(\d+)", output)
        if m:
            n = int(m.group(1))
            return f"{n - (int(bad.group(1)) if bad else 0)}/{n}"
    if check == "cucumber":
        m = re.search(r"(\d+) scenarios? passed, (\d+) failed", output)          # behave
        if m:
            p, f = int(m.group(1)), int(m.group(2))
            return f"{p}/{p + f}"
        m = re.search(r"(\d+) scenarios? \((?:.*?)(\d+) passed", output)        # cucumber-js
        if m:
            return f"{m.group(2)}/{m.group(1)}"
    return "pass"


def realdata_needs(feature_text: str) -> tuple[bool, list[str]]:
    """(has @realdata scenarios, env vars they need from @needs:VAR tags) (REQ-RDC-001)."""
    scen = [s for s in fl.parse_feature(feature_text) if "@realdata" in s.tags]
    needs = sorted({t.split(":", 1)[1] for s in scen for t in s.tags if t.startswith("@needs:") and ":" in t})
    return bool(scen), needs


def failing_scenarios(output: str) -> list[str]:
    """Scenario names from a behave or cucumber-js failure list (names come from the spec, not data)."""
    m = re.search(r"Failing scenarios:\n((?:\s+\S.*\n?)+)", output)
    if m:
        return [ln.strip() for ln in m.group(1).splitlines() if ln.strip()][:10]
    return [ln.strip() for ln in re.findall(r"^\s*\d+\) Scenario: (.+?)(?:\s+#.*)?$", output, re.M)][:10]


def summary_metrics(path: Path) -> dict[str, str]:
    m = re.search(r"^## Metrics\n((?:- .*\n?)*)", path.read_text(), re.M)
    out = {}
    for ln in (m.group(1).splitlines() if m else []):
        k, _, v = ln[2:].partition(": ")
        if v:
            out[k] = v
    return out


class Budget:
    MIN = 0.5

    def __init__(self, total: float):
        self.total, self.spent = float(total), 0.0
        self._lock = threading.Lock()

    def remaining(self) -> float:
        return max(0.0, self.total - self.spent)

    def charge(self, usd: float) -> None:
        with self._lock:
            self.spent += usd

    def share(self, n: int) -> float:
        return self.remaining() / max(n, 1)

    def exhausted(self) -> bool:
        return self.remaining() < self.MIN


# ---------------------------------------------------------------- driver

class Driver:
    def __init__(self, root: Path, d: Path, *, autopilot: bool, runner: Runner, budget: Budget,
                 labels: list[str] | None = None, feedback: Path | None = None, interactive: bool = False):
        self.root, self.d = root, d
        self.rel = str(d.relative_to(root))
        self.cfg = fl.load_config(root)
        self.base = self.cfg.get("base_branch", "main")
        self.steps_dir = self.cfg.get("acceptance", {}).get("steps_dir", "features/step_definitions")
        self.autopilot, self.runner, self.budget = autopilot, runner, budget
        self.labels = labels or []
        self.feedback = feedback
        self.interactive = interactive
        self.out = root / ".factory" / "out"
        self.out.mkdir(parents=True, exist_ok=True)
        self.runs = 0
        self._lock = threading.Lock()
        self.started: dict[int, str] = {}  # stage number -> first agent start (feature report durations)

    # -------------------------------------------------- helpers
    def log(self, msg: str) -> None:
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%H:%M:%S")
        print(f"[factory {stamp}] {msg}", file=sys.stderr, flush=True)
        p = self.d / "phases" / "run-log.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, p.open("a") as f:
            f.write(f"- {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {msg}\n")

    def git(self, *args: str, cwd: Path | None = None, check: bool = True) -> str:
        r = subprocess.run(["git", "-C", str(cwd or self.root), *args], capture_output=True, text=True)
        if check and r.returncode != 0:
            raise Stop(EXIT_STOP, "git", f"git {' '.join(args[:2])} failed", r.stderr.strip())
        return r.stdout

    def commit(self, msg: str, cwd: Path | None = None, everything: bool = False) -> bool:
        """Commit tracked changes plus new spec/doc files; `everything` adds all files (task worktrees)."""
        cwd = cwd or self.root
        if everything:
            self.git("add", "-A", cwd=cwd)
        else:
            self.git("add", "-u", cwd=cwd)
            paths = [p for p in ("specs", "docs") if (cwd / p).exists()]
            if paths:
                self.git("add", "-A", "--", *paths, cwd=cwd)
        if not self.git("status", "--porcelain", "--untracked-files=no", cwd=cwd).strip():
            return False
        self.git("commit", "-q", "-m", msg, cwd=cwd)
        return True

    def agent(self, name: str, prompt: str, *, phase: str, cwd: Path | None = None,
              model: str | None = None, limit: float | None = None) -> AgentResult:
        if self.budget.exhausted():
            raise Stop(EXIT_BUDGET, phase, f"budget exhausted (spent {self.budget.spent:.2f} of {self.budget.total:.2f})")
        cap = min(limit if limit is not None else self.budget.remaining(), self.budget.remaining())
        self.log(f"{phase}: start {name}{' (' + model + ')' if model else ''}, cap {cap:.2f}")
        for n in feature_report.stages_of(name, phase):
            self.started.setdefault(n, phase_summary.now())
        res = self.runner(name, prompt, cwd or self.root, model, cap)
        self.budget.charge(res.cost)
        with self._lock:
            self.runs += 1
            cost_ledger.record_feature(self.d, res.cost, f"{name}:{phase}")
        self.log(f"{phase}: {name} {'ok' if res.ok else 'FAILED'} cost {res.cost:.2f}"
                 + ("" if res.ok else f": {(res.error or 'no output').strip().splitlines()[0][:300]}"))
        if not res.ok:
            raise Stop(EXIT_STOP, phase, f"agent {name} failed", res.error)
        return res

    def lint(self) -> list[str]:
        return fs.lint_problems(self.root, self.d)

    def lint_or_fix(self, author: str, phase: str) -> None:
        probs = self.lint()
        if not probs:
            return
        f = self.out / "lint.txt"
        f.write_text("\n".join(probs) + "\n")
        self.agent(author, f"Feature folder: `{self.rel}`. Fix the spec lint problems listed in "
                           f"`{f.relative_to(self.root)}`. Change nothing else.", phase=phase)
        probs = self.lint()
        if probs:
            raise Stop(EXIT_STOP, phase, "spec lint still failing after one fix", "\n".join(probs[:20]))

    def summary(self, n: int, name: str, owner: str, result: str = "PASS", gate: str = "auto",
                metrics: dict | None = None) -> None:
        facts = {"phase": f"P{n}", "name": name, "scope": f"feature {self.d.name}", "owner": owner,
                 "result": result, "started": self.started.get(n, phase_summary.now()),
                 "finished": phase_summary.now(),
                 "input": self.git("rev-parse", "--short", "HEAD", check=False).strip(), "gate": gate,
                 "link": phase_summary.default_link(), "metrics": {k: str(v) for k, v in (metrics or {}).items()}}
        pdir = self.d / "phases"
        pdir.mkdir(parents=True, exist_ok=True)
        for old in pdir.glob(f"P{n:02d}-*.md"):
            old.unlink()
        (pdir / phase_summary.file_name(facts)).write_text(phase_summary.render(facts, auto=True))
        feature_report.write(self.d)  # the feature report follows every stage (REQ-FRP-001)
        step = os.environ.get("GITHUB_STEP_SUMMARY")
        if step:  # each stage reports its progress in the run as it ends (REQ-FRP-002)
            with self._lock, open(step, "a") as f:
                f.write(f"- **P{n} {name}**: {result} ({', '.join(f'{k} {v}' for k, v in facts['metrics'].items())})\n")
        self.log(f"P{n} {name}: {result}")

    def has_summary(self, n: int) -> bool:
        return n in fl.phase_summaries(self.d)

    def approver(self, name: str) -> str:
        fm, _ = fl.parse_front_matter((self.d / name).read_text())
        return (fm or {}).get("approved_by") or "unknown"

    def tasks(self) -> list[fl.Task]:
        p = self.d / "tasks.md"
        return fl.parse_tasks(p.read_text()) if p.exists() else []

    def last_review_commit(self, path: Path) -> str:
        """The commit that last changed a review file: what a re-review starts from (REQ-SCR-017/018)."""
        return self.git("log", "-1", "--format=%h", "--", str(path.relative_to(self.root)), check=False).strip()

    def since_prompt(self, path: Path, what: str) -> str:
        sha = self.last_review_commit(path) if path.exists() and path.read_text().strip() else ""
        if not sha:
            return ""
        return (f" Your last review is in commit `{sha}`. Verify that its findings are fixed, then review only "
                f"{what} since then (`git diff {sha}..HEAD`), reading other files only as context; do not "
                f"re-review unchanged work.")

    def review_models(self) -> dict[str, str | None]:
        """REQ-SCR-016: Opus where the risk needs it, Sonnet (the agent default) otherwise."""
        risky, complex_ = self.risky(), any("complex" in t.flags for t in self.tasks())
        return {"P6": "opus" if risky or complex_ else None, "P7": "opus" if risky and complex_ else None}

    def risky(self) -> bool:
        files = self.git("diff", "--name-only", f"{self.base}...HEAD", check=False).split()
        return risk_check.check(files, self.cfg, self.d, self.labels)["risky"]

    # -------------------------------------------------- phases
    def p1(self) -> None:
        self.agent("analyst", f"Feature folder: `{self.rel}`. Read `{self.rel}/request.md`. "
                              f"Write `requirements.md` and `acceptance.feature`.", phase="P1")
        self.lint_or_fix("analyst", "P1")
        self.commit(f"docs(spec): {self.d.name} P1 requirements")

    def p2(self) -> None:
        self.ensure_gate_summary(1)
        self.agent("architect", f"Feature folder: `{self.rel}`. Requirements and scenarios are approved. "
                                f"Write `design.md` and any ADRs; propose deployment spec changes if needed. "
                                f"Check `docs/scripts.md` and specify repeatable operations as project scripts.",
                   phase="P2")
        self.lint_or_fix("architect", "P2")
        self.commit(f"docs(spec): {self.d.name} P2 design")

    def ensure_gate_summary(self, g: int) -> None:
        if not self.has_summary(g):
            files = fs.GATE_FILES[g]
            n = 1 if g == 1 else 2
            name, owner = ("Requirements spec", "analyst") if g == 1 else ("Design spec", "architect")
            metrics = {}
            if g == 1:
                reqs = fl.parse_requirements((self.d / "requirements.md").read_text())
                metrics = {"requirements": len(reqs),
                           "scenarios": len(fl.parse_feature((self.d / "acceptance.feature").read_text()))}
            self.summary(n, name, owner, gate=f"approved:{self.approver(files[0])}", metrics=metrics)
            self.commit(f"docs(spec): {self.d.name} P{n} summary")

    def gate(self, g: int) -> int | None:
        author = "analyst" if g == 1 else "architect"
        ro = fs.reopened(self.d)
        if ro and not ro.get(author) and not self.feedback:  # REQ-ORCH-010: the change reaches both authors
            self.agent(author, f"Feature folder: `{self.rel}`. The feature passed P7 and was reopened: read the "
                               f"last \"## Change after the feature passed P7\" section of `{self.rel}/request.md`, "
                               f"then revise {'`requirements.md` and `acceptance.feature`' if g == 1 else '`design.md`'}"
                               f" for that change only.", phase=f"GATE{g}")
            self.lint_or_fix(author, f"GATE{g}")
            ro[author] = True
            (self.d / "phases" / fs.REOPENED).write_text(json.dumps(ro, indent=2) + "\n")
        if self.feedback:
            fb = self.feedback.resolve()
            self.agent(author, f"Feature folder: `{self.rel}`. The maintainer answered at Gate {g}: read "
                               f"`{os.path.relpath(fb, self.root)}` and `{self.rel}/request.md`, then revise "
                               f"{'`requirements.md` and `acceptance.feature`' if g == 1 else '`design.md`'}. "
                               f"Move each question the owner answered from the questions section to "
                               f"\"Decisions\" with the answer; keep any still unanswered.",
                       phase=f"GATE{g}")
            self.lint_or_fix(author, f"GATE{g}")
            self.feedback = None
        if not self.autopilot:
            return self.human_gate(g)
        rp = self.d / "review-spec.md"
        n = critic_sections(rp.read_text() if rp.exists() else "", g) + 1
        self.agent("spec-critic", f"Feature folder: `{self.rel}`. Gate {g} attempt {n}."
                   + (self.since_prompt(rp, "the spec files changed") if n > 1 else ""), phase=f"GATE{g}",
                   model="opus")
        self.commit(f"docs(spec): {self.d.name} gate {g} review attempt {n}")  # a re-review starts here (REQ-SCR-018)
        rv = fl.parse_critic(rp.read_text(), g)
        if rv and rv.notes:
            self.log(f"GATE{g}: {len(rv.notes)} uncategorised BLOCKING finding(s) counted as notes (REQ-AUTO-018)")
        if rv and rv.verdict == "FAIL" and may_rework(rp.read_text(), g):
            self.agent(author, f"Feature folder: `{self.rel}`. Fix the `BLOCKING: behaviour|testability|safety:` "
                               f"findings in the last `## Gate {g}` section of `{self.rel}/review-spec.md`. "
                               f"Change nothing else.",
                       phase=f"GATE{g}")
            self.lint_or_fix(author, f"GATE{g}")
            self.agent("spec-critic", f"Feature folder: `{self.rel}`. Gate {g} attempt {n + 1}."
                       + self.since_prompt(rp, "the spec files changed"),
                       phase=f"GATE{g}", model="opus")
        res, code = fs.cmd_autogate(self.root, self.d, g, self.labels)
        self.commit(f"docs(spec): {self.d.name} gate {g} {'approved by autopilot' if code == 0 else 'waiting'}")
        if code != 0:
            self.log(f"GATE{g}: waiting for a human: {'; '.join(res['reasons'])}")
            return EXIT_WAIT
        self.ensure_gate_summary(g)
        return None

    def human_gate(self, g: int) -> int | None:
        files = [str(p.relative_to(self.root)) for p in fs.gate_files(self.root, self.d, g)]
        asked = fs.open_questions(self.root, self.d, g)   # REQ-AUTO-019
        wait = {"gate": g, "approved": False, "reasons": ["human approval required (autopilot off)"] + asked,
                "questions": asked, "files": files}
        if not self.interactive:
            (self.d / "phases" / "gate-wait.json").write_text(json.dumps(wait, indent=2) + "\n")
            return EXIT_WAIT
        print(f"\nGate {g}: review {', '.join(files)}", file=sys.stderr)
        for q in asked:
            print(f"  {q}", file=sys.stderr)
        ans = input("Answer the questions: " if asked else
                    "Approve? [y = approve / anything else = feedback]: ").strip()
        if ans.lower() in ("y", "yes") and not asked:
            user = self.git("config", "user.name", check=False).strip() or "human"
            for p in fs.gate_files(self.root, self.d, g):
                fs.cmd_approve(p.parent, p.name, user)
            self.commit(f"docs(spec): {self.d.name} gate {g} approved by {user}")
            self.ensure_gate_summary(g)
            return None
        fb = self.out / "feedback.md"
        fb.write_text(ans + "\n")
        self.feedback = fb
        return None

    def p3(self) -> None:
        self.ensure_gate_summary(2)
        probs = subprocess.run([sys.executable, str(Path(__file__).parent / "spec_lint.py"), "--root",
                                   str(self.root), "--check-approved", str(self.d)],
                                  capture_output=True, text=True)
        if probs.returncode != 0:
            raise Stop(EXIT_STOP, "P3", "specs are not approved", probs.stdout)
        ro = fs.reopened(self.d)
        if ro and (self.d / "tasks.md").exists():  # REQ-ORCH-010: add tasks for the change, keep the rest
            self.agent("planner", f"Feature folder: `{self.rel}`. The feature was reopened for the change in the "
                                  f"last \"## Change after the feature passed P7\" section of `{self.rel}/request.md`. "
                                  f"Add new open tasks to `tasks.md` (IDs after the last one) that implement and test "
                                  f"that change from the approved specs. Do not change or untick existing tasks.",
                       phase="P3")
            ro["planner"] = True
            (self.d / "phases" / fs.REOPENED).write_text(json.dumps(ro, indent=2) + "\n")
        else:
            self.agent("planner", f"Feature folder: `{self.rel}`. Write `tasks.md` from the approved specs, "
                                  f"maximising parallel tasks. Include tasks for any project scripts in the design.",
                       phase="P3")
        self.lint_or_fix("planner", "P3")
        fs.cmd_approve(self.d, "tasks.md", "factory")
        self.summary(3, "Task plan", "planner", metrics={"tasks": len(self.tasks())})
        self.commit(f"docs(spec): {self.d.name} P3 plan")

    def p4p5(self, ready: dict) -> None:
        todo = [(t, "dev") for t in ready.get("dev", [])] + [(t, "test") for t in ready.get("test", [])]
        cap = self.budget.share(len(todo))
        wt_root = self.root / ".factory" / "wt"
        wt_root.mkdir(parents=True, exist_ok=True)

        def place(t):
            return wt_root / t["id"], f"factory-wt/{self.d.name}/{t['id']}"

        for t, _ in todo:                       # git worktree add is not safe to run concurrently
            wt, br = place(t)
            self.git("worktree", "remove", "--force", str(wt), check=False)
            self.git("worktree", "add", "-q", "-B", br, str(wt), "HEAD")

        def run(item):
            t, track = item
            wt, br = place(t)
            agent = "developer" if track == "dev" else "test-engineer"
            model = "opus" if track == "dev" and t.get("complex") else None
            res = self.agent(agent, f"Feature folder: `{self.rel}`. Implement task `{t['id']}` only. "
                                    f"Check `docs/scripts.md` first. Commit your work on the current branch.",
                             phase=f"P4P5 {t['id']}", cwd=wt, model=model, limit=cap)
            return t, wt, br, res

        with ThreadPoolExecutor(max_workers=max(len(todo), 1)) as ex:
            results = list(ex.map(run, todo))          # preserves task order
        gaps = []
        for t, wt, br, res in results:
            gap = spec_gap(res.text)
            if gap:  # keep the other tasks' finished work; stop after merging them
                (self.d / "phases" / f"spec-gap-{t['id']}.md").write_text(res.text.strip() + "\n")
                gaps.append((t, gap, res))
                self.git("worktree", "remove", "--force", str(wt), check=False)
                self.git("branch", "-D", br, check=False)
                continue
            self.commit(f"feat({self.d.name}): {t['id']} {t['title']}", cwd=wt, everything=True)
            r = subprocess.run(["git", "-C", str(self.root), "merge", "--no-ff", "-q", br, "-m",
                                f"merge {t['id']}"], capture_output=True, text=True)
            if r.returncode != 0:
                subprocess.run(["git", "-C", str(self.root), "merge", "--abort"], capture_output=True)
                raise Stop(EXIT_STOP, "P4P5", f"merge conflict on {t['id']}", r.stdout + r.stderr)
            fs.cmd_tick(self.d, t["id"])
            self.commit(f"chore({self.d.name}): tick {t['id']}")
            self.git("worktree", "remove", "--force", str(wt), check=False)
            self.git("branch", "-D", br, check=False)
        if gaps:
            self.commit(f"docs(spec): {self.d.name} spec gap reports")
            t, gap, res = gaps[0]
            raise Stop(EXIT_STOP, "P4P5", f"{t['id']} reported a SPEC GAP: {gap[:200]}",
                       f"Full report: {self.rel}/phases/spec-gap-{t['id']}.md\n\n" + res.text[-2000:])

    def run_checks(self) -> dict[str, tuple[int, str]]:
        def one(c):
            r = subprocess.run([sys.executable, str(Path(__file__).parent / "factory_cmd.py"), c],
                               cwd=self.root, capture_output=True, text=True)
            return c, (r.returncode, (r.stdout + r.stderr)[-20000:])
        with ThreadPoolExecutor(max_workers=len(CHECKS)) as ex:
            return dict(ex.map(one, CHECKS))

    def fix_failures(self, failed: dict[str, str], phase: str) -> None:
        by_agent: dict[str, list[str]] = {}
        for c, out in failed.items():
            f = self.out / f"check-{c}.log"
            f.write_text(out)
            by_agent.setdefault(route_failure(c, out, self.steps_dir), []).append(str(f.relative_to(self.root)))
        for agent, logs in by_agent.items():
            self.agent(agent, f"Feature folder: `{self.rel}`. These checks fail; the output is in "
                              f"{', '.join(f'`{x}`' for x in logs)}. Fix the cause and commit. "
                              f"Never weaken or delete a test to make it pass.", phase=phase)
            self.commit(f"fix({self.d.name}): {phase} checks")

    def suite(self) -> None:
        for rnd in range(SUITE_ROUNDS + 1):
            res = self.run_checks()
            failed = {c: out for c, (code, out) in res.items() if code != 0}
            if not failed:
                break
            if rnd == SUITE_ROUNDS:
                raise Stop(EXIT_STOP, "SUITE", f"checks still failing after {SUITE_ROUNDS} fix rounds: "
                                               f"{', '.join(failed)}", "\n".join(o[-1500:] for o in failed.values()))
            self.fix_failures(failed, "SUITE")
        real = self.realdata()  # REQ-RDC-003: before the reviews, so a failure costs no review
        tasks = self.tasks()
        dev = sum(1 for t in tasks if t.track != "test")
        self.summary(4, "Develop and unit tests", "developer",
                     metrics={"tasks": dev, "unit": parse_counts("unit", res["unit"][1]), "fix_rounds": rnd})
        self.summary(5, "Acceptance tests", "test-engineer",
                     metrics={"tasks": len(tasks) - dev, "scenarios": parse_counts("cucumber", res["cucumber"][1]),
                              "realdata": real})
        subprocess.run([sys.executable, str(Path(__file__).parent / "traceability.py"), str(self.d),
                        "--base", self.base], cwd=self.root, capture_output=True)
        self.commit(f"docs(spec): {self.d.name} P4 P5 summaries")

    def realdata(self) -> str:
        """Run the feature's @realdata scenarios (REQ-RDC-002..005); returns the P5 metric."""
        af = self.d / "acceptance.feature"
        has, needs = realdata_needs(af.read_text() if af.exists() else "")
        if not has:
            return "none"
        cmd = self.cfg.get("commands", {}).get("realdata", "")
        if not cmd.strip():
            self.log("REALDATA: @realdata scenarios but no 'realdata' command in .claude/factory.json")
            return "not configured"
        missing = [v for v in needs if not os.environ.get(v)]
        if missing:
            self.log(f"REALDATA: pending, needs {', '.join(missing)}")
            return f"pending: needs {', '.join(missing)}"
        self.log(f"REALDATA: running {cmd}")
        r = subprocess.run(["bash", "-euo", "pipefail", "-c", cmd], cwd=self.root, capture_output=True,
                           text=True, env={**os.environ, "FACTORY_FEATURE": self.rel})
        out = r.stdout + r.stderr
        (self.out / "realdata.log").write_text(out[-200000:])  # .factory/ is git-ignored (REQ-RDC-005)
        if r.returncode == REALDATA_SKIP:
            why = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip()), "prerequisite missing")
            self.log(f"REALDATA: pending, {why}")
            return f"pending: {why[:200]}"
        if r.returncode != 0:
            names = failing_scenarios(out)
            raise Stop(EXIT_STOP, "REALDATA",
                       "the real-data check failed" + (f" ({'; '.join(names)})" if names else "")
                       + ". Read .factory/out/realdata.log, then reopen the feature with "
                       f"`factory_state.py reopen {self.rel} --reason ...` (REQ-ORCH-010), "
                       "writing the cause without real values")
        res = parse_counts("cucumber", out)
        self.log(f"REALDATA: {res}")
        return res

    def rerun_realdata(self) -> int:
        """--realdata: rerun only the check on a feature past the suite and update P5 (REQ-RDC-004)."""
        p5 = fl.phase_summaries(self.d).get(5)
        if not p5:
            raise Stop(EXIT_STOP, "REALDATA", "the feature has no P5 summary yet; run the driver first")
        real = self.realdata()
        metrics = {**summary_metrics(p5), "realdata": real}
        fm, _ = fl.parse_front_matter(p5.read_text())
        self.started[5] = str((fm or {}).get("started", "")) or phase_summary.now()
        self.summary(5, "Acceptance tests", "test-engineer", metrics=metrics)
        self.commit(f"docs(spec): {self.d.name} real-data check {real}")
        return EXIT_DONE

    @staticmethod
    def review_written(path: Path, n: int) -> bool:
        text = path.read_text() if path.exists() else ""
        return review_attempts(text) >= n and last_verdict(text) is not None

    def reviews(self, pending: list[str]) -> None:
        maxa = int(self.cfg.get("max_review_attempts", 3))
        models = self.review_models()
        sides = {"P6": ("code-reviewer", "review-code.md", "developer", 6, "Code review"),
                 "P7": ("test-reviewer", "review-test.md", "test-engineer", 7, "Test review")}
        todo = [p for p in ("P6", "P7") if p in pending]

        def review(p):
            agent, f, _, _, _ = sides[p]
            path = self.d / f
            n = review_attempts(path.read_text() if path.exists() else "") + 1
            prompt = (f"Feature folder: `{self.rel}`, branch `factory/{self.d.name}`, base "
                      f"`{self.base}`. Review attempt {n}." + self.since_prompt(path, "the code and tests changed"))
            model = models[p]
            self.agent(agent, prompt, phase=p, model=model)
            if not self.review_written(path, n):   # REQ-ORCH-006: one retry, then stop with the reason
                self.log(f"{p}: {agent} wrote no `## Attempt {n}` section with a VERDICT in {f}; retrying once")
                self.agent(agent, prompt + f" You must append a `## Attempt {n}` section ending in a "
                                           f"`VERDICT: PASS` or `VERDICT: FAIL` line to `{self.rel}/{f}`.",
                           phase=p, model=model)
                if not self.review_written(path, n):
                    raise Stop(EXIT_STOP, p, f"{agent} wrote no review for attempt {n} in {f}")
            return p, n

        with ThreadPoolExecutor(max_workers=2) as ex:
            done = list(ex.map(review, todo))
        self.commit(f"docs(spec): {self.d.name} review attempt")  # before fixes, so a re-review sees them (REQ-SCR-017)
        fixed = False
        for p, n in done:
            agent, f, fixer, num, name = sides[p]
            text = (self.d / f).read_text()
            v = last_verdict(text)
            if v == "PASS":
                blocking = len(re.findall(r"^- BLOCKING:", text, re.M))
                self.summary(num, name, agent, metrics={"attempts": n, "blocking_found": blocking})
                continue
            if n >= maxa:
                raise Stop(EXIT_STOP, p, f"{name} still FAIL after {n} attempts", text[-3000:])
            self.agent(fixer, f"Feature folder: `{self.rel}`. Fix the BLOCKING findings in the last "
                              f"`## Attempt {n}` section of `{self.rel}/{f}`. Commit.", phase=p)
            self.commit(f"fix({self.d.name}): {p} review findings")
            fixed = True
        if fixed:
            res = self.run_checks()
            failed = {c: out for c, (code, out) in res.items() if code != 0}
            if failed:
                self.fix_failures(failed, "REVIEW-FIX")
        self.commit(f"docs(spec): {self.d.name} reviews")

    def finish_pr(self) -> int:
        tr = subprocess.run([sys.executable, str(Path(__file__).parent / "traceability.py"), str(self.d),
                             "--base", self.base], cwd=self.root, capture_output=True, text=True)
        if tr.returncode != 0:
            raise Stop(EXIT_STOP, "P7", "a functional requirement has no executing test (REQ-TRC-002)",
                       tr.stdout + tr.stderr)
        msgs = [m for m in phase_summary.check_feature(self.d)]
        if msgs:
            raise Stop(EXIT_STOP, "P7", "phase summaries incomplete", "\n".join(msgs))
        fs.cmd_set_status(self.d, "implemented")
        report = feature_report.write(self.d)  # REQ-FRP-002: the PR body is the feature report
        self.commit(f"docs(spec): {self.d.name} implemented")
        title = (fl.parse_front_matter((self.d / "requirements.md").read_text())[0] or {}).get("title", self.d.name)
        title = re.sub(r":\s*Requirements$", "", title)
        (self.out / "pr-title.txt").write_text(f"feat: {title} ({self.d.name})\n")
        stack = self.d / "phases" / "stack.json"
        lower = json.loads(stack.read_text()).get("base") if stack.exists() else None
        (self.out / "pr-base.txt").write_text(f"{lower or self.base}\n")   # REQ-ORCH-011
        note = (f"> **Stacked on `{lower}`.** Merge that branch's PR into `{self.base}` first; GitHub then "
                f"retargets this PR to `{self.base}`. Never merge this PR into `{lower}`, and resolve a conflict in "
                f"a factory-managed file with `python3 scripts/factory_sync.py .`, never by picking a side "
                f"(REQ-UNI-008).\n\n") if lower else ""
        (self.out / "pr-body.md").write_text(
            note + report.read_text().replace("# Feature report: ", "## Feature report: ", 1)
            + f"\nSpecs: `{self.rel}/`; traceability: `{self.rel}/traceability.md`. "
            f"Model runs this session: {self.runs}, estimated cost {self.budget.spent:.2f} USD.\n")
        return EXIT_DONE

    def fix_ci(self, log: Path) -> int:
        text = log.read_text() if log.exists() else ""
        check = next((c for c in CHECKS if re.search(rf"\b{c}\b", text[:5000])), "unit")
        agent = route_failure(check, text, self.steps_dir)
        if re.search(r"\bspec-lint\b|\bphase-check\b", text[:5000]):
            agent = "developer"
        self.agent(agent, f"Feature folder: `{self.rel}`. A PR check failed; its log is "
                          f"`{os.path.relpath(log.resolve(), self.root)}`. Fix the cause and commit. "
                          f"Never weaken or delete a test to make it pass.", phase="CI-FIX")
        self.commit(f"fix({self.d.name}): CI {check}")
        failed = {c: o for c, (code, o) in self.run_checks().items() if code != 0}
        if failed:
            raise Stop(EXIT_STOP, "CI-FIX", f"checks still failing locally: {', '.join(failed)}",
                       "\n".join(o[-1500:] for o in failed.values()))
        return EXIT_DONE

    # -------------------------------------------------- loop
    def run(self, fix_ci: Path | None = None, realdata: bool = False) -> int:
        stale = self.out / "autopilot-stop.json"
        if stale.exists():
            stale.unlink()
        try:
            if fix_ci:
                return self.fix_ci(fix_ci)
            if realdata:
                return self.rerun_realdata()
            prev = None
            for _ in range(80):                                   # hard stop against loops
                st = fs.cmd_status(self.root, self.d)
                nxt = st["next"]
                self.log(f"next: {nxt}")
                if nxt in ("P1", "P2", "P3") and nxt == prev:     # REQ-SCR-015: no progress
                    raise Stop(EXIT_STOP, nxt, f"{nxt} ran but the feature did not advance",
                               json.dumps(st)[:2000])
                prev = nxt
                if nxt == "P1":
                    self.p1()
                elif nxt in ("GATE1", "GATE2"):
                    code = self.gate(int(nxt[-1]))
                    if code is not None:
                        return code
                elif nxt == "P2":
                    self.p2()
                elif nxt == "P3":
                    self.p3()
                elif nxt == "P4P5":
                    self.p4p5(st["ready"])
                elif nxt == "SUITE":
                    self.suite()
                elif nxt == "P6P7":
                    self.reviews(st.get("reviews", ["P6", "P7"]))
                elif nxt == "PR":
                    return self.finish_pr()
                else:
                    raise Stop(EXIT_STOP, nxt, st.get("reason", f"cannot continue from {nxt}"))
            raise Stop(EXIT_STOP, "LOOP", "too many steps without finishing")
        except Stop as s:
            self.log(f"STOP {s.phase}: {s.reason}")
            (self.out / "autopilot-stop.json").write_text(json.dumps(
                {"phase": s.phase, "reason": s.reason, "detail": s.detail[-4000:]}, indent=2) + "\n")
            try:
                self.commit(f"chore(factory): {self.d.name} stopped at {s.phase}")
            except Stop:
                pass
            return s.code
        finally:
            (self.out / "claude.json").write_text(json.dumps({
                "type": "result", "is_error": (self.out / "autopilot-stop.json").exists(),
                "result": self._stop_text(), "num_turns": self.runs,
                "total_cost_usd": round(self.budget.spent, 4)}, indent=2) + "\n")

    def _stop_text(self) -> str:
        p = self.out / "autopilot-stop.json"
        if not p.exists():
            return "ok"
        s = json.loads(p.read_text())
        return f"{s.get('phase')}: {s.get('reason')}"


# ---------------------------------------------------------------- entry

def start_point(root: Path, base: str) -> str:
    """origin/<base> (fetched) when the remote has it, else the local base branch (REQ-ORCH-011)."""
    if fl.git(root, "remote").strip():
        subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin", base], capture_output=True)
        if fl.git(root, "rev-parse", "--verify", "-q", f"origin/{base}").strip():
            return f"origin/{base}"
    return base


def start_feature(root: Path, request: str, on: str | None = None) -> Path:
    base = fl.load_config(root).get("base_branch", "main")
    start = on or start_point(root, base)
    made = fs.cmd_new(root, request.splitlines()[0][:80], None)
    d = root / made["dir"]
    (d / "request.md").write_text(f"# Request\n\n{request.strip()}\n")
    r = subprocess.run(["git", "-C", str(root), "switch", "-q", "-c", made["branch"], "--no-track", start],
                       capture_output=True, text=True)
    if r.returncode != 0:
        subprocess.run(["git", "-C", str(root), "switch", "-q", made["branch"]], check=True)
    if on:
        (d / "phases").mkdir(exist_ok=True)
        (d / "phases" / "stack.json").write_text(json.dumps({"base": on}) + "\n")
    subprocess.run(["git", "-C", str(root), "add", "-A", "--", "specs"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", f"docs(spec): {made['id']} request"], check=True)
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="feature request text or an existing specs/NNN-slug folder")
    ap.add_argument("--root")
    ap.add_argument("--autopilot", action="store_true")
    ap.add_argument("--feedback-file")
    ap.add_argument("--labels", default="")
    ap.add_argument("--budget", type=float)
    ap.add_argument("--fix-ci")
    ap.add_argument("--interactive", action="store_true")
    ap.add_argument("--realdata", action="store_true")
    ap.add_argument("--on", help="new feature only: stack it on this branch (REQ-ORCH-011)")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    tgt = (root / a.target)
    d = tgt.resolve() if tgt.is_dir() else start_feature(root, a.target, a.on)
    if a.budget is None:
        b = fl.autopilot_config(fl.load_config(root))["budget_usd"]
        a.budget = cost_ledger.allowed(b, cost_ledger.feature_spent(d), None)["allowed_usd"]
    drv = Driver(root, d, autopilot=a.autopilot, runner=claude_runner, budget=Budget(a.budget),
                 labels=[x for x in a.labels.split(",") if x], interactive=a.interactive,
                 feedback=Path(a.feedback_file) if a.feedback_file else None)
    code = drv.run(Path(a.fix_ci) if a.fix_ci else None, realdata=a.realdata)
    print(json.dumps({"exit": code, "dir": str(d.relative_to(root)), "agent_runs": drv.runs,
                      "spent_usd": round(drv.budget.spent, 4)}))
    return code


if __name__ == "__main__":
    sys.exit(main())
