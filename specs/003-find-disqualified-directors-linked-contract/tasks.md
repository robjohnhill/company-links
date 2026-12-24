---
id: 003-find-disqualified-directors-linked-contract
title: Find disqualified directors linked to contract-winning companies: Tasks
status: implemented
owner:
approved_by: factory
supersedes:
---

# Find disqualified directors linked to contract-winning companies: Tasks

Module paths, signatures, outputs and error messages are those of `design.md`
(sections 2 to 4 and 8). Dev tasks build against those signatures. Paths named
`disqualified/...`, `loaders/...` and so on are under `src/links/`. No
requirement of an earlier feature changes.

## Dev track

- [x] **T1: Schema, package and person name keys** `REQ-DISQ-001` `REQ-DISQ-017` `REQ-DISQ-020` `REQ-DISQ-030`
  - Track: dev
  - Files: src/links/db.py, src/links/disqualified/__init__.py, src/links/disqualified/names.py, tests/test_db.py, tests/test_cli.py, tests/test_disqualified_names.py
  - Depends on: none
  - Done when: `init_schema` creates the five tables of design section 3 and keeps existing rows; `test_db.py` and `test_cli.py` expect the new tables; `names.py` follows design 4.5, with unit tests for the name cases of design 4.10; existing unit tests pass; lint clean

- [x] **T2: Companies House API client** `REQ-DISQ-002` `REQ-DISQ-004` `REQ-DISQ-005` `REQ-DISQ-006` `REQ-DISQ-007` `REQ-DISQ-008` `REQ-DISQ-009` `REQ-DISQ-014` `REQ-DISQ-048`
  - Track: dev
  - Files: src/links/loaders/companies_house_api.py, tests/test_companies_house_api.py
  - Depends on: none
  - Done when: `check_base_url` and `Client` follow design 4.1 and 4.2; unit tests cover every case in the "Client" row of design 4.10, using a local server and a fake clock and sleep; lint clean
  - Flags: complex

- [x] **T3: Project script: real-data disqualification run** `REQ-DISQ-019` `REQ-DISQ-027` `REQ-DISQ-043`
  - Track: dev
  - Files: scripts/refresh_disqualified.sh, tests/test_refresh_disqualified.py, docs/scripts.md
  - Depends on: none
  - Done when: the script behaves as in design section 8 (order of the four commands, default `reports`, stop at the first failure, usage line and exit 2, `LINKS_DB` and `LINKS_DATA` honoured); unit tests stub the `links` package; the `docs/scripts.md` row is added; lint clean

- [x] **T4: Reduce and parse API responses** `REQ-DISQ-013` `REQ-DISQ-017` `REQ-DISQ-023` `REQ-DISQ-024` `REQ-DISQ-025` `REQ-DISQ-050` `REQ-DISQ-051` `REQ-DISQ-052` `REQ-DISQ-055` `REQ-DISQ-056` `REQ-NFR-005`
  - Track: dev
  - Files: src/links/disqualified/parse.py, tests/test_disqualified_parse.py
  - Depends on: T1
  - Done when: `OfficerRow`, `Disqualified`, the three reducers, `officer_rows`, `candidate_ids` and `disqualified_record` follow design sections 2, 4.4 and 4.5, with no I/O; unit tests cover the "parsing" cases of design 4.10 and show that no unlisted field survives a reducer; lint clean

- [x] **T5: Response cache** `REQ-DISQ-004` `REQ-DISQ-010` `REQ-DISQ-011` `REQ-DISQ-049` `REQ-DISQ-054` `REQ-NFR-004` `REQ-NFR-005`
  - Track: dev
  - Files: src/links/disqualified/cache.py, tests/test_disqualified_cache.py
  - Depends on: T1
  - Done when: `ResponseCache` and `Entry` follow design 2 and 4.4, including `discard`, `purge` and its warning line; unit tests cover the "Cache" row of design 4.10 (age limits, `max_age_days` 0, purge of all three kinds, other raw downloads untouched, corrupt entry, hashed paths); lint clean

- [x] **T6: Match query and rebuild** `REQ-DISQ-029` `REQ-DISQ-030` `REQ-DISQ-031` `REQ-DISQ-032` `REQ-DISQ-033` `REQ-DISQ-034` `REQ-DISQ-059` `REQ-NFR-004`
  - Track: dev
  - Files: src/links/disqualified/match.py, tests/test_disqualified_match.py
  - Depends on: T1
  - Done when: `matches_sql` and `rebuild_matches` follow design 4.6; unit tests fill the tables directly and cover every status, end-day boundaries, two permissions, partial cover, duplicate officer rows (each gives its own match) and a null key or birth date; lint clean
  - Note: review-spec Gate 2: join one `companies` row per company number, with a left join, so that a repeated or missing company neither duplicates nor drops a match
  - Flags: complex

