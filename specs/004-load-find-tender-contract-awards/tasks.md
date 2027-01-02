---
id: 004-load-find-tender-contract-awards
title: Load Find a Tender contract awards as a second contract source: Tasks
status: implemented
owner:
approved_by: factory
supersedes:
---

# Load Find a Tender contract awards as a second contract source: Tasks

Module paths, signatures, outputs and error messages are those of `design.md`
(sections 2 to 4 and 8). Dev tasks build against those signatures. Paths named
`loaders/...`, `tenders/...` and so on are under `src/links/`.

## Dev track

- [x] **T1: Schema, shared insert and source on Contracts Finder loads** `REQ-FTS-019` `REQ-FTS-025` `REQ-FTS-034` `REQ-CH-001` `REQ-CON-001` `REQ-CON-010` `REQ-CH-*`
  - Track: dev
  - Files: src/links/db.py, src/links/contracts/load.py, tests/test_db.py, tests/test_contracts_load.py
  - Depends on: none
  - Note: `REQ-CH-*` is there for lint coverage of a revised earlier feature; only REQ-CH-001 changes, and the rest must keep passing
  - Done when: `init_schema` adds the columns of design section 3 in that order, keeps existing rows and is repeatable; `insert_rows` (moved from `contracts/load._insert`) and `sourced` follow design 2 and 3; `load contracts` sets `source`, and its stored-rank lookup and deletes are limited to `Contracts Finder`, shown by a test with a Find a Tender award of the same key; `tests/test_load_officers.py` still passes; existing unit tests pass; lint clean

- [x] **T2: Shared OCDS paging and the Find a Tender request** `REQ-FTS-001` `REQ-FTS-002` `REQ-FTS-003` `REQ-FTS-004` `REQ-FTS-005` `REQ-FTS-006` `REQ-FTS-007` `REQ-FTS-021` `REQ-CON-*`
  - Note: `REQ-CON-*` is there for lint coverage of a revised earlier feature; this task moves the Contracts Finder request code, whose behaviour must not change
  - Track: dev
  - Files: src/links/loaders/ocds.py, src/links/loaders/contracts_finder.py, src/links/loaders/find_tender.py, tests/test_find_tender.py
  - Depends on: none
  - Done when: `fetch_pages` and both `fetch_releases` follow design 2 and 4.2; unit tests cover the query parameters, `Retry-After` with a fake `sleep`, the origin rule and that no error message holds a value or URL; `tests/test_contracts_finder.py` passes unchanged; lint clean
  - Flags: complex

- [x] **T3: Parse Find a Tender releases** `REQ-FTS-009` `REQ-FTS-012` `REQ-FTS-013` `REQ-FTS-014` `REQ-FTS-015` `REQ-FTS-016` `REQ-FTS-017` `REQ-FTS-018` `REQ-FTS-034`
  - Track: dev
  - Files: src/links/contracts/parse.py, src/links/tenders/__init__.py, src/links/tenders/parse.py, tests/test_tenders_parse.py
  - Depends on: none
  - Done when: `parse_release` follows design 4.3, reusing the now public helpers of `contracts/parse.py`, with no I/O; `Award` has the last field `related_lots`; unit tests cover the "Parsing" row of design 4.11 and show that no `contactPoint` or `streetAddress` value survives; `tests/test_contracts_parse.py` passes unchanged; lint clean

- [x] **T4: Merge plan: rank, unsuccessful and republications** `REQ-FTS-010` `REQ-FTS-011` `REQ-FTS-015` `REQ-FTS-019` `REQ-FTS-032` `REQ-FTS-033`
  - Track: dev
  - Files: src/links/tenders/merge.py, tests/test_tenders_merge.py
  - Depends on: none
  - Done when: `Copy`, `Plan` and `plan_load` follow design 4.4, with no I/O; unit tests cover the "Merge" row of design 4.11; lint clean
  - Note: `tenders/__init__.py` belongs to T3; do not create it here
  - Flags: complex

- [x] **T5: Link both sources and the unlabelled-number rule** `REQ-FTS-022` `REQ-FTS-023` `REQ-FTS-024` `REQ-FTS-025` `REQ-FTS-028`
  - Track: dev
  - Files: src/links/contracts/link.py, tests/test_contracts_link.py
  - Depends on: T1
  - Done when: `rebuild_links` and `unlabelled_number_sql` follow design 4.5 and stay set-based; each link copies its supplier row's `source`; unit tests cover the "Linking" row of design 4.11 and equal keys in both sources; lint clean
  - Flags: complex

