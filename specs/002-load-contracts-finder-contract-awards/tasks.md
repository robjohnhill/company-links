---
id: 002-load-contracts-finder-contract-awards
title: Load Contracts Finder contract awards and link suppliers to companies: Tasks
status: implemented
owner:
approved_by: factory
supersedes:
---

# Load Contracts Finder contract awards and link suppliers to companies: Tasks

Module paths, signatures, outputs and error messages are those of `design.md`
(sections 2 to 4 and 8). Dev tasks build against those signatures. Paths named
`contracts/...`, `loaders/...` and so on are under `src/links/`.

## Dev track

- [x] **T1: Schema: contract tables, `suppliers_without_id` upgrade, package** `REQ-CON-001` `REQ-CON-019` `REQ-CON-031` `REQ-CON-034` `REQ-CON-038` `REQ-CH-*`
  - Track: dev
  - Files: src/links/db.py, src/links/contracts/__init__.py, tests/test_db.py, tests/test_cli.py
  - Depends on: none
  - Done when: `init_schema` matches design section 3 (three new tables; `suppliers_without_id` added by `CREATE` and by `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`); unit tests show an upgrade keeps rows and that upgraded and new databases have the same column order; the expected `load_runs` columns in `test_db.py` and the table set in `test_cli.py` are updated; the existing unit tests pass; lint clean
  - Note: `REQ-CH-*` covers feature 001's requirements, edited in place by this feature (design section 3, `load_runs`). Its behaviour change in `links stats` is T7

- [x] **T2: Parse and rank releases** `REQ-CON-010` `REQ-CON-011` `REQ-CON-012` `REQ-CON-013` `REQ-CON-016` `REQ-CON-017` `REQ-CON-029` `REQ-CON-030` `REQ-CON-032` `REQ-CON-033`
  - Track: dev
  - Files: src/links/contracts/parse.py, tests/test_contracts_parse.py
  - Depends on: none
  - Done when: `Supplier`, `Award`, `parse_release` and `rank` follow design sections 2 and 4.3, with no I/O; unit tests cover every parsing case in design 4.8; lint clean

- [x] **T3: Fetch every page of the search result** `REQ-CON-002` `REQ-CON-003` `REQ-CON-004` `REQ-CON-005` `REQ-CON-006` `REQ-CON-007` `REQ-CON-008` `REQ-CON-028`
  - Track: dev
  - Files: src/links/loaders/contracts_finder.py, tests/test_contracts_finder.py
  - Depends on: none
  - Done when: `fetch_releases` follows design 4.2 and raises `LinksError` with the messages of design 4.1, carrying no response content and no chained exception; unit tests use a local server and a fake `sleep` and cover every request case in design 4.8; lint clean

- [x] **T4: Link suppliers to companies** `REQ-CON-014` `REQ-CON-020` `REQ-CON-021` `REQ-CON-022` `REQ-CON-023` `REQ-CON-024` `REQ-CON-025` `REQ-CON-034` `REQ-CON-035` `REQ-CON-036` `REQ-CON-037` `REQ-CON-038` `REQ-CON-039` `REQ-NFR-003`
  - Track: dev
  - Files: src/links/contracts/link.py, tests/test_contracts_link.py
  - Depends on: T1
  - Done when: `rebuild_links` and `link_suppliers` follow design 4.5 (set-based SQL, semi-join on supplier keys); unit tests fill the tables directly and cover each rule, each unmatched reason, null and empty keys never matching, and a failure after the delete keeping the old links; lint clean
  - Flags: complex

- [x] **T5: Load contracts: store awards, re-link, record the run** `REQ-CON-008` `REQ-CON-010` `REQ-CON-011` `REQ-CON-014` `REQ-CON-015` `REQ-CON-016` `REQ-CON-017` `REQ-CON-018` `REQ-CON-019` `REQ-CON-020` `REQ-CON-027` `REQ-CON-031` `REQ-CON-034` `REQ-NFR-003`
  - Track: dev
  - Files: src/links/contracts/load.py, tests/test_contracts_load.py
  - Depends on: T1, T2, T3, T4
  - Done when: `load_contracts` follows design 4.4, with batched inserts and the database closed while fetching; unit tests use a local fixture server or a patched `fetch_releases` and cover the load cases in design 4.8, replacement without duplicates, an empty result and the `load_runs` values; lint clean
  - Flags: complex

