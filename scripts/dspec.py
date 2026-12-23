#!/usr/bin/env python3
"""Read and execute the project's deployment spec (docs/deployment/deployment.md).

  dspec.py validate                      exit 1 on contract problems (REQ-DSP-002)
  dspec.py get build.registry            print one value (dotted key; environments.<name>.<key>)
  dspec.py envs [--nonprod|--prod]       JSON list of environment names in spec order
  dspec.py secrets [--env NAME]          JSON list of secret names
  dspec.py run STEP [--env NAME]         run a command from the spec; exit with its status

STEP is one of: build, scan, promote (release-level) or deploy, health, tests,
smoke, rollback (per environment). Commands get FACTORY_DIGEST, FACTORY_VERSION,
FACTORY_REGISTRY, FACTORY_ENV, FACTORY_ENV_URL, FACTORY_DIGEST_FILE in their environment.
Commands are read at run time, so editing them needs no workflow change.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402

RELEASE_STEPS = ("build", "scan", "promote")
ENV_STEPS = ("deploy", "health", "tests", "smoke", "rollback")


def load(root: Path, spec: str | None) -> tuple[dict, Path]:
    path = Path(spec) if spec else root / fl.DEPLOYMENT_SPEC
    if not path.exists():
        raise SystemExit(f"deployment spec not found: {path} (REQ-DSP-005: run /factory-setup)")
    return fl.load_deployment(path), path


def env_of(cfg: dict, name: str) -> dict:
    for e in cfg.get("environments", []):
        if e.get("name") == name:
            return e
    raise SystemExit(f"environment '{name}' is not defined in the deployment spec (REQ-DSP-004)")


def get(cfg: dict, key: str):
    parts = key.split(".")
    if parts[0] == "environments" and len(parts) >= 2:
        cur = env_of(cfg, parts[1])
        parts = parts[2:]
    else:
        cur = cfg
    for p in parts:
        if not isinstance(cur, dict) or p not in cur:
            raise SystemExit(f"key not found: {key}")
        cur = cur[p]
    return cur


def run(root: Path, cfg: dict, step: str, env_name: str | None, require_approved: bool, path: Path) -> int:
    if require_approved:
        fm, _ = fl.parse_front_matter(path.read_text())
        if (fm or {}).get("status") not in fl.APPROVED_OR_LATER:
            print("deployment spec is not approved (REQ-DSP-003)", file=sys.stderr)
            return 2
    env = os.environ.copy()
    out_dir = root / ".factory" / "out"
    env.setdefault("FACTORY_DIGEST_FILE", str(out_dir / "digest"))
    env.setdefault("FACTORY_REGISTRY", str(cfg.get("build", {}).get("registry", "")))
    digest_file = Path(env["FACTORY_DIGEST_FILE"])
    if "FACTORY_DIGEST" not in env and digest_file.exists():
        env["FACTORY_DIGEST"] = digest_file.read_text().strip()
    if step in RELEASE_STEPS:
        cmd = cfg.get(step, {}).get("command")
        if step == "build":
            digest_file.parent.mkdir(parents=True, exist_ok=True)
    elif step in ENV_STEPS:
        if not env_name:
            raise SystemExit(f"step '{step}' needs --env")
        e = env_of(cfg, env_name)
        cmd = e.get(step)
        env["FACTORY_ENV"] = env_name
        env["FACTORY_ENV_URL"] = e.get("url", "")
    else:
        raise SystemExit(f"unknown step '{step}'")
    if not cmd:
        raise SystemExit(f"no command for step '{step}'" + (f" in environment '{env_name}'" if env_name else ""))
    print(f"[dspec] {step}{' @' + env_name if env_name else ''}: {cmd}", file=sys.stderr)
    rc = subprocess.run(["bash", "-euo", "pipefail", "-c", cmd], cwd=root, env=env).returncode
    if step == "build" and rc == 0 and not (digest_file.exists() and digest_file.read_text().strip()):
        print(f"build succeeded but wrote no digest to {digest_file} (REQ-BLD-002)", file=sys.stderr)
        return 3
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--spec")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    g = sub.add_parser("get"); g.add_argument("key")
    e = sub.add_parser("envs"); grp = e.add_mutually_exclusive_group()
    grp.add_argument("--nonprod", action="store_true"); grp.add_argument("--prod", action="store_true")
    s = sub.add_parser("secrets"); s.add_argument("--env")
    r = sub.add_parser("run"); r.add_argument("step"); r.add_argument("--env")
    r.add_argument("--allow-draft", action="store_true", help="skip the approval check (local testing)")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    cfg, path = load(root, a.spec)

    if a.cmd == "validate":
        probs = fl.deployment_problems(cfg)
        for p in probs:
            print(p)
        return 1 if probs else 0
    if a.cmd == "get":
        v = get(cfg, a.key)
        print(v if isinstance(v, str) else json.dumps(v))
    elif a.cmd == "envs":
        envs = cfg.get("environments", [])
        if a.nonprod:
            envs = [x for x in envs if not x.get("production")]
        elif a.prod:
            envs = [x for x in envs if x.get("production")]
        print(json.dumps([x["name"] for x in envs]))
    elif a.cmd == "secrets":
        print(json.dumps(fl.all_secrets(cfg, a.env)))
    elif a.cmd == "run":
        return run(root, cfg, a.step, a.env, not a.allow_draft, path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
