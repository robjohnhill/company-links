---
id: 004-load-find-tender-contract-awards
title: Load Find a Tender contract awards as a second contract source
status: implemented
owner:
approved_by: Robert Hill
supersedes:
---

# Load Find a Tender contract awards as a second contract source: Requirements

## 1. Purpose
Procurements started since 24 February 2025 under the Procurement Act 2023 are published on Find a Tender and need not appear on Contracts Finder. This feature loads Find a Tender awards beside Contracts Finder ones, so that the person running the pipeline does not miss recent awards.

## 2. Scope
### In scope
- The command `links load tenders --from YYYY-MM-DD --to YYYY-MM-DD` and `scripts/refresh_tenders.sh`.
- A `source` on awards, suppliers and links, and migration of existing databases.
- Keeping the awards of every release, and one copy of an award that a later release republishes exactly.
- Linking a company-number-shaped identifier that has no scheme.
- Find a Tender counts in `links stats`, and the source of each contract in the disqualified report.

### Out of scope
- Merging, deduplicating or deleting contracts published on both services.
- Deciding whether two awards that differ are a correction or separate contracts.
- Tender and planning notices, lot details other than an award's lot ids, and storing contact points, street addresses or contract rows.
- Any change to how Contracts Finder suppliers are linked.

## 3. Requirements (EARS)
The definitions in `specs/002-load-contracts-finder-contract-awards/requirements.md` apply, and "the contracts rules" means the behaviour that file specifies for `links load contracts` and for linking. In addition:
- The "service" is Find a Tender at the base URL of the run. A "result" is all the releases on all the pages of one `links load tenders` run.
- "Release rank" is the contracts rules' order of releases: latest timestamp, a missing or unreadable `date` ranking oldest, ties going to the greatest release `id`.
- An award's "contracts" are the entries of the same release's `contracts[]` whose `awardID` equals the award's `id`.
- A Find a Tender award is a "republication" of another when both have the same `ocid`, they come from releases with different `id`s, and they have the same set of supplier names (each supplier row's `name_key`, or its `name` where that is empty), the same `related_lots`, the same `award_date`, the same `value_amount` and the same `value_currency`, null being equal to null.
- A supplier row's "unlabelled number" is its `identifier_id`, trimmed and in upper case, where `identifier_scheme` is null and that text is 8 digits, or 2 letters and 6 digits.

### Command and requests
- **REQ-FTS-001:** WHEN `links load tenders --from F --to T` is run, the system SHALL request `/api/1.0/ocdsReleasePackages` under the base URL with `updatedFrom` = F followed by `T00:00:00`, `updatedTo` = T followed by `T23:59:59`, `stages=award` and `limit=100`.
- **REQ-FTS-002:** WHERE `--base-url URL` is given to `links load tenders`, the system SHALL use that base URL instead of `https://www.find-tender.service.gov.uk`.
- **REQ-FTS-003:** WHEN a result page has `links.next`, the system SHALL request that URL, and repeat until a page has no `links.next`.
- **REQ-FTS-004:** IF a `links.next` URL has a different scheme, host or port from the base URL, THEN the system SHALL not request it and SHALL fail the load as in REQ-FTS-007.
- **REQ-FTS-005:** The system SHALL send requests to the service one at a time, never starting one before the previous response has ended.
- **REQ-FTS-006:** IF a request to the service returns HTTP 429 or 5xx, THEN the system SHALL retry it, up to 5 attempts in total, waiting at least 1, 2, 4 and 8 seconds before the successive retries, or the `Retry-After` number of seconds where that is longer.
- **REQ-FTS-007:** IF a tenders load fails (a request still failing after its retries, any other non-200 response, a connection failure, a response that is not JSON or has no `releases` array, or a database write failure), THEN the system SHALL print an error message, exit with a non-zero code and leave all database rows as they were.
- **REQ-FTS-008:** IF `--from` or `--to` of `links load tenders` is missing or is not a valid YYYY-MM-DD date, or `--from` is later than `--to`, THEN the system SHALL print an error message, exit with a non-zero code and send no request.

### Stored awards and suppliers
- **REQ-FTS-009:** WHEN a tenders load succeeds, the system SHALL store one `contracts` row with `source` = `Find a Tender` for each distinct pair of `ocid` and award `id` among the awards of every release of the result, except as REQ-FTS-015, REQ-FTS-018 and REQ-FTS-032 say, taking `release_id`, `release_date`, `title`, `buyer_name` and `status` from the release and award by the contracts rules.
- **REQ-FTS-010:** IF a Find a Tender award with the same `ocid` and `id` appears in more than one release, whether within one result or already stored, THEN the system SHALL keep the content of the release of highest release rank, whatever the order in which the releases are received.
- **REQ-FTS-011:** WHEN a stored Find a Tender award is loaded again from a release of the same or higher release rank than the stored one, the system SHALL replace its `contracts`, supplier and link rows without creating duplicates, keeping all other awards except as REQ-FTS-032 says.
- **REQ-FTS-032:** WHEN a tenders load succeeds, the system SHALL keep no Find a Tender award, among those of the result and those already stored, that is a republication of an award from a release of higher release rank, and SHALL keep no supplier or link row of such an award, whatever the order in which the releases were loaded.
- **REQ-FTS-033:** The system SHALL keep every one of two or more awards of the same release that have the same supplier names, lots, award date, value and currency, unless a release of higher release rank republishes them.
- **REQ-FTS-034:** WHEN a tenders load succeeds, the system SHALL store in the `related_lots` column of each Find a Tender `contracts` row the distinct values of the award's `relatedLots`, sorted as strings, as a JSON array, `[]` where there are none.
- **REQ-FTS-012:** WHEN a tenders load succeeds, the system SHALL store as `award_date` the earliest readable `dateSigned` of the award's contracts, or null where there is none.
- **REQ-FTS-013:** WHEN every one of an award's contracts has a readable `value.amount` and they all have the same `value.currency`, the system SHALL store the sum of the amounts as `value_amount` and that currency as `value_currency`.
- **REQ-FTS-014:** IF an award has no contract, or any of its contracts lacks a readable `value.amount` or `value.currency`, or their currencies differ, THEN the system SHALL store null `value_amount` and `value_currency`.
- **REQ-FTS-015:** IF an award's `status` is `unsuccessful` in the release of highest release rank that holds it, THEN the system SHALL keep no `contracts`, supplier or link row for it.
- **REQ-FTS-016:** WHEN a tenders load succeeds, the system SHALL store each awarded supplier's row, with `source` = `Find a Tender`, by the contracts rules for supplier rows (party fields, a supplier with no party or no `id`, the postcode from `streetAddress`, `coh_number` and the matching keys).
- **REQ-FTS-017:** The system SHALL store no `contactPoint` value and no `streetAddress` value from the service in the database or in any file.
- **REQ-FTS-018:** IF a Find a Tender award has no `id`, or its release has no `ocid`, THEN the system SHALL leave it out, count it as rejected and continue the load.
- **REQ-FTS-019:** WHEN a tenders load succeeds, including one with an empty result, the system SHALL add one `load_runs` row with `feed` = `tenders`, `source_file` = `F..T`, `snapshot_date` = `T`, `rows` = the number of distinct awards of the result that are not rejected, unsuccessful or left out as republications, `rejected_rows` = the number of rejected awards, `unsuccessful_awards` = the number of distinct awards of the result that are `unsuccessful` in the highest-ranked release of the result that holds them, `republished_awards` = the number of distinct awards, of the result or stored before the load, that this load removed or did not store under REQ-FTS-032, `suppliers_without_id` = the number of supplier rows stored with a generated id, `repaired_rows` = 0 and the start and finish times.
- **REQ-FTS-020:** WHEN a tenders load succeeds, the system SHALL print only the line `loaded <a> awards, <s> suppliers, rejected <r> awards, republished <p> awards`, where `<a>`, `<r>` and `<p>` are the `rows`, `rejected_rows` and `republished_awards` of its `load_runs` row and `<s>` is the number of supplier rows stored by this load.
- **REQ-FTS-021:** The system SHALL not print any value taken from a release in the output of `links load tenders`, including its error messages.

### Linking
- **REQ-FTS-022:** WHEN a tenders load succeeds, the system SHALL rebuild `supplier_company_links` with exactly one row for every stored supplier row of both sources, each carrying the `source` of its supplier row.
- **REQ-FTS-023:** WHEN links are rebuilt and a Find a Tender supplier row is not linked by `company_number`, and its unlabelled number is the `company_number` of a company whose `name_key` equals the row's non-empty `name_key`, the system SHALL link it to that company with `method` = `unlabelled_number` and `confidence` = 0.9, in preference to the name and postcode rules and the name-only rule.
- **REQ-FTS-024:** IF a Find a Tender supplier row's unlabelled number is not linked under REQ-FTS-023, THEN the system SHALL link or leave unmatched that row by the contracts rules for name and postcode and for name alone, without using the number.

### Existing databases
- **REQ-FTS-025:** WHEN `links db init`, a load or `links link suppliers` is run on a database made before this feature, the system SHALL add the `source`, `related_lots`, `unsuccessful_awards` and `republished_awards` columns, set `source` = `Contracts Finder` on every existing `contracts`, `contract_suppliers` and `supplier_company_links` row and keep every row and its other values.
- **REQ-FTS-026:** WHEN `links stats` or `links report disqualified` is run on a database made before this feature, the system SHALL treat every stored award as from `Contracts Finder` and succeed.

### Stats, report and script
- **REQ-FTS-027:** WHEN `links stats` is run after a successful tenders load, the system SHALL print the line `Linked by unlabelled_number (Find a Tender): <n>`, counting Find a Tender links with that method.
- **REQ-FTS-028:** WHEN `links stats` is run after a successful tenders load, the system SHALL print the line `Unlabelled number, different name (Find a Tender): <n>`, counting Find a Tender supplier rows whose unlabelled number is the `company_number` of a company with a different `name_key`.
- **REQ-FTS-029:** WHEN `links report disqualified` succeeds, the system SHALL state in `disqualified.md` that a contract may appear in both Contracts Finder and Find a Tender.
- **REQ-FTS-035:** WHEN `links report disqualified` succeeds, the system SHALL state in `disqualified.md` that a corrected notice may appear as a second award.
- **REQ-FTS-030:** WHEN `scripts/refresh_tenders.sh FROM TO` is run, the system SHALL load tenders for that range and then show `links stats`, using the database of `LINKS_DB` and stopping at the first failure.
- **REQ-FTS-031:** IF `scripts/refresh_tenders.sh` is not given exactly two arguments, THEN the system SHALL print a usage line and exit 2 without loading.

## 4. Non-functional requirements
- **REQ-NFR-007:** WHEN 10,000 Find a Tender awards are loaded and linked against 5.5 million companies on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 2 minutes, excluding time spent waiting for the service, with peak resident memory below 4 GB.

## 5. Open questions
- None.

### Decisions
Owner's answer at Gate 1 (2027-01-02):
- **Awards of every release:** the request's "keep the latest release per `ocid`" is replaced. In live data (updated 2026-10-01 to 2026-12-01), later releases did not repeat or replace earlier award ids, so keeping only the latest release would drop awards. Awards are kept per (source, `ocid`, award `id`).
- **Republications:** an award that a later release repeats with the same supplier names, lots, date, value and currency is kept once. Awards that differ in any of these are all kept, and the report says a corrected notice may appear as a second award. Awards in the same release are never republications of each other.
- **Counting:** republications are counted in `load_runs.republished_awards` and in the printed line; `links stats` does not show them.
- Everything else, including the choices below that were put to Gate 1, is accepted.

### Choices for review at Gate 1
Made where the request and answer were silent:
- "An id without a scheme" is the party's `identifier.id`, not the party `id`. Numbers shorter than 8 characters are not padded, and `additionalIdentifiers` without a scheme are ignored.
- The method is `unlabelled_number` with confidence 0.9. The rule applies to Find a Tender suppliers only.
- `Unlabelled number, different name` counts rows however they are then linked. A number that no company has is not counted.
- All of an award's contracts count, whatever their `status`. One missing amount empties the value, so that a partial sum is never shown.
- An award id that a higher-ranked release makes `unsuccessful` is removed. Nothing is remembered about it, so an older release loaded in a later run can store it again.
- Awards with any status other than `unsuccessful` are stored.
- Lots are stored in a new `contracts` column, `related_lots`, which has no value on Contracts Finder rows.
- Where one release holds several identical awards and a higher-ranked release holds one of the same content, only the higher-ranked one is kept.
- A republication is also removed when its suppliers' parties differ in anything but the name, such as the postcode or identifier; the higher-ranked release's rows are the ones kept.
- The printed line of a tenders load ends `, republished <p> awards`. The Contracts Finder line is unchanged.
- `links link suppliers` keeps its line format; `linked <l> suppliers` counts supplier rows of both sources.
- `links stats` prints a block only for a source that has a successful load.
- The REQ-NFR-007 limits repeat those set for Contracts Finder loads.

## 6. Changes to earlier features
- `specs/001-load-companies-house-basic-company/requirements.md` and `acceptance.feature`: `load_runs` gains `unsuccessful_awards` and `republished_awards`.
- `specs/002-load-contracts-finder-contract-awards/requirements.md` and `acceptance.feature`: an award is identified by source too; the three contract tables gain `source`; `contracts` gains `related_lots`; `links stats` counts by source and shows link age after either load.
- `specs/003-find-disqualified-directors-linked-contract/requirements.md` and `acceptance.feature`: the report gives each contract's source and the CSV gains a last column `source`.