- [x] **T6: CLI: `load contracts` and `link suppliers`** `REQ-CON-003` `REQ-CON-008` `REQ-CON-009` `REQ-CON-027` `REQ-CON-028` `REQ-CON-035` `REQ-CON-036` `REQ-CON-037`
  - Track: dev
  - Files: src/links/__main__.py, tests/test_cli_contracts.py
  - Depends on: none
  - Done when: the commands, options, date and base URL checks, output lines, error lines and help of design 4.1 work; bad input opens no database and sends no request; handlers import their modules lazily so unit tests fake them through `sys.modules`; lint clean

- [x] **T7: Stats: contract counts, link coverage and link age** `REQ-CON-026` `REQ-CON-040` `REQ-CON-041` `REQ-CH-021`
  - Track: dev
  - Files: src/links/stats.py, tests/test_stats.py
  - Depends on: T1
  - Done when: `stats_lines` follows design 4.6, stays read-only and leaves a feature 001 database unchanged; rejected and repaired counts come from the latest `companies` load; existing inserted `load_runs` rows in `test_stats.py` have `feed = 'companies'`; lint clean

- [x] **T8: Project scripts: fixture award service and contracts measurement** `REQ-NFR-003`
  - Track: dev
  - Files: scripts/serve_awards.py, scripts/measure_contracts.py, tests/test_serve_awards.py, tests/test_measure_contracts.py, docs/scripts.md
  - Depends on: none
  - Done when: both scripts behave as in design section 8 and have rows in `docs/scripts.md`; unit tests pass without the `load contracts` command (stub it), cover the pages of 100, repeatable output and every link method occurring in the data, and for the measurement the failure, time and memory exits, the unchanged source database and counts-only output; lint clean

- [x] **T9: Project scripts: contracts refresh, re-link in the company refresh** `REQ-CON-026` `REQ-CON-035`
  - Track: dev
  - Files: scripts/refresh_contracts.sh, scripts/refresh_companies.sh, tests/test_refresh_contracts.py, tests/test_refresh_companies.py, docs/scripts.md
  - Depends on: none
  - Done when: both scripts behave as in design section 8, including stopping at the first failure and the usage line with exit 2; unit tests stub the `links` package; the `docs/scripts.md` rows are added or updated; lint clean

- [x] **T14: Street address postcodes and their stats count** `REQ-CON-042` `REQ-CON-043`
  - Track: dev
  - Files: src/links/contracts/parse.py, src/links/stats.py, tests/test_contracts_parse.py, tests/test_stats.py
  - Depends on: T2, T7
  - Done when: a missing or empty `postalCode` is replaced by the street postcode of `streetAddress`, or null where there is none; `links stats` prints `Suppliers with a postcode: <n>` after a successful contracts load; unit tests cover both requirements; lint clean

- [x] **T16: Fixture award service: postcodes only in the street address** `REQ-CON-042` `REQ-NFR-003`
  - Track: dev
  - Files: scripts/serve_awards.py, tests/test_serve_awards.py, docs/scripts.md
  - Depends on: T8
  - Done when: as in design section 8, every supplier that has an address gives only `streetAddress`, ending in the postcode (`<i> Invented Street, Exampletown, <postcode>`), with no `postalCode`; unit tests check this without relying on T14, and still show repeatable output and every link method occurring in the data; the `docs/scripts.md` row is still accurate; lint clean

## Test track

Step files must not define the same or overlapping patterns (behave rejects
ambiguous steps). T10 owns the fixture service, the fixture awards and every step
used by more than one of T11 to T13. Reuse the steps already in `specs/steps/`
(`field_steps.py` owns `its <column> is ...`). Follow design 4.7.