- [x] **T6: Load tenders in one transaction** `REQ-FTS-007` `REQ-FTS-009` `REQ-FTS-010` `REQ-FTS-011` `REQ-FTS-016` `REQ-FTS-019` `REQ-FTS-020` `REQ-FTS-022` `REQ-FTS-032` `REQ-NFR-007`
  - Track: dev
  - Files: src/links/tenders/load.py, tests/test_tenders_load.py
  - Depends on: T1, T2, T3, T4
  - Done when: `load_tenders` follows design 4.5, with the database closed while fetching, batched inserts and one transaction; unit tests fake the fetch and cover the returned counts, the `load_runs` values, an empty result, re-loading, rollback on a write failure and an untouched Contracts Finder award of the same key; lint clean
  - Flags: complex

- [x] **T7: CLI: `load tenders`** `REQ-FTS-001` `REQ-FTS-002` `REQ-FTS-007` `REQ-FTS-008` `REQ-FTS-020` `REQ-FTS-021`
  - Track: dev
  - Files: src/links/__main__.py, tests/test_cli_tenders.py
  - Depends on: none
  - Done when: options, check order, default base URL, output line, error lines and help follow design 4.1; a refused option opens no database and sends no request; the load module is imported lazily, so unit tests fake it through `sys.modules`; lint clean

- [x] **T8: Stats per source** `REQ-FTS-026` `REQ-FTS-027` `REQ-FTS-028` `REQ-CON-026` `REQ-CON-040` `REQ-CON-043`
  - Track: dev
  - Files: src/links/stats.py, tests/test_stats.py
  - Depends on: T1, T5
  - Done when: `stats_lines` follows design 4.6, reads the contract tables through `sourced` and stays read-only; unit tests cover one source, both, neither and an unmigrated database left byte for byte unchanged; lint clean

- [x] **T9: Report: source per contract and the two notes** `REQ-FTS-026` `REQ-FTS-029` `REQ-FTS-035` `REQ-DISQ-038` `REQ-DISQ-039` `REQ-DISQ-*`
  - Note: `REQ-DISQ-*` is there for lint coverage of a revised earlier feature; only REQ-DISQ-038 and 039 change, and the rest must keep passing
  - Track: dev
  - Files: src/links/disqualified/report.py, tests/test_disqualified_report.py
  - Depends on: T1
  - Done when: the report follows design 4.7; unit tests cover the same `ocid` and award id in both sources, the CSV column, both sentences with and without matches, and an unmigrated database left unchanged; lint clean

- [x] **T10: Project script: real-data tenders run** `REQ-FTS-030` `REQ-FTS-031`
  - Track: dev
  - Files: scripts/refresh_tenders.sh, tests/test_refresh_tenders.py, docs/scripts.md
  - Depends on: none
  - Done when: the script behaves as in design 4.8 (load then stats, stop at the first failure, usage line and exit 2, `LINKS_DB` honoured); unit tests stub the `links` package; the `docs/scripts.md` row is added; lint clean

- [x] **T11: Project script: serve synthetic Find a Tender awards** `REQ-NFR-007`
  - Track: dev
  - Files: scripts/serve_awards.py, tests/test_serve_awards.py, docs/scripts.md
  - Depends on: T10
  - Done when: the change of design section 8 works (format by requested path, one award and one contract per release, 100 to a page, relative `links.next`, distinct `ocid`s, five equal supplier parts); the Contracts Finder output is unchanged; the `docs/scripts.md` row is updated; lint clean
  - Note: depends on T10 only because they share `docs/scripts.md`

- [x] **T12: Project script: tenders load measurement** `REQ-NFR-007`
  - Track: dev
  - Files: scripts/measure_contracts.py, tests/test_measure_contracts.py, docs/scripts.md
  - Depends on: T11
  - Done when: `--feed contracts|tenders` follows design section 8 (same limits; with `tenders` runs `load tenders` and also prints `awards republished`); unit tests use small sizes and a fake command and show counts-only output; the `docs/scripts.md` row is updated; lint clean

## Test track

behave loads every step file together and rejects ambiguous patterns. T13 owns
the fixture tender service, the release builders and **every** step used by more
than one of T14 to T18. Reuse the steps already in `specs/steps/`. Follow design
4.9.

