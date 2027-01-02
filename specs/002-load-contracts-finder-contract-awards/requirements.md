---
id: 002-load-contracts-finder-contract-awards
title: Load Contracts Finder contract awards and link suppliers to companies
status: approved
owner:
approved_by: Robert Hill
supersedes:
revised: 2027-01-02 by 004-load-find-tender-contract-awards
---

# Load Contracts Finder contract awards and link suppliers to companies: Requirements

## 1. Purpose
This feature loads Contracts Finder contract awards into the local DuckDB database and links each awarded supplier to a company loaded by feature 001. It shows the person running the pipeline which companies win public contracts, and how sure each link is.

## 2. Scope
### In scope
- The commands `links load contracts --from YYYY-MM-DD --to YYYY-MM-DD` and `links link suppliers`.
- The `contracts`, `contract_suppliers` and `supplier_company_links` tables, and the `suppliers_without_id` column of `load_runs`.
- Supplier to company linking, and contract counts, supplier postcode count, link coverage and link age in `links stats`.
- Reading a supplier's postcode from `streetAddress` when `postalCode` is not given.

### Out of scope
- Disqualified officers, and any report naming suppliers or companies.
- Tender and planning notices, and any data beyond the columns listed below (including contact points and street addresses).
- Any change to `links load companies`: it does not re-link stored suppliers.
- Removing stored awards that the service no longer returns.

## 3. Requirements (EARS)
Table and column names are part of the external interface. In these requirements:
- A "result" is all the releases on all the pages of one `links load contracts` run.
- An "award" is one entry of a release's `awards[]`, identified by the service it came from (its `source`, `Contracts Finder` or `Find a Tender`), the release's `ocid` and the award's `id`.
- A "supplier row" is a `contract_suppliers` row: one supplier of one award.
- A supplier's "party" is the entry of the same release's `parties[]` with the same `id`, or the one chosen under REQ-CON-029.
- A release's "timestamp" is the full date and time in its `date`, compared as an instant.
- `name_key`, `postcode_key` and company number normalisation are those specified for companies in `specs/001-load-companies-house-basic-company/requirements.md`.
- A "street postcode" is the last substring of a `streetAddress` that is in the "UK postcode format" of that file, ignoring case, with no space or one space between the outward and inward codes, and with no letter or digit immediately before or after it.