- [x] **T10: Fixture search service, shared contract steps, schema and output scenarios** `REQ-CON-001` `REQ-CON-028`
  - Track: test
  - Files: specs/steps/contracts_support.py, specs/steps/contracts_common_steps.py
  - Depends on: none
  - Done when: `contracts_support.py` provides a threaded local service (pages, scripted failures, delays, request log) and release builders; the common steps cover `I load contracts from ... to ...`, `a fixture search service with the fixture awards` and `... with no releases`, `a database with the fixture awards loaded` (also `with only ...`) and the `contains no ... from any release` checks; scenarios tagged @REQ-CON-001 and the "Load output carries counts only" scenario are runnable
  - Note: the fixture awards hold distinctive values and suppliers that T13's snapshots can link by each method, plus one unmatched

- [x] **T11: Request, retry, failed load and date steps** `REQ-CON-002` `REQ-CON-003` `REQ-CON-004` `REQ-CON-005` `REQ-CON-006` `REQ-CON-007` `REQ-CON-008` `REQ-CON-009` `REQ-CON-027` `REQ-CON-028`
  - Track: test
  - Files: specs/steps/contracts_request_steps.py
  - Depends on: T10
  - Done when: the request, paging, second server, overlap, retry, failed load and bad date steps are defined; the scenarios from "The date range is requested" and "All pages of a result are loaded", and those tagged @REQ-CON-005 to 009, are runnable

- [x] **T12: Stored fields, supplier ids, keys, release order and rejection steps** `REQ-CON-010` `REQ-CON-011` `REQ-CON-012` `REQ-CON-013` `REQ-CON-014` `REQ-CON-015` `REQ-CON-016` `REQ-CON-017` `REQ-CON-018` `REQ-CON-027` `REQ-CON-029` `REQ-CON-030` `REQ-CON-031` `REQ-CON-032` `REQ-CON-033`
  - Track: test
  - Files: specs/steps/contracts_storage_steps.py
  - Depends on: T10
  - Done when: scenarios from "Award and supplier fields are stored" to "Supplier matching keys use the company rules", and those for re-runs, other ranges, release order, rejected awards and load recording, are runnable

- [x] **T13: Upgrade, linking, re-link and stats steps** `REQ-CON-019` `REQ-CON-020` `REQ-CON-021` `REQ-CON-022` `REQ-CON-023` `REQ-CON-024` `REQ-CON-025` `REQ-CON-026` `REQ-CON-028` `REQ-CON-034` `REQ-CON-035` `REQ-CON-036` `REQ-CON-037` `REQ-CON-038` `REQ-CON-039` `REQ-CON-040` `REQ-CON-041` `REQ-CH-021`
  - Track: test
  - Files: specs/steps/contracts_link_steps.py
  - Depends on: T10
  - Done when: the earlier schema, database creation, snapshot-and-linking, re-link and stats steps are defined, including the two new steps of feature 001's "A contracts load does not change the company load counts"; all those scenarios are runnable
  - Note: the REQ-NFR-003 scenario is `@manual` and needs no step definitions; it is run with the T8 scripts

- [x] **T15: Street address postcode and postcode count steps** `REQ-CON-042` `REQ-CON-043`
  - Track: test
  - Files: specs/steps/contracts_support.py, specs/steps/contracts_storage_steps.py, specs/steps/contracts_link_steps.py
  - Depends on: T10, T12, T13
  - Done when: the scenarios tagged @REQ-CON-042 and @REQ-CON-043 are runnable

## Parallel waves

- Dev: 11 tasks. Test: 5 tasks.
- Wave 1: T1, T2, T3, T6, T8, T10
- Wave 2: T4, T7, T9, T11, T12, T13 (T9 waits only because it shares `docs/scripts.md` with T8)
- Wave 3: T5
- Wave 4: T14, T15, T16
