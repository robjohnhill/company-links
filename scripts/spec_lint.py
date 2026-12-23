#!/usr/bin/env python3
"""Spec lint for the software factory (REQ-LNT-001).

Usage:
  spec_lint.py                      lint every spec, ADR, deployment spec and summary
  spec_lint.py PATH...              lint the features / files containing these paths
  spec_lint.py --feature DIR        lint one feature folder
  spec_lint.py --check-approved DIR exit 1 unless requirements and design are approved

Output: one problem per line, `file:line: CODE message`. Exit 0 clean, 1 errors.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402


class Lint:
    def __init__(self, root: Path):
        self.root = root
        self.problems: list[str] = []

    def err(self, path: Path, line: int, code: str, msg: str) -> None:
        try:
            rel = path.resolve().relative_to(self.root)
        except ValueError:
            rel = path
        self.problems.append(f"{rel}:{line}: {code} {msg}")

    # ------------------------------------------------------------ generic

    def front_matter(self, path: Path, text: str, keys=fl.SPEC_KEYS, statuses=fl.STATUSES) -> dict:
        fm, _ = fl.parse_front_matter(text)
        if fm is None:
            self.err(path, 1, "FM001", "missing or unterminated front-matter")
            return {}
        for k in keys:
            if k not in fm:
                self.err(path, 1, "FM002", f"front-matter is missing '{k}'")
        if statuses and "status" in fm and fm["status"] not in statuses:
            self.err(path, fl.line_of(text, "status:"), "FM003",
                     f"status '{fm['status']}' is not one of {', '.join(statuses)}")
        if fm.get("status") in fl.APPROVED_OR_LATER and "approved_by" in fm and not fm["approved_by"]:
            self.err(path, fl.line_of(text, "approved_by"), "FM004", "approved spec needs approved_by")
        return fm

    def bad_tokens(self, path: Path, text: str, inline: bool = True) -> None:
        for i, line in enumerate(fl.strip_code(text, inline).splitlines(), start=1):
            for tok in fl.REQ_TOKEN_RE.findall(line):
                if not fl.REQ_ID_RE.fullmatch(tok):
                    self.err(path, i, "REQ001", f"malformed REQ-ID '{tok}' (expected REQ-<AREA>-<NNN>)")

    def unknown_refs(self, path: Path, text: str, known: set[str]) -> None:
        for i, line in enumerate(fl.strip_code(text).splitlines(), start=1):
            for m in fl.REQ_ID_RE.finditer(line):
                if m.group(0) not in known:
                    self.err(path, i, "REQ003", f"{m.group(0)} is not defined in requirements.md")

    # ------------------------------------------------------------ feature

    def feature(self, d: Path) -> None:
        req_path = d / "requirements.md"
        for name in ("requirements.md", "acceptance.feature", "design.md", "tasks.md"):
            p = d / name
            if p.exists():
                self.front_matter(p, p.read_text())
        if not req_path.exists():
            if any((d / n).exists() for n in ("design.md", "tasks.md")):
                self.err(d, 1, "SPEC001", "requirements.md is missing")
            return
        text = req_path.read_text()
        reqs = fl.parse_requirements(text)
        ids = [r.id for r in reqs]
        known = set(ids)
        revised = self.revised_reqs(d)  # earlier REQs this feature edited in place (REQ-SPEC-010)
        seen: set[str] = set()
        for r in reqs:
            if r.id in seen:
                self.err(req_path, r.line, "REQ002", f"duplicate requirement {r.id}")
            seen.add(r.id)
            if r.placeholder:
                self.err(req_path, r.line, "REQ005", f"{r.id} still contains template placeholder text")
            if "SHALL" not in r.text:
                self.err(req_path, r.line, "EARS001", f"{r.id} must use SHALL")
        self.bad_tokens(req_path, text)
        self.unknown_refs(req_path, text, known)
        functional = [r.id for r in reqs if r.functional]

        tagged: set[str] = set()
        feat = d / "acceptance.feature"
        if feat.exists():
            ftext = feat.read_text()
            scenarios = fl.parse_feature(ftext)
            if not scenarios and not revised:
                self.err(feat, 1, "GHK001", "no scenarios found")
            for s in scenarios:
                for rid in s.req_ids:
                    tagged.add(rid)
                    if rid not in known:
                        self.err(feat, s.line, "REQ003", f"@{rid} is not defined in requirements.md")
                if not s.req_ids:
                    self.err(feat, s.line, "GHK002", f"scenario '{s.name}' has no @REQ tag")
            for rid in functional:
                if rid not in tagged:
                    self.err(feat, 1, "COV001", f"{rid} has no scenario (REQ-ANL-002)")

        des = d / "design.md"
        if des.exists():
            dtext = des.read_text()
            self.bad_tokens(des, dtext)
            self.unknown_refs(des, dtext, known | {r.id for r in revised})

        tp = d / "tasks.md"
        if tp.exists():
            self.tasks(tp, ids + [r.id for r in revised],
                       functional + [r.id for r in revised if r.functional], tagged)

        for name in ("review-code.md", "review-test.md"):
            p = d / name
            if p.exists():
                verdicts = re.findall(r"^VERDICT: (\S+)\s*$", p.read_text(), re.M)
                if not verdicts:
                    self.err(p, 1, "REV001", "review has no 'VERDICT: PASS|FAIL' line")
                for v in verdicts:
                    if v not in ("PASS", "FAIL"):
                        self.err(p, 1, "REV002", f"bad verdict '{v}'")

        p = d / "review-spec.md"            # Spec Critic, autopilot (REQ-AUTO-003)
        if p.exists():
            text = p.read_text()
            heads = list(fl.CRITIC_HEAD_RE.finditer(text))
            if not heads:
                self.err(p, 1, "REV003", "no '## Gate N attempt M' section (REQ-AUTO-003)")
            for i, m in enumerate(heads):
                end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
                vs = re.findall(r"^VERDICT: (\S+)\s*$", text[m.end():end], re.M)
                ln = fl.line_of(text, m.group(0).strip())
                if len(vs) != 1:
                    self.err(p, ln, "REV003", f"section '{m.group(0).strip()}' needs exactly one VERDICT line")
                elif vs[0] not in fl.CRITIC_VERDICTS:
                    self.err(p, ln, "REV002", f"bad verdict '{vs[0]}' (PASS|QUESTIONS|FAIL)")

        for p in sorted((d / "phases").glob("P[0-9][0-9]-*.md")) if (d / "phases").is_dir() else []:
            self.summary(p)

    def revised_reqs(self, d: Path) -> list:
        """Requirements of earlier features whose `revised:` names this feature (REQ-SPEC-010)."""
        return fl.revised_requirements(self.root, d)

    def tasks(self, tp: Path, ids: list[str], functional: list[str], tagged: set[str]) -> None:
        text = tp.read_text()
        self.bad_tokens(tp, text, inline=False)
        tasks = fl.parse_tasks(text)
        if not tasks:
            self.err(tp, 1, "TSK001", "no tasks found ('- [ ] **T1: title** `REQ-…`')")
        known = set(ids)
        task_ids = {t.id for t in tasks}
        dev_cov: set[str] = set()
        test_cov: set[str] = set()
        seen: set[str] = set()
        for t in tasks:
            if t.id in seen:
                self.err(tp, t.line, "TSK002", f"duplicate task {t.id}")
            seen.add(t.id)
            for m in fl.REQ_ID_RE.finditer(t.refs_text):
                if m.group(0) not in known:
                    self.err(tp, t.line, "REQ003", f"{m.group(0)} is not defined in requirements.md")
            for m in fl.REQ_WILDCARD_RE.finditer(t.refs_text):
                if not any(k.split("-")[1] == m.group(1) for k in ids):
                    self.err(tp, t.line, "REQ004", f"no requirements in area {m.group(1)}")
            refs = fl.expand_refs(t.refs_text, ids)
            if not refs:
                self.err(tp, t.line, "TSK003", f"{t.id} has no REQ-IDs")
            for key in ("Track", "Files", "Depends on", "Done when"):
                if key not in t.has:
                    self.err(tp, t.line, "TSK004", f"{t.id} is missing '{key}:'")
            if t.track not in ("dev", "test"):
                self.err(tp, t.line, "TSK005", f"{t.id} track must be 'dev' or 'test'")
            for dep in t.depends:
                if dep not in task_ids:
                    self.err(tp, t.line, "TSK006", f"{t.id} depends on unknown task {dep}")
            (dev_cov if t.track == "dev" else test_cov).update(refs)
        if self._cycle(tasks):
            self.err(tp, 1, "TSK007", "task dependencies contain a cycle")
        for rid in functional:
            if rid not in dev_cov:
                self.err(tp, 1, "COV002", f"{rid} has no dev task (REQ-PLN-004)")
            if rid in tagged and rid not in test_cov:
                self.err(tp, 1, "COV003", f"scenarios for {rid} have no test task (REQ-PLN-004)")

    @staticmethod
    def _cycle(tasks) -> bool:
        graph = {t.id: t.depends for t in tasks}
        state: dict[str, int] = {}

        def visit(n: str) -> bool:
            if state.get(n) == 1:
                return True
            if state.get(n) == 2 or n not in graph:
                return False
            state[n] = 1
            if any(visit(m) for m in graph[n]):
                return True
            state[n] = 2
            return False

        return any(visit(t) for t in graph)

    # ------------------------------------------------------------ summaries

    def summary(self, p: Path) -> None:
        text = p.read_text()
        fm = self.front_matter(p, text, keys=fl.SUMMARY_KEYS, statuses=())
        if not fm:
            return
        if fm.get("result") not in fl.SUMMARY_RESULTS:
            self.err(p, fl.line_of(text, "result:"), "SUM001",
                     f"result '{fm.get('result')}' is not one of {', '.join(fl.SUMMARY_RESULTS)}")
        try:
            fl.phase_num(fm.get("phase", ""))
        except ValueError:
            self.err(p, fl.line_of(text, "phase:"), "SUM002", f"bad phase '{fm.get('phase')}'")
        for sect in fl.SUMMARY_SECTIONS:
            if sect not in text:
                self.err(p, 1, "SUM003", f"missing section '{sect}'")
        facts = p.parent / "facts.json"
        if facts.exists():
            try:
                fr = json.loads(facts.read_text()).get("result")
            except json.JSONDecodeError:
                fr = None
                self.err(facts, 1, "SUM005", "facts.json is not valid JSON")
            if fr and fr != fm.get("result"):
                self.err(p, fl.line_of(text, "result:"), "SUM004",
                         f"result '{fm.get('result')}' differs from facts.json '{fr}' (REQ-SUM-005)")

    # ------------------------------------------------------------ ADRs

    def adr(self, p: Path) -> None:
        text = p.read_text()
        fm = self.front_matter(p, text)
        if not re.match(r"^\d{4}-[a-z0-9-]+\.md$", p.name):
            self.err(p, 1, "ADR001", "ADR file name must be NNNN-slug.md")
        for sect in ("## Context and problem statement", "## Considered options", "## Decision outcome"):
            if sect not in text:
                self.err(p, 1, "ADR002", f"missing MADR section '{sect}'")
        sup = fm.get("supersedes", "")
        if sup:
            num = re.sub(r"\D", "", sup)
            if num and not list(p.parent.glob(f"{int(num):04d}-*.md")):
                self.err(p, fl.line_of(text, "supersedes"), "ADR003", f"superseded ADR {sup} not found")

    # ------------------------------------------------------------ deployment

    def deployment(self, p: Path) -> None:
        text = p.read_text()
        self.front_matter(p, text)
        block, line = fl.extract_toml(text)
        if block is None:
            self.err(p, 1, "DSP001", "no ```toml contract block")
            return
        import tomllib
        try:
            cfg = tomllib.loads(block)
        except tomllib.TOMLDecodeError as e:
            self.err(p, line, "DSP002", f"invalid TOML: {e}")
            return
        for msg in fl.deployment_problems(cfg):
            self.err(p, line, "DSP003", msg)
        wf = self.root / ".github" / "workflows" / "factory-release.yml"
        if wf.exists():
            self.workflow(wf, cfg)

    def workflow(self, wf: Path, cfg: dict) -> None:
        text = wf.read_text()
        envs = [e.get("name") for e in cfg.get("environments", [])]
        nonprod = [e.get("name") for e in cfg.get("environments", []) if not e.get("production")]
        for n in nonprod:
            if not re.search(rf"^\s{{2}}deploy-{re.escape(n)}:\s*$", text, re.M):
                self.err(wf, 1, "WF001", f"no 'deploy-{n}' job for environment '{n}' (REQ-DSP-004)")
        for m in re.finditer(r"^\s{2}deploy-([a-z0-9-]+):\s*$", text, re.M):
            name = m.group(1)
            if name != "prod" and name not in envs:
                self.err(wf, fl.line_of(text, m.group(0).strip()), "WF002",
                         f"job 'deploy-{name}' targets an environment not in the deployment spec")
        for s in fl.all_secrets(cfg):
            if f"secrets.{s}" not in text:
                self.err(wf, 1, "WF003", f"secret {s} from the deployment spec is not referenced")

    # ------------------------------------------------------------ driver

    def run_all(self) -> None:
        for d in fl.feature_dirs(self.root):
            self.feature(d)
        adr_dir = self.root / "docs" / "architecture" / "adr"
        for p in sorted(adr_dir.glob("*.md")) if adr_dir.is_dir() else []:
            self.adr(p)
        dep = self.root / fl.DEPLOYMENT_SPEC
        if dep.exists():
            self.deployment(dep)
        out = self.root / ".factory" / "out"
        for p in sorted(out.glob("*/summary.md")) if out.is_dir() else []:
            self.summary(p)
        cat = self.root / "docs" / "scripts.md"
        if cat.exists():
            self.catalog(cat)
        rules = self.root / "docs" / "factory-rules.md"
        if rules.exists():
            self.rules(rules)

    def rules(self, p: Path) -> None:
        """Owner rules (REQ-SPEC-009): every cited REQ-ID and ADR must exist."""
        known = {r.id for d in fl.feature_dirs(self.root) if (d / "requirements.md").exists()
                 for r in fl.parse_requirements((d / "requirements.md").read_text())}
        adr_dir = self.root / "docs" / "architecture" / "adr"
        for i, line in enumerate(p.read_text().splitlines(), start=1):
            for m in fl.REQ_ID_RE.finditer(line):
                if m.group(0) not in known:
                    self.err(p, i, "RUL001", f"rule cites unknown {m.group(0)} (REQ-SPEC-009)")
            for m in re.finditer(r"\bADR-(\d{4})\b", line):
                if not list(adr_dir.glob(f"{m.group(1)}-*.md")):
                    self.err(p, i, "RUL001", f"rule cites unknown ADR-{m.group(1)} (REQ-SPEC-009)")
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if re.match(r"^R\d+$", cells[0]) and len(cells) >= 4 and not cells[-1]:
                self.err(p, i, "RUL002", "rule has no enforcement listed (REQ-SPEC-009)")

    def catalog(self, p: Path) -> None:
        """Project script catalog (REQ-SCR-013): every listed script must exist."""
        for i, line in enumerate(p.read_text().splitlines(), start=1):
            m = re.match(r"^\|\s*`([^`]+)`\s*\|", line)
            if m and not (self.root / m.group(1).split()[0]).exists():
                self.err(p, i, "CAT001", f"script {m.group(1)} is listed but does not exist (REQ-SCR-013)")

    def run_paths(self, paths: list[str]) -> None:
        done: set[Path] = set()
        for raw in paths:
            p = Path(raw)
            p = (p if p.is_absolute() else self.root / p).resolve()
            try:
                rel = p.relative_to(self.root)
            except ValueError:
                continue
            parts = rel.parts
            if len(parts) >= 2 and parts[0] == "specs" and fl.FEATURE_DIR_RE.match(parts[1]):
                d = self.root / "specs" / parts[1]
                if d not in done:
                    done.add(d)
                    self.feature(d)
            elif parts[:3] == ("docs", "architecture", "adr") and p.suffix == ".md" and p.exists():
                self.adr(p)
            elif rel == fl.DEPLOYMENT_SPEC or rel == Path(".github/workflows/factory-release.yml"):
                dep = self.root / fl.DEPLOYMENT_SPEC
                if dep.exists():
                    self.deployment(dep)
            elif p.name == "summary.md" and p.exists():
                self.summary(p)


def check_approved(root: Path, d: Path) -> list[str]:
    msgs = []
    for name in ("requirements.md", "design.md"):
        p = d / name
        if not p.exists():
            msgs.append(f"{name} does not exist")
            continue
        fm, _ = fl.parse_front_matter(p.read_text())
        st = (fm or {}).get("status")
        if st not in fl.APPROVED_OR_LATER:
            msgs.append(f"{name} status is '{st}', not approved (REQ-GATE-007)")
    return msgs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--feature")
    ap.add_argument("--check-approved", metavar="DIR")
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()

    if a.check_approved:
        d = Path(a.check_approved)
        d = d if d.is_absolute() else root / d
        msgs = check_approved(root, d)
        for m in msgs:
            print(f"{d.name}: GATE007 {m}")
        return 1 if msgs else 0

    lint = Lint(root)
    if a.feature:
        d = Path(a.feature)
        lint.feature(d if d.is_absolute() else root / d)
    elif a.paths:
        lint.run_paths(a.paths)
    else:
        lint.run_all()
    for p in lint.problems:
        print(p)
    if not lint.problems:
        print("spec lint: clean", file=sys.stderr)
    return 1 if lint.problems else 0


if __name__ == "__main__":
    sys.exit(main())
