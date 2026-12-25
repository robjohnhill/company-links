---
name: factory
description: Run the spec-first software factory for one feature, phases P1–P7. Takes a feature request (free text or a file) or an existing specs/NNN-slug folder to resume. A script (scripts/factory_run.py) drives the pipeline and calls a model only for the phase agents; this skill holds the human gates in the conversation.
argument-hint: "<feature request> | specs/NNN-slug"
---

# /factory: spec-first feature pipeline (P1–P7)

A deterministic script runs the pipeline (ADR-0007). It creates worktrees, runs
the phase agents in parallel, merges, ticks tasks, lints, runs the project
commands, enforces retry limits and writes the phase summaries. Your job here is
only to start it, hold the human gates, and report. **Never do the driver's work
yourself, and never write specs, code or tests yourself.**

Arguments: `$ARGUMENTS`

## 1. Run the driver
If `$ARGUMENTS` is a file path, use its text as the request. Run with Bash,
**in the background** (it can take 30+ minutes), and wait for the notification:

```
python3 scripts/factory_run.py "<request>"      # new feature: creates specs/NNN-slug and branch factory/NNN-slug
python3 scripts/factory_run.py specs/NNN-slug   # resume
```
It prints one JSON line at the end (`exit`, `dir`, `agent_runs`, `spent_usd`);
progress is in `<dir>/phases/run-log.txt`. Act on the exit code:

## 2. Exit 10: a gate is waiting for the user
Read `<dir>/phases/gate-wait.json` (`gate`, `files`: paths from the repo root; at Gate 1
they include earlier features' specs this feature edited in place). Show the user:
- Gate 1: the number of requirements and scenarios, the REQ-IDs with one-line
  titles, the `@smoke` scenarios, and any open questions in the files.
- Gate 2: the components, interfaces, new ADRs, any `docs/deployment/deployment.md`
  change (show the diff), project scripts in the design, and top risks.

Ask: approve, or reject with feedback.
- **Approve:** for each path in `files`:
  `python3 scripts/factory_state.py approve <its folder> <its file name> <git user.name>`.
  At Gate 2 also approve draft ADRs and a changed deployment spec the user
  approved. Commit (`docs(spec): <id> gate <n> approved by <user>`), then run the
  driver again on `<dir>` (step 1).
- **Reject:** write the feedback to `.factory/out/feedback.md` and run
  `python3 scripts/factory_run.py <dir> --feedback-file .factory/out/feedback.md`.

## 3. Exit 0: ready for a PR
Show `.factory/out/pr-title.txt` and `pr-body.md`. **Ask** whether to push and
open the PR. Only on a clear yes: `git push -u origin factory/<id>` and
`gh pr create --base "$(cat .factory/out/pr-base.txt)" --title "<title>" --body-file .factory/out/pr-body.md`. Merging is
for a human (P8).

## 4. Exit 20 or 3: stopped
Read `.factory/out/autopilot-stop.json` (`phase`, `reason`, `detail`) and explain
it in plain words: what failed, what the driver already tried, and the options
(fix by hand and re-run, change the spec, raise the budget). Re-run the driver
only when the user says so. Exit 3 means the budget is used up.

## Autopilot
In GitHub Actions the autopilot workflow runs `factory_run.py --autopilot`
directly; this skill isn't used there.
