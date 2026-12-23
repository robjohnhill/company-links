---
id: ADR-0004
title: Check and repair rows in one streaming Python pass, and load with DuckDB
status: approved
owner:
approved_by: autopilot
supersedes: ADR-0003
date: 2026-12-23
---

# ADR-0004: Check and repair rows in one streaming Python pass, and load with DuckDB

## Context and problem statement
The real Companies House snapshot (5.7 million rows) holds one record split over
two physical lines by a line break between fields. ADR-0003 allows a Python pass
that only checks rows, and DuckDB rejects the split record, so the file cannot be
loaded. REQ-CH-030 requires such records to be joined, and REQ-CH-031 requires
empty lines to be ignored. The limits of ADR-0003 still apply: under 10 minutes
and 4 GB (REQ-NFR-001, REQ-NFR-002), a failed load changes nothing (REQ-CH-017),
errors carry no row content (REQ-CH-029), and the user's file is not modified.

## Considered options
1. The streaming row check also joins split records, writing a repaired copy of
   the CSV for DuckDB only when one is needed (a zip is extracted through the
   check, so there is one CSV on disk).
2. Insert the joined rows from Python after DuckDB skips the bad lines
   (`ignore_errors`). This hides other bad rows and gives a second load path.
3. Always write a cleaned copy of every file. Simpler control flow, but a
   needless multi-gigabyte write for a clean CSV.

## Decision outcome
**Chosen: option 1**, because DuckDB stays the only thing that parses values into
the database, and the pass that already reads every line is where a split is seen.

- The pass reads rows one at a time and holds at most one short row. It may join
  that row's text to the next non-empty line and write text to a copy of the CSV.
  It never converts, normalises or inserts values.
- Only the repair defined by REQ-CH-030 is allowed. Every other bad row fails
  the load, and every repair is counted in `load_runs.repaired_rows`.
- The source file is never modified. Copies go in a temporary directory beside
  the database and are removed on success and failure.
- Kept from ADR-0003: the check runs on every load and either it or DuckDB's
  strict reader can reject the file; a space after a closing quote is malformed
  quoting; DuckDB `read_csv` reads every field as text with no sniffing;
  normalisation and matching keys are SQL, with `links.companies.keys` their only
  implementation; validation runs on a temporary staging table; `companies` and
  the `load_runs` row are written in one transaction; DuckDB exception messages
  are never printed or logged.

### Consequences
- Good: the real snapshot loads; repairs are visible in the counts; a zip needs
  no more disk than before.
- Bad: DuckDB may load text that differs from the source by the joins. A plain CSV
  that needs a repair is read once more and needs disk space for a second copy.
  A file that only DuckDB rejects still gives no line number.
