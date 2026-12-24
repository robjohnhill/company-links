---
id: ADR-0003
title: Check every row in Python on every load, and load with DuckDB
status: superseded
owner:
approved_by: autopilot
supersedes: ADR-0001
date: 2026-12-23
---

# ADR-0003: Check every row in Python on every load, and load with DuckDB

## Context and problem statement
ADR-0001 reads the file with DuckDB's strict CSV reader and rescans it in Python
only after a failure. Building the load showed that DuckDB 1.5.6 accepts two bad
rows (`specs/001-load-companies-house-basic-company/phases/spec-gap-T9.md`):

- an unquoted comma in a name, when the last column is empty: the surplus field
  is dropped and every value shifts one column to the right;
- a space after a closing quote (`"B" ,`).

A bad file must change nothing (REQ-CH-017), so both must fail the load. The other
limits of ADR-0001 still apply: 5.5 million rows in under 10 minutes below 4 GB
(REQ-NFR-001, REQ-NFR-002), and errors with a line number and cause but no row
content (REQ-CH-028, REQ-CH-029).

## Considered options
1. Run the streaming Python row check (`diagnose.first_bad_row`) on every load, as
   well as DuckDB's strict reader. Either one can reject the file.
2. Check only field counts in Python. Faster, but the parsers still disagree on a
   space after a closing quote.
3. Add a surplus DuckDB column with `null_padding`. It rejects valid multi-line
   fields when parallel, and silently drops a cut-off row when serial.

## Decision outcome
**Chosen: option 1**, because it catches both cases at an acceptable cost: about
50 seconds for 5.5 million rows, extrapolated from 3.5 seconds for 400,000.

- One validation pass in Python is allowed. It reads and checks rows one at a
  time; it never builds, keeps or inserts them.
- A space after a closing quote is malformed quoting.
- Loading is unchanged from ADR-0001: DuckDB `read_csv` reads every field as text,
  with strict parsing and no sniffing; normalisation and matching keys are SQL
  expressions, and `links.companies.keys` is their only implementation;
  validation runs on a temporary staging table; the replacement of `companies` and
  the `load_runs` row are written in one transaction.
- DuckDB exception messages are never printed or logged.

### Consequences
- Good: rows DuckDB would silently accept are rejected; bad rows get their line
  and cause from one place; no error text from DuckDB can leak a name.
- Bad: every successful load reads the CSV twice and takes longer. A file that
  either parser rejects fails, and if only DuckDB rejects it the error has no
  line number. Keys can only be computed through DuckDB.
