# Test review: 004-load-find-tender-contract-awards

## Attempt 1

Reviewed at `13ac523`: the tests and steps of feature 004, and its changes to the steps and scenarios of features 001 to 003.

**Evidence**
- Unit suite re-run: 487 tests pass. Acceptance suite re-run: 324 scenarios pass, 0 fail, matching the P5 summary. No step is undefined. 8 scenarios are skipped by tag; 3 belong to this feature (2 `@manual`, 1 `@realdata`).
- Not run in this review: the `@realdata` scenario and the REQ-NFR-007 measurement, because both needed an approval that was not available. The P5 summary records `realdata: 1/1`.
- `traceability.md`: no `**none**` rows. Every functional REQ-ID has a unit test that runs. REQ-FTS-030 has only a `@manual` scenario, but `tests/test_refresh_tenders.py` runs the script against a stand-in `links` package.
- 59 single faults were put into scratch copies of `src/links/`. The unit tests caught 46. The other 13 also passed the scenarios of features 003 and 004. In those copies one feature 003 scenario (`acceptance.feature:495`) errored with or without a fault, so it was ignored; it passes in the repository. Two of the 13 break no requirement: which of two equally ranked copies in one result is kept, and a body length check that the standard library also makes. The findings below cover the other 11.
- Steps use the CLI, the fixture service and its request log, the DuckDB tables, the report files and the script (design section 4). None is pending or swallows an error. Checks that something is absent first confirm there was something to check. `tests/test_cli_tenders.py` mocks the load module, but the scenarios run the real one.
- `@smoke` scenarios are safe in production: each uses its own temporary directory, synthetic data and a local fixture service.

**Findings**
- BLOCKING: `tests/test_contracts_link.py:190`, `specs/steps/tenders_link_steps.py:227` (REQ-FTS-023, REQ-FTS-024): no test protects the rule that the name must agree. Removing `AND u.name_key = s.name_key` from the join at `src/links/contracts/link.py:91` passes both suites. The linking SQL only considers companies whose name some supplier has, and in every wrong-name test no supplier has the name of the company that owns the number. With two suppliers, `ALPHA LTD` and `GAMMA LTD`, both giving the number of company `ALPHA LTD`, the faulty code links `GAMMA LTD` to that company with confidence 0.9. Real data can hold such a pair, and the officers and the disqualified report would then be those of the wrong company. The code is correct today. Needed: in `test_unlabelled_number_of_another_name_is_not_used`, add a supplier with the name of company `99000001` (`ALPHA LTD`) and check that `S1` to `S3` are still linked as now. A scenario with two such suppliers would also cover it.
- NON-BLOCKING: `tests/test_stats.py:168` (REQ-CON-026, REQ-CON-043, design 4.6): `tender_block` always expects 0 for the Find a Tender lines for suppliers with a postcode, `company_number`, `name_postcode` and `name`, and the stats scenario does not check them. Printing a fixed 0 on any of these four lines passes both suites. Suggested: give the test a different non-zero count for each.
- NON-BLOCKING: `tests/test_stats.py:210` (REQ-FTS-028): counting Contracts Finder rows in `Unlabelled number, different name (Find a Tender)` passes both suites. Suggested: add a Contracts Finder supplier with no scheme and the number of a company with another name, and expect the same count.
- NON-BLOCKING: `tests/test_tenders_load.py:104`, `specs/steps/tenders_storage_steps.py:117` (REQ-FTS-019): `finished_at` always equal to `started_at` passes both suites. Suggested: patch `_utc_now` with increasing times and expect exactly those.
- NON-BLOCKING: `tests/test_tenders_load.py:156` (REQ-FTS-015, design 4.3): treating `Unsuccessful` in any letter case as unsuccessful passes both suites, though the design says the text must match exactly. Suggested: load an award with status `Unsuccessful` and expect it to be stored.
- NON-BLOCKING: `tests/test_disqualified_report.py:276` (REQ-DISQ-038, design 4.7): ordering contracts without `source` passes both suites, because the test's two awards share one key. Suggested: add a Find a Tender award whose `ocid` sorts before the Contracts Finder one.
- NON-BLOCKING: `tests/test_stats.py:239`, `tests/test_disqualified_report.py:310` (REQ-FTS-026, design 4.6): opening the database for writing in `stats` or the report passes both suites. The file's bytes stay the same either way, so the requirement itself is tested. Suggested: assert the `read_only` argument.
- NON-BLOCKING: `specs/004-load-find-tender-contract-awards/acceptance.feature:689` (REQ-NFR-007): no result of this `@manual` scenario is recorded, and this feature changed the linking SQL for both sources. Suggested: run `scripts/measure_contracts.py --feed tenders` on a database of 5.5 million synthetic companies before release and record the seconds and peak memory.
- NON-BLOCKING: `traceability.md:7`, `:9`, `:15`, `:31`, `:38`: compiled `__pycache__/*.pyc` files are listed as tests. Coverage is unaffected. The generator is a factory script, so the fix belongs in the software-factory repo.

VERDICT: FAIL

## Attempt 2

Reviewed at `cd3b60e`. Since attempt 1 the only test change is in `tests/test_contracts_link.py` (`2822d17`); `src/`, `specs/steps/` and the scenarios are unchanged, so the other checks of attempt 1 still hold and were not repeated.

**Evidence**
- Unit suite re-run: 487 tests pass. Acceptance suite re-run: 324 scenarios pass, 0 fail, 8 skipped by tag. No step is undefined.
- `traceability.md`: no `**none**` rows.
- The blocking finding of attempt 1 is fixed (REQ-FTS-023, REQ-FTS-024). `test_unlabelled_number_of_another_name_is_not_used` now has a supplier with the name of the company that owns the number. With `AND u.name_key = s.name_key` removed from the linking SQL in memory, that test fails; with the SQL unchanged, it passes. Three other faults in the same rule (used on Contracts Finder rows, number ignored in the join, wrong confidence) are also caught by the tests of that file.
- Not run in this review: the `@realdata` scenario (the P5 summary records 1/1) and the REQ-NFR-007 measurement.

**Findings**
- NON-BLOCKING: `tests/test_stats.py:168` (REQ-CON-026, REQ-CON-043), `tests/test_stats.py:210` (REQ-FTS-028), `tests/test_tenders_load.py:104` (REQ-FTS-019), `tests/test_tenders_load.py:156` (REQ-FTS-015), `tests/test_disqualified_report.py:276` (REQ-DISQ-038), `tests/test_stats.py:239` and `tests/test_disqualified_report.py:310` (REQ-FTS-026): the test gaps listed as non-blocking in attempt 1 are still open, with the same suggestions.
- NON-BLOCKING: `specs/004-load-find-tender-contract-awards/acceptance.feature:424` (REQ-NFR-007; attempt 1 gave a wrong line): still no recorded result of this `@manual` measurement. Suggested: run it before release and record the seconds and peak memory.
- NON-BLOCKING: `traceability.md:7`, `:9`, `:15`, `:31`, `:38`: compiled `__pycache__/*.pyc` files are still listed as tests. The fix belongs in the software-factory repo.

VERDICT: PASS
