# Test review: 002-load-contracts-finder-contract-awards

## Attempt 1

Reviewed at `f9e94dd` against `main`.

**Evidence**
- Unit suite re-run: 214 tests pass. Acceptance suite re-run (both features): 155 scenarios pass, 0 fail; 2 are skipped, both `@manual`. No step is undefined or pending. This matches the P5 summary.
- `traceability.md`: no `**none**` rows. Every functional REQ-ID has an executing scenario and a unit test.
- 42 single faults were put into scratch copies of `src/links/` and both suites were run on each (unit: the eight modules for contracts, CLI, database and stats). 31 were caught, all by the unit tests and 19 also by the scenarios. Of the 11 that passed, 3 do not change behaviour in any state the CLI can produce; the other 8 are the findings below. An unmodified control copy passed.
- The steps use only the CLI, the local fixture service's request log and the DuckDB tables, as design 4.7 asks. Steps that could pass vacuously guard against it: the failing page must have been requested, the first server must have been called, and the tables compared must not be empty.
- Mocks are confined to unit tests at module seams: the CLI handlers and `fetch_releases`. The scenarios run the same paths unmocked.
- Rollback is tested after rows have been deleted, for both the load and the re-link, so REQ-CON-008 and REQ-CON-037 do not rest only on the scenarios, which fail before any write.
- `@smoke` scenarios are safe in production: temporary directory, synthetic data, and requests only to a service on 127.0.0.1.
- REQ-NFR-003 measured with `scripts/measure_contracts.py`: 10,000 awards against 5.5 million synthetic companies took 19.7 s with a 230 MB peak (limits 120 s and 4 GB). The machine has 4 cores and 15 GB of memory; the database was on a memory-backed file system, not an SSD.

**Findings**
- NON-BLOCKING: `tests/test_stats.py:142` (REQ-CON-041): no test has links dated later than the companies snapshot, which happens when an older snapshot is loaded. Printing the "links are older" warning whenever the dates differ passes both suites. Suggested: add that case and expect no warning.
- NON-BLOCKING: `tests/test_contracts_link.py:87`, `acceptance.feature:301` (REQ-CON-024): no company has a status that contains `Active` without beginning with it. Matching `Active` anywhere in the status passes both suites. Suggested: add a company with an invented status such as `Not Active`.
- NON-BLOCKING: `tests/test_contracts_finder.py:110` (REQ-CON-004, REQ-CON-005, design 4.2): nothing checks that a missing port equals 80 or 443. Without that rule both suites pass, but a `links.next` written with `:443` would fail a load from the real service. Suggested: test `_next_url` with a default port given on one side only.
- NON-BLOCKING: `tests/test_contracts_finder.py:197` (REQ-CON-008, design 4.2): removing the 60 s socket timeout passes both suites, so a silent server could hang a load for ever. Suggested: patch `_TIMEOUT` to a fraction of a second against a server that does not answer.
- NON-BLOCKING: `tests/test_contracts_parse.py:126` (REQ-CON-011, design 4.3): no test has two parties with the same `id`; taking the last instead of the first passes both suites. Suggested: add that case.
- NON-BLOCKING: `tests/test_contracts_load.py:167`, `specs/steps/contracts_storage_steps.py:415` (REQ-CON-018): recorded times are checked only for order. Two faults pass both suites: `finished_at` always equal to `started_at`, and local time instead of UTC (this machine is on GMT, so that fault had no effect here). Suggested: patch `_utc_now` with two increasing times and expect exactly those, and compare an unpatched load with UTC readings under a `TZ` other than UTC. Feature 001 has the same open finding.
- NON-BLOCKING: `tests/test_stats.py:166` (REQ-CON-026, design 4.6): opening the database for writing in `stats` passes both suites, because the file's bytes stay the same. Suggested: assert the `read_only` argument. Feature 001 has the same open finding.
- NON-BLOCKING: `traceability.md:8`, `:16` (REQ-CON-002, REQ-CON-010): compiled `__pycache__/*.pyc` files are listed as tests. Coverage is unaffected; the fix belongs in the software-factory repo.

VERDICT: PASS

## Attempt 2

Reviewed at `8cdb1e7`, after the feature was reopened for postcodes in street addresses (T14 to T16). The review covers the change since `8e09c1c`, plus a re-run of both full suites. Attempt 1 covers the rest, whose code and tests are unchanged.

**Evidence**
- Unit suite re-run: 222 tests pass. Acceptance suite re-run (both features): 169 scenarios pass, 0 fail; 2 are skipped, both `@manual`. No step is undefined or pending. This matches the P5 summary.
- `traceability.md`: no `**none**` rows. REQ-CON-042 and REQ-CON-043 each have executing scenarios and unit tests.
- 24 single faults were put into scratch copies: 18 in the postcode extraction, 4 in the new count, 1 in `serve_awards.py` and 1 in the reload of an equally ranked release. Each was run against the unit tests of the affected modules, and all but the last also against this feature's scenarios (without the retry ones). The unit tests caught 21, and the scenarios also caught 10 of those. The 3 that passed are the first two findings below. An unmodified control copy passed.
- The reload fault matters because stored awards gain street postcodes only by being loaded again (design section 5). `tests/test_contracts_load.py:110` catches it.
- The new steps use only the CLI, the local fixture service and the DuckDB tables. They compare exact values, and an empty expected cell is checked as null. The output check also looks for the postcodes inside the street addresses, and first requires a successful command that printed something.
- The new `@smoke` scenario is safe in production: temporary directory, synthetic data, and requests only to 127.0.0.1.
- REQ-NFR-003 measured again, now with postcodes only in the street address: 10,000 awards against 5.5 million synthetic companies took 19.5 s with a 229 MB peak (limits 120 s and 4 GB). The database was on a memory-backed file system, not an SSD, so the `@manual` scenario still has to be run on disk.

**Findings**
- NON-BLOCKING: `tests/test_contracts_parse.py:210` (REQ-CON-042, design 4.3): no test has a non-ASCII letter or digit inside a postcode. Two faults pass both suites: compiling the pattern with `re.IGNORECASE`, which the design rules out for this reason, and matching digits with `\d`. Suggested: expect null for `ZZ1 1Z\u017f` and `ZZ\u0663 1ZZ`.
- NON-BLOCKING: `tests/test_stats.py:144`, `acceptance.feature:107` (REQ-CON-043): every counted supplier has a different postcode. Counting distinct postcodes instead of supplier rows passes both suites, but would give too low a count on real data. Suggested: give two suppliers the same postcode.
- NON-BLOCKING: the eight findings of attempt 1 are still open (REQ-CON-002, 004, 005, 008, 010, 011, 018, 024, 026, 041). This change did not touch the tests they name.

VERDICT: PASS
