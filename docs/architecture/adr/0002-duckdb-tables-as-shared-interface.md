---
id: ADR-0002
title: DuckDB tables are the shared interface, holding one snapshot per feed
status: superseded
owner:
approved_by: autopilot
supersedes:
date: 2026-12-23
---

# ADR-0002: DuckDB tables are the shared interface, holding one snapshot per feed

## Context and problem statement
Later features and tests read the database file directly, so its table shapes are
costly to change. `companies` is large and is rebuilt from a public file every
month.

## Considered options
1. Keep history: append each snapshot, or maintain slowly changing rows.
2. Hold the current snapshot only, with a primary key on `company_number`.
3. Hold the current snapshot only, with no constraints or indexes. The loader
   enforces uniqueness before it writes.

## Decision outcome
**Chosen: option 3.** History is out of scope. A primary key index on 5.5 million
rows costs load time and memory, and the loader must detect duplicates anyway to
name the number (REQ-CH-027).

Table and column names and types are fixed in the feature 001 design. Columns may
be added. Renaming, retyping or removing one needs a new ADR. There is no
migration framework: a database can be deleted and rebuilt from the source files.

### Consequences
- Good: small file, fast load, simple replacement.
- Bad: no history; other code must not assume the database enforces uniqueness;
  `load_runs` history is lost if the database is deleted.
