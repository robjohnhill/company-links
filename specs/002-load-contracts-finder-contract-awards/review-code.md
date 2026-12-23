## Attempt 1

Checked: the feature 002 commits up to `f9e94dd`, against the requirements and design. `main` does not contain feature
001 yet, so `main...HEAD` also shows that feature's code; it was reviewed in its own folder, and only the parts that
002 changes were reviewed here. Unit tests 214/214, lint clean, acceptance 155/155 (2 `@manual` skipped).

Extra checks (synthetic data only):
- **Limits (REQ-NFR-003):** `scripts/measure_contracts.py` with 10,000 awards against 5.5 million companies took 20.0 s
  with a 232 MB peak. The database was on a memory-backed `/tmp`, not an SSD, so the `@manual` scenario still has to be
  run on disk before release.
- **Odd input:** 11 hand-made responses were sent through the CLI. A NUL character, `NaN`, a byte order mark and the
  years 1 and 9999 load. A 5,000-digit integer and invalid UTF-8 are refused as `response is not a release package`.
  The three that fail less well are the first two findings.

Findings:

- NON-BLOCKING: `src/links/contracts/parse.py:103` (`_text`; REQ-CON-008, REQ-CON-010): one text value holding a lone
  UTF-16 surrogate makes the whole load fail.
  - **Reproduced:** a tender title, and separately a supplier name, containing `\ud83d` without its second half (for
    example an emoji cut by a length limit) gives `error: load contracts failed (RuntimeError)`. Valid JSON can carry
    this escape, and the insert into DuckDB fails on it.
  - **Effect:** no date range containing that release can be loaded, and the message does not say why. Design section 7
    asks for tolerant parsing, "never a crash".
  - **Why not blocking:** the failure is clean, as REQ-CON-008 requires for a write failure. The input is malformed text
    that the design does not mention, and I have no evidence that the real service sends it.
  - **Suggested fix:** replace lone surrogates in `_text`, for example with
    `value.encode("utf-8", "replace").decode("utf-8")`, and add a parsing test.
- NON-BLOCKING: `src/links/loaders/contracts_finder.py:83` (REQ-CON-008): a number whose exponent is beyond `Decimal`'s
  range, such as `1e99999999999999999999`, raises `decimal.InvalidOperation`, which `except (ValueError, RecursionError)`
  does not catch.
  - **Effect:** the user sees `error: load contracts failed (InvalidOperation)` instead of
    `response is not a release package`. Nothing is changed and nothing leaks.
  - **Suggested fix:** also catch `ArithmeticError`, and add the case to `test_response_that_is_not_a_release_package`.
- NON-BLOCKING: `src/links/contracts/link.py:99` and `src/links/contracts/load.py:61` (REQ-CON-008, REQ-CON-037): the
  begin, commit, roll back and close sequence is written out twice, comments included. A small context manager in
  `db.py` would keep the two all-or-nothing paths the same.
- NON-BLOCKING: `specs/002-load-contracts-finder-contract-awards/traceability.md:8` (REQ-CON-002; also the REQ-CON-010
  row): the generated table lists untracked `__pycache__/*.pyc` files as tests. This was also reported for feature 001;
  the fix belongs in the factory's `scripts/traceability.py`.

No other defects found:
- **Requests:** paging, the same-server check, refused redirects, retries, waits and response closing match design 4.2,
  and error messages carry no response content.
- **Storage and linking:** ranking, replacement, rollback, the link rules and their order, and the unmatched reasons
  match design 4.3 to 4.5.
- **Design drift:** none in components, signatures, schema, messages or stats output.
- **Traceability:** every code commit cites REQ-IDs, and the files changed by T1 to T13 match their `Files:` lists.
- **Unit tests:** every dev task has tests that check behaviour, and they cover the cases in design 4.8.
- **Script-first (REQ-SCR-012):** the new and changed scripts exist, are tested and have rows in `docs/scripts.md`.

VERDICT: PASS