- **REQ-CON-001:** WHEN `links db init` is run, the system SHALL also create the tables `contracts` (`ocid`, `award_id`, `release_id`, `release_date`, `title`, `buyer_name`, `status`, `award_date`, `value_amount`, `value_currency`, `source`, `related_lots`), `contract_suppliers` (`ocid`, `award_id`, `supplier_id`, `name`, `postcode`, `identifier_scheme`, `identifier_id`, `coh_number`, `name_key`, `postcode_key`, `source`) and `supplier_company_links` (`ocid`, `award_id`, `supplier_id`, `company_number`, `method`, `confidence`, `unmatched_reason`, `companies_snapshot_date`, `source`).
- **REQ-CON-002:** WHEN `links load contracts --from F --to T` is run, the system SHALL request `/Published/Notices/OCDS/Search` under the base URL with `publishedFrom` set to F followed by `T00:00:00`, `publishedTo` set to T followed by `T23:59:59`, and `stages=award`.
- **REQ-CON-003:** WHERE `--base-url URL` is given to `links load contracts`, the system SHALL use that base URL instead of `https://www.contractsfinder.service.gov.uk`.
- **REQ-CON-004:** WHEN a result page has `links.next`, the system SHALL request that URL, and repeat until a page has no `links.next`.
- **REQ-CON-005:** IF a `links.next` URL has a different scheme, host or port from the base URL, THEN the system SHALL not request it and SHALL fail the load as in REQ-CON-008.
- **REQ-CON-006:** The system SHALL send requests to the search service one at a time, never starting one before the previous response has ended.
- **REQ-CON-007:** IF a request returns HTTP 429 or 5xx, THEN the system SHALL retry it, up to 5 attempts in total, waiting at least 1, 2, 4 and 8 seconds before the successive retries, or the `Retry-After` number of seconds where that is longer.
- **REQ-CON-008:** IF a load fails (including a request that still fails after the attempts in REQ-CON-007, any other non-200 response, a connection failure, a response that is not JSON or has no `releases` array, or a database write failure), THEN the system SHALL print an error message, exit with a non-zero code and leave `contracts`, `contract_suppliers`, `supplier_company_links` and `load_runs` rows exactly as they were.
- **REQ-CON-009:** IF `--from` or `--to` is missing or is not a valid YYYY-MM-DD date, or `--from` is later than `--to`, THEN the system SHALL print an error message, exit with a non-zero code and send no request.
- **REQ-CON-010:** WHEN a load succeeds, the system SHALL store one `contracts` row per award in the result, taking `release_id` and `release_date` (with its time of day) from the release's `id` and `date`, `title` from `tender.title` (otherwise the award's `title`), `buyer_name` from `buyer.name` (otherwise the name of the party with the role `buyer`), and `status`, `award_date`, `value_amount` and `value_currency` from the award's `status`, `date`, `value.amount` and `value.currency`, storing null for a value that is absent or cannot be read, with `source` = `Contracts Finder` on the row and on its supplier and link rows.
- **REQ-CON-011:** WHEN a load succeeds, the system SHALL store one `contract_suppliers` row per distinct supplier `id` (given, taken from a party or generated) in each award's `suppliers[]`, taking `name`, `postcode`, `identifier_scheme` and `identifier_id` from the party's `name`, `address.postalCode`, `identifier.scheme` and `identifier.id`, storing null for a value that is absent (for `postcode`, subject to REQ-CON-042).
- **REQ-CON-042:** IF the `address.postalCode` of a supplier's party is missing or empty, THEN the system SHALL store in `postcode` the street postcode of that party's `address.streetAddress`, as written there, or null where there is none.
- **REQ-CON-012:** IF an awarded supplier has no party in its release, THEN the system SHALL store its supplier row with the `name` given in `suppliers[]` and null postcode and identifiers.
- **REQ-CON-029:** IF a `suppliers[]` entry has no `id` and exactly one party in the same release has the role `supplier` and the same `name`, THEN the system SHALL use that party and its `id` for the supplier row.
- **REQ-CON-030:** IF a `suppliers[]` entry has no `id` and REQ-CON-029 gives it none, THEN the system SHALL store its supplier row with `supplier_id` = `<ocid>/<award id>/<position>` (where `<position>` is the entry's place in the award's `suppliers[]`, counting from 1), the entry's `name`, and null postcode and identifiers.
- **REQ-CON-031:** WHEN a contracts load succeeds, the system SHALL record in the `suppliers_without_id` column of its `load_runs` row the number of supplier rows stored by this load with a generated id under REQ-CON-030.
- **REQ-CON-013:** WHEN a supplier's party has an entry with scheme `GB-COH` in `identifier` or `additionalIdentifiers`, the system SHALL store in `coh_number` that entry's `id`, with any leading `GB-COH-` removed, normalised as a company number, and otherwise null.
- **REQ-CON-014:** WHEN a supplier row is stored, the system SHALL set its `name_key` from `name` and its `postcode_key` from `postcode` by the same rules as for companies.
- **REQ-CON-015:** WHEN a stored award is loaded again from a release that REQ-CON-016 ranks the same as or later than the stored one, the system SHALL replace its `contracts`, `contract_suppliers` and `supplier_company_links` rows without creating duplicates, keeping all other awards.
- **REQ-CON-016:** IF an award appears in more than one release, whether within one result or already stored, THEN the system SHALL keep the content of the release with the latest timestamp, whatever the order in which the releases are received.
- **REQ-CON-032:** IF a release's `date` is missing or unreadable, THEN the system SHALL rank that release as older than any release with a readable `date`.
- **REQ-CON-033:** IF releases of an award have equal timestamps, or all lack a readable `date`, THEN the system SHALL keep the content of the release whose `id` is greatest by string comparison.
- **REQ-CON-017:** IF an award has no `id`, or its release has no `ocid`, THEN the system SHALL leave it out, count it as rejected and continue the load.
- **REQ-CON-018:** WHEN a contracts load succeeds, including one with an empty result, the system SHALL add one `load_runs` row with `feed` = `contracts`, `source_file` = `F..T` (the two dates given), `snapshot_date` = `T`, `rows` = the number of distinct awards in the result that were not rejected, `rejected_rows` = the number of rejected awards, `repaired_rows` = 0, and the start and finish times.
- **REQ-CON-019:** WHEN `links load contracts` is run and the database file or any table does not exist, the system SHALL create what is missing and keep all existing rows.
- **REQ-CON-034:** WHEN `links db init`, `links load contracts` or `links link suppliers` is run on a database whose `load_runs` table has no `suppliers_without_id` column, the system SHALL add the column and keep all existing rows.
- **REQ-CON-020:** WHEN a contracts load succeeds, the system SHALL rebuild `supplier_company_links`, as `links link suppliers` does, with exactly one row for every stored supplier row, including those from earlier loads, matched against the current `companies` table.
- **REQ-CON-035:** WHEN `links link suppliers` is run, the system SHALL replace all rows of `supplier_company_links`, in one transaction, with exactly one row for every stored supplier row, matched against the current `companies` table.
- **REQ-CON-036:** WHEN `links link suppliers` succeeds, the system SHALL print only the line `linked <l> suppliers, unmatched <u>`, giving the numbers of linked and unmatched supplier rows.
- **REQ-CON-037:** IF `links link suppliers` fails, THEN the system SHALL print an error message, exit with a non-zero code and leave the database rows exactly as they were.
- **REQ-CON-038:** WHEN `links link suppliers` is run and the database file or any table does not exist, the system SHALL create what is missing and keep all existing rows.
- **REQ-CON-039:** WHEN links are rebuilt, the system SHALL store in each row's `companies_snapshot_date` the `snapshot_date` of the `companies` table they were matched against, or null where no snapshot is loaded.
- **REQ-CON-021:** WHEN a supplier row's `coh_number` equals a `company_number` in `companies`, the system SHALL link it to that company with `method` = `company_number` and `confidence` = 1.0.
- **REQ-CON-022:** WHEN a supplier row is not linked under REQ-CON-021 and its `name_key` and `postcode_key` together match exactly one company, the system SHALL link it to that company with `method` = `name_postcode` and `confidence` = 0.8.
- **REQ-CON-023:** IF a supplier row is not linked under REQ-CON-021 and its `name_key` and `postcode_key` together match more than one company, THEN the system SHALL record it as unmatched with `unmatched_reason` = `ambiguous_name_postcode`, without trying a name-only match.
- **REQ-CON-024:** WHEN a supplier row is not linked under REQ-CON-021 or REQ-CON-022, is not ambiguous under REQ-CON-023, and its `name_key` matches exactly one company whose `status` begins with `Active`, the system SHALL link it to that company with `method` = `name` and `confidence` = 0.5.
- **REQ-CON-025:** IF no rule in REQ-CON-021 to REQ-CON-024 links a supplier row or records it under REQ-CON-023, THEN the system SHALL record it with `method` = `unmatched`, null `company_number` and `confidence`, and `unmatched_reason` = `no_name` where its `name_key` is null or empty, `ambiguous_name` where the name matches more than one active company, and `no_match` otherwise.
- **REQ-CON-026:** WHEN `links stats` is run, the system SHALL print, for each source `<s>` that has a successful load (a `contracts` load for `Contracts Finder`, a `tenders` load for `Find a Tender`), the lines `Contracts (<s>): <n>`, `Awarded suppliers (<s>): <n>`, `Linked by company_number (<s>): <n>`, `Linked by name_postcode (<s>): <n>`, `Linked by name (<s>): <n>` and `Unmatched (<s>): <n>`, counting only that source's `contracts` rows, supplier rows and links by method, with no total across sources and no names, company numbers or postcodes, whether or not a company snapshot is loaded.
- **REQ-CON-043:** WHEN `links stats` is run, the system SHALL print, for each source `<s>` that has a successful load, the line `Suppliers with a postcode (<s>): <n>`, counting that source's supplier rows whose `postcode` is neither null nor empty.
- **REQ-CON-040:** WHEN `links stats` is run on a database with a successful contracts or tenders load, the system SHALL print the line `Links made against snapshot: <date>`, giving the links' `companies_snapshot_date` as YYYY-MM-DD, or `none` where there are no links or the date is null.
- **REQ-CON-041:** IF `links stats` finds links whose `companies_snapshot_date` is null or earlier than the `snapshot_date` of the `companies` table, THEN the system SHALL print the line ``links are older than the companies snapshot: run `links link suppliers` `` and exit 0.
- **REQ-CON-027:** WHEN a contracts load succeeds, the system SHALL print `loaded <a> awards, <s> suppliers, rejected <r> awards`, where `<a>` and `<r>` are the `rows` and `rejected_rows` of REQ-CON-018 and `<s>` is the number of supplier rows stored by this load.
- **REQ-CON-028:** The system SHALL not print any value taken from a release (such as a title, name, postcode or identifier) in the output of `links load contracts` or `links link suppliers`, including their error messages.

