---
issue: #2
---
# Request

Load Contracts Finder contract awards and link suppliers to companies

Adds money: which companies win public contracts.

Source: Contracts Finder OCDS search API,
https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search, filtered by
publication date range and the award stage, paged. Output is based on OCDS 1.0 with
some 1.1 additions, so field paths may vary. Awarded suppliers carry a Companies
House number (identifier scheme GB-COH, e.g. "GB-COH-02807736") only when the buyer
entered it; roughly a third to a half of supplier records have one.

What I want:
- `links load contracts --from YYYY-MM-DD --to YYYY-MM-DD` loads awards into
  DuckDB: notice/OCID, title, buyer, award date, value and currency, and each
  awarded supplier (name, address postcode, identifiers). Re-running a range is
  idempotent; each load is recorded in `load_runs`.
- Supplier → company linking, recorded in a `supplier_company_links` table with
  the method and a confidence:
  1. exact: the GB-COH number matches a company in `companies`;
  2. partial: normalised supplier name + normalised postcode match exactly one company
     (same normalisation as feature 001);
  3. partial, name only: normalised name matches exactly one active company (lower
     confidence). Ambiguous or missing matches are recorded as unmatched with the reason.
- `links stats` adds contract counts and link coverage by method (counts only).

Tests use recorded synthetic OCDS pages served by a local fixture server.

Facts from a real call (2026-12-23) to
`.../Published/Notices/OCDS/Search?publishedFrom=2026-12-01T00:00:00&publishedTo=2026-12-02T00:00:00&stages=award&limit=5`:
- The response is an OCDS 1.1 release package: `releases[]`, plus `links.next` holding the URL of the next
  page (a `cursor` query parameter) when there are more results. Follow `links.next` until it is absent.
- Each release has `ocid`, `id`, `date`, `tag`, `tender`, `buyer`, `parties[]` and `awards[]`.
- Parties carry `roles` (e.g. `["buyer"]`, `["supplier"]`), `name`, `identifier` {`scheme`, `id`, `legalName`}
  and `address` (`streetAddress`, `locality`, `postalCode`, `countryName`; any may be missing, e.g. a supplier
  with only `streetAddress`). Suppliers with a Companies House number have `identifier.scheme` "GB-COH" and
  `identifier.id` the bare number, e.g. "01958909". Buyers use other schemes (e.g. "GB-SRS").
- `awards[]` have `id`, `status`, `date`, `datePublished`, `value` {`amount`, `currency`}, `contractPeriod`,
  and `suppliers[]` of {`id`, `name`} that refer to a party `id` in the same release.
Make fixture pages follow this shape, including a missing postcode, a supplier without GB-COH, and a
multi-page result linked by `links.next`. Be polite to the service: one request at a time, retry with
backoff on HTTP 429/5xx.

This feature builds on feature 001 (companies table, normalised name and postcode keys), which is in PR #4.
