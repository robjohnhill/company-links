"""Shared helpers for the software factory scripts (Python 3.11+, stdlib only)."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

REQ_ID_RE = re.compile(r"\bREQ-([A-Z]{2,5})-(\d{3})\b")
REQ_TOKEN_RE = re.compile(r"\bREQ-[A-Z0-9]+-[0-9A-Za-z]+\b")
REQ_WILDCARD_RE = re.compile(r"\bREQ-([A-Z]{2,5})-\*")
REQ_DEF_RE = re.compile(r"^\s*-\s+\*\*(REQ-[A-Z]{2,5}-\d{3})\b")

SPEC_KEYS = ("id", "title", "status", "owner", "approved_by", "supersedes")
STATUSES = ("draft", "approved", "implemented", "released", "superseded")
APPROVED_OR_LATER = ("approved", "implemented", "released")
NON_FUNCTIONAL_AREAS = ("NFR",)
PLACEHOLDER_AREA = "XXX"

SUMMARY_KEYS = ("phase", "name", "scope", "owner", "result", "started",
                "finished", "input", "gate", "link")
SUMMARY_RESULTS = ("PASS", "FAIL", "SKIPPED", "ROLLED_BACK")
SUMMARY_SECTIONS = ("## Summary", "## Metrics", "## Issues and follow-ups")
PLACEHOLDER = "_To be written by"

FEATURE_DIR_RE = re.compile(r"^(\d{3})-[a-z0-9][a-z0-9-]*$")


def repo_root(start: Path | None = None) -> Path:
    env = os.environ.get("FACTORY_ROOT")
    if env:
        return Path(env).resolve()
    p = (start or Path.cwd()).resolve()
    for cand in (p, *p.parents):
        if (cand / ".claude" / "factory.json").exists() or (cand / ".git").exists():
            return cand
    return p


def load_config(root: Path) -> dict:
    path = root / ".claude" / "factory.json"
    if path.exists():
        return json.loads(path.read_text())
    return {}


# ---------------------------------------------------------------- front-matter

def parse_front_matter(text: str) -> tuple[dict | None, int]:
    """Return (fields, body_start_line). Supports YAML-style '---' blocks and
    '# key: value' comment headers (for Gherkin files). Flat keys only."""
    lines = text.splitlines()
    fields: dict[str, str] = {}
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                return fields, i + 1
            m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
            if m:
                fields[m.group(1)] = _strip_value(m.group(2))
        return None, 0  # unterminated
    i = 0
    while i < len(lines):
        m = re.match(r"^#\s*([A-Za-z_][\w-]*):\s*(.*)$", lines[i])
        if not m:
            break
        fields[m.group(1)] = _strip_value(m.group(2))
        i += 1
    return (fields if fields else None), i


def _strip_value(v: str) -> str:
    v = re.sub(r"\s+#.*$", "", v).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def set_front_matter(text: str, updates: dict) -> str:
    """Update flat keys in an existing front-matter block, keeping layout."""
    lines = text.splitlines(keepends=True)
    yaml_style = bool(lines) and lines[0].strip() == "---"
    done = set()
    for i, line in enumerate(lines):
        if yaml_style:
            if i == 0:
                continue
            if line.strip() == "---":
                insert = [f"{k}: {v}\n" for k, v in updates.items() if k not in done]
                lines[i:i] = insert
                break
            m = re.match(r"^([A-Za-z_][\w-]*):", line)
        else:
            m = re.match(r"^#\s*([A-Za-z_][\w-]*):", line)
            if not m:
                break
        if m and m.group(1) in updates:
            k = m.group(1)
            prefix = "" if yaml_style else "# "
            lines[i] = f"{prefix}{k}: {updates[k]}\n"
            done.add(k)
    return "".join(lines)


# ---------------------------------------------------------------- text helpers

def strip_code(text: str, inline: bool = True) -> str:
    """Blank out fenced code blocks (and inline code spans if inline=True), keeping line count."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append("")
            continue
        out.append("" if fenced else (re.sub(r"`[^`]*`", "", line) if inline else line))
    return "\n".join(out)



def line_of(text: str, needle: str) -> int:
    for i, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return i
    return 1


# ---------------------------------------------------------------- requirements

