# Request

Load Find a Tender contract awards as a second contract source

Under the Procurement Act 2023, procurements started since 24 February 2025 are published on Find a Tender and
need not appear on Contracts Finder, so Contracts Finder alone misses recent awards. This adds Find a Tender beside it.

Source: `GET https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages` with `updatedFrom`, `updatedTo`
(YYYY-MM-DDTHH:MM:SS), `stages=award` and `limit` (up to 100). Open Government Licence, no key. UK-wide, high-value
notices plus notices required by the 2023 Act.

What I want:
- `links load tenders --from YYYY-MM-DD --to YYYY-MM-DD` with the same rules as `links load contracts` (feature 002):
  same base-URL option style, one request at a time, backoff on HTTP 429/5xx, one transaction, idempotent for a range,
  recorded in `load_runs` under its own feed name, suppliers re-linked at the end.
- Awards and suppliers go into the same tables as Contracts Finder awards, with a `source` that says which service each
  came from, so linking, `links report disqualified` and officer loading use both without change for the user. The report
  shows the source of each contract.
- Existing databases made by features 001 to 003 are migrated in place: existing awards get source "Contracts Finder".
  No rows are lost.
- `links stats` shows award, supplier and link counts by source (counts only).
- `scripts/refresh_tenders.sh FROM TO`, like `scripts/refresh_contracts.sh`.

Facts from real calls (2027-01-02), window 2026-12-01 to 2026-12-08: 199 releases on 2 pages, 312 awards, 321 supplier parties.
- OCDS 1.1 release package: `releases[]` and `links.next` (URL with a `cursor`); follow it until absent.
- Release keys: `ocid` (prefix `ocds-h6vhtk-`), `id`, `date`, `tag`, `tender`, `buyer`, `parties`, `awards`, and usually `contracts`.
  8 ocids repeated in the window: keep the latest release per ocid by feature 002's ordering rule.
- `awards[]` have `id`, `status` ("active" 306, "unsuccessful" 6), `relatedLots`, and `suppliers[]` {`id`, `name`} (absent on unsuccessful awards).
  They have NO `value` and NO `date` (0 of 312).
- Value and date are on `contracts[]`: `awardID` (matched an award in all 306 cases), `status`, `dateSigned` (306 of 306),
  `value` {`amount`, `currency`} (255 of 306). Take the award's value and date from its contract.
- Supplier parties have `name`, `id`, `identifier`, `address` {`locality`, `region`, `countryName`, sometimes `postalCode` (223 of 321) and `streetAddress`}.
- Identifiers: 115 have scheme "GB-COH"; 11 another scheme; 117 have no id; 78 have an `id` with NO `scheme`.
  Of those 78, 68 have the shape of a UK company number (8 digits, or 2 letters and 6 digits). Looked up at Companies
  House: 47 had the same normalised name as the supplier, 20 a different name, 1 did not exist.

Decisions:
1. An id without a scheme that has the shape of a UK company number is NOT an exact link by itself. Link it only when that
   company exists in `companies` and its normalised name equals the supplier's; record its own method and a confidence
   between "exact" and "name + postcode". Otherwise fall through to the existing name rules, and count
   "unlabelled number, different name" in stats.
2. Unsuccessful awards are not stored; they are counted in `load_runs`.
3. Several contracts for one award: sum the amounts when all have one currency, otherwise leave the value empty; the date is the earliest `dateSigned`.
4. The same contract can be published on both services. Do not merge or delete; totals are shown per source and never added
   together, and the report says a contract may appear in both.
5. Never store `contactPoint` or street addresses (feature 002's privacy decision applies).
6. Include at least one `@realdata` scenario on a one-day window, counts and invariants only. No key is needed.
Tests use synthetic pages from a local fixture server, including every identifier form above.
