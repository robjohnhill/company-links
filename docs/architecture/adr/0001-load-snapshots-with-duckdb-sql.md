---
id: ADR-0001
title: Load snapshots with DuckDB's CSV reader and set-based SQL
status: superseded
owner:
approved_by: autopilot
supersedes:
date: 2026-12-23
---

# ADR-0001: Load snapshots with DuckDB's CSV reader and set-based SQL

## Context and problem statement
A full snapshot has about 5.5 million rows and must load in under 10 minutes below
4 GB (REQ-NFR-001, REQ-NFR-002). A bad file must change nothing (REQ-CH-017), and
errors must give a line number and cause without any row content (REQ-CH-028,
REQ-CH-029). DuckDB's CSV error messages can quote the offending line. The same
matching keys will be needed by later feeds.

## Considered options
1. Parse and transform every row with Python's `csv` module, then insert.
2. Read with DuckDB's CSV reader, transform in SQL, and take line numbers from
   DuckDB's error text.
3. Read with DuckDB's CSV reader and transform in SQL. Only after a failure,
   rescan the file with Python's `csv` module to find the line and cause.

## Decision outcome
**Chosen: option 3.**

- DuckDB `read_csv` reads every field as text, with strict parsing and no sniffing.
- Normalisation and matching keys are SQL expressions. `links.companies.keys` is
  their only implementation, and later feeds use it too.
- Validation runs on a temporary staging table. The replacement of `companies` and
  the `load_runs` row are written in one transaction.
- DuckDB exception messages are never printed or logged.

### Consequences
- Good: the successful path has no row-by-row Python; a failed load rolls back;
  no error text from DuckDB can leak a name.
- Bad: a bad file is read twice. The two parsers could disagree, in which case
  the error has no line number. Keys can only be computed through DuckDB.
