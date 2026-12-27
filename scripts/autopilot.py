#!/usr/bin/env python3
"""Autopilot driver for GitHub Actions (REQ-AUTO-002/006/007/010/012/017). Prints JSON.

  autopilot.py start  --event $GITHUB_EVENT_PATH --event-name $GITHUB_EVENT_NAME
      decide what the event means (new | resume | approve | clarify | ignore), set up the
      feature branch, and print {"action", "dir", "branch", "issue", "skill_args", "labels"}
  autopilot.py finish --issue N --dir specs/NNN-x [--run-url URL] [--result-json F]
      after the headless run: push; open the PR + auto-merge, or wait for a human, or alert
  autopilot.py fix-plan --branch factory/NNN-x
      PR number and next fix attempt for a failed PR run, or "exhausted"
  autopilot.py push --branch B [--message M]
      commit anything left and push with the bot token

Agents never run this script: it holds the bot token (GH_TOKEN) and pushes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402
import alert as alerts  # noqa: E402
import factory_state as fs  # noqa: E402
import risk_check  # noqa: E402

TRIGGER_LABEL = "factory"
WAIT_LABEL = "factory:needs-human"
FIX_LABEL = "factory:fix-{n}"
TRUSTED_ASSOC = ("OWNER", "MEMBER", "COLLABORATOR")
WRITE_PERMS = ("admin", "maintain", "write")
OUT = Path(".factory/out")

Gh = Callable[[list[str], str | None], str]


# ---------------------------------------------------------------- helpers

def sh(*args: str, check: bool = True, cwd: Path | None = None) -> str:
    r = subprocess.run(list(args), capture_output=True, text=True, cwd=cwd)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:3])} failed: {r.stderr.strip()}")
    return r.stdout


def has_write(gh: Gh, repo: str, user: str, owner: str = "") -> bool:
    """Write access via the API; the repository owner always qualifies.

    Some tokens (e.g. fine-grained PATs) cannot read collaborator permissions, so an
    API failure falls back to the owner check and is logged, never silently denied."""
    if user and owner and user.lower() == owner.lower():
        return True
    try:
        perm = gh(["api", f"repos/{repo}/collaborators/{user}/permission", "--jq", ".permission"], None).strip()
    except RuntimeError as e:
        print(f"::warning::cannot read {user}'s permission on {repo}: {e}", file=sys.stderr)
        return False
    return perm in WRITE_PERMS


def labels_of(issue: dict) -> list[str]:
    return [lb.get("name", "") for lb in issue.get("labels", []) or []]


def find_feature(root: Path, issue: int, base: str) -> dict | None:
    """Feature folder whose request.md says `issue: #N`, on a factory branch or the base."""
    needle = f"issue: #{issue}"
    refs = sh("git", "-C", str(root), "for-each-ref", "--format=%(refname:short)",
              "refs/remotes/origin/factory/", check=False).split()
    for ref in refs:                                   # git grep has no -x: anchor the pattern instead
        hits = sh("git", "-C", str(root), "grep", "-l", "-E", "-e", rf"^issue: #{issue}[[:space:]]*$", ref,
                  "--", "specs/*/request.md", check=False).split()
        for h in hits:
            m = re.search(r"specs/(\d{3}-[^/]+)/request\.md$", h)
            if m:
                return {"dir": f"specs/{m.group(1)}", "branch": ref.split("/", 1)[1], "merged": False}
    for p in sorted((root / "specs").glob("*/request.md")):
        if needle in p.read_text().splitlines():
            return {"dir": f"specs/{p.parent.name}", "branch": f"factory/{p.parent.name}", "merged": True}
    return None


# ---------------------------------------------------------------- decide (pure; unit-tested)

def decide(event_name: str, ev: dict, repo: str, gh: Gh,
           locate: Callable[[int], dict | None]) -> dict:
    """Map a GitHub event to an autopilot action (REQ-AUTO-002/007/017)."""
    def ignore(reason: str) -> dict:
        return {"action": "ignore", "reason": reason}

    issue = ev.get("issue") or {}
    if not issue or issue.get("pull_request"):
        return ignore("not an issue event")
    if (ev.get("repository") or {}).get("full_name", repo) != repo:
        return ignore("event from another repository")
    num = int(issue["number"])
    labels = labels_of(issue)
    owner = ((ev.get("repository") or {}).get("owner") or {}).get("login", "") or repo.split("/")[0]

    if event_name == "issues":
        if ev.get("action") != "labeled" or (ev.get("label") or {}).get("name") != TRIGGER_LABEL:
            return ignore("not the factory label")
        sender = (ev.get("sender") or {}).get("login", "")
        if not has_write(gh, repo, sender, owner):
            return ignore(f"{sender} has no write access")
        found = locate(num)
        if found and found["merged"]:
            return ignore(f"issue #{num} is already implemented in {found['dir']}")
        if found:
            return {"action": "resume", "issue": num, "labels": labels, **found}
        return {"action": "new", "issue": num, "labels": labels,
                "title": issue.get("title", "").strip(), "body": issue.get("body") or ""}

    if event_name == "issue_comment":
        if ev.get("action") != "created":
            return ignore("comment not created")
        if WAIT_LABEL not in labels:
            return ignore("issue is not waiting for a human")
        c = ev.get("comment") or {}
        user = (c.get("user") or {})
        if user.get("type") == "Bot":
            return ignore("comment from a bot")
        if c.get("author_association") not in TRUSTED_ASSOC or not has_write(gh, repo, user.get("login", ""), owner):
            return ignore(f"{user.get('login')} has no write access")
        found = locate(num)
        if not found or found["merged"]:
            return ignore(f"no open feature for issue #{num}")
        text = (c.get("body") or "").strip()
        base = {"issue": num, "labels": labels, "user": user["login"], **found}
        if text == "/approve":
            return {"action": "approve", **base}
        return {"action": "clarify", "comment": text, **base}

    return ignore(f"unhandled event {event_name}")


# ---------------------------------------------------------------- start

def request_text(issue: int, title: str, body: str) -> str:
    return f"# Request\n\nissue: #{issue}\n\n## {title}\n\n{body.strip()}\n"


def approve_waiting(root: Path, d: Path, user: str) -> dict:
    st = fs.cmd_status(root, d)
    gate = {"GATE1": 1, "GATE2": 2}.get(st["next"])
    if gate is None:
        return {"approved": [], "note": f"nothing waiting for approval (next {st['next']})"}
    asked = fs.open_questions(root, d, gate)
    if asked:  # REQ-AUTO-019: an unanswered question is answered by a comment, not approved past
        return {"approved": [], "note": "unanswered owner questions; reply with the answers", "questions": asked}
    done = []
    for p in fs.gate_files(root, d, gate):
        fs.cmd_approve(p.parent, p.name, user)
        done.append(str(p.relative_to(root)))
    if gate == 2:
        for p in fs.draft_adrs(root):
            p.write_text(fl.set_front_matter(p.read_text(), {"status": "approved", "approved_by": user}))
            done.append(str(p.relative_to(root)))
        dsp = root / fl.DEPLOYMENT_SPEC
        if fs.status_of(dsp) == "draft":
            dsp.write_text(fl.set_front_matter(dsp.read_text(), {"status": "approved", "approved_by": user}))
            done.append(str(fl.DEPLOYMENT_SPEC))
    w = d / "phases" / "gate-wait.json"
    if w.exists():
        w.unlink()
    return {"gate": gate, "approved": done, "by": user}


def git_commit(root: Path, msg: str, paths: tuple[str, ...] = ("specs", "docs")) -> bool:
    """Commit tracked changes plus new files under `paths` (never stray worktrees or outputs)."""
    sh("git", "-C", str(root), "add", "-u")
    existing = [p for p in paths if (root / p).exists()]
    if existing:
        sh("git", "-C", str(root), "add", "-A", "--", *existing)
    if not sh("git", "-C", str(root), "status", "--porcelain", check=False).strip():
        return False
    sh("git", "-C", str(root), "commit", "-q", "-m", msg)
    return True


def cmd_start(root: Path, event_name: str, ev: dict, repo: str, gh: Gh) -> dict:
    base = fl.load_config(root).get("base_branch", "main")
    res = decide(event_name, ev, repo, gh, lambda n: find_feature(root, n, base))
    act = res["action"]
    if act == "ignore":
        return res
    OUT.mkdir(parents=True, exist_ok=True)
    if act == "new":
        made = fs.cmd_new(root, res["title"] or f"Issue {res['issue']}", None)
        res.update(dir=made["dir"], branch=made["branch"])
        sh("git", "-C", str(root), "switch", "-q", "-c", res["branch"])
        (root / res["dir"] / "request.md").write_text(request_text(res["issue"], res["title"], res["body"]))
        git_commit(root, f"docs(spec): {made['id']} request from #{res['issue']}", ("specs",))
    else:
        sh("git", "-C", str(root), "switch", "-q", res["branch"])
    d = root / res["dir"]
    args = ["--autopilot", res["dir"]]
    if act == "approve":
        res["gate"] = approve_waiting(root, d, res["user"])
        git_commit(root, f"docs(spec): {d.name} gate approved by {res['user']} on #{res['issue']}")
    elif act == "clarify":
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        with (d / "request.md").open("a") as f:
            f.write(f"\n## Clarification from @{res['user']} ({stamp})\n\n{res['comment']}\n")
        fb = OUT / "feedback.md"
        fb.write_text(res["comment"] + "\n")
        args += ["--feedback-file", str(fb)]
        git_commit(root, f"docs(spec): {d.name} clarification from #{res['issue']}", ("specs",))
    if act in ("approve", "clarify"):
        try:
            gh(["issue", "edit", str(res["issue"]), "--remove-label", WAIT_LABEL], None)
        except RuntimeError:
            pass
    res["skill_args"] = " ".join(args)
    return res


# ---------------------------------------------------------------- finish

def push(root: Path, branch: str, repo: str) -> None:
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise RuntimeError("GH_TOKEN (FACTORY_BOT_TOKEN) is not set; cannot push")
    url = f"https://x-access-token:{token}@github.com/{repo}.git"
    r = subprocess.run(["git", "-C", str(root), "push", "-q", url, f"HEAD:refs/heads/{branch}"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("git push failed: " + r.stderr.replace(token, "***").strip())


def claude_error(path: Path | None = None) -> str | None:
    """The headless run's own error (e.g. an invalid API key), from --output-format json."""
    path = path or OUT / "claude.json"
    if not path.exists():
        return None
    try:
        d = json.loads(path.read_text() or "{}")
    except json.JSONDecodeError:
        return None
    if isinstance(d, dict) and d.get("is_error"):
        return f"Claude run failed after {d.get('num_turns', '?')} turn(s): {str(d.get('result', ''))[:2000]}"
    return None


