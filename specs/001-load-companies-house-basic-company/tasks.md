---
id: 001-load-companies-house-basic-company
title: Load Companies House basic company data into DuckDB: Tasks
status: implemented
owner:
approved_by: factory
supersedes:
---

# Load Companies House basic company data into DuckDB: Tasks

Module paths, signatures, outputs and error messages are those of `design.md`
(sections 2 to 4). Tasks in the same wave build against those signatures, not
against each other's code.

## Dev track

- [x] **T1: Package foundation: errors, config, database and schema** `REQ-CH-001` `REQ-CH-002` `REQ-CH-003` `REQ-CH-024` `REQ-CH-029` `REQ-NFR-002`
  - Track: dev
  - Files: src/links/errors.py, src/links/config.py, src/links/db.py, src/links/companies/__init__.py, src/links/loaders/__init__.py, tests/test_config.py, tests/test_db.py
  - Depends on: none
  - Done when: `LinksError`, `db_path`, `raw_dir`, `connect` and `init_schema` match design sections 2 to 4; `connect` applies the connection settings of 4.3 and creates missing parent directories when not read-only; unit tests cover the schema, a repeated init keeping rows, and `--db`/`LINKS_DB`/default precedence; lint clean

- [x] **T2: Project scripts: synthetic snapshot, load measurement, monthly refresh** `REQ-NFR-001` `REQ-NFR-002`
  - Track: dev
  - Files: scripts/make_snapshot.py, scripts/measure_load.py, scripts/refresh_companies.sh, tests/test_make_snapshot.py, tests/test_measure_load.py, tests/test_refresh_companies.py, docs/scripts.md
  - Depends on: none
  - Done when: all three behave as in design section 8 and each has a row in `docs/scripts.md`; unit tests pass without the `links load` command existing (run the CLI as a subprocess and stub it in tests); `measure_load.py` tests cover the failure, time-limit and memory-limit exits and that only counts and measurements are printed; lint clean
  - Note: one task for all three scripts because they share `docs/scripts.md`

- [x] **T3: CLI commands and error printing** `REQ-CH-001` `REQ-CH-003` `REQ-CH-005` `REQ-CH-007` `REQ-CH-017` `REQ-CH-029`
  - Track: dev
  - Files: src/links/__main__.py, tests/test_cli.py
  - Depends on: T1
  - Done when: every command, option, output, help and exit code of design 4.1 works; `LinksError` prints `error: <message>` and any other exception `error: <command> failed (<class name>)`, with no traceback or exception text; each handler imports its module lazily as `from links.<module> import <function>`, so unit tests can fake modules not yet built through `sys.modules`; lint clean

- [x] **T4: Download the newest "as one file" zip** `REQ-CH-004` `REQ-CH-005` `REQ-CH-006` `REQ-CH-007` `REQ-CH-008`
  - Track: dev
  - Files: src/links/loaders/companies_house.py, tests/test_download.py
  - Depends on: T1
  - Done when: `download_latest` follows design 4.2; unit tests use a local fixture server, include the newest link in the middle of the page and a truncated transfer; lint clean

- [x] **T5: Name and postcode matching keys** `REQ-CH-018` `REQ-CH-019` `REQ-CH-020` `REQ-CH-023`
  - Track: dev
  - Files: src/links/companies/keys.py, tests/test_keys.py
  - Depends on: T1
  - Done when: `name_key_sql` and `postcode_key_sql` follow "Matching keys" in the design; unit tests run the SQL in DuckDB over every suffix in REQ-CH-019, Welsh letters and all six postcode forms; lint clean

- [x] **T6: Snapshot file handling: date, zip extraction, header** `REQ-CH-009` `REQ-CH-013` `REQ-CH-017`
  - Track: dev
  - Files: src/links/companies/snapshot.py, tests/test_snapshot.py
  - Depends on: T1
  - Done when: `snapshot_date`, `open_csv` and `read_header` follow design 4.3 steps 1, 4 and 5, raising `LinksError` with the listed messages; temporary files are removed on success and failure; lint clean

- [x] **T7: Diagnose the first bad row** `REQ-CH-028` `REQ-CH-029`
  - Track: dev
  - Files: src/links/companies/diagnose.py, tests/test_diagnose.py
  - Depends on: T1
  - Done when: `first_bad_row` returns the starting line and one of the listed causes; unit tests cover every cause with LF and CRLF and rows after multi-line fields, and show no data value is returned; lint clean

- [x] **T8: Stats** `REQ-CH-021` `REQ-CH-025`
  - Track: dev
  - Files: src/links/stats.py, tests/test_stats.py
  - Depends on: T1
  - Done when: `stats_lines` follows design 4.4, opens read-only and creates nothing when there is no snapshot; unit tests fill the tables directly; lint clean