- [x] **T7: Stats: officer and match counts** `REQ-DISQ-045` `REQ-DISQ-046` `REQ-DISQ-047` `REQ-DISQ-062`
  - Track: dev
  - Files: src/links/stats.py, tests/test_stats.py
  - Depends on: T1
  - Done when: `stats_lines` follows design 4.8, stays read-only, and prints as before for a database without the new loads or tables; unit tests fill the tables directly; lint clean

- [x] **T8: CLI: officer and disqualification loads and the report** `REQ-DISQ-003` `REQ-DISQ-004` `REQ-DISQ-006` `REQ-DISQ-011` `REQ-DISQ-012` `REQ-DISQ-014` `REQ-DISQ-019` `REQ-DISQ-027` `REQ-DISQ-035` `REQ-DISQ-043` `REQ-DISQ-048`
  - Track: dev
  - Files: src/links/__main__.py, tests/test_cli_disqualified.py
  - Depends on: T2
  - Done when: the three commands, options, check order, output lines, error lines and help of design 4.1 work; a refused option or missing key opens no database and sends no request; `load contracts` keeps its own base URL check; handlers import lazily, so unit tests fake the load and report modules through `sys.modules`; lint clean

- [x] **T9: Project script: rate limit check** `REQ-DISQ-007`
  - Track: dev
  - Files: scripts/check_rate_limit.py, tests/test_check_rate_limit.py, docs/scripts.md
  - Depends on: T3
  - Done when: the script behaves as in design section 8 (own fixture server, request count, most in any 300 s, overlap count, exit 1 on a breach); unit tests use small sizes and a fake command or clock; the `docs/scripts.md` row is added; lint clean
  - Note: depends on T3 only because they share `docs/scripts.md`

- [x] **T10: Read lists and details through the cache** `REQ-DISQ-010` `REQ-DISQ-012` `REQ-DISQ-016` `REQ-DISQ-018` `REQ-DISQ-021` `REQ-DISQ-022` `REQ-DISQ-026` `REQ-DISQ-050` `REQ-DISQ-051` `REQ-DISQ-052` `REQ-DISQ-053` `REQ-DISQ-054` `REQ-DISQ-057`
  - Track: dev
  - Files: src/links/disqualified/fetch.py, tests/test_disqualified_fetch.py
  - Depends on: T4, T5
  - Done when: `read_officer_list`, `read_search`, `read_details` and `ListResult` follow design 4.3; unit tests use a fake client and cover paging, pages smaller than 100, the five-page stop, each 404 and incomplete case, what is cached or discarded, and one details read per officer per run; lint clean
  - Flags: complex

- [x] **T11: Disqualified officers report** `REQ-DISQ-035` `REQ-DISQ-036` `REQ-DISQ-037` `REQ-DISQ-038` `REQ-DISQ-039` `REQ-DISQ-040` `REQ-DISQ-041` `REQ-DISQ-042` `REQ-DISQ-043` `REQ-DISQ-044` `REQ-DISQ-058` `REQ-DISQ-059` `REQ-DISQ-060` `REQ-DISQ-061`
  - Track: dev
  - Files: src/links/disqualified/report.py, tests/test_disqualified_report.py
  - Depends on: T6
  - Done when: `write_report` follows design 4.7; unit tests fill the tables directly and cover the "Matching and report" cases of design 4.10, the permission section, the missing-load refusal and the returned counts; lint clean
  - Note: the CSV paragraph of design 4.7 omits two rules: `disqualified_until` is `end date unreadable: verify` when the flag is true (REQ-DISQ-060), and `match_label` follows REQ-DISQ-061. Each entry under "Permission to act granted" must contain the lower-case text "possible match" (add `- Label: possible match`; review-spec Gate 2)
  - Flags: complex

- [x] **T12: Project script: cached load measurement** `REQ-NFR-004`
  - Track: dev
  - Files: scripts/measure_disqualified.py, tests/test_measure_disqualified.py, docs/scripts.md
  - Depends on: T5, T9
  - Done when: the script behaves as in design section 8, reusing `measure_load.run_load` and writing the cache with `ResponseCache`; unit tests use small sizes and a fake command and cover the failure, time and memory exits and counts-only output; the `docs/scripts.md` row is added; lint clean

