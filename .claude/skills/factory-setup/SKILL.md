---
name: factory-setup
description: Phase P0 for the software factory. Installs or updates delivery for a project. Drafts the deployment spec if it is missing (with human gates), generates the GitHub Actions PR and release workflows from it via the deploy agent, and opens a PR. Re-run whenever the deployment spec's environments or secrets change.
argument-hint: "[--regenerate]"
---

# /factory-setup: P0 pipeline setup

You are the orchestrator for P0. The **deploy** agent generates the workflows;
you hold the gates and run the git and GitHub steps after asking the user.

## 0. Embed the factory (REQ-UNI-001…004)
From a committed software-factory checkout, run
`python3 <factory>/scripts/factory_sync.py <project>`. It copies the managed set
(scripts, agents, skills, hooks, templates, rules, guardrail settings), writes the
managed `CLAUDE.md` block and `.claude/factory.lock.json`, and regenerates the
workflows. Re-run it to update the project to a newer factory. Never edit managed
files in the project: `scripts/factory_conformance.py` fails the PR if they drift.

## 1. Project config
Read `.claude/factory.json`. If `commands.unit`, `lint`, `typecheck` or `cucumber`
are empty or still the factory's own defaults, look at the repo (package.json,
pyproject, Makefile, go.mod, pom.xml …), propose values, and ask the user to
confirm. Also confirm `acceptance.steps_dir` and `base_branch`. Write them.
The `cucumber` command must exclude `@realdata` (and `@manual`) scenarios, and
`commands.realdata` runs the `@realdata` scenarios of the feature folder in
`$FACTORY_FEATURE`, exiting 77 when a prerequisite is missing (REQ-RDC-002;
e.g. `behave "$FACTORY_FEATURE" --tags=@realdata`). Leave it empty if the
project reads no external data.
Cucumber must read the features from `specs/*/acceptance.feature` (e.g. in
`cucumber.js`: `paths: ['specs/*/acceptance.feature']`). Add that config if it
is missing and the user agrees.

## 1b. Project script catalog
If `docs/scripts.md` is missing, create it from `templates/scripts.md` and list the
project's existing scripts (build, run, test, seed, deploy helpers) with the user.

## 2. Deployment spec (REQ-DSP-001/003/005)
- If `docs/deployment/deployment.md` does not exist: tell the user, then have the
  **architect** agent draft it from the repository and `templates/deployment.md`
  (REQ-DSP-006). It lists every DevOps decision it cannot read from the repo
  under "Questions for the owner" with a proposed answer: the artifact, registry,
  environments (in order, production last), hosting and cost, deploy, health,
  test, smoke and rollback commands, secret **names** and the accounts behind
  them, and the release trigger (manual or merge). Ask the owner each question
  (with its options, proposed answer first), write the answers under
  "### Decisions" and set the section to `- none`. `factory_state.py approve`
  refuses while any question is open (REQ-AUTO-019).
  The draft goes through **Gate 1** (are the environments and behaviours right?)
  and **Gate 2** (are the commands and secrets right?). Approve with
  `python3 scripts/factory_state.py approve docs/deployment deployment.md <user>`.
- If it exists but is `draft`: show its diff from `base_branch` and ask for approval.
- Run `python3 scripts/dspec.py validate` and `python3 scripts/spec_lint.py docs/deployment/deployment.md` until both are clean.

Write the P0 summary into `.factory/out/P00-pipeline-setup/` with
`phase_summary.py facts` + `render`, owner `deploy`.

## 3. Generate workflows (REQ-PIPE-001, REQ-SCR-007)
Fill `ci` in `.claude/factory.json` with the user: `setup` (toolchain steps as YAML
list items, e.g. `- uses: actions/setup-node@v4` and `- run: npm ci`),
`claude_credential` (`subscription` if they use a Claude Pro/Max token: no API key
anywhere; `api` or `either` otherwise), and `allowed_tools_extra` (Bash rules for
the project's own commands, e.g. `Bash(npm:*)`). Then run, with no model:

```
python3 scripts/generate_workflows.py
python3 scripts/spec_lint.py docs/deployment/deployment.md
```
The lint cross-checks the jobs and secrets against the spec. If the generator
refuses (unhandled template markers or spec problems), fix the cause; don't
hand-edit `.github/workflows/`. Re-run the generator whenever the deployment
spec or the templates change (`--check` reports whether they are out of date).

## 4. Propose as a pull request (REQ-PIPE-002/003)
Show the user the generated jobs per environment and the secrets to create.
**Ask before each external action:**
1. `git switch -c factory/pipeline-setup`, commit the workflows, spec and config,
   then push and `gh pr create`. The workflows take effect only when a human merges.
2. Offer to configure GitHub (only on the user's yes; each is a `gh api` call that
   they approve):
   - environments: one per spec environment; `production` with **required
     reviewers** (REQ-DEP-003). Note that private repos need a paid plan for this.
   - branch protection on `base_branch`: required checks `spec-lint`, `unit`, `lint`,
     `typecheck`, `cucumber`, `phase-check`, and 1 approving review (REQ-PIPE-005).
   - the Claude credential: `CLAUDE_CODE_OAUTH_TOKEN` (the user runs `claude setup-token`
     to use their Claude subscription, no API charges) or `ANTHROPIC_API_KEY` (API
     billing); ask which. Then each environment's secrets: give
     the user the `gh secret set NAME --env ENV` commands to run **themselves**.
     Never handle secret values.
   - Allow GitHub Actions to create pull requests (used for the "mark released" PR).

## 4b. Autopilot (optional, ADR-0006)
Ask whether the user wants **autopilot**: unattended from a labelled issue to
production, with a human contacted only when there is a problem. Explain the
trade-offs in two lines (specs are approved by the Spec Critic and the risk
rules instead of a human; production deploys automatically for low-risk
releases). Recommend leaving it **off** for the first few features. On yes,
and asking before each `gh api` call:
1. Show the default risk rules (`autopilot.risk` in `.claude/factory.json`, with
   the defaults in `scripts/factory_lib.py`) and the budgets; adjust them with the user.
2. Create the GitHub environment `production-auto` with **no** required
   reviewers, and give the user `gh secret set NAME --env production-auto` commands
   for the same secrets as `production`.
3. Branch protection: keep the required checks, but set required approving
   reviews to 0 (auto-merge would otherwise wait for ever; high-risk PRs have
   auto-merge switched off instead). Enable "Allow auto-merge" on the repo.
4. Labels: `factory`, `factory:needs-human`, `factory:alert`, `risk:high`.
5. Secrets the user sets themselves: `FACTORY_BOT_TOKEN` (fine-grained PAT or GitHub
   App token for this repo with contents, pull requests, issues and variables
   read/write; the default token cannot trigger other workflows), and optionally
   `FACTORY_ALERT_WEBHOOK` (a Slack incoming webhook URL).
6. Last, and only on an explicit yes: `gh variable set FACTORY_AUTOPILOT --body on`.
   Tell the user that `gh variable set FACTORY_AUTOPILOT --body off` restores
   every human gate at once.

## 5. Report
Tell the user what was generated, the PR link, and what they still need to do
(secrets, environment reviewers, merging the PR).
