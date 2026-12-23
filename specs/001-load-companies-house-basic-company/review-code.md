## Attempt 1

Checked: the diff `main...HEAD` (at `1c7b0f5`) against the requirements and design. Unit tests 98/98,
lint clean, acceptance 78/78 (1 `@manual` skipped). Extra probes used synthetic data only.

- BLOCKING: `src/links/companies/load.py:97` (REQ-CH-009, REQ-NFR-001; design 4.3 "CSV dialect"): a valid CRLF
  snapshot with a line break inside a quoted field can fail to load, depending on where that field falls in the file.
  The design says such files are valid.
  - **Reproduced:** one quoted CRLF placed at, or up to 5 bytes after, byte 8,000,000, 16,000,000 or 32,000,000 made
    `read_csv` raise every time (offsets 0, 1, 2 and 5 tested), although `first_bad_row` returned `None`. Offsets
    -400 to -1, 20 and 100 loaded. Two of twelve 200,000-row CRLF files with such names and ordinary dates also
    failed: DuckDB tried to parse `United Kingdom`, a value from another column, as a date.
  - **Effect:** the snapshot cannot be loaded at all, and the user sees only
    `error: load companies failed (NotImplementedException)` (or `InvalidInputException`), with no line number.
    I found no case where wrong rows were stored: every load that succeeded matched the source.
  - **Cause:** DuckDB 1.5.6's parallel CSV scan. Setting `threads=1` does not avoid it.
  - **Suggested fix:** add `parallel = false` to the `read_csv` call. With it, all the boundary cases and both
    failing 200,000-row files loaded. A synthetic 5.5 million row load took 74 s with a 2.2 GB peak, against 63 s
    and 1.7 GB as shipped, so both NFR limits still hold.
  - **Tests:** add a unit test with a quoted CRLF on the 8,000,000-byte boundary. The existing `test_dialect`
    (`tests/test_load.py:105`) uses files too small to show this.
- NON-BLOCKING: `src/links/companies/diagnose.py:35` (REQ-CH-009, REQ-CH-028): an empty line before the header makes
  a good file fail with `line 2: invalid date in IncorporationDate`, because the header is checked as a data row.
  `snapshot.read_header` (`src/links/companies/snapshot.py:79`) skips such lines, and design 4.3 says wholly empty
  lines are ignored. Track "header seen" instead of `start > 1`, and add a test.
- NON-BLOCKING: `src/links/companies/snapshot.py:82` (REQ-CH-028): the mapping from `csv` error text to a cause is
  duplicated in `diagnose._csv_cause` (`src/links/companies/diagnose.py:47`). The two also use different field limits
  (128 KiB for the header, 2 MiB for rows). Share one helper.
- NON-BLOCKING: `src/links/companies/diagnose.py:1` (REQ-CH-028): the docstring says the check runs "after a load has
  failed". Since ADR-0003 it runs on every load.

No other defects found:
- **Design drift:** none in components, signatures, schema, messages or connection settings.
- **Traceability:** every code commit cites REQ-IDs, and files changed match each task's `Files:` list.
- **Unit tests:** every dev task has tests that check behaviour, including the rollback between `DELETE` and `COMMIT`.
- **Safety:** DuckDB error text is never printed, and zip member names are never used as paths.
- **Script-first (REQ-SCR-012):** the three new scripts exist, are tested and have rows in `docs/scripts.md`.

VERDICT: FAIL