- [x] **T13: Load officers** `REQ-DISQ-012` `REQ-DISQ-015` `REQ-DISQ-017` `REQ-DISQ-018` `REQ-DISQ-019` `REQ-DISQ-028` `REQ-DISQ-029` `REQ-DISQ-049` `REQ-DISQ-062` `REQ-NFR-004`
  - Track: dev
  - Files: src/links/disqualified/load_officers.py, tests/test_load_officers.py
  - Depends on: T6, T10
  - Done when: `load_officers` follows design 4.5, with the database closed while fetching, batched inserts, one transaction and `purge` only after commit; unit tests cover replacement, the `load_runs` values, the match rebuild and rollback on a database write failure; lint clean

- [x] **T14: Load disqualifications** `REQ-DISQ-012` `REQ-DISQ-020` `REQ-DISQ-022` `REQ-DISQ-023` `REQ-DISQ-025` `REQ-DISQ-026` `REQ-DISQ-027` `REQ-DISQ-028` `REQ-DISQ-029` `REQ-DISQ-049` `REQ-NFR-004`
  - Track: dev
  - Files: src/links/disqualified/load_disqualifications.py, tests/test_load_disqualifications.py
  - Depends on: T6, T10
  - Done when: `load_disqualifications` follows design 4.5, with the database closed while fetching, batched inserts, one transaction and `purge` only after commit; unit tests cover the distinct name searches, which officers are stored, the returned counts, the `load_runs` values and rollback on a database write failure; lint clean

## Test track

behave loads every step file together and rejects ambiguous patterns. T15 owns
the fixture API, the data builders and **every** step used by more than one of
T16 to T19, including all `the fixture case ...` Givens used by more than one.
Reuse the steps already in `specs/steps/` (for example `the output is the line`,
`"<table>" has N rows`, `the service received N requests`). Follow design 4.9.

- [x] **T15: Fixture API, shared steps, schema and officer load scenarios** `REQ-DISQ-001` `REQ-DISQ-002` `REQ-DISQ-006` `REQ-DISQ-015` `REQ-DISQ-017` `REQ-DISQ-019` `REQ-DISQ-028`
  - Track: test
  - Files: specs/steps/disqualified_support.py, specs/steps/disqualified_common_steps.py, specs/steps/contracts_request_steps.py
  - Depends on: none
  - Done when: a threaded fixture API (design 4.9: scripted answers, delays, request log) and builders for linked companies exist; the shared steps cover the fixture case and its variants (officers loaded, both loads run, disqualification from/until), `I load officers` / `I load disqualifications` (also with `--max-age 0`), `both loads are run` (and the report written), `each exit code is 0`, `the match has status`, `all database rows are unchanged`; the scenarios tagged @REQ-DISQ-001 and "Officers of linked companies are loaded" are runnable
  - Note: the existing `no two requests overlapped` step assumes the contracts service's `pages`; generalise it so it serves both fixtures and the contracts scenarios still pass. Loading contracts sets `context.service`, so point `context.service` at the fixture API after that setup

- [x] **T16: Officer list, name search and candidate steps** `REQ-DISQ-013` `REQ-DISQ-016` `REQ-DISQ-017` `REQ-DISQ-018` `REQ-DISQ-020` `REQ-DISQ-021` `REQ-DISQ-022` `REQ-DISQ-023` `REQ-DISQ-024` `REQ-DISQ-025` `REQ-DISQ-026` `REQ-DISQ-027` `REQ-DISQ-028` `REQ-DISQ-029` `REQ-DISQ-030` `REQ-DISQ-050` `REQ-DISQ-055` `REQ-DISQ-057` `REQ-DISQ-062`
  - Track: test
  - Files: specs/steps/disqualified_load_steps.py
  - Depends on: T15
  - Done when: the scenarios from "All pages are read" to "An officer with an unreadable resignation date", from "A company the API does not know" to "A disqualified officer whose details are not found", and "A list that says it has no results", "A name search answering 404" and "Missing and unreadable fields" are runnable

- [x] **T17: Matching status and permission steps** `REQ-DISQ-025` `REQ-DISQ-031` `REQ-DISQ-032` `REQ-DISQ-033` `REQ-DISQ-034` `REQ-DISQ-056` `REQ-DISQ-060`
  - Track: test
  - Files: specs/steps/disqualified_match_steps.py
  - Depends on: T15
  - Done when: "An unreadable disqualification end date", "A match is flagged when the appointment overlaps" and "Permission to act removes the lead" are runnable

