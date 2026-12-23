#!/usr/bin/env python3
"""Run a project command from .claude/factory.json (unit, lint, typecheck, cucumber).

  factory_cmd.py unit        exit with the command's status; an empty command is a no-op (exit 0, warns)
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    root = fl.repo_root()
    cmd = fl.load_config(root).get("commands", {}).get(argv[0], "")
    if not cmd.strip():
        print(f"::warning::no '{argv[0]}' command configured in .claude/factory.json", file=sys.stderr)
        return 0
    print(f"[factory] {argv[0]}: {cmd}", file=sys.stderr)
    return subprocess.run(["bash", "-euo", "pipefail", "-c", cmd], cwd=root).returncode


if __name__ == "__main__":
    sys.exit(main())
