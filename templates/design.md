---
id: {{id}}
title: {{title}}: Design
status: draft
owner:
approved_by:
supersedes:
---

# {{title}}: Design

## 1. Overview
<!-- The approach in a paragraph. -->

## 2. Component view
```mermaid
flowchart LR
    A[Component] --> B[Component]
```

## 3. Data model
<!-- Entities, fields, storage, migrations. -->

## 4. Interfaces
<!-- APIs, CLI, UI, events. Exact enough for the Test Engineer to write step
definitions without seeing the implementation (P4 and P5 run in parallel). -->

## 5. Deployment impact
<!-- New config, secrets, environments or build changes. If any, propose the
edit to docs/deployment/deployment.md here (REQ-ARC-004). Otherwise "none". -->

## 6. Requirement mapping
| REQ-ID | Components |
|---|---|
| REQ-XXX-001 | |

## 7. Risks
| Risk | Mitigation |
|---|---|

## 8. Project scripts
<!-- REQ-SCR-010: every operation this feature makes repeatable (run, build, seed or
migrate data, generate code or scaffolding, deploy, check) as a script. Check
docs/scripts.md first and reuse what exists. Table: path | purpose | usage | new or existing. -->

| Script | Purpose | Usage | New? |
|---|---|---|---|

## 9. ADRs
<!-- Links to ADRs written for this feature, or "none". -->

## 10. Questions for the owner
<!-- Decisions only the owner can make (REQ-ARC-006). One item each:
- **Q1:** <decision> Options: A) … B) … Proposed: <pick and why>.
Gate 2 waits until this says "none"; answered items move under "### Decisions". -->
- none
