---
id: deployment
title: company-links deployment spec
status: approved
owner: rob
approved_by: robjohnhill
supersedes:
---

# Deployment spec: company-links

company-links is a **batch CLI**, not a service. The release artifact is a
container image that runs `python -m links`. An environment is a GitHub Actions
runner that pulls the image by digest and runs it: staging runs the acceptance
suite against the image with synthetic fixtures; production runs the `@smoke`
scenarios. Real-data pipeline runs and reports happen on the owner's machine,
never in CI (data protection, see `CLAUDE.md`).

## Runtime configuration

| Variable | Needed by | Where it is set |
|---|---|---|
| `COMPANIES_HOUSE_API_KEY` | `links load officers`, `links load disqualifications` (real runs) | The owner's machine only, as an environment variable. It is **not** a CI or release secret: staging and production smoke tests use a local fixture API and an invented key. |

`deploy/env.sh cmd` forwards the variable into the container. Real runs cache
personal data under `data/raw/companies-house/` and write it to `reports/`; both
stay on the owner's machine.

```toml
[release]
trigger = "manual"                # autopilot also releases on every merge

[build]
artifact_type = "container-image"
registry = "ghcr.io/robjohnhill/company-links"
command = '''
echo "$GITHUB_TOKEN" | docker login ghcr.io -u "${GITHUB_ACTOR:-factory}" --password-stdin
docker build -t "$FACTORY_REGISTRY:$FACTORY_VERSION" .
docker push "$FACTORY_REGISTRY:$FACTORY_VERSION"
docker inspect --format='{{index .RepoDigests 0}}' "$FACTORY_REGISTRY:$FACTORY_VERSION" > "$FACTORY_DIGEST_FILE"
'''
secrets = ["GITHUB_TOKEN"]

[scan]
command = '''
if git grep -nIE 'sk-ant-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----' -- ':!docs' ':!specs'; then
  echo "possible secret committed"; exit 1
fi
if git ls-files | grep -E '\.(duckdb|parquet)$|^data/|^reports/'; then
  echo "data or reports committed (data protection)"; exit 1
fi
python3 -m compileall -q src
'''

[promote]
command = '''
echo "$GITHUB_TOKEN" | docker login ghcr.io -u "${GITHUB_ACTOR:-factory}" --password-stdin
docker buildx imagetools create -t "$FACTORY_REGISTRY:stable" "$FACTORY_DIGEST"
'''
secrets = ["GITHUB_TOKEN"]

[[environments]]
name = "staging"
url = ""
deploy = "bash deploy/env.sh deploy"
health = "bash deploy/env.sh health"
tests = '''bash deploy/env.sh ensure && pip install -q -r requirements-dev.txt && LINKS_CMD="$(bash deploy/env.sh cmd)" behave specs --tags='not @manual and not @realdata' -f json -o "$FACTORY_PHASE_DIR/cucumber.json" -f progress'''
rollback = "bash deploy/env.sh rollback"
secrets = ["GITHUB_TOKEN"]

[[environments]]
name = "production"
production = true
url = ""
deploy = "bash deploy/env.sh deploy"
health = "bash deploy/env.sh health"
smoke = '''bash deploy/env.sh ensure && pip install -q -r requirements-dev.txt && LINKS_CMD="$(bash deploy/env.sh cmd)" behave specs --tags='@smoke and not @manual' -f json -o "$FACTORY_PHASE_DIR/cucumber.json" -f progress && bash deploy/env.sh mark-good'''
rollback = "bash deploy/env.sh rollback"
secrets = ["GITHUB_TOKEN"]
```
