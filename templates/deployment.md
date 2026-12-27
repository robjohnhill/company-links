---
id: deployment
title: {{project}} deployment spec
status: draft
owner:
approved_by:
supersedes:
---

# {{project}}: Deployment spec

This document is the source of truth for how this project is built,
deployed, tested and rolled back. The Deploy agent generates the GitHub
Actions workflows from it (P0), and `scripts/dspec.py` runs its commands at
release time. Change it through Gate 2 like any other spec.

## Artifact
<!-- What is built (container image, package, bundle) and where it is stored. -->

## Environments
<!-- Each environment, why it exists, who approves deploys. Production must be
last and protected by required reviewers in GitHub (Settings > Environments). -->

## Health, tests and smoke
<!-- What "healthy" means; which suites run where; what @smoke covers. -->

## Rollback
<!-- How to restore the previous version; how long it takes. -->

## Secrets
<!-- Names only, never values. Store them as GitHub environment secrets. -->

## Questions for the owner
<!-- DevOps decisions only the owner can make (REQ-DSP-006): artifact and registry,
environments and production approvers, hosting and cost, secrets and accounts,
release trigger. One item each: - **Q1:** <decision> Options: … Proposed: ….
The spec cannot be approved until this says "none"; answers move under "### Decisions". -->
- none

## Contract
Commands run with `bash -euo pipefail` and receive `FACTORY_DIGEST`,
`FACTORY_VERSION`, `FACTORY_REGISTRY`, `FACTORY_ENV`, `FACTORY_ENV_URL`,
`FACTORY_DIGEST_FILE` and `FACTORY_PHASE_DIR` (write test reports, e.g. Cucumber
JSON, to `$FACTORY_PHASE_DIR/cucumber.json` so they reach the release report).
The build command MUST write the artifact's immutable digest to
`$FACTORY_DIGEST_FILE`.

```toml
[release]
trigger = "manual"                # manual | merge

[build]
artifact_type = "container-image"
registry = "ghcr.io/OWNER/REPO"
command = """
docker build -t "$FACTORY_REGISTRY:$FACTORY_VERSION" .
docker push "$FACTORY_REGISTRY:$FACTORY_VERSION"
docker inspect --format='{{index .RepoDigests 0}}' "$FACTORY_REGISTRY:$FACTORY_VERSION" > "$FACTORY_DIGEST_FILE"
"""
secrets = []

[scan]
command = "echo 'replace with e.g. trivy fs --exit-code 1 --severity CRITICAL . && gitleaks detect'"

[promote]
command = "echo 'replace with e.g. crane tag \"$FACTORY_DIGEST\" stable'"
secrets = []

[[environments]]
name = "staging"
url = "https://staging.example.com"
deploy = "echo 'replace with your staging deploy command using $FACTORY_DIGEST'"
health = "curl -fsS \"$FACTORY_ENV_URL/healthz\""
tests = '''npx cucumber-js --tags 'not @manual and not @realdata' --format "json:$FACTORY_PHASE_DIR/cucumber.json"'''
rollback = "echo 'replace with your staging rollback command'"
secrets = []

[[environments]]
name = "production"
production = true
url = "https://example.com"
deploy = "echo 'replace with your production deploy command using $FACTORY_DIGEST'"
health = "curl -fsS \"$FACTORY_ENV_URL/healthz\""
smoke = '''npx cucumber-js --tags '@smoke and not @manual and not @realdata' --format "json:$FACTORY_PHASE_DIR/cucumber.json"'''
rollback = "echo 'replace with your production rollback command'"
secrets = []
```