## 4. Non-functional requirements
- **REQ-NFR-003:** WHEN 10,000 awards are loaded and linked against 5.5 million companies on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 2 minutes, excluding time spent waiting for the search service, with peak resident memory below 4 GB.

## 5. Open questions
- None.

### Decisions
Owner's answers at Gate 1 (2026-12-23):
- **Re-linking:** feature 001's load is unchanged. `links link suppliers` rebuilds the links, every contracts load does the same, and `links stats` warns when the links are older than the latest companies snapshot.
- **Suppliers without an `id`:** matched to the one supplier party of the same name, otherwise stored under a generated id and counted in `load_runs`.
- **Release order:** full timestamp; a release without a readable date is oldest; equal timestamps are settled by the greatest release `id`.
- **Personal data:** the privacy risk is accepted. Awarded suppliers can be sole traders. Storing supplier name, postcode and identifiers is needed for linking, and the source is public (Open Government Licence). Street addresses and contact points are not stored; only the postcode is taken from a street address. CI and `links stats` output carry counts only.
- **Schema migration:** the risk is accepted (Gate 1 attempt 2). Adding `suppliers_without_id` to `load_runs` is additive and keeps every row, and scenarios cover it for `links db init`, `links load contracts` and `links link suppliers`. A real database with feature 001's schema exists locally.

