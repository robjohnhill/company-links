#!/usr/bin/env python3
"""PostToolUse hook: run spec lint on spec writes and feed errors back (REQ-LNT-002).

Only problems in the file just written are reported, so drafting a spec file by
file is not interrupted by coverage errors that belong to files not yet written.
Exit 2 sends stderr back to the agent that made the edit.
"""
import json
import subprocess
import sys
from pathlib import Path

WATCH = ("specs/", "docs/architecture/", "docs/deployment/", ".github/workflows/factory-release.yml")


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    raw = (data.get("tool_input") or {}).get("file_path")
    if not raw:
        return 0
    p = Path(raw)
    if not p.is_absolute():
        p = Path(data.get("cwd") or ".") / p
    p = p.resolve()
    root = next((c for c in (p.parent, *p.parents) if (c / ".claude" / "factory.json").exists()), None)
    if root is None:
        return 0
    rel = p.relative_to(root).as_posix()
    if not rel.startswith(WATCH):
        return 0
    r = subprocess.run([sys.executable, str(root / "scripts" / "spec_lint.py"), "--root", str(root), rel],
                       capture_output=True, text=True)
    mine = [ln for ln in r.stdout.splitlines() if ln.startswith(rel + ":")]
    if rel.startswith("docs/deployment/") or rel.startswith(".github/"):
        mine = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if not mine:
        return 0
    print("Spec lint found problems in the file you just wrote. Fix them before finishing:\n"
          + "\n".join(mine[:40]), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
