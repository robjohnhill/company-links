#!/usr/bin/env python3
"""PreToolUse hook: block writes outside an agent's allowed paths (REQ-SAF-001).

Declared in each agent's front-matter as:  python3 .../path_guard.py <agent-name>
Reads the hook JSON on stdin. Exit 2 (stderr goes back to the agent) blocks the write.
Policy: .claude/factory.json "paths". "_all" patterns are always allowed, then
"deny" wins over "allow". {steps} and {extra} expand from "acceptance".
"""
import json
import re
import sys
from pathlib import Path


def glob_re(pat: str) -> re.Pattern:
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


def expand(patterns, acc):
    res = []
    for p in patterns:
        if p == "{extra}":
            res += acc.get("extra_paths", [])
        else:
            res.append(p.replace("{steps}", acc.get("steps_dir", "features/step_definitions").rstrip("/")))
    return res


def find_root(path: Path) -> Path | None:
    for cand in (path.parent, *path.parents):
        if (cand / ".claude" / "factory.json").exists():
            return cand
    return None


def decide(agent: str, rel: str, cfg: dict) -> tuple[bool, str]:
    paths, acc = cfg.get("paths", {}), cfg.get("acceptance", {})
    if any(glob_re(p).match(rel) for p in expand(paths.get("_all", []), acc)):
        return True, "always allowed"
    pol = paths.get(agent)
    if pol is None:
        return False, f"no path policy for agent '{agent}'"
    for p in expand(pol.get("deny", []), acc):
        if glob_re(p).match(rel):
            return False, f"'{rel}' matches deny pattern '{p}'"
    for p in expand(pol.get("allow", []), acc):
        if glob_re(p).match(rel):
            return True, f"matches '{p}'"
    return False, f"'{rel}' is outside the allowed paths {expand(pol.get('allow', []), acc)}"


def main() -> int:
    agent = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    ti = data.get("tool_input", {}) or {}
    raw = ti.get("file_path") or ti.get("notebook_path")
    if not raw:
        return 0
    p = Path(raw)
    if not p.is_absolute():
        p = Path(data.get("cwd") or ".") / p
    p = p.resolve()
    root = find_root(p)
    if root is None:
        print(f"[path-guard:{agent}] blocked: {p} is outside the project", file=sys.stderr)
        return 2
    cfg = json.loads((root / ".claude" / "factory.json").read_text())
    rel = p.relative_to(root).as_posix()
    ok, why = decide(agent, rel, cfg)
    if ok:
        return 0
    print(f"[path-guard:{agent}] blocked: {why}. This agent may not write there "
          f"(REQ-SAF-001). If the change is needed, report it instead.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
