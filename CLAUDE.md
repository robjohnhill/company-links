# company-links

Links UK public data feeds (Companies House companies and disqualified officers,
Contracts Finder awards) in a local DuckDB database and reports integrity leads.

## App contract (every feature must keep it)

- Python 3.12. Runtime dependency: `duckdb` only (`requirements.txt`); HTTP with the
  standard library (`urllib`). Dev/test dependencies in `requirements-dev.txt`.
- Code in the package `src/links/`. The CLI is `PYTHONPATH=src python3 -m links <command>`;
  `python3 -m links --version` prints `links <version>` and exits 0.
- The database is one DuckDB file, default `data/links.duckdb`, overridable with
  `--db PATH` or `LINKS_DB`. Downloads cache under `data/raw/` (`LINKS_DATA`).
- In CI pre-prod and prod the CLI runs in the release container with host networking
  and the scenario temp directory mounted as its working directory (`/work`), so
  paths for `LINKS_DB`/`LINKS_DATA` in scenarios must be relative to the working directory.
- Network access only through loader modules that take a base URL, so tests point
  them at local fixture servers or files. **Unit and acceptance tests never call
  the real services**, with one exception: acceptance scenarios tagged `@realdata`,
  run only by the `realdata` command in `.claude/factory.json` and excluded from
  every CI and environment run. Fixtures in `tests/fixtures/` are synthetic:
  invented names, company numbers in a test range (e.g. `TS000001`), no real people.
- The Companies House API key comes only from the `COMPANIES_HOUSE_API_KEY`
  environment variable. Never log, print or store it. Respect its rate limit
  (600 requests per 5 minutes): throttle and retry on HTTP 429.
- Unit tests in `tests/` (stdlib `unittest`):
  `PYTHONPATH=src python3 -m unittest discover -s tests -q`.
- Acceptance tests: behave reads `specs/*/acceptance.feature`. Step definitions in
  `specs/steps/`. `specs/environment.py` (already written) gives each scenario
  `context.run(*args)`, which runs the CLI in a fresh temp working directory
  and returns the completed process (`returncode`, `stdout`, `stderr`), plus
  `context.workdir` and `context.fixtures`. In CI pre-prod and prod, `LINKS_CMD`
  makes it run the released container image instead of local code.
- `Dockerfile` and `deploy/` belong to the deployment spec; features don't change them.

## Data protection (every feature must keep it)

- Disqualification records are personal data (UK GDPR). Process only what a report
  needs; never commit real data, databases or reports (`data/` is git-ignored).
- A name-and-date-of-birth match is a **possible** match. Reports say "possible
  match" and "appointment overlaps disqualification period: verify", never
  "breach" or "offence", and show the evidence (source IDs, dates, match method).
- CI logs, job summaries and artifacts carry **counts only**, never names.

## Commands

All project commands are in `.claude/factory.json`; run them with
`python3 scripts/factory_cmd.py unit|lint|typecheck|cucumber`.

<!-- factory:begin: managed by the software factory (templates/claude-factory.md); edit it in the factory repo and sync, never here -->
## Software factory

This project is built and delivered by the [software factory](https://github.com/robjohnhill/software-factory).
Every factory project follows the same generic architecture: the same phases
P0–P16, agents, gates, guardrails, phase summaries, feature and release
reports, and these instructions. Only the technology-specific parts differ:
commands and toolchain in `.claude/factory.json`, environments and
deploy/test/rollback commands in `docs/deployment/deployment.md`.

- **The factory rules apply here.** They are in `.claude/factory/rules.md`, a copy
  of the factory's `docs/factory-rules.md`. Read them before changing how this
  project is specified, built, tested or delivered.
- **Factory files are managed.** The files listed in `.claude/factory.lock.json`,
  this section and the generated `.github/workflows/factory-*.yml` are never
  edited in this project. `scripts/factory_conformance.py` runs in every PR and
  fails on any drift. This project customises only `.claude/factory.json`, the
  deployment spec, its specs, code and project scripts, the rest of this file,
  and extra `permissions.allow` rules.
- **A merge conflict in a managed file is resolved by `factory_sync.py`
  (REQ-UNI-008),** run on the merged branch, never by choosing either side.
- **Features start from the base branch (REQ-ORCH-011).** Stack a feature on an
  unmerged one only when it needs that code: `factory_run.py "<request>" --on
  factory/<lower>`. Merge stacked PRs bottom-up into the base branch, never into
  each other.
- **Factory changes are made in the factory (REQ-UNI-005).** An owner instruction
  about how the factory works, or a factory bug found here, is a change to the
  software-factory repo: a rule in its `docs/factory-rules.md`, then spec-first,
  then code and tests. Then sync every project from the factory with
  `python3 scripts/factory_sync.py <project>` and deliver the sync as a PR.
- **Do everything unprompted (R17).** Commit, push, re-run autopilot, close stale
  alerts, approve waiting gates and production deployments, and fix factory bugs
  you find, without asking first. End with a report, never a question. Stop only to
  ask the owner's advice on a decision only they can make (R20). Run project and
  factory scripts without asking permission (R21).
<!-- factory:end -->