Owner's change after the real-data check (2026-12-23 23:13 UTC):
- **Postcodes in street addresses:** real supplier parties usually give the postcode only inside `streetAddress`. It is taken from there when `postalCode` is missing or empty; a `postalCode` that is present wins. `links stats` shows how many suppliers have a postcode.

Choices made where the request and answers were silent, for review at Gate 1:
- A street postcode must not touch another letter or digit, so that part of a longer code or reference is never taken (without this, the last substring of `ZZ1A 1AA` in postcode format would be `Z1A 1AA`).
- A `postalCode` that is present but not in UK postcode format still wins: `streetAddress` is not searched.
- `Suppliers with a postcode` counts supplier rows, including those whose `postalCode` is not a UK postcode.
- Awards stored before this change gain street postcodes only when they are loaded again, because street addresses are not stored; `links link suppliers` alone cannot add them.
- `--to` includes the whole of that day.
- A `GB-COH` number that matches no company falls through to the name rules.
- Name and postcode matching more than one company is not retried by name alone.
- "Active" means a status beginning with `Active`, which includes `Active - Proposal to Strike off`.
- Confidence values are 1.0, 0.8 and 0.5.
- Awards of every status are stored and counted; `status` is kept for later reports.
- The count of suppliers without an id is a new `load_runs` column, `suppliers_without_id`, added to existing databases (REQ-CON-034). Its value on `companies` rows has no meaning.
- `<position>` in a generated id counts from 1.
- A timestamp with no time zone is read as UTC. A release with no `id` ranks below one with an `id`. Releases with the same `ocid`, `id` and timestamp are taken to be copies of one release.
- A contracts load and its re-linking are one all-or-nothing change (REQ-CON-008).
- `links link suppliers` adds no `load_runs` row.
- Links made with no company snapshot loaded count as older than any snapshot.
- The warning line is printed exactly as the owner wrote it, backticks included.
- The REQ-NFR-003 limits are proposed by the Analyst.

## 6. Changes to earlier features
- `specs/001-load-companies-house-basic-company/requirements.md`: the `links stats` requirement now takes the rejected and repaired counts from the latest successful `companies` load, since `load_runs` also records contracts loads. The `links db init` requirement now lists the `suppliers_without_id` column of `load_runs`.
- `specs/001-load-companies-house-basic-company/acceptance.feature`: added one scenario, under the `links stats` requirement, for stats after a contracts load, and added `suppliers_without_id` to the expected `load_runs` columns in the schema scenario.
