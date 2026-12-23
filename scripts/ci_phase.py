#!/usr/bin/env python3
"""Run one CI phase step and record its facts (REQ-SUM-001/002/005, REQ-TEX-004).

  ci_phase.py --phase P10 --dir P10-deploy-staging --name "Pre-prod deploy (staging)" \
      --owner deploy --scope "release v1.4.0" [--input DIGEST] [--pass-result PASS] \
      --run "python3 scripts/dspec.py run deploy --env staging"

Runs the command with bash (FACTORY_PHASE_DIR points at .factory/out/<dir>), tees
the log to <dir>/log.txt, writes <dir>/facts.json with the result decided by the
exit code, appends a row to the GitHub job summary, and exits with the command's status.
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
from phase_summary import default_link, now  # noqa: E402

MAX_LOG = 200_000


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--phase", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--owner", required=True)
    ap.add_argument("--scope", required=True)
    ap.add_argument("--input", default="")
    ap.add_argument("--gate", default="auto")
    ap.add_argument("--pass-result", default="PASS", choices=fl.SUMMARY_RESULTS)
    ap.add_argument("--out", default=".factory/out")
    ap.add_argument("--run", required=True)
    a = ap.parse_args(argv)

    d = Path(a.out) / a.dir
    d.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["FACTORY_PHASE_DIR"] = str(d.resolve())
    started = now()
    proc = subprocess.Popen(["bash", "-euo", "pipefail", "-c", a.run], stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=env, text=True)
    log = []
    size = 0
    for line in proc.stdout:
        sys.stdout.write(line)
        if size < MAX_LOG:
            log.append(line)
            size += len(line)
    rc = proc.wait()
    (d / "log.txt").write_text("".join(log) + ("\n[log truncated]\n" if size >= MAX_LOG else ""))
    result = a.pass_result if rc == 0 else "FAIL"
    facts = {"phase": f"P{fl.phase_num(a.phase)}", "name": a.name, "scope": a.scope, "owner": a.owner,
             "result": result, "started": started, "finished": now(),
             "input": a.input or env.get("FACTORY_DIGEST") or env.get("GITHUB_SHA", ""),
             "gate": a.gate, "link": default_link(), "metrics": {"exit_code": str(rc)}}
    (d / "facts.json").write_text(json.dumps(facts, indent=2))
    gs = os.environ.get("GITHUB_STEP_SUMMARY")
    if gs:
        with open(gs, "a") as f:
            f.write(f"| {facts['phase']} | {a.name} | **{result}** | {facts['started']} → {facts['finished']} |\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
