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

## Attempt 2

Reviewed at `fcdd160`: the change made after attempt 1, which is the `@realdata` scenario, the REQ-NFR-006 scenario and their steps in `specs/steps/disqualified_realdata_steps.py`. `src/`, `tests/` and every other step file are unchanged since attempt 1, so its findings still stand and are not repeated.

**Evidence**
- Unit suite re-run: 388 tests pass. Acceptance suite re-run: 249 scenarios pass, 0 fail, matching the P5 summary. No step is undefined. 5 scenarios are skipped: 4 `@manual` and the 1 `@realdata`.
- `traceability.md`: no `**none**` rows. REQ-NFR-006 has an executing scenario.
- **The real-data check has not run on real data.** P5 records `pending: needs COMPANIES_HOUSE_API_KEY`, a result the factory driver allows.
- To test its steps anyway, the `@realdata` scenario was run in this review against local fixture servers with 25 invented suppliers, through a wrapper set as `LINKS_CMD`. It passed with a possible match, with none, and with a match that has no case identifier. It asked for exactly 20 companies.
- 14 faults were then injected one at a time: a failed command, wrong counts, missing rows, IDs or births, a company number in the output, the key in the database or the report, an empty CSV, and too many companies not found. The scenario failed for all 14. No failure output held a name, company number or the key.
- Two checks were not isolated by these faults, because an earlier step failed first: "has a row in `disqualifications`" and the database part of the key check.
- The REQ-NFR-006 scenario failed, as it should, when `@realdata` was no longer excluded from the cucumber command or the staging command, when the real-data scenario was also tagged `@smoke`, and when the smoke command had no `--tags`.
- `@smoke` is unchanged and still safe in production: the real-data scenario does not carry the tag.

**Findings**
- NON-BLOCKING: `specs/003-find-disqualified-directors-linked-contract/phases/P05-acceptance-tests.md:19` (REQ-DISQ-015, REQ-DISQ-020, REQ-DISQ-037): real response shapes are still unchecked. Once the key is set, run `python3 scripts/factory_run.py specs/003-find-disqualified-directors-linked-contract --realdata` before relying on a report.
- NON-BLOCKING: `specs/steps/disqualified_realdata_steps.py:35`, `:228` (REQ-DISQ-029, REQ-DISQ-043): the real-data check can fail on correct code. Matches are told apart by six columns that leave out the disqualification dates, so two disqualifications of one person with the same case identifier (or none) count as one. This was reproduced with two periods under one case identifier. The columns come from design 4.11. Suggested: add `disqualified_from` and `disqualified_until` in the design and the step.

VERDICT: PASS
