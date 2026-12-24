# Code review: 003-find-disqualified-directors-linked-contract

## Attempt 1

Checked: the feature 003 task commits (`f96ca41..729c4b7`). The diff against `main` also holds features 001 and 002, which
have their own reviews and were not reviewed again. The feature's source and scripts were read in full.

- Unit tests: 388/388 pass.
- **REQ-NFR-004:** `scripts/measure_disqualified.py --officers 100000` took 104.3 s in total with a 195 MB peak (limits
  300 s and 4 GB).
- Not run in this review: the acceptance suite, lint, and `scripts/check_rate_limit.py` (the `@manual` REQ-DISQ-007
  scenario). For the report and match tests, only the test names and the start of the report test file were read.

Findings (none blocking):

- NON-BLOCKING: `src/links/loaders/companies_house_api.py:141` (REQ-DISQ-008): `Retry-After` has no upper bound. A very large
  value makes the load sleep silently for that long, or fail as `OverflowError` if it is beyond what `sleep` accepts. The
  requirement asks to wait at least the given time, so a limit needs a specification decision.
- NON-BLOCKING: `src/links/disqualified/report.py:190` (REQ-DISQ-038): a missing currency is written as
  `(currency not known)`, where design 4.7 says a missing value is `not known`. The meaning is clear; align the text or the
  design.
- NON-BLOCKING: `src/links/stats.py:16` (REQ-DISQ-046): the overlap and permission status texts are copied from
  `src/links/disqualified/match.py:13`. If one changes, the counts silently become 0. Import `OVERLAP` and `PERMITTED`.
- NON-BLOCKING: `src/links/disqualified/fetch.py:29` (REQ-DISQ-026): a module-level weak dictionary remembers the details
  read in a run, and `load_disqualifications.py:126` (`records`) already reads each officer once. One mechanism is enough;
  holding it in the run's own objects would avoid global state.
- NON-BLOCKING: `src/links/disqualified/load_officers.py:72` and `src/links/disqualified/load_disqualifications.py:78`
  (REQ-DISQ-012, REQ-DISQ-028): the transaction, run record and batched insert are written out twice. A shared helper would
  keep the two loads the same.

No other defects found:
- **Security:** the key goes only into the request header. Redirects are not followed, plain HTTP is limited to `localhost`
  and `127.0.0.1` without a proxy, and errors are fixed text or a class name. Cache paths are hashed and bodies reduced by
  allow-lists. CSV formula prefixes and Markdown code spans follow the design.
- **Failure handling:** both loads fetch with the database closed, write in one transaction, roll back on any exception and
  purge the cache only after the commit.
- **Matching:** period ends, unknown start, unreadable end, single-permission cover and repeated company rows follow
  design 4.6.
- **Design drift:** none in components, tables, signatures or output lines, apart from the currency text above.
- **Traceability and files:** every task commit cites REQ-IDs and stays within its task's `Files:` list.
- **Unit tests:** every dev task has unit tests; those read in full check behaviour.
- **Script-first (REQ-SCR-012):** the three new scripts exist, are tested and have rows in `docs/scripts.md`.

VERDICT: PASS

## Attempt 2

Scope: the change after P7 (T20 and T21, `729c4b7..HEAD`), plus a second full read of the feature's source, scripts and
unit tests except `test_stats.py` and the script tests. No file under `src/` or `tests/` has changed since attempt 1.
Features 001 and 002, and the synced factory files, were not reviewed line by line. `specs/steps/` belongs to the test
review (P7).

Checks run:
- Unit tests: 388/388 pass.
- Acceptance suite (`cucumber` command): 249 scenarios pass, 0 fail, 5 skipped by tag.
- Lint, `spec_lint.py` and `factory_conformance.py`: clean.
- Not run: the `@realdata` scenario (P5 records it as pending, `COMPANIES_HOUSE_API_KEY` is not set), and the two
  `@manual` scenarios. Attempt 1 measured REQ-NFR-004 on the same source.

New findings:

- NON-BLOCKING: `docs/scripts.md:11` (REQ-NFR-006): the `scripts/factory_cmd.py` row lists only
  `unit|lint|typecheck|cucumber`. The `realdata` command and the `FACTORY_FEATURE` variable it needs (design section 8)
  are missing, so the catalog does not show how to run the check. `CLAUDE.md:48` has the same list. Neither edit was in
  T20's scope.
- NON-BLOCKING: `CLAUDE.md:18` (REQ-NFR-006): T20 is a dev task with no unit test. It changes one documentation rule and
  no behaviour, so there is nothing to unit test, and this is not counted as a REQ-CRV-003 failure. The rule itself is
  guarded by the passing `@REQ-NFR-006` scenario.

Still open from attempt 1, all non-blocking:

- NON-BLOCKING: `src/links/loaders/companies_house_api.py:141` (REQ-DISQ-008): `Retry-After` has no upper bound.
- NON-BLOCKING: `src/links/disqualified/report.py:190` (REQ-DISQ-038): `(currency not known)` differs from the
  `not known` of design 4.7.
- NON-BLOCKING: `src/links/stats.py:16` (REQ-DISQ-046): status texts are copied from `match.py` instead of imported.
- NON-BLOCKING: `src/links/disqualified/fetch.py:29` (REQ-DISQ-026): module-level memory of details duplicates `records`
  in `load_disqualifications.py`.
- NON-BLOCKING: `src/links/disqualified/load_officers.py:72` and `src/links/disqualified/load_disqualifications.py:78`
  (REQ-DISQ-012, REQ-DISQ-028): the transaction, run record and batched insert are written twice.

No other defects found:
- **REQ-NFR-006:** the `cucumber` command and the staging `tests` command exclude `@realdata`; the production `smoke`
  command selects `@smoke`, which the `@realdata` scenario does not carry. The PR workflow runs only `unit`, `lint`,
  `typecheck` and `cucumber`.
- **T20:** the `CLAUDE.md` text matches design section 5; the data protection rules and the managed section are unchanged.
- **Files and traceability:** the T20 and T21 commits change only their listed files and cite REQ-NFR-006.
- **Design drift:** none beyond the currency text above. Design 4.11 needs no source, CLI or schema change, and none was
  made.
- **Unit tests:** every dev task that changes code has unit tests. The match and report tests, only partly read in
  attempt 1, check statuses, end-day boundaries, permission cover, escaping and exact output.
- **Script-first (REQ-SCR-012):** the real-data check runs through existing scripts; the feature's three new scripts exist
  and have rows in `docs/scripts.md`.

VERDICT: PASS
