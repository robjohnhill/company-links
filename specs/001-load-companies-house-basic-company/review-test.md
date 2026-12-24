# Test review: 001-load-companies-house-basic-company

## Attempt 1

Reviewed at `1c7b0f5` against `main`.

**Evidence**
- Unit suite re-run: 98 tests pass. Acceptance suite re-run: 78 scenarios pass, 0 fail; 1 is skipped, the `@manual` REQ-NFR scenario. This matches the P5 summary (78/78).
- `traceability.md`: no `**none**` rows; every functional REQ-ID has an executing scenario and a unit test.
- 42 single faults were put into a scratch copy of `src/links/`, and both suites were run on each. 39 were caught, 3 were not (first two findings).
- Steps use only the CLI, the snapshot files, the HTTP fixture site and the DuckDB tables (design section 4). No step is pending or swallows an error. Unit tests that mock the CLI's modules are backed by scenarios that run the real ones.
- `@smoke` scenarios are safe in production: each works in its own temporary directory with synthetic data and makes no network request.

**Findings**
- NON-BLOCKING: `tests/test_load.py:174`, `specs/steps/load_steps.py:224` (REQ-CH-016): the tests check only that `started_at <= finished_at`, not that either is the real time. Two faults pass both suites: a clock fixed at 2000-01-01, and `finished_at` always equal to `started_at`. The code is correct today. Suggested: patch `_utc_now` with two increasing times and expect exactly those, and check that an unpatched load's times fall between UTC readings taken before and after it.
- NON-BLOCKING: `tests/test_stats.py:34` (REQ-CH-021, design 4.4): nothing checks that stats opens a loaded database read-only; opening it for writing passes both suites. Suggested: run it on a database file without write permission, or assert the `read_only` argument.
- NON-BLOCKING: `specs/001-load-companies-house-basic-company/acceptance.feature:365` (REQ-NFR-001, REQ-NFR-002): no result for a 5.5 million row load is recorded in the feature folder, though `review-spec.md` asked for one once T9 was built. The unit tests cover the measuring script with a stub, not the real load. Not measured in this review. Record a `scripts/measure_load.py` result before release.
- NON-BLOCKING: `specs/steps/common_steps.py:189` (REQ-CH-003): the "LINKS_DB and --db" example does not check that `env.duckdb` was not created. `tests/test_cli.py:89` does check it.
- NON-BLOCKING: `traceability.md:10`, `:16`, `:35` (REQ-CH-004, REQ-CH-010, REQ-CH-029): compiled `__pycache__/*.pyc` files are listed as tests. Each row also lists real test files, so coverage is unaffected. The generator is a factory script, so the fix belongs in the software-factory repo.

VERDICT: PASS

## Attempt 2

Reviewed at `457c540` against `main`, concentrating on what changed since attempt 1: split-record repair (REQ-CH-030), empty lines (REQ-CH-031) and `repaired_rows`.

**Evidence**
- Unit suite re-run: 116 tests pass. Acceptance suite re-run: 84 scenarios pass, 0 fail; 1 is skipped, the `@manual` REQ-NFR scenario. No step is undefined. This matches the P4 and P5 summaries.
- `traceability.md`: no `**none**` rows; every functional REQ-ID has an executing scenario and a unit test.
- 33 single faults were put into scratch copies of `src/links/`, mostly in the repair, empty-line, `load_runs` and stats code, and both suites were run on each. 29 were caught, all by the unit suite and 13 also by the scenarios. The other 4 are covered by the first two findings. An unmodified control copy passed.
- Every case in design 4.6 has a unit test that can fail, including the unchanged source file, the single pass over a zip, `corrupt zip` taking priority over a bad row, and removal of `links-load-*`.
- The new steps use only the CLI, the snapshot files and the DuckDB tables. The "same value as if its record had not been split" step compares every column with a separate load of the unsplit file, so a lost or shifted value fails.
- `@smoke` scenarios are still safe in production: temporary directory, synthetic data, no network request.

**Findings**
- NON-BLOCKING: `tests/test_load.py:195`, `specs/steps/load_steps.py:227` (REQ-CH-016): still open from attempt 1. Recorded times are checked only for order. Two faults pass both suites: a clock fixed at 2000-01-01, and `finished_at` always equal to `started_at`. A third, local time instead of UTC (design section 3), also passed, but this machine is on GMT, so it had no effect here; no test compares the times with UTC. The code is correct today. Suggested: patch `_utc_now` with two increasing times and expect exactly those, and check an unpatched load's times against UTC readings taken before and after it, with `TZ` set to a zone other than UTC.
- NON-BLOCKING: `tests/test_stats.py:34` (REQ-CH-021, design 4.4): still open from attempt 1. Opening a loaded database for writing in `stats` passes both suites. Suggested: assert the `read_only` argument.
- NON-BLOCKING: `specs/001-load-companies-house-basic-company/acceptance.feature:429` (REQ-NFR-001, REQ-NFR-002): the 5.5 million row result in `review-code.md` attempt 2 (73.8 s, 2,334 MB) was measured before the row check was rewritten to keep raw text and write a zip's CSV. It does not cover the current code, and this review did not measure it. Record a new `scripts/measure_load.py` result for a zip before release.
- NON-BLOCKING: `specs/steps/common_steps.py:190` (REQ-CH-003): still open from attempt 1. The "LINKS_DB and --db" example does not check that `env.duckdb` was not created; `tests/test_cli.py:89` does.
- NON-BLOCKING: `traceability.md:10`, `:16`, `:35` (REQ-CH-004, REQ-CH-010, REQ-CH-029): still open from attempt 1. Compiled `__pycache__/*.pyc` files are listed as tests. Coverage is unaffected; the fix belongs in the software-factory repo.

VERDICT: PASS