@dataclass
class Requirement:
    id: str
    area: str
    line: int
    text: str

    @property
    def functional(self) -> bool:
        return self.area not in NON_FUNCTIONAL_AREAS

    @property
    def placeholder(self) -> bool:
        """Still the template text: REQ-XXX-… or an unreplaced <placeholder>."""
        return self.area == PLACEHOLDER_AREA or bool(re.search(r"<[a-z][^>]*>", re.sub(r"`[^`]*`", "", self.text)))


def parse_requirements(text: str) -> list[Requirement]:
    reqs: list[Requirement] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = REQ_DEF_RE.match(lines[i])
        if m:
            start = i
            body = [lines[i]]
            i += 1
            while i < len(lines) and lines[i].strip() and not lines[i].lstrip().startswith(("- ", "#")):
                body.append(lines[i])
                i += 1
            rid = m.group(1)
            reqs.append(Requirement(rid, rid.split("-")[1], start + 1, " ".join(b.strip() for b in body)))
            continue
        i += 1
    return reqs


def expand_refs(text: str, known: list[str]) -> set[str]:
    refs = {m.group(0) for m in REQ_ID_RE.finditer(text)}
    for m in REQ_WILDCARD_RE.finditer(text):
        refs |= {k for k in known if k.split("-")[1] == m.group(1)}
    return refs


# ---------------------------------------------------------------- gherkin

@dataclass
class Scenario:
    name: str
    line: int
    tags: list[str]

    @property
    def req_ids(self) -> list[str]:
        return [t[1:] for t in self.tags if t.startswith("@") and REQ_ID_RE.fullmatch(t[1:])]


def parse_feature(text: str) -> list[Scenario]:
    scenarios, pending = [], []
    for i, line in enumerate(text.splitlines(), start=1):
        s = line.strip()
        if s.startswith("@"):
            pending += s.split()
        elif re.match(r"^(Scenario|Scenario Outline|Scenario Template|Example):", s):
            scenarios.append(Scenario(s.split(":", 1)[1].strip(), i, pending))
            pending = []
        elif s.startswith(("Feature:", "Rule:", "Background:")):
            pending = []
    return scenarios


# ---------------------------------------------------------------- tasks

TASK_RE = re.compile(r"^- \[( |x|X)\] \*\*(T\d+)\s*:\s*(.*?)\*\*(.*)$")


@dataclass
class Task:
    id: str
    title: str
    done: bool
    line: int
    refs_text: str
    track: str = ""
    files: list[str] = field(default_factory=list)
    depends: list[str] = field(default_factory=list)
    done_when: str = ""
    flags: list[str] = field(default_factory=list)
    has: set = field(default_factory=set)


def parse_tasks(text: str) -> list[Task]:
    tasks: list[Task] = []
    cur: Task | None = None
    for i, line in enumerate(text.splitlines(), start=1):
        m = TASK_RE.match(line)
        if m:
            cur = Task(m.group(2), m.group(3).strip(), m.group(1) != " ", i, m.group(4))
            tasks.append(cur)
            continue
        if cur is None:
            continue
        m = re.match(r"^\s+-\s+(Track|Files|Depends on|Done when|Flags)\s*:\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            cur.has.add(key)
            if key == "Track":
                cur.track = val.lower()
            elif key == "Files":
                cur.files = [f.strip().strip("`") for f in val.split(",") if f.strip()]
            elif key == "Depends on":
                cur.depends = [] if val.lower() in ("none", "-", "") else re.findall(r"T\d+", val)
            elif key == "Done when":
                cur.done_when = val
            elif key == "Flags":
                cur.flags = [f.strip() for f in val.split(",") if f.strip()]
    return tasks


def files_overlap(a: list[str], b: list[str]) -> bool:
    for x in a:
        for y in b:
            xs, ys = x.rstrip("/"), y.rstrip("/")
            if xs == ys or xs.startswith(ys + "/") or ys.startswith(xs + "/"):
                return True
    return False


# ---------------------------------------------------------------- features

def feature_dirs(root: Path) -> list[Path]:
    specs = root / "specs"
    if not specs.is_dir():
        return []
    return sorted(p for p in specs.iterdir() if p.is_dir() and FEATURE_DIR_RE.match(p.name))


def revised_requirements(root: Path, d: Path) -> list:
    """Requirements of earlier features whose `revised:` names feature `d` (REQ-SPEC-010)."""
    out = []
    for other in feature_dirs(root):
        p = other / "requirements.md"
        if other.resolve() == d.resolve() or not p.exists():
            continue
        fm, _ = parse_front_matter(p.read_text())
        if d.name in str((fm or {}).get("revised", "")):
            out += parse_requirements(p.read_text())
    return out


def phase_num(phase: str) -> int:
    m = re.match(r"^P(\d{1,2})$", phase.strip())
    if not m:
        raise ValueError(f"bad phase id: {phase}")
    return int(m.group(1))


def phase_summaries(dirpath: Path) -> dict[int, Path]:
    out: dict[int, Path] = {}
    d = dirpath / "phases" if (dirpath / "phases").is_dir() else dirpath
    for p in sorted(d.glob("P*.md")):
        m = re.match(r"^P(\d{2})-", p.name)
        if m:
            out[int(m.group(1))] = p
    return out


def git(root: Path, *args: str, check: bool = False) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=check)
        return r.stdout if r.returncode == 0 else ""
    except FileNotFoundError:
        return ""