- [x] **T18: Failure, retry, cache and security steps** `REQ-DISQ-003` `REQ-DISQ-004` `REQ-DISQ-005` `REQ-DISQ-006` `REQ-DISQ-007` `REQ-DISQ-008` `REQ-DISQ-009` `REQ-DISQ-010` `REQ-DISQ-011` `REQ-DISQ-012` `REQ-DISQ-014` `REQ-DISQ-019` `REQ-DISQ-027` `REQ-DISQ-048` `REQ-DISQ-049` `REQ-DISQ-050` `REQ-DISQ-051` `REQ-DISQ-052` `REQ-DISQ-053` `REQ-DISQ-054` `REQ-NFR-004` `REQ-NFR-005`
  - Track: test
  - Files: specs/steps/disqualified_request_steps.py
  - Depends on: T15
  - Done when: the scenarios for incomplete responses, cache purge, base URL, missing key, key never written, redirect, one at a time, retries, caching, failed load and resume, counts-only output and unused personal details are runnable
  - Note: the `@manual` scenarios (rate limit, large cached load) need no step definitions; they are run with the T9 and T12 scripts

- [x] **T19: Report and stats steps** `REQ-DISQ-035` `REQ-DISQ-036` `REQ-DISQ-037` `REQ-DISQ-038` `REQ-DISQ-039` `REQ-DISQ-040` `REQ-DISQ-041` `REQ-DISQ-042` `REQ-DISQ-043` `REQ-DISQ-044` `REQ-DISQ-045` `REQ-DISQ-046` `REQ-DISQ-047` `REQ-DISQ-058` `REQ-DISQ-059` `REQ-DISQ-061` `REQ-DISQ-062`
  - Track: test
  - Files: specs/steps/disqualified_report_steps.py
  - Depends on: T15
  - Done when: the scenarios from "The report shows each possible match" to "Stats warn when officers are newer than disqualifications" are runnable

## Parallel waves

- Dev: 14 tasks. Test: 5 tasks.
- Wave 1: T1, T2, T3, T15
- Wave 2: T4, T5, T6, T7, T8, T9, T16, T17, T18, T19
- Wave 3: T10, T11, T12
- Wave 4: T13, T14

## Change after P7: real-data check (rule R23)

Design 4.11 and 5. It needs no source, CLI, schema, script or
`specs/environment.py` change. The staging `tests` command in
`docs/deployment/deployment.md` already selects `not @manual and not @realdata`,
and the `cucumber` and `realdata` commands in `.claude/factory.json` already
exist, so neither needs a task.

- [x] **T20: Allow real-data scenarios in the app contract** `REQ-NFR-006`
  - Track: dev
  - Files: CLAUDE.md
  - Depends on: none
  - Done when: the "App contract" rule that unit and acceptance tests never call the real services names the one exception (design section 5): `@realdata` scenarios, run only by the `realdata` command and excluded from every CI and environment run; the data protection rules and the managed "Software factory" section are unchanged; existing unit tests pass

- [x] **T21: Real-data scenario and command tag steps** `REQ-DISQ-004` `REQ-DISQ-014` `REQ-DISQ-015` `REQ-DISQ-017` `REQ-DISQ-019` `REQ-DISQ-020` `REQ-DISQ-027` `REQ-DISQ-029` `REQ-DISQ-035` `REQ-DISQ-037` `REQ-DISQ-043` `REQ-NFR-006`
  - Track: test
  - Files: specs/steps/disqualified_realdata_steps.py
  - Depends on: none
  - Done when: the steps of "A small real sample loads, matches and reports" and "No CI or environment command runs real-data scenarios" follow design 4.11 (sample, setup order, timeouts, no values in failure messages, nothing printed); the `@REQ-NFR-006` scenario passes; the suite with `not @manual and not @realdata` passes with no undefined or ambiguous step; the `@realdata` scenario passes under `FACTORY_FEATURE=specs/003-find-disqualified-directors-linked-contract python3 scripts/factory_cmd.py realdata` where `COMPANIES_HOUSE_API_KEY` is set, and is otherwise reported as not run
  - Note: the shared `I run "..."` step passes no `env`, so make sure the report reads the same default database and raw directory as the loads, even if `LINKS_DB` or `LINKS_DATA` is set outside. "every command exited 0" covers that step's result too
  - Flags: complex

Waves for this change: T20, T21 together (1 dev task, 1 test task).
