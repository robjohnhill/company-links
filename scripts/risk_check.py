#!/usr/bin/env python3
"""Risk check for autopilot (REQ-AUTO-008). Prints JSON {"risky", "reasons"}.

  risk_check.py --diff origin/main            files changed on this branch
  risk_check.py --since v1.4.0                files changed since a tag (a release)
  risk_check.py --files a.py b.sql            explicit files
  risk_check.py --feature specs/002-x         + task `risky` flags and critic RISK findings
  risk_check.py --labels risk:high,foo        + issue/PR labels
  --exit-code                                 exit 1 when risky
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402


def check(files: list[str], cfg: dict, feature: Path | None = None,
          labels: list[str] | None = None) -> dict:
    ap = fl.autopilot_config(cfg)
    risk = ap["risk"]
    reasons: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(rule: str, detail: str) -> None:
        if (rule, detail) not in seen:
            seen.add((rule, detail))
            reasons.append({"rule": rule, "detail": detail})

    for f in sorted(set(files)):
        for cat, pats in risk.get("paths", {}).items():
            p = fl.glob_match(f, pats)
            if p:
                add(cat, f"{f} matches {p}")
        p = fl.glob_match(f, risk.get("manifests", []))
        if p:
            add("dependencies", f"{f} is a dependency manifest")

    for lab in labels or []:
        if lab in risk.get("labels", []):
            add("label", f"label {lab}")

    if feature is not None:
        tp = feature / "tasks.md"
        flag = risk.get("task_flag", "risky")
        if tp.exists():
            for t in fl.parse_tasks(tp.read_text()):
                if flag in t.flags:
                    add("task-flag", f"{t.id} is flagged {flag}")
        rp = feature / "review-spec.md"
        if rp.exists():
            text = rp.read_text()
            for gate in (1, 2):
                rv = fl.parse_critic(text, gate)
                for cat, why in (rv.risks if rv else []):
                    add("critic", f"Gate {gate}: {cat}: {why}".rstrip(": "))
    return {"risky": bool(reasons), "reasons": reasons}


def changed_files(root: Path, diff: str | None, since: str | None) -> list[str]:
    files: list[str] = []
    if diff:
        files += fl.git(root, "diff", "--name-only", f"{diff}...HEAD").split()
    if since is not None:
        rng = f"{since}..HEAD" if since else "HEAD"
        files += fl.git(root, "log", "--format=", "--name-only", rng).split()
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--diff")
    ap.add_argument("--since", nargs="?", const="")
    ap.add_argument("--files", nargs="*", default=[])
    ap.add_argument("--feature")
    ap.add_argument("--labels", default="")
    ap.add_argument("--exit-code", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    files = list(a.files) + changed_files(root, a.diff, a.since)
    feature = (root / a.feature) if a.feature else None
    labels = [x.strip() for x in a.labels.split(",") if x.strip()]
    out = check(files, fl.load_config(root), feature, labels)
    print(json.dumps(out, indent=2))
    return 1 if (a.exit_code and out["risky"]) else 0


if __name__ == "__main__":
    sys.exit(main())
