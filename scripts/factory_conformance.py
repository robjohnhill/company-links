#!/usr/bin/env python3
"""Check that a project still follows the factory it embeds (REQ-UNI-003, REQ-UNI-004).

  factory_conformance.py [--root DIR]

Fails (exit 1) when a managed file is missing or differs from .claude/factory.lock.json; an
agent, skill, hook or factory file not in the lock exists; the CLAUDE.md factory block differs
from templates/claude-factory.md; the settings lack the factory's hooks, deny or ask rules; or
the generated workflows are out of date. Technology-specific files (.claude/factory.json, the
deployment spec, specs, code, project scripts) are the project's own and are not checked here.
In the factory repo itself (no lock, docs/factory-rules.md present) it passes.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402


def problems(root: Path) -> list[str]:
    lock_path = root / fl.LOCK_PATH
    if not lock_path.exists():
        if (root / "docs" / "factory-rules.md").exists():
            return []  # the factory source repo
        return [f"{fl.LOCK_PATH} is missing: install the factory with factory_sync.py"]
    lock = json.loads(lock_path.read_text())
    files: dict[str, str] = lock.get("files", {})
    out: list[str] = []
    for path, digest in files.items():
        p = root / path
        if not p.is_file():
            out.append(f"{path}: managed file is missing")
        elif fl.sha256(p) != digest:
            out.append(f"{path}: differs from factory {lock.get('version', '?')[:12]}; "
                       "change it in the factory repo and sync")
    for d in fl.CLOSED_DIRS:
        base = root / d
        for p in sorted(base.rglob("*")) if base.is_dir() else []:
            rel = p.relative_to(root).as_posix()
            if p.is_file() and "__pycache__" not in p.parts and rel not in files:
                out.append(f"{rel}: not part of the factory; add it in the factory repo or remove it")

    tpl = root / fl.CLAUDE_BLOCK_TEMPLATE
    cm = root / "CLAUDE.md"
    block = fl.claude_block(cm.read_text()) if cm.exists() else None
    if tpl.exists() and block != tpl.read_text().strip("\n"):
        out.append("CLAUDE.md: the factory block is missing or edited; it must equal templates/claude-factory.md")

    fs_path = root / ".claude" / "factory" / "settings.json"
    sp = root / ".claude" / "settings.json"
    if fs_path.exists():
        fset = json.loads(fs_path.read_text())
        proj = json.loads(sp.read_text()) if sp.exists() else {}
        if proj.get("hooks") != fset.get("hooks"):
            out.append(".claude/settings.json: hooks differ from the factory's")
        for k in ("deny", "ask"):
            have = proj.get("permissions", {}).get(k, [])
            for rule in fset.get("permissions", {}).get(k, []):
                if rule not in have:
                    out.append(f".claude/settings.json: missing factory {k} rule {rule}")

    gen = root / "scripts" / "generate_workflows.py"
    if gen.exists() and (root / fl.DEPLOYMENT_SPEC).exists():
        r = subprocess.run([sys.executable, str(gen), "--root", str(root), "--check"],
                           capture_output=True, text=True, cwd=root)
        if r.returncode != 0:
            out.append(".github/workflows: out of date or edited; re-run scripts/generate_workflows.py "
                       f"({(r.stdout + r.stderr).strip().splitlines()[-1:] or ''})")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    found = problems(root)
    for p in found:
        print(f"CONFORMANCE: {p}")
    if not found:
        lock = root / fl.LOCK_PATH
        v = json.loads(lock.read_text()).get("version", "?")[:12] if lock.exists() else "factory source"
        print(f"factory conformance: clean ({v})")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
