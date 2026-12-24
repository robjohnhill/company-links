# Test review: 003-find-disqualified-directors-linked-contract

## Attempt 1

Reviewed at `f6b87a1`: the tests and steps of feature 003. The diff against `main` also holds features 001 and 002, which have their own test reviews.

**Evidence**
- Unit suite re-run: 388 tests pass. Acceptance suite re-run: 248 scenarios pass, 0 fail, matching the P5 summary. 79 of them belong to this feature. No step is undefined. The 4 skipped scenarios are `@manual`; 2 belong to this feature.
- `@manual` REQ-DISQ-007: `scripts/check_rate_limit.py` was run in this review with 700 companies. It made 700 requests, at most 600 in any 300 s, with no overlap.
- `@manual` REQ-NFR-004: not run again. `review-code.md` records 104.3 s and 195 MB for 100,000 officers (limits 300 s and 4 GB).
- `traceability.md`: no `**none**` rows. Every functional REQ-ID has a scenario and a unit test.
- 56 single faults were put into scratch copies of `src/links/`. The feature's unit tests caught 48. The other 8 also passed this feature's scenarios; the findings below cover them. An unmodified control copy passed.
- Steps use only the CLI, the fixture API, the report files, the cache directory and the DuckDB tables (design section 4). None is pending or swallows an error, and checks that something is absent first confirm there was something to check. `tests/test_cli_disqualified.py` mocks the CLI's modules, but the scenarios run the real ones.
- `@smoke` scenarios are safe in production: each uses its own temporary directory, synthetic data, an invented key and a local fixture API.

**Findings**
- NON-BLOCKING: `tests/test_load_officers.py:209`, `tests/test_load_disqualifications.py:264` (REQ-DISQ-031, REQ-DISQ-037): the most useful gap to close. No test checks that a load from the cache stores the date the response was fetched. Storing the time of the load instead passes both suites, in either load. With responses up to 30 days old, the report would then show a wrong fetch date, and an overlap could be flagged for days the officer list does not cover. The code is correct today (`load_officers.py:51`, `load_disqualifications.py:136`). Suggested: cache a response with an earlier `cached_at`, load, and expect that time in `fetched_at`.
- NON-BLOCKING: `tests/test_disqualified_report.py:336`, `specs/steps/disqualified_report_steps.py:237` (REQ-DISQ-042): only the contract title is tested with hostile text. Giving the company name a plain one-backtick span, which a backtick in the name would break, passes both suites. Suggested: repeat the backtick and line break cases for every string field, including names, court and lists of companies.
- NON-BLOCKING: `tests/test_load_officers.py:140`, `tests/test_load_disqualifications.py:218` (REQ-DISQ-028, REQ-DISQ-047): `finished_at` always equal to `started_at` passes both suites, in either load. The stats warning compares `finished_at`. Suggested: patch `_utc_now` with increasing times and expect exactly those.
- NON-BLOCKING: `tests/test_load_officers.py:179` (REQ-DISQ-012): replacing `ROLLBACK` with `COMMIT` in the officers load passes both suites, because the test uses a database error, after which DuckDB cannot commit anyway. The disqualifications test raises from `rebuild_matches` instead, which does not have this weakness. Suggested: do the same here.
- NON-BLOCKING: `tests/test_disqualified_report.py:129`, `tests/test_stats.py:190` (design 4.7, 4.8; REQ-DISQ-035, REQ-DISQ-045): opening the database for writing in `report` or `stats` passes both suites. Suggested: assert the `read_only` argument.
- NON-BLOCKING: `specs/003-find-disqualified-directors-linked-contract/acceptance.feature:331` (REQ-DISQ-010): "can be resumed" does not show that the failed load cached anything, since the first two companies were already cached by the setup. `tests/test_load_officers.py:176` and `tests/test_disqualified_fetch.py:177` do check it.
- NON-BLOCKING: `traceability.md:7`, `:9`, `:26`, `:40`, `:51`, `:58`, `:70`: compiled `__pycache__/*.pyc` files are listed as tests. Coverage is unaffected. The generator is a factory script, so the fix belongs in the software-factory repo.

VERDICT: PASS
