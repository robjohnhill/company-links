# Software factory rules

Every instruction the owner (rob) gives about how the factory works is a rule
here: numbered, dated, in the owner's words, with what enforces it (REQ-SPEC-009).
Rules are never deleted. A rule that changes is marked `Replaced by R<n>`.
The spec lint checks that every REQ-ID and ADR cited here exists.

| # | Date | Rule (owner's words, condensed) | Enforced by |
|---|---|---|---|
| R1 | 2026-12-20 | Use a specialist agent for each phase of the SDLC. | REQ-ORCH-001; `.claude/agents/` |
| R2 | 2026-12-20 | The factory is a Claude workflow. | ADR-0001; `.claude/skills/` |
| R3 | 2026-12-20 | Everything is documented spec-first, with a layered docs-as-code scheme. | ADR-0002; REQ-SPEC-001…007; `scripts/spec_lint.py` |
| R4 | 2026-12-20 | The phases are: document (spec), develop with unit tests, Cucumber tests, develop review, test review, pre-prod deploy, test execution, promote artifact, git release and release notes, prod deployment, prod smoke. | requirements §2 (P1–P16) |
| R5 | 2026-12-20 | The deploy agent relies on each project's own deployment spec. | ADR-0004; REQ-DSP-001…005 |
| R6 | 2026-12-20 | CI/CD runs on GitHub Actions, with a summary after each phase completes. | REQ-PIPE-001…006; REQ-SUM-001…005 |
| R7 | 2026-12-20 | Every phase of every release is reported in a release report, included in the GitHub release notes. | ADR-0005; REQ-RPT-001…005 |
| R8 | 2026-12-20 | Parallelise as much as possible (e.g. write Cucumber tests at the same time as development). | REQ-ORCH-003, REQ-ORCH-008; REQ-PIPE-006 |
| R9 | 2026-12-20 | Automate as much as possible; only alert a human when there are problems. | ADR-0006; REQ-AUTO-001…017; REQ-ALRT-001…005 |
| R10 | 2026-12-21 | Never bill API usage; run on the Claude subscription, and stop when its usage runs out. | REQ-AUTO-016; `ci.claude_credential`; `scripts/generate_workflows.py` |
| R11 | 2026-12-22 | Use Sonnet wherever the token saving is significant compared with the loss of precision. | design §4 (models); `.claude/agents/*.md` `model:` |
| R12 | 2026-12-22 | Maximise scripting during the SDLC: models only where scripts can't do the job. | ADR-0007; REQ-SCR-001…008; `scripts/factory_run.py` |
| R13 | 2026-12-22 | The factory writes scripts for a project wherever it can. | ADR-0007; REQ-SCR-009…013; `docs/scripts.md` |
| R14 | 2026-12-22 | When a spec changes behaviour, change the existing scenario's expectations; don't skip or supersede scenarios. | REQ-SPEC-008, REQ-SPEC-010; `.claude/agents/analyst.md`; `scripts/spec_lint.py` |
| R15 | 2026-12-22 | Everything the owner says becomes a written factory rule. | REQ-SPEC-009; this file; `CLAUDE.md` |
| R16 | 2026-12-22 | The Spec Critic blocks only on what affects behaviour, testability or safety; documentation nits (comments, docstrings, wording, metadata) are notes. | REQ-AUTO-018; `.claude/agents/spec-critic.md`; `scripts/factory_lib.py` `parse_critic` |
| R17 | 2026-12-23 | Claude sessions do everything unprompted: commit, push, re-run, close alerts, approve waiting gates and deployments, and fix what they find, without asking first. They report, never ask. | `CLAUDE.md` |
| R18 | 2026-12-23 | The factory generates each project's DevOps and embeds it in the project; its value is that every project follows the same DevOps, guardrails, stages and instructions. Stage commands can differ by technology, but the same generic architecture applies. | ADR-0008; REQ-UNI-001…006; `scripts/factory_sync.py`; `scripts/factory_conformance.py` |
| R19 | 2026-12-23 | Each stage reports its progress, and there is an overall report for each feature. | REQ-SUM-001…005; REQ-FRP-001…004; `scripts/feature_report.py` |
| R20 | 2026-12-23 | Do the work end to end; stop only to ask the owner for advice on a decision only they can make. | `templates/claude-factory.md`; `CLAUDE.md` |
| R21 | 2026-12-23 | Do not ask permission to run scripts; just run them. | `templates/claude-factory.md`; `CLAUDE.md`; the owner sets the matching allow rules in `.claude/settings.json` (Claude may not widen its own permissions) |
| R22 | 2026-12-23 | (Claude, under R17) A finished feature that real data or a later finding shows to be wrong is reopened by a script, not by hand: back through both gates, with the planner adding tasks for the change. | REQ-ORCH-010; `scripts/factory_state.py` `reopen`; `scripts/factory_run.py` |
| R23 | 2026-12-24 | (Owner, "yes, add it" to a real-data check stage) Every feature that reads external data is checked against a small real sample before its reviews and PR, so the factory finds what synthetic fixtures miss. | ADR-0009; REQ-RDC-001…005; `scripts/factory_run.py`; `.claude/agents/analyst.md`; `.claude/agents/test-engineer.md` |
| R24 | 2026-12-25 | (Owner, "yes, fix it" to the stacked-PR gap) A feature PR stacked on another gets the same checks as any PR; new features start from the base branch unless stacking is asked for; and a stacked PR says how to merge it, so the base branch never ends up with an older factory. | REQ-ORCH-011; REQ-UNI-007; REQ-UNI-008; `scripts/factory_run.py`; `templates/workflows/factory-pr.yml`; `templates/claude-factory.md` |
| R25 | 2026-12-27 | The Analyst and Architect ask the owner whenever there is a decision to make about the spec or the initial build of the DevOps, instead of deciding it themselves; the gate waits until every question is answered. | REQ-ANL-003; REQ-ANL-005; REQ-ARC-006; REQ-DSP-006; REQ-AUTO-019; `scripts/factory_state.py`; `.claude/agents/analyst.md`; `.claude/agents/architect.md`; `.claude/skills/factory-setup/SKILL.md` |
| R26 | 2026-12-27 | The generated DevOps runs thoroughly but also quickly and cheaply, and the rules are copied to every project (company-links included). No check is dropped to save tokens: work already reviewed is not reviewed again, the costliest model is used only where the risk needs it, and features stay small. | REQ-SCR-016…019; REQ-ANL-006; R18 (`scripts/factory_sync.py`) |