- [x] **T13: Fixture tender service, shared steps and request scenarios** `REQ-FTS-001` `REQ-FTS-002` `REQ-FTS-003` `REQ-FTS-004` `REQ-FTS-005` `REQ-FTS-006` `REQ-FTS-007` `REQ-FTS-008` `REQ-FTS-021`
  - Track: test
  - Files: specs/steps/tenders_support.py, specs/steps/tenders_common_steps.py, specs/steps/contracts_support.py, specs/steps/contracts_request_steps.py
  - Depends on: none
  - Done when: the fixture service, builders and "the fixture tenders" of design 4.9 exist, with the shared `load tenders` steps; the scenarios from "The date range is requested from the given base URL" to "Bad dates are refused before any request" (except "All pages are loaded") and "Load output carries counts only" are runnable; the contracts scenarios still pass
  - Note: existing request steps (first request, pages, overlap, gaps) serve both services; do not duplicate them

- [x] **T14: Stored awards and suppliers steps** `REQ-FTS-003` `REQ-FTS-009` `REQ-FTS-012` `REQ-FTS-013` `REQ-FTS-014` `REQ-FTS-015` `REQ-FTS-016` `REQ-FTS-017` `REQ-FTS-018` `REQ-FTS-019` `REQ-FTS-020`
  - Track: test
  - Files: specs/steps/tenders_storage_steps.py
  - Depends on: T13
  - Done when: "All pages are loaded into the shared tables with their source" and the scenarios from "An award's value and date come from its contracts" to "An empty result is a successful load" are runnable

- [x] **T15: Release rank and republication steps** `REQ-FTS-009` `REQ-FTS-010` `REQ-FTS-011` `REQ-FTS-019` `REQ-FTS-020` `REQ-FTS-022` `REQ-FTS-032` `REQ-FTS-033` `REQ-FTS-034`
  - Track: test
  - Files: specs/steps/tenders_merge_steps.py
  - Depends on: T13
  - Done when: the scenarios from "A second release with different lots keeps both awards" to "Loading the same range again does not duplicate rows" are runnable

- [x] **T16: Linking, migration and stats steps** `REQ-FTS-022` `REQ-FTS-023` `REQ-FTS-024` `REQ-FTS-025` `REQ-FTS-026` `REQ-FTS-027` `REQ-FTS-028`
  - Track: test
  - Files: specs/steps/tenders_link_steps.py
  - Depends on: T13
  - Done when: the scenarios from "A tenders load keeps Contracts Finder awards" to "Stats count each source separately" are runnable; the earlier database is built with the DDL of commit `ef42979` (design 4.9)

- [x] **T17: Report, refresh script and earlier features' steps** `REQ-FTS-029` `REQ-FTS-030` `REQ-FTS-031` `REQ-FTS-035` `REQ-NFR-007` `REQ-CON-010` `REQ-DISQ-038` `REQ-DISQ-039`
  - Track: test
  - Files: specs/steps/tenders_report_steps.py, specs/steps/disqualified_report_steps.py, specs/steps/contracts_storage_steps.py
  - Depends on: T13
  - Done when: both report scenarios and "The refresh script needs two dates" are runnable; the steps for the edited scenarios of features 002 ("have source") and 003 ("with the source", "source ... in the last column", CSV header ending `source`) exist
  - Note: the `@manual` scenarios (REQ-FTS-030, REQ-NFR-007) need no step definitions; they are run with the T10 and T12 scripts

- [x] **T18: Real-data scenario steps** `REQ-FTS-001` `REQ-FTS-003` `REQ-FTS-009` `REQ-FTS-012` `REQ-FTS-016` `REQ-FTS-019` `REQ-FTS-020` `REQ-FTS-021` `REQ-FTS-022`
  - Track: test
  - Files: specs/steps/tenders_realdata_steps.py
  - Depends on: T13
  - Done when: "A one-day real sample loads" follows design 4.10, reports only counts and percentages on failure, and passes under `FACTORY_FEATURE=specs/004-load-find-tender-contract-awards python3 scripts/factory_cmd.py realdata` once the dev tasks are merged; no undefined or ambiguous step

## Parallel waves

- Dev: 12 tasks. Test: 6 tasks.
- Wave 1: T1, T2, T3, T4, T7, T10, T13
- Wave 2: T5, T6, T9, T11, T14, T15, T16, T17, T18
- Wave 3: T8, T12
