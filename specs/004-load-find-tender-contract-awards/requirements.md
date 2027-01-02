---
id: 004-load-find-tender-contract-awards
title: Load Find a Tender contract awards as a second contract source
status: draft
owner:
approved_by:
supersedes:
---

# Load Find a Tender contract awards as a second contract source: Requirements

## 1. Purpose
Procurements started since 24 February 2025 under the Procurement Act 2023 are published on Find a Tender and need not appear on Contracts Finder. This feature loads Find a Tender awards beside Contracts Finder ones, so that the person running the pipeline does not miss recent awards.

## 2. Scope
### In scope
- The command `links load tenders --from YYYY-MM-DD --to YYYY-MM-DD` and `scripts/refresh_tenders.sh`.
- A `source` on awards, suppliers and links, and migration of existing databases.
- Linking a company-number-shaped identifier that has no scheme.
- Find a Tender counts in `links stats`, and the source of each contract in the disqualified report.

### Out of scope
- Merging, deduplicating or deleting contracts published on both services.
- Tender and planning notices, lots, and storing contact points, street addresses or contract rows.
- Any change to how Contracts Finder suppliers are linked.

## 3. Requirements (EARS)
The definitions in `specs/002-load-contracts-finder-contract-awards/requirements.md` apply, and "the contracts rules" means the behaviour that file specifies for `links load contracts` and for linking. In addition:
- The "service" is Find a Tender at the base URL of the run. A "result" is all the releases on all the pages of one `links load tenders` run.
- "Release rank" is the contracts rules' order of releases: latest timestamp, a missing or unreadable `date` ranking oldest, ties going to the greatest release `id`.
- An award's "contracts" are the entries of the same release's `contracts[]` whose `awardID` equals the award's `id`.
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
- **REQ-FTS-009:** WHEN a tenders load succeeds, the system SHALL store one `contracts` row with `source` = `Find a Tender` for each award of the latest-ranked release of each `ocid`, taking `release_id`, `release_date`, `title`, `buyer_name` and `status` from the release and award by the contracts rules.
- **REQ-FTS-010:** The system SHALL choose the latest release of a Find a Tender `ocid` by release rank among those of the result and the stored one that have at least one award with an `id`, and SHALL store no award of any other release of that `ocid`.
- **REQ-FTS-011:** WHEN the chosen release of an `ocid` ranks the same as or later than the stored one, the system SHALL replace every stored Find a Tender award of that `ocid`, with its supplier and link rows, by those of the chosen release.
- **REQ-FTS-012:** WHEN a tenders load succeeds, the system SHALL store as `award_date` the earliest readable `dateSigned` of the award's contracts, or null where there is none.
- **REQ-FTS-013:** WHEN every one of an award's contracts has a readable `value.amount` and they all have the same `value.currency`, the system SHALL store the sum of the amounts as `value_amount` and that currency as `value_currency`.
- **REQ-FTS-014:** IF an award has no contract, or any of its contracts lacks a readable `value.amount` or `value.currency`, or their currencies differ, THEN the system SHALL store null `value_amount` and `value_currency`.
- **REQ-FTS-015:** IF an award's `status` is `unsuccessful`, THEN the system SHALL store no `contracts`, supplier or link row for it.
- **REQ-FTS-016:** WHEN a tenders load succeeds, the system SHALL store each awarded supplier's row, with `source` = `Find a Tender`, by the contracts rules for supplier rows (party fields, a supplier with no party or no `id`, the postcode from `streetAddress`, `coh_number` and the matching keys).
- **REQ-FTS-017:** The system SHALL store no `contactPoint` value and no `streetAddress` value from the service in the database or in any file.
- **REQ-FTS-018:** IF a Find a Tender award has no `id`, or its release has no `ocid`, THEN the system SHALL leave it out, count it as rejected and continue the load.
- **REQ-FTS-019:** WHEN a tenders load succeeds, including one with an empty result, the system SHALL add one `load_runs` row with `feed` = `tenders`, `source_file` = `F..T`, `snapshot_date` = `T`, `rows` = the number of awards of the chosen releases that are neither rejected nor unsuccessful, `rejected_rows` = the number of rejected awards, `unsuccessful_awards` = the number of unsuccessful awards of the chosen releases, `suppliers_without_id` = the number of supplier rows stored with a generated id, `repaired_rows` = 0 and the start and finish times.
- **REQ-FTS-020:** WHEN a tenders load succeeds, the system SHALL print only the line `loaded <a> awards, <s> suppliers, rejected <r> awards`, where `<a>` and `<r>` are the `rows` and `rejected_rows` of its `load_runs` row and `<s>` is the number of supplier rows stored by this load.
- **REQ-FTS-021:** The system SHALL not print any value taken from a release in the output of `links load tenders`, including its error messages.

