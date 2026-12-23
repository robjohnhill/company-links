---
id: {{id}}
title: {{title}}: Tasks
status: draft
owner:
approved_by:
supersedes:
---

# {{title}}: Tasks

<!--
Rules (REQ-PLN-*):
- Every functional REQ-ID in at least one dev task; every scenario's REQ-ID in at least one test task.
- Track: dev (code + unit tests, P4) or test (Cucumber step definitions, P5).
- Files: every file or directory the task will touch. Tasks with disjoint Files and
  met dependencies run in PARALLEL, so keep Files accurate and tasks small (<~400 lines).
- Depends on: task IDs or "none". Prefer few dependencies: more parallelism.
- Flags: optional, e.g. "complex" (runs the Developer on the stronger model).
- `REQ-<AREA>-*` covers every requirement in an area.
-->

- [ ] **T1: <title>** `REQ-XXX-001`
  - Track: dev
  - Files: src/..., tests/...
  - Depends on: none
  - Done when: unit tests for REQ-XXX-001 pass; lint and typecheck clean

- [ ] **T2: Step definitions for <scenarios>** `REQ-XXX-001`
  - Track: test
  - Files: features/step_definitions/xxx.steps.ts
  - Depends on: none
  - Done when: scenarios tagged @REQ-XXX-001 are runnable
