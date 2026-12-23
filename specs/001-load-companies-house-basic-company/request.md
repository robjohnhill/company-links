---
issue: #1
---
# Request

Load Companies House basic company data into DuckDB

The backbone every other feed links to: every UK company, keyed by company number.

Source: Companies House "Free Company Data Product", a monthly bulk CSV of all live
companies (about 5.5 million rows), published as zip files on
https://download.companieshouse.gov.uk/en_output.html (one "as one file" zip, named
like BasicCompanyDataAsOneFile-YYYY-MM-01.zip, plus split parts). Free, no key.
The CSV header row has the documented column names, some with a leading space
(e.g. " CompanyNumber"), and dotted names such as "RegAddress.PostCode",
"SICCode.SicText_1", "Accounts.AccountCategory". Dates are DD/MM/YYYY.

What I want:
- `links db init` creates the database schema (idempotent).
- `links download companies` finds the newest "as one file" zip on the download page
  (base URL configurable for tests) and saves it under data/raw/, skipping it if
  already downloaded.
- `links load companies --file PATH` (zip or csv) loads the snapshot into a
  `companies` table: company number (normalised: upper case, zero-padded to 8 where
  numeric), name, status, category, incorporation and dissolution dates, registered
  postcode, SIC codes, and the snapshot date (from the file name). Reloading the same
  snapshot replaces it; a newer snapshot replaces the table contents. Each load is
  recorded in a `load_runs` provenance table (feed, source file, snapshot date,
  rows, started/finished).
- Matching keys for later features: a normalised name (upper case, punctuation and
  "THE" removed, LIMITED/LTD, PUBLIC LIMITED COMPANY/PLC, LIMITED LIABILITY
  PARTNERSHIP/LLP and similar suffixes standardised) and a normalised postcode
  (upper case, single space before the inward code).
- `links stats` prints counts only: companies by status, and the latest snapshot date.
- The full file must load in well under 10 minutes on a laptop with bounded memory:
  use DuckDB's CSV reader, not row-by-row Python.

Tests use a small synthetic CSV and zip with the real header layout and a local
fixture HTTP server for the download page. Follow the app contract and data
protection rules in CLAUDE.md.

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 21:12 UTC

Answers to the Gate 1 questions and blocking findings:

1. Older snapshot: refuse it with a clear error and a non-zero exit, leaving `companies` and `load_runs` unchanged.
2. Name key suffixes: standardise to the English short form, so Welsh and English forms match:
   LIMITED, LTD, CYFYNGEDIG, CYF -> LTD; PUBLIC LIMITED COMPANY, PLC, CWMNI CYFYNGEDIG CYHOEDDUS, CCC -> PLC;
   LIMITED LIABILITY PARTNERSHIP, LLP, PARTNERIAETH ATEBOLRWYDD CYFYNGEDIG, PAC -> LLP;
   COMMUNITY INTEREST COMPANY, CIC -> CIC; LIMITED PARTNERSHIP, LP -> LP. Only as the final word(s) of the name.
   "&" becomes "AND" before punctuation is removed.
3. Postcode key: null for anything not in UK postcode format (overseas, partial, empty); the original stays in `postcode`.
4. No database or schema: `links load companies` creates the schema automatically (as `db init` would). `links stats` on a missing or empty database prints "no snapshot loaded" and exits 0.
5. Any failed load (corrupt zip, zip with no CSV, missing required column, malformed or truncated row, failure partway such as disk full) leaves `companies` and `load_runs` exactly as they were: the load is one transaction. Add scenarios for a corrupt zip, a zip with no CSV and a malformed row.
6. Company numbers: a row with an empty company number is rejected and counted (the load continues; the rejected count is stored in `load_runs` and shown by `links stats`). Two rows with the same company number after normalisation fail the whole load (a sign of a bad file), leaving the tables unchanged, and the error names the number.
7. Memory limit of 4 GB is fine. Staging runs the CLI in the release container with host networking and the scenario temp directory as its working directory (CLAUDE.md), so fixture servers on localhost work there.

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 21:14 UTC

Answers to Gate 1 attempt 2:

1. A snapshot with no loadable rows (header only, or every row rejected) is a bad file: the load fails and leaves `companies` and `load_runs` unchanged. Add header-only and all-rejected rows to the REQ-CH-017 scenario outline and limit REQ-CH-026 to loads with at least one loadable row.
2. "&" becomes the word AND with a space on each side, then repeated spaces collapse: "Invented&Sons Limited" -> `INVENTED AND SONS LTD`.
3. Hyphens and slashes become spaces (so "SMITH-JONES" and "SMITH JONES" match); other punctuation is deleted (so "P.L.C." -> PLC).
4. Error messages give the line number and cause only, never the row's content (no names in logs).

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 21:56 UTC

Change after a real-data check (owner, via Claude under R17).

The real Companies House snapshot (BasicCompanyDataAsOneFile-2026-12-23.zip, 5,701,006 records) fails to load:
"error: line 23959: too few fields". It has exactly one broken record: a line break between two fields
(outside quotes) splits the record across two physical lines. The first line has 52 fields; the next
physical line starts with a comma and has 4 fields (the first empty), so joining them gives exactly the
55 header fields. The file also ends with an empty line. Every other record has 55 fields.

Requirements change:
- New REQ-CH-030: WHEN a physical line starts with a comma and joining it to the previous line (without the
  line break) gives a row with exactly the header's number of fields, the system SHALL load the joined row
  and count it as repaired; `load_runs` stores the repaired count and `links stats` shows it.
- Empty lines (including a trailing empty line) are ignored, not errors.
- Any other malformed row still fails the load (REQ-CH-017 unchanged).
- Add a scenario with a split record that is repaired, and one where joining does not give the header's
  field count, which still fails.
Design: the repair happens in the streaming Python row check (it already reads every line) by writing a
repaired copy only when a repair is needed, or an equivalent approach that keeps DuckDB loading the rows;
the 10-minute and 4 GB limits still hold. Task T14 implements it.

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 21:58 UTC

Answer to Gate 1 attempt 3 (owner, via Claude under R17):

No migration is needed. This feature has never been released or merged; the only database with the earlier
`load_runs` schema was a throwaway created by a local test of this branch, and it has been deleted. The
schema is defined once, by this feature, including `repaired_rows`. Do not add migration requirements;
schema migrations start with the first released schema (a later feature). Mention this in the open
questions/decisions so Gate 1 can pass.
