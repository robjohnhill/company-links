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

## Attempt 2

Checked: the diff `main...HEAD` (at `771ef60`), concentrating on the fix `7ddd81c`. Unit tests 99/99, lint clean,
acceptance 78/78 (1 `@manual` skipped). Extra probes used synthetic data only.

The blocking finding of attempt 1 is fixed: `src/links/companies/load.py:101` (REQ-CH-009, REQ-NFR-001) now reads with
`parallel = false`.
- **Boundary cases:** 36 files with a quoted line break near byte 8,000,000, 16,000,000 or 32,000,000 (LF and CRLF)
  all loaded, with every name and number equal to the source. So did 8 random 200,000-row files.
- **Regression test:** `tests/test_load.py:119` fails when `parallel = false` is removed, so it does guard the fix.
- **No lost rows:** ADR-0003 warns that a serial scan with `null_padding` can drop a cut-off row. This load does not use
  `null_padding`. Cutting the last row at every byte gave either a `line 3` error or both rows loaded.
- **Limits:** `scripts/measure_load.py` on 5.5 million synthetic rows took 73.8 s with a 2,334 MB peak, inside
  REQ-NFR-001 and REQ-NFR-002.

Findings (the first three are carried over from attempt 1, not yet addressed):

- NON-BLOCKING: `src/links/companies/diagnose.py:35` (REQ-CH-009, REQ-CH-028): an empty line before the header still makes
  a good file fail with `line 2: invalid date in IncorporationDate` (reproduced). Design 4.3 says wholly empty lines are
  ignored. Track "header seen" instead of `start > 1`, and add a test.
- NON-BLOCKING: `src/links/companies/snapshot.py:82` (REQ-CH-028): the mapping from `csv` error text to a cause is
  duplicated in `src/links/companies/diagnose.py:47`, and the two use different field limits. Share one helper.
- NON-BLOCKING: `src/links/companies/diagnose.py:1` (REQ-CH-028): the docstring says the check runs "after a load has
  failed". Since ADR-0003 it runs on every load.
- NON-BLOCKING: `specs/001-load-companies-house-basic-company/design.md:168` (REQ-CH-009): step 7 of design 4.3 lists the
  `read_csv` options but not `parallel=false`. The code does not contradict the design, but the option is needed for
  correctness, so the architect should record it there.

No other defects found:
- **Design drift:** none in components, signatures, schema or messages.
- **Traceability:** every code commit cites REQ-IDs, and files changed match each task's `Files:` list.
- **Unit tests:** every dev task has tests that check behaviour.
- **Script-first (REQ-SCR-012):** the three new scripts exist, are tested and have rows in `docs/scripts.md`.

VERDICT: PASS

## Attempt 3

Checked: the diff `main...HEAD` (at `457c540`), concentrating on T14 (`6e95680`): split-record repair and empty lines.
Unit tests 116/116, lint clean, acceptance 84/84 (1 `@manual` skipped).

Extra checks (counts only for the real file; everything else synthetic):
- **Real snapshot:** `scripts/measure_load.py` on `BasicCompanyDataAsOneFile-2026-12-23.zip`, the file that failed
  before, loaded 5,701,004 rows, rejected 0 and repaired 1, in 76.1 s with a 2,291 MB peak. A separate count with
  Python's `csv` agrees: 5,701,003 complete data rows plus one 52 + 4 field split. The 5,701,006 records in
  `request.md` also count the header and both halves.
- **Limits (REQ-NFR-001, REQ-NFR-002):** 5.5 million synthetic rows took 93.7 s and 2,241 MB as a zip, and 134.0 s and
  2,287 MB as a plain CSV with one late split (the two-pass case).
- **Repair (REQ-CH-030, REQ-CH-031):** 400 random small files (CSV and zip, LF and CRLF, splits at any field, empty
  lines, quoted line breaks, empty names) all gave the expected numbers, names and repaired count.

Findings:

- NON-BLOCKING: `src/links/companies/snapshot.py:72` (REQ-CH-031, REQ-CH-028): a file that mixes LF and CRLF passes the
  row check, but DuckDB's strict reader then rejects it.
  - **Reproduced, CSV and zip:** a stray LF empty line in a CRLF file (and the reverse), or one row ending in LF in a
    CRLF file, gives `error: load companies failed (InvalidInputException)`, with no line number.
  - **Why not blocking:** design 4.3 describes the dialect as LF or CRLF and does not cover a mixture, no data is
    changed, and the real file loads. A split whose inner break differs from the file's line ending is repaired.
  - **Follow-up:** REQ-CH-031 read literally covers the stray empty line, so the spec should say whether mixed endings
    are supported. If so, normalise row endings in the copy; if not, report the line and a clear cause.
- NON-BLOCKING: `specs/001-load-companies-house-basic-company/traceability.md:10` (REQ-CH-004; also the REQ-CH-010 and
  REQ-CH-029 rows): the generated table lists untracked `__pycache__/*.pyc` files as tests. The fix belongs in the
  factory's `scripts/traceability.py`.

Earlier findings, all resolved:
- An empty line before the header now loads (`src/links/companies/diagnose.py:72`), with tests through DuckDB.
- The duplicated `csv` error mapping is gone: header and rows share `check_rows` and one field limit.
- The `diagnose.py` docstring is correct, and design 4.3 step 5 now lists `parallel=false`.

No other defects found:
- **Design drift:** none in components, signatures, schema, messages or connection settings; the old functions are removed.
- **Traceability:** every code commit cites REQ-IDs, and the files changed by T14 and T15 match their `Files:` lists.
- **Unit tests:** every dev task has tests that check behaviour, and T14 covers each case in design 4.6.
- **Safety:** row content does not reach error messages, the source file is only read, and temporary copies are removed.
- **Script-first (REQ-SCR-012):** the three new scripts exist, are tested and have rows in `docs/scripts.md`.

VERDICT: PASS
