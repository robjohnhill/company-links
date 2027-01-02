---
id: ADR-0007
title: Contract awards from several sources share tables; exact republications are deleted
status: approved
owner:
approved_by: Robert Hill
supersedes: ADR-0005
date: 2027-01-02
---

# ADR-0007: Contract awards from several sources share tables; exact republications are deleted

## Context and problem statement
Find a Tender is a second source of awards. The same `ocid` and award id may
exist in both services (REQ-FTS-009). Find a Tender releases of one `ocid` do not
replace each other: later releases usually carry other award ids, and sometimes
repeat an award under a new id (REQ-FTS-010, 032, 033). ADR-0005 keys contract
tables by (`ocid`, `award_id`) and never removes an award.

## Considered options
1. Separate tables for each source.
2. The same tables with a `source` column; keep every release and hide
   republications in a view.
3. The same tables with a `source` column; keep one current row per
   (`source`, `ocid`, `award_id`) and delete exact republications at load time.

## Decision outcome
**Chosen: option 3.** Option 1 would make linking, officer loading, stats and the
report read every source separately. Option 2 stores release history that no
requirement needs, and every reader would have to use the view.

Carried over from ADR-0005, unchanged:
- Table and column names and types are fixed in the feature designs. Columns may
  be added. Renaming, retyping or removing one needs a new ADR.
- No primary keys, constraints or indexes. Loaders enforce uniqueness before they
  write.
- `companies` holds the current snapshot only.
- `supplier_company_links` is derived data: always rebuilt whole, never edited.
- Schema upgrades are additive `IF NOT EXISTS` statements in `db.init_schema`,
  appended so that new and upgraded databases have the same column order. There
  is no migration framework.

Changed:
- `contracts`, `contract_suppliers` and `supplier_company_links` carry `source`,
  and an award is keyed by (`source`, `ocid`, `award_id`). Every statement that
  joins, replaces or deletes awards uses all three. Rows that existed before are
  `Contracts Finder`, which is also the column default.
- The tables are cumulative and hold the content of the highest-ranked release
  seen of each key. An award is never removed for being absent from a result. A
  Find a Tender award **is** removed when a higher-ranked release makes it
  `unsuccessful` or republishes it exactly. Nothing is remembered about a removed
  award.
- Awards published on both services are kept twice and never merged.

### Consequences
- Good: one set of readers for all sources; a third source needs no new table.
- Good: existing databases upgrade in place with no reload.
- Bad: removal is destructive. If the award that caused it later changes, the
  removed award comes back only when its date range is loaded again, so the
  database can depend on load order in that case.
- Bad: a query that forgets `source` silently mixes services.
- Bad: no award history; totals across sources would double count.
