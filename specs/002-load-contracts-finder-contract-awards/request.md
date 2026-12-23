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

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 22:28 UTC

Answers to Gate 1 (owner, via Claude under R17):

1. Re-linking: do not change feature 001's load. Add `links link suppliers`, which rebuilds
   `supplier_company_links` for every stored supplier against the current `companies` snapshot in one
   transaction, and run it at the end of every `links load contracts`. Record the companies snapshot date
   the links were made against; `links stats` shows it and prints a warning line when it is older than the
   latest companies snapshot ("links are older than the companies snapshot: run `links link suppliers`").
2. A `suppliers[]` entry with no `id`: use the party in the same release with role "supplier" and the same
   `name` if exactly one exists; otherwise store it under the generated id `<ocid>/<award id>/<position>`
   with its name and no identifiers, and count it in `load_runs` as "suppliers without id".
3. Release order: compare the full timestamp, not the day. A release with a missing or unreadable `date`
   is older than any dated release. For equal timestamps keep the release with the greatest `id` (string
   comparison), so the result never depends on input order.
4. Add the two-run scenario: the newer release loaded last, with a changed value and one supplier removed;
   the old supplier row and its link are gone.
5. Privacy risk accepted: storing supplier name, postcode and identifiers is needed for linking; the
   source is public (Open Government Licence); street addresses and contact points are not stored; CI and
   stats output counts only. Note it as a decision in requirements.md.

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 22:31 UTC

Answers to Gate 1 attempt 2 (owner, via Claude under R17):
1. Fix the fifth example of "Releases are ranked by full timestamp, then by id": the undated `rel-1`
   loaded after dated `rel-9` must keep value 100 (REQ-CON-032). Keep the case; add an expected-value column.
2. Migration risk accepted: adding `suppliers_without_id` to `load_runs` is additive, keeps every row and is
   covered by scenarios for all three commands. A real database with feature 001's schema exists locally.

## Change after the feature passed P7 (2026-12-23 23:13 UTC)

Real-data check (owner, via Claude under R17): loading real awards for 2026-12-01..07 gave 734 awards and
750 suppliers, linked 340 by company number, 262 by name only, 148 unmatched, and **0 by name + postcode**.
Cause: no supplier had a postcode stored. In real Contracts Finder data, supplier parties' `address` has only
`streetAddress` (106 of 106 suppliers in a sample of 100 releases), and the postcode is inside it
(100 of 106), e.g. "1 Example Street, Exampletown, AB1 2CD".

Change: when a party's `address.postalCode` is missing or empty, take the postcode from `streetAddress`: the
last substring in UK postcode format (outward code, optional space, inward code), case-insensitive, and
store it in `postcode` (and normalised in `postcode_key` as before). If `postalCode` is present it wins.
`links stats` shows how many suppliers have a postcode. Add fixtures and scenarios where the postcode is
only inside `streetAddress`, at the end and in the middle, and where there is none.
