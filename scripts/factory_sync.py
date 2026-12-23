#!/usr/bin/env python3
"""Install or update the factory in a project, from one factory version (REQ-UNI-001, REQ-UNI-002).

  factory_sync.py PROJECT [--factory DIR] [--allow-dirty] [--no-generate]

Run from (or point --factory at) a committed software-factory checkout. Copies the managed set
(factory scripts, agents, skills, hooks, templates, rules, guardrail settings) byte for byte,
removes managed files the factory dropped, writes the managed CLAUDE.md block, merges the
factory's hooks and deny/ask rules into the project's settings, writes .claude/factory.lock.json
and regenerates the workflows. Deliver the result as a PR in the project.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402


def factory_version(factory: Path) -> str:
    return fl.git(factory, "rev-parse", "HEAD").strip()


def factory_url(factory: Path) -> str:
    url = fl.git(factory, "remote", "get-url", "origin").strip()
    if url.startswith("git@github.com:"):
        url = "https://github.com/" + url[len("git@github.com:"):]
    return url.removesuffix(".git")


def sync(project: Path, factory: Path, allow_dirty: bool = False, generate: bool = True) -> dict:
    if (project.resolve() == factory.resolve()):
        raise SystemExit("factory_sync: the project is the factory itself")
    dirty = fl.git(factory, "status", "--porcelain").strip()
    if dirty and not allow_dirty:
        raise SystemExit("factory_sync: the factory checkout has uncommitted changes; commit them first "
                         "so every project gets one recorded version (REQ-UNI-002)")
    managed = fl.managed_files(factory)
    lock_path = project / fl.LOCK_PATH
    old = json.loads(lock_path.read_text()).get("files", {}) if lock_path.exists() else {}

    removed = []
    for path in sorted(set(old) - set(managed)):
        p = project / path
        if p.is_file():
            p.unlink()
            removed.append(path)
    changed = []
    for dst, src in managed.items():
        s, d = factory / src, project / dst
        if not d.exists() or d.read_bytes() != s.read_bytes():
            changed.append(dst)
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)
        shutil.copymode(s, d)

    block = (factory / fl.CLAUDE_BLOCK_TEMPLATE).read_text()
    cm = project / "CLAUDE.md"
    cm.write_text(fl.put_claude_block(cm.read_text() if cm.exists() else "", block))

    sp = project / ".claude" / "settings.json"
    proj = json.loads(sp.read_text()) if sp.exists() else {}
    fset = json.loads((factory / ".claude" / "settings.json").read_text())
    sp.write_text(json.dumps(fl.merge_settings(proj, fset), indent=2) + "\n")

    lock = {"_comment": "Written by scripts/factory_sync.py. Managed files must match these hashes "
                        "(scripts/factory_conformance.py, REQ-UNI-003).",
            "factory": factory_url(factory), "version": factory_version(factory) + ("-dirty" if dirty else ""),
            "files": {p: fl.sha256(project / p) for p in managed}}
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(json.dumps(lock, indent=2) + "\n")

    generated = False
    if generate and (project / fl.DEPLOYMENT_SPEC).exists():
        subprocess.run([sys.executable, str(project / "scripts" / "generate_workflows.py"),
                        "--root", str(project)], check=True, cwd=project,
                       stdout=subprocess.DEVNULL)
        generated = True
    return {"version": lock["version"], "changed": changed, "removed": removed, "generated": generated}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("--factory", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--allow-dirty", action="store_true", help="for tests only: records <sha>-dirty")
    ap.add_argument("--no-generate", action="store_true")
    a = ap.parse_args(argv)
    res = sync(Path(a.project).resolve(), Path(a.factory).resolve(), a.allow_dirty, not a.no_generate)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