def slugify(text: str, max_words: int = 5) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    stop = {"a", "an", "the", "to", "of", "for", "and", "by", "with", "in", "on", "add"}
    kept = [w for w in words if w not in stop] or words
    return "-".join(kept[:max_words]) or "feature"


# ---------------------------------------------------------------- deployment spec

DEPLOYMENT_SPEC = Path("docs/deployment/deployment.md")
SECRET_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")


def extract_toml(text: str) -> tuple[str | None, int]:
    """Return the first ```toml fenced block and its starting line."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower() == "```toml":
            body = []
            for j in range(i + 1, len(lines)):
                if lines[j].strip().startswith("```"):
                    return "\n".join(body), i + 2
                body.append(lines[j])
            return None, i + 1
    return None, 0


def load_deployment(path: Path) -> dict:
    import tomllib
    text = path.read_text()
    block, _ = extract_toml(text)
    if block is None:
        raise ValueError(f"{path}: no ```toml block found")
    return tomllib.loads(block)


def deployment_problems(cfg: dict) -> list[str]:
    """Validate the deployment contract (REQ-DSP-002). Returns messages."""
    errs: list[str] = []
    rel = cfg.get("release", {})
    if rel.get("trigger") not in ("manual", "merge"):
        errs.append("release.trigger must be 'manual' or 'merge'")
    for sect in ("build", "scan", "promote"):
        if not str(cfg.get(sect, {}).get("command", "")).strip():
            errs.append(f"{sect}.command is required")
    if not cfg.get("build", {}).get("registry"):
        errs.append("build.registry is required")
    if not cfg.get("build", {}).get("artifact_type"):
        errs.append("build.artifact_type is required")
    envs = cfg.get("environments", [])
    if len(envs) < 2:
        errs.append("at least one non-production environment and one production environment are required")
    names = [e.get("name", "") for e in envs]
    if len(set(names)) != len(names):
        errs.append("environment names must be unique")
    prods = [e for e in envs if e.get("production")]
    if len(prods) != 1:
        errs.append("exactly one environment must have production = true")
    elif envs and not envs[-1].get("production"):
        errs.append("the production environment must be the last environment")
    for e in envs:
        n = e.get("name") or "<unnamed>"
        if not re.match(r"^[a-z][a-z0-9-]*$", n):
            errs.append(f"environment name '{n}' must be lowercase letters, digits and dashes")
        need = ["deploy", "health", "rollback"] + (["smoke"] if e.get("production") else ["tests"])
        for k in need:
            if not str(e.get(k, "")).strip():
                errs.append(f"environment '{n}': '{k}' is required")
    for name in all_secrets(cfg):
        if not SECRET_NAME_RE.match(name):
            errs.append(f"secret name '{name}' must match {SECRET_NAME_RE.pattern}")
    return errs


def all_secrets(cfg: dict, env: str | None = None) -> list[str]:
    out: list[str] = []
    for sect in ("build", "scan", "promote"):
        out += cfg.get(sect, {}).get("secrets", [])
    for e in cfg.get("environments", []):
        if env is None or e.get("name") == env:
            out += e.get("secrets", [])
    seen, uniq = set(), []
    for s in out:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq


# ---------------------------------------------------------------- autopilot (rev 4, design §13)

def glob_re(pat: str) -> re.Pattern:
    """Glob to regex: `**/` = any directories (incl. none), `*` = one segment."""
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**/", i):
            out += "(?:.*/)?"; i += 3
        elif pat.startswith("**", i):
            out += ".*"; i += 2
        elif pat[i] == "*":
            out += "[^/]*"; i += 1
        elif pat[i] == "?":
            out += "[^/]"; i += 1
        else:
            out += re.escape(pat[i]); i += 1
    return re.compile(f"^{out}$")


def glob_match(path: str, patterns: list[str]) -> str | None:
    for p in patterns:
        if glob_re(p).match(path):
            return p
    return None


AUTOPILOT_DEFAULTS: dict = {
    "fix_attempts": 2,
    "merge_method": "squash",
    "budget_usd": {"per_run": 20, "per_feature": 60, "per_month": 500},
    "risk": {
        "paths": {
            "migrations": ["**/migrations/**", "**/migrate/**", "**/*.sql", "db/**", "prisma/schema.prisma"],
            "auth": ["**/auth/**", "**/authn/**", "**/authz/**", "**/security/**", "**/session*", "**/login*", "**/oauth*"],
            "payments": ["**/payment*/**", "**/billing/**", "**/checkout/**", "**/stripe*"],
            "secrets": ["**/secrets/**", "**/*secret*", "**/.env*", "**/credentials*", "**/*.pem", "**/*.key"],
            "deployment": ["docs/deployment/**", "Dockerfile", "**/Dockerfile", "infra/**", "terraform/**", "k8s/**", "helm/**"],
            "factory": [".claude/**", ".github/**", "templates/**", "scripts/factory_*.py", "scripts/spec_lint.py",
                        "scripts/phase_summary.py", "scripts/traceability.py", "scripts/dspec.py", "scripts/ci_phase.py",
                        "scripts/next_version.py", "scripts/release_report.py", "scripts/risk_check.py",
                        "scripts/alert.py", "scripts/cost_ledger.py", "scripts/autopilot.py"],
        },
        "manifests": ["**/package.json", "**/package-lock.json", "**/yarn.lock", "**/pnpm-lock.yaml",
                      "**/requirements*.txt", "**/pyproject.toml", "**/poetry.lock", "**/uv.lock", "**/Pipfile*",
                      "**/go.mod", "**/go.sum", "**/pom.xml", "**/build.gradle*", "**/Cargo.toml", "**/Cargo.lock",
                      "**/Gemfile*", "**/composer.json", "**/*.csproj"],
        "labels": ["risk:high"],
        "task_flag": "risky",
    },
}


def autopilot_config(cfg: dict) -> dict:
    """factory.json `autopilot` merged over the defaults (one level deep for dicts)."""
    user = cfg.get("autopilot", {}) or {}
    out = json.loads(json.dumps(AUTOPILOT_DEFAULTS))
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            for k2, v2 in v.items():
                out[k][k2] = v2
        else:
            out[k] = v
    return out


CRITIC_HEAD_RE = re.compile(r"^## Gate ([12]) attempt (\d+)\s*$", re.M)
CRITIC_VERDICTS = ("PASS", "QUESTIONS", "FAIL")
BLOCKING_CATEGORIES = ("behaviour", "testability", "safety")  # REQ-AUTO-018


@dataclass
class CriticReview:
    gate: int
    attempt: int
    verdict: str | None
    questions: list[str] = field(default_factory=list)
    blocking: list[str] = field(default_factory=list)
    risks: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # demoted BLOCKING findings
    critic_verdict: str | None = None  # the critic's own VERDICT line


def parse_critic(text: str, gate: int) -> CriticReview | None:
    """Latest `## Gate N attempt M` section of review-spec.md for `gate`."""
    heads = list(CRITIC_HEAD_RE.finditer(text))
    latest = None
    for i, m in enumerate(heads):
        if int(m.group(1)) != gate:
            continue
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        latest = (m, text[m.end():end])
    if latest is None:
        return None
    m, body = latest
    verdicts = re.findall(r"^VERDICT: (\S+)\s*$", body, re.M)
    raw = verdicts[-1] if verdicts else None
    rv = CriticReview(gate, int(m.group(2)), None, critic_verdict=raw)
    for line in body.splitlines():
        s = re.match(r"^\s*-\s+(QUESTION|BLOCKING|RISK):\s*(.*)$", line)
        if not s:
            continue
        kind, val = s.group(1), s.group(2).strip()
        if kind == "QUESTION":
            rv.questions.append(val)
        elif kind == "BLOCKING":
            cat, _, why = val.partition(":")
            if cat.strip().lower() in BLOCKING_CATEGORIES and why.strip():
                rv.blocking.append(val)
            else:
                rv.notes.append(val)  # not behaviour/testability/safety: a note
        else:
            cat, _, why = val.partition(":")
            rv.risks.append((cat.strip() or "unspecified", why.strip()))
    # REQ-AUTO-018: the script, not the critic, derives the verdict from the findings.
    if raw is not None:
        rv.verdict = "QUESTIONS" if rv.questions else "FAIL" if rv.blocking else "PASS"
    return rv


# ---------------------------------------------------------------- uniform projects (REQ-UNI-*)
LOCK_PATH = Path(".claude/factory.lock.json")
CLAUDE_BLOCK_TEMPLATE = Path("templates/claude-factory.md")
BLOCK_BEGIN = "<!-- factory:begin"
BLOCK_END = "<!-- factory:end -->"
# Factory paths copied unchanged into every project (git-tracked files only).
MANAGED_GLOBS = ["scripts/*.py", ".claude/agents/**", ".claude/skills/**", ".claude/hooks/**", "templates/**"]
# Factory files copied to another path in the project.
MANAGED_RENAMES = {"docs/factory-rules.md": ".claude/factory/rules.md",
                   ".claude/settings.json": ".claude/factory/settings.json"}
# Project directories where only managed files may exist (no project additions).
CLOSED_DIRS = [".claude/agents", ".claude/skills", ".claude/hooks", ".claude/factory"]


def sha256(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def managed_files(factory: Path) -> dict[str, str]:
    """{project path: factory path} for the managed set of a factory checkout (REQ-UNI-001)."""
    tracked = git(factory, "ls-files").splitlines()
    out = {f: f for f in tracked if glob_match(f, MANAGED_GLOBS)}
    for src, dst in MANAGED_RENAMES.items():
        if src in tracked:
            out[dst] = src
    return dict(sorted(out.items()))


def claude_block(text: str) -> str | None:
    """The managed factory block of a CLAUDE.md (markers included), or None."""
    i = text.find(BLOCK_BEGIN)
    j = text.find(BLOCK_END, i if i >= 0 else 0)
    if i < 0 or j < 0:
        return None
    return text[i:j + len(BLOCK_END)]


def put_claude_block(text: str, block: str) -> str:
    """Replace the managed block, or append it, keeping the project's own text."""
    block = block.strip("\n")
    old = claude_block(text)
    if old is not None:
        return text.replace(old, block, 1)
    return (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"


def merge_settings(project: dict, factory: dict) -> dict:
    """Project settings keep their allow rules; factory hooks replace theirs; deny/ask are unioned."""
    out = dict(project)
    perms = dict(project.get("permissions", {}))
    fperms = factory.get("permissions", {})
    for k in ("allow", "ask", "deny"):
        merged = list(perms.get(k, []))
        merged += [r for r in fperms.get(k, []) if r not in merged]
        if merged:
            perms[k] = merged
    out["permissions"] = perms
    if "hooks" in factory:
        out["hooks"] = factory["hooks"]
    return out


# ---------------------------------------------------------------- owner questions (REQ-AUTO-019)
QUESTIONS_HEADING = re.compile(r"^#{2,3}\s+(?:\d+\.\s*)?(?:Open questions|Questions for the owner)\s*$", re.I)
NO_QUESTION = re.compile(r"^(?:none|n/?a|no open questions|nothing)\W*$", re.I)


def owner_questions(text: str) -> list[str]:
    """Unanswered owner questions: the list items under "Open questions" or "Questions for the owner",
    up to the next heading; "none" means none. Answered ones belong under "Decisions"."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    out, inside = [], False
    for line in text.splitlines():
        s = line.strip()
        if QUESTIONS_HEADING.match(s):
            inside = True
            continue
        if inside and s.startswith("#"):
            inside = False
        if inside and re.match(r"^(?:[-*]|\d+[.)])\s+", s):
            item = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", s).strip()
            if item and not NO_QUESTION.match(item.strip("*_ ")):
                out.append(item)
    return out