def last_failure(d: Path) -> str:
    err = claude_error()
    if err:
        return err
    stop = OUT / "autopilot-stop.json"
    if stop.exists():
        try:
            s = json.loads(stop.read_text())
            return f"{s.get('phase', '?')}: {s.get('reason', '')}\n\n{s.get('detail', '')}".strip()
        except json.JSONDecodeError:
            pass
    for n, p in sorted(fl.phase_summaries(d).items(), reverse=True):
        fm, _ = fl.parse_front_matter(p.read_text())
        if (fm or {}).get("result") == "FAIL":
            return p.read_text()[:4000]
    return "The headless run ended without reaching the PR step and left no failure record."


def gate_comment(wait: dict, issue: int) -> str:
    lines = [f"**The factory is waiting for you at Gate {wait.get('gate')}.**", "", "Why:"]
    lines += [f"- {r}" for r in wait.get("reasons", [])]
    if wait.get("questions"):
        lines += ["", "Questions for you (answer them in a comment):"] + [f"- {q}" for q in wait["questions"]]
    lines += ["", "Reply on this issue to continue:",
              "- `/approve` approves the gate as it stands (your login is recorded as the approver);",
              "- any other comment is added to the request as a clarification and the phase re-runs."]
    return "\n".join(lines)


def cmd_finish(root: Path, issue: int, d: Path, repo: str, run_url: str, gh: Gh,
               labels: list[str] | None = None) -> dict:
    cfg = fl.load_config(root)
    ap = fl.autopilot_config(cfg)
    base = cfg.get("base_branch", "main")
    branch = f"factory/{d.name}"
    key = f"{d.name}"
    git_commit(root, f"chore(factory): {d.name} autopilot checkpoint")
    issue_url = f"https://github.com/{repo}/issues/{issue}"
    links = [run_url, issue_url]
    try:
        push(root, branch, repo)
    except RuntimeError as e:
        # Never fail silently: the work stays in the run's artifact, the human gets told.
        detail = str(e) + ("\n\n" + claude_error() if claude_error() else "")
        body = alerts.render_body(
            f"The autopilot could not push branch `{branch}` for issue #{issue}.", detail, "Nothing.",
            "Check that FACTORY_BOT_TOKEN is valid and has Contents: read and write on this repository, "
            f"then remove and re-add the `factory` label on #{issue}.", links)
        alerts.open_alert(gh, f"{d.name}/push", f"{d.name}: cannot push the feature branch", body,
                          os.environ.get("FACTORY_ALERT_WEBHOOK") or None)
        raise
    st = fs.cmd_status(root, d)

    wait = d / "phases" / "gate-wait.json"
    if st["next"] in ("GATE1", "GATE2") and wait.exists():
        w = json.loads(wait.read_text())
        gh(["issue", "comment", str(issue), "--body-file", "-"], gate_comment(w, issue))
        gh(["issue", "edit", str(issue), "--add-label", WAIT_LABEL], None)
        return {"outcome": "waiting", "gate": w.get("gate"), "reasons": w.get("reasons")}

    if st["next"] == "PR":
        risk = risk_check.check(
            sh("git", "-C", str(root), "diff", "--name-only", f"origin/{base}...HEAD", check=False).split(),
            cfg, d, labels or [])
        title_f, body_f = OUT / "pr-title.txt", OUT / "pr-body.md"
        title = title_f.read_text().strip() if title_f.exists() else f"feat: {d.name}"
        body = body_f.read_text() if body_f.exists() else f"Feature `{d.name}`. See `{d}/traceability.md`.\n"
        body += f"\n\nCloses #{issue}\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
        existing = gh(["pr", "list", "--head", branch, "--state", "open", "--json", "number,url"], None)
        prs = json.loads(existing or "[]")
        if prs:
            pr = prs[0]["url"]
        else:
            pr = gh(["pr", "create", "--head", branch, "--base", base, "--title", title,
                     "--label", TRIGGER_LABEL, "--body-file", "-"], body).strip()
        links.insert(0, pr)
        if risk["risky"]:
            gh(["pr", "edit", pr, "--add-label", "risk:high"], None)
            body = alerts.render_body(
                f"Feature `{d.name}` is high-risk, so autopilot will not merge it.",
                "\n".join(f"{r['rule']}: {r['detail']}" for r in risk["reasons"]),
                "All phases P1-P7 passed; the PR is open.",
                "Review the PR and merge it yourself if it is right.", links)
            alerts.open_alert(gh, f"{key}/risk", f"{d.name}: high-risk PR needs review", body,
                              os.environ.get("FACTORY_ALERT_WEBHOOK") or None)
            return {"outcome": "pr-needs-review", "pr": pr, "risk": risk["reasons"]}
        gh(["pr", "merge", pr, "--auto", f"--{ap.get('merge_method', 'squash')}"], None)
        alerts.resolve(gh, f"Resolved: {d.name} reached a PR with auto-merge ({run_url}).", prefix=f"{key}/")
        try:
            gh(["issue", "edit", str(issue), "--remove-label", WAIT_LABEL], None)
        except RuntimeError:
            pass
        return {"outcome": "auto-merge", "pr": pr}

    detail = last_failure(d)
    body = alerts.render_body(
        f"The autopilot run for `{d.name}` (issue #{issue}) stopped at `{st['next']}`.",
        detail, "Lint retries, review loops and automatic fixes as configured.",
        f"Fix the cause (the branch `{branch}` has the work so far), then comment on #{issue} to resume.",
        links)
    alerts.open_alert(gh, f"{key}/run", f"{d.name}: autopilot run stopped at {st['next']}", body,
                      os.environ.get("FACTORY_ALERT_WEBHOOK") or None)
    gh(["issue", "edit", str(issue), "--add-label", WAIT_LABEL], None)
    return {"outcome": "alerted", "next": st["next"]}


