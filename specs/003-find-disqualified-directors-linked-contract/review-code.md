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
