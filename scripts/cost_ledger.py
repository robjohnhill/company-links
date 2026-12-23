#!/usr/bin/env python3
"""Budgets for headless Claude runs (REQ-AUTO-015). Prints JSON.

  cost_ledger.py budget --feature specs/002-x [--no-month]
      -> {"allowed_usd": 5.0, ...}; exit 3 when a budget is exhausted
  cost_ledger.py record --feature specs/002-x --result-json claude.json [--run ID] [--no-month]
      adds the run's total_cost_usd to the feature and month ledgers

Feature ledger: <feature>/phases/cost.json (committed with the feature).
Month ledger:   repository variable FACTORY_SPEND = {"month": "YYYY-MM", "usd": N},
                read and written with `gh variable` (needs FACTORY_BOT_TOKEN as GH_TOKEN).
Budgets: .claude/factory.json autopilot.budget_usd {per_run, per_feature, per_month}.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402

EXHAUSTED_EXIT = 3
MIN_RUN_USD = 0.5          # below this a run cannot do useful work
VAR = "FACTORY_SPEND"


def this_month(now: dt.datetime | None = None) -> str:
    return (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m")


def feature_spent(d: Path) -> float:
    p = d / "phases" / "cost.json"
    if not p.exists():
        return 0.0
    return float(json.loads(p.read_text()).get("total_usd", 0.0))


def month_spent(raw: str | None, month: str) -> float:
    if not raw:
        return 0.0
    try:
        v = json.loads(raw)
    except json.JSONDecodeError:
        return 0.0
    return float(v.get("usd", 0.0)) if v.get("month") == month else 0.0


def allowed(budget: dict, feature_usd: float, month_usd: float | None) -> dict:
    per_run = float(budget.get("per_run", 20))
    rem_feature = float(budget.get("per_feature", 60)) - feature_usd
    rem_month = None if month_usd is None else float(budget.get("per_month", 500)) - month_usd
    cands = {"per_run": per_run, "feature_remaining": rem_feature}
    if rem_month is not None:
        cands["month_remaining"] = rem_month
    limit_by = min(cands, key=cands.get)
    amount = round(max(0.0, cands[limit_by]), 2)
    return {"allowed_usd": amount, "limited_by": limit_by, "feature_spent": round(feature_usd, 4),
            "month_spent": None if month_usd is None else round(month_usd, 4),
            "exhausted": amount < MIN_RUN_USD}


def gh_var_get() -> str | None:
    r = subprocess.run(["gh", "variable", "get", VAR], capture_output=True, text=True)
    if r.returncode != 0:
        if "not found" in (r.stderr or "").lower():
            return ""
        raise RuntimeError(f"cannot read repository variable {VAR}: {r.stderr.strip()}")
    return r.stdout.strip()


def gh_var_set(value: str) -> None:
    r = subprocess.run(["gh", "variable", "set", VAR, "--body", value], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"cannot write repository variable {VAR}: {r.stderr.strip()}")


def run_cost(result_json: Path) -> float:
    """total_cost_usd from `claude -p --output-format json` (last JSON object in the file)."""
    text = result_json.read_text().strip() if result_json.exists() else ""
    for line in reversed(text.splitlines() or [""]):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "total_cost_usd" in obj:
            return float(obj["total_cost_usd"])
    try:
        obj = json.loads(text)
        if isinstance(obj, list):
            obj = next((o for o in reversed(obj) if isinstance(o, dict) and "total_cost_usd" in o), {})
        return float(obj.get("total_cost_usd", 0.0))
    except (json.JSONDecodeError, AttributeError):
        return 0.0


def record_feature(d: Path, usd: float, run: str) -> float:
    p = d / "phases" / "cost.json"
    data = json.loads(p.read_text()) if p.exists() else {"runs": [], "total_usd": 0.0}
    data["runs"].append({"run": run, "usd": round(usd, 4),
                         "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    data["total_usd"] = round(sum(r["usd"] for r in data["runs"]), 4)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n")
    return data["total_usd"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("budget"); b.add_argument("--feature", required=True); b.add_argument("--no-month", action="store_true")
    r = sub.add_parser("record"); r.add_argument("--feature", required=True)
    r.add_argument("--result-json", required=True); r.add_argument("--run", default="local")
    r.add_argument("--no-month", action="store_true")
    r.add_argument("--month-only", action="store_true",
                   help="only add to the month ledger (factory_run.py already recorded each agent run)")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    d = root / a.feature
    budget = fl.autopilot_config(fl.load_config(root))["budget_usd"]
    month = this_month()

    if a.cmd == "budget":
        try:
            m = None if a.no_month else month_spent(gh_var_get(), month)
        except RuntimeError as e:
            # Fail closed: an unreadable month ledger is a problem worth an alert.
            print(json.dumps({"allowed_usd": 0, "exhausted": True, "error": str(e)}, indent=2))
            return EXHAUSTED_EXIT
        out = allowed(budget, feature_spent(d), m)
        print(json.dumps(out, indent=2))
        return EXHAUSTED_EXIT if out["exhausted"] else 0

    usd = run_cost(Path(a.result_json))
    total = feature_spent(d) if a.month_only else record_feature(d, usd, a.run)
    out = {"run_usd": usd, "feature_total_usd": total}
    if not a.no_month:
        try:
            spent = month_spent(gh_var_get(), month) + usd
            gh_var_set(json.dumps({"month": month, "usd": round(spent, 4)}))
            out["month_total_usd"] = round(spent, 4)
        except RuntimeError as e:
            print(f"::warning::{e}", file=sys.stderr)
            out["month_error"] = str(e)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