# ---------------------------------------------------------------- fix-plan

def fix_plan(branch: str, gh: Gh, max_attempts: int) -> dict:
    prs = json.loads(gh(["pr", "list", "--head", branch, "--state", "open",
                         "--json", "number,labels,url"], None) or "[]")
    if not prs:
        return {"action": "ignore", "reason": f"no open PR for {branch}"}
    pr = prs[0]
    names = {lb["name"] for lb in pr.get("labels", [])}
    done = max((int(m.group(1)) for n in names if (m := re.match(r"^factory:fix-(\d+)$", n))), default=0)
    out = {"pr": pr["number"], "url": pr["url"], "attempts_done": done}
    if "risk:high" in names:
        return {**out, "action": "ignore", "reason": "high-risk PR: a human owns it"}
    if done >= max_attempts:
        return {**out, "action": "exhausted"}
    return {**out, "action": "fix", "attempt": done + 1, "label": FIX_LABEL.format(n=done + 1)}


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("--event", required=True); s.add_argument("--event-name", required=True)
    f = sub.add_parser("finish"); f.add_argument("--issue", type=int, required=True); f.add_argument("--dir", required=True)
    f.add_argument("--run-url", default="")
    f.add_argument("--labels", default="")
    x = sub.add_parser("fix-plan"); x.add_argument("--branch", required=True)
    p = sub.add_parser("push"); p.add_argument("--branch", required=True); p.add_argument("--message", default="")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    gh = alerts.gh_runner

    if a.cmd == "start":
        out = cmd_start(root, a.event_name, json.loads(Path(a.event).read_text()), repo, gh)
    elif a.cmd == "finish":
        labels = [x.strip() for x in a.labels.split(",") if x.strip()]
        out = cmd_finish(root, a.issue, root / a.dir, repo, a.run_url, gh, labels)
    elif a.cmd == "fix-plan":
        out = fix_plan(a.branch, gh, int(fl.autopilot_config(fl.load_config(root))["fix_attempts"]))
    else:
        if a.message:
            git_commit(root, a.message)
        push(root, a.branch, repo)
        out = {"pushed": a.branch}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