- [x] **T9: Load a snapshot into `companies`** `REQ-CH-009` `REQ-CH-010` `REQ-CH-011` `REQ-CH-012` `REQ-CH-013` `REQ-CH-014` `REQ-CH-015` `REQ-CH-016` `REQ-CH-017` `REQ-CH-022` `REQ-CH-023` `REQ-CH-024` `REQ-CH-026` `REQ-CH-027` `REQ-CH-028` `REQ-CH-029` `REQ-NFR-001` `REQ-NFR-002`
  - Track: dev
  - Files: src/links/companies/load.py, tests/test_load.py
  - Depends on: T1, T5, T6, T7
  - Done when: `load_companies` follows design 4.3 and the normalisation rules; unit tests cover each strict-parsing failure with LF and CRLF, a forced failure between `DELETE` and `COMMIT`, and no data value in any error other than a duplicate company number; lint clean. If `read_csv` accepts a row the spec calls bad, stop and report it for a design revision (design section 7)
  - Flags: complex

## Test track

Step files must not define the same or overlapping patterns (behave rejects
ambiguous steps). T10 owns every shared step; T11 to T13 define only their own.
Follow design 4.5.

- [ ] **T14: Repair a record split across two lines** `REQ-CH-030` `REQ-CH-031` `REQ-CH-017`
  - Track: dev
  - Files: src/links/companies/diagnose.py, src/links/companies/load.py, src/links/companies/snapshot.py, src/links/db.py, src/links/stats.py, src/links/__main__.py, scripts/measure_load.py, tests/test_load.py, tests/test_diagnose.py, tests/test_snapshot.py, tests/test_db.py, tests/test_stats.py, tests/test_cli.py, tests/test_measure_load.py
  - Depends on: T9
  - Done when: a record split by a line break between fields is joined and loaded when the join gives the header's field count, counted as repaired in `load_runs` and `links stats`; empty lines are ignored; any other bad row still fails; unit tests cover each case; lint clean

- [x] **T10: Shared steps and helpers, schema and database location** `REQ-CH-001` `REQ-CH-002` `REQ-CH-003`
  - Track: test
  - Files: specs/steps/support.py, specs/steps/common_steps.py
  - Depends on: none
  - Done when: `support.py` writes synthetic snapshots (real header layout, CSV or zip) and queries the database; `common_steps.py` defines the steps for running a command, exit code, error message, output line, database states (none, empty file, initialised, loaded snapshot), `a snapshot ... file dated ...` setups, loading the file (again), row counts, `"companies" is unchanged` and `holds only`, plus the steps only the schema and location scenarios use; scenarios tagged @REQ-CH-001 to 003 are runnable

- [x] **T11: Download steps** `REQ-CH-004` `REQ-CH-005` `REQ-CH-006` `REQ-CH-007` `REQ-CH-008`
  - Track: test
  - Files: specs/steps/download_steps.py
  - Depends on: T10
  - Done when: a fixture site on `127.0.0.1` serves valid, failing and truncated responses and records requests; scenarios tagged @REQ-CH-004 to 008 are runnable

- [x] **T12: Field value and matching key steps** `REQ-CH-010` `REQ-CH-011` `REQ-CH-012` `REQ-CH-018` `REQ-CH-019` `REQ-CH-020` `REQ-CH-023`
  - Track: test
  - Files: specs/steps/field_steps.py
  - Depends on: T10
  - Done when: the `a snapshot with a company ...` and `its ...` / stored-value steps are defined and match empty quoted values (`""`, which the default `{name}` pattern does not); scenarios with these tags are runnable

- [x] **T13: Load behaviour, failure and stats steps** `REQ-CH-009` `REQ-CH-013` `REQ-CH-014` `REQ-CH-015` `REQ-CH-016` `REQ-CH-017` `REQ-CH-021` `REQ-CH-022` `REQ-CH-024` `REQ-CH-025` `REQ-CH-026` `REQ-CH-027` `REQ-CH-028` `REQ-CH-029` `REQ-NFR-001` `REQ-NFR-002`
  - Track: test
  - Files: specs/steps/load_steps.py
  - Depends on: T10
  - Done when: the remaining steps are defined, including every "load a snapshot file that <problem>" and "line 3 <problem>" case with distinctive data values; all non-`@manual` scenarios with these tags are runnable
  - Note: the REQ-NFR scenario is `@manual` and needs no step definitions; it is run with the T2 scripts

- [ ] **T15: Split record and empty line steps** `REQ-CH-030` `REQ-CH-031`
  - Track: test
  - Files: specs/steps/load_steps.py
  - Depends on: T13
  - Done when: the split record, empty line and repaired row count steps are defined; scenarios tagged @REQ-CH-030 or @REQ-CH-031 are runnable

## Parallel waves

- Dev: 10 tasks. Test: 5 tasks.
- Wave 1: T1, T2, T10
- Wave 2: T3, T4, T5, T6, T7, T8, T11, T12, T13
- Wave 3: T9
- Wave 4: T14, T15