### Linking
- **REQ-FTS-022:** WHEN a tenders load succeeds, the system SHALL rebuild `supplier_company_links` with exactly one row for every stored supplier row of both sources, each carrying the `source` of its supplier row.
- **REQ-FTS-023:** WHEN links are rebuilt and a Find a Tender supplier row is not linked by `company_number`, and its unlabelled number is the `company_number` of a company whose `name_key` equals the row's non-empty `name_key`, the system SHALL link it to that company with `method` = `unlabelled_number` and `confidence` = 0.9, in preference to the name and postcode rules and the name-only rule.
- **REQ-FTS-024:** IF a Find a Tender supplier row's unlabelled number is not linked under REQ-FTS-023, THEN the system SHALL link or leave unmatched that row by the contracts rules for name and postcode and for name alone, without using the number.

### Existing databases
- **REQ-FTS-025:** WHEN `links db init`, a load or `links link suppliers` is run on a database made before this feature, the system SHALL add the `source` and `unsuccessful_awards` columns, set `source` = `Contracts Finder` on every existing `contracts`, `contract_suppliers` and `supplier_company_links` row and keep every row and its other values.
- **REQ-FTS-026:** WHEN `links stats` or `links report disqualified` is run on a database made before this feature, the system SHALL treat every stored award as from `Contracts Finder` and succeed.

### Stats, report and script
- **REQ-FTS-027:** WHEN `links stats` is run after a successful tenders load, the system SHALL print the line `Linked by unlabelled_number (Find a Tender): <n>`, counting Find a Tender links with that method.
- **REQ-FTS-028:** WHEN `links stats` is run after a successful tenders load, the system SHALL print the line `Unlabelled number, different name (Find a Tender): <n>`, counting Find a Tender supplier rows whose unlabelled number is the `company_number` of a company with a different `name_key`.
- **REQ-FTS-029:** WHEN `links report disqualified` succeeds, the system SHALL state in `disqualified.md` that a contract may appear in both Contracts Finder and Find a Tender.
- **REQ-FTS-030:** WHEN `scripts/refresh_tenders.sh FROM TO` is run, the system SHALL load tenders for that range and then show `links stats`, using the database of `LINKS_DB` and stopping at the first failure.
- **REQ-FTS-031:** IF `scripts/refresh_tenders.sh` is not given exactly two arguments, THEN the system SHALL print a usage line and exit 2 without loading.

## 4. Non-functional requirements
- **REQ-NFR-007:** WHEN 10,000 Find a Tender awards are loaded and linked against 5.5 million companies on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 2 minutes, excluding time spent waiting for the service, with peak resident memory below 4 GB.

## 5. Open questions
- **Awards in earlier releases of an `ocid`:** the request keeps only the latest release per `ocid`. If a later release for one lot does not repeat the awards of earlier lots, those awards are dropped. Should awards instead be kept per (`ocid`, award id), as for Contracts Finder? As written: latest release per `ocid` (REQ-FTS-009 to REQ-FTS-011).

### Choices for review at Gate 1
Made where the request was silent:
- "An id without a scheme" is the party's `identifier.id`, not the party `id`. Numbers shorter than 8 characters are not padded, and `additionalIdentifiers` without a scheme are ignored.
- The method is `unlabelled_number` with confidence 0.9. The rule applies to Find a Tender suppliers only.
- `Unlabelled number, different name` counts rows however they are then linked. A number that no company has is not counted.
- All of an award's contracts count, whatever their `status`. One missing amount empties the value, so that a partial sum is never shown.
- An award that a newer release makes `unsuccessful` is removed. If a release leaves no stored award for an `ocid`, an older release loaded later can store its awards again.
- Awards with any status other than `unsuccessful` are stored.
- A release with no award that has an `id` never replaces stored awards.
- `links link suppliers` and the load output keep their present line formats; `linked <l> suppliers` counts supplier rows of both sources.
- `links stats` prints a block only for a source that has a successful load.
- The REQ-NFR-007 limits repeat those set for Contracts Finder loads.

## 6. Changes to earlier features
- `specs/001-load-companies-house-basic-company/requirements.md` and `acceptance.feature`: `load_runs` gains `unsuccessful_awards`.
- `specs/002-load-contracts-finder-contract-awards/requirements.md` and `acceptance.feature`: an award is identified by source too; the three contract tables gain `source`; `links stats` counts by source and shows link age after either load.
- `specs/003-find-disqualified-directors-linked-contract/requirements.md` and `acceptance.feature`: the report gives each contract's source and the CSV gains a last column `source`.
