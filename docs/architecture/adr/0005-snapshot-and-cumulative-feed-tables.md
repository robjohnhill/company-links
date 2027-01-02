---
id: ADR-0005
title: Tables are the shared interface; contracts accumulate, links are derived
status: superseded
owner:
approved_by: robjohnhill
supersedes: ADR-0002
date: 2026-12-23
---

# ADR-0005: Tables are the shared interface; contracts accumulate, links are derived

## Context and problem statement
ADR-0002 made the DuckDB tables the shared interface and said each feed holds one
snapshot. Contracts Finder is not a snapshot: it is queried by publication date
range, so one load returns only part of the data (REQ-CON-015). Supplier links
depend on two feeds that are loaded at different times. A real database with the
feature 001 schema already exists and must gain a column (REQ-CON-034).

## Considered options
1. Contracts hold only the last range loaded, like `companies`.
2. Keep every release and derive the current award in a view.
3. Keep one current row per award, replaced by the latest release; rebuild all
   supplier links as derived data.

For schema changes: (a) delete and reload the database; (b) a versioned migration
framework; (c) additive, idempotent statements in `db.init_schema`.

## Decision outcome
**Chosen: options 3 and (c)**, because they meet the requirements with the least
stored data and no new dependency.

- Table and column names and types are fixed in the feature designs. Columns may
  be added. Renaming, retyping or removing one needs a new ADR.
- No primary keys, constraints or indexes. Loaders enforce uniqueness before they
  write.
- `companies` holds the current snapshot only (unchanged from ADR-0002).
- `contracts` and `contract_suppliers` are cumulative, keyed by
  (`ocid`, `award_id`), holding the content of the latest release seen. Release
  history is not kept, and awards are never removed for being absent from a result.
- `supplier_company_links` is derived data: always rebuilt whole, never edited.
- Schema upgrades are additive `IF NOT EXISTS` statements in `db.init_schema`,
  appended so that new and upgraded databases have the same column order. There
  is no migration framework.

### Consequences
- Good: simple queries, no duplicates, existing databases upgrade in place.
- Bad: no award history; a wrong later release overwrites a right one. Re-linking
  cost grows with the number of stored suppliers. A database can still be rebuilt
  from the sources, but contracts need the same date ranges loaded again, and the
  service may return different content by then.
