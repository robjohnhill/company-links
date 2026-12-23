---
id: 002-load-contracts-finder-contract-awards
title: Load Contracts Finder contract awards and link suppliers to companies
status: draft
owner:
approved_by:
supersedes:
---

# Load Contracts Finder contract awards and link suppliers to companies: Requirements

## 1. Purpose
This feature loads Contracts Finder contract awards into the local DuckDB database and links each awarded supplier to a company loaded by feature 001. It shows the person running the pipeline which companies win public contracts, and how sure each link is.

## 2. Scope
### In scope
- The command `links load contracts --from YYYY-MM-DD --to YYYY-MM-DD`.
- The `contracts`, `contract_suppliers` and `supplier_company_links` tables.
- Supplier to company linking, and contract counts and link coverage in `links stats`.

### Out of scope
- Disqualified officers, and any report naming suppliers or companies.
- Tender and planning notices, and any data beyond the columns listed below (including contact points and street addresses).
- Re-linking during `links load companies` (see open question 1).
- Removing stored awards that the service no longer returns.

## 3. Requirements (EARS)
Table and column names are part of the external interface. In these requirements:
- A "result" is all the releases on all the pages of one `links load contracts` run.
- An "award" is one entry of a release's `awards[]`, identified by the release's `ocid` and the award's `id`.
- A "supplier row" is a `contract_suppliers` row: one supplier of one award.
- A supplier's "party" is the entry of the same release's `parties[]` with the same `id`.
- `name_key`, `postcode_key` and company number normalisation are those specified for companies in `specs/001-load-companies-house-basic-company/requirements.md`.

- **REQ-CON-001:** WHEN `links db init` is run, the system SHALL also create the tables `contracts` (`ocid`, `award_id`, `release_id`, `release_date`, `title`, `buyer_name`, `status`, `award_date`, `value_amount`, `value_currency`), `contract_suppliers` (`ocid`, `award_id`, `supplier_id`, `name`, `postcode`, `identifier_scheme`, `identifier_id`, `coh_number`, `name_key`, `postcode_key`) and `supplier_company_links` (`ocid`, `award_id`, `supplier_id`, `company_number`, `method`, `confidence`, `unmatched_reason`).
- **REQ-CON-002:** WHEN `links load contracts --from F --to T` is run, the system SHALL request `/Published/Notices/OCDS/Search` under the base URL with `publishedFrom` set to F followed by `T00:00:00`, `publishedTo` set to T followed by `T23:59:59`, and `stages=award`.
- **REQ-CON-003:** WHERE `--base-url URL` is given to `links load contracts`, the system SHALL use that base URL instead of `https://www.contractsfinder.service.gov.uk`.
- **REQ-CON-004:** WHEN a result page has `links.next`, the system SHALL request that URL, and repeat until a page has no `links.next`.
- **REQ-CON-005:** IF a `links.next` URL has a different scheme, host or port from the base URL, THEN the system SHALL not request it and SHALL fail the load as in REQ-CON-008.
- **REQ-CON-006:** The system SHALL send requests to the search service one at a time, never starting one before the previous response has ended.
- **REQ-CON-007:** IF a request returns HTTP 429 or 5xx, THEN the system SHALL retry it, up to 5 attempts in total, waiting at least 1, 2, 4 and 8 seconds before the successive retries, or the `Retry-After` number of seconds where that is longer.
- **REQ-CON-008:** IF a load fails (including a request that still fails after the attempts in REQ-CON-007, any other non-200 response, a connection failure, a response that is not JSON or has no `releases` array, or a database write failure), THEN the system SHALL print an error message, exit with a non-zero code and leave `contracts`, `contract_suppliers`, `supplier_company_links` and `load_runs` rows exactly as they were.
- **REQ-CON-009:** IF `--from` or `--to` is missing or is not a valid YYYY-MM-DD date, or `--from` is later than `--to`, THEN the system SHALL print an error message, exit with a non-zero code and send no request.
- **REQ-CON-010:** WHEN a load succeeds, the system SHALL store one `contracts` row per award in the result, taking `release_id` and `release_date` from the release's `id` and `date`, `title` from `tender.title` (otherwise the award's `title`), `buyer_name` from `buyer.name` (otherwise the name of the party with the role `buyer`), and `status`, `award_date`, `value_amount` and `value_currency` from the award's `status`, `date`, `value.amount` and `value.currency`, storing null for a value that is absent or cannot be read.
- **REQ-CON-011:** WHEN a load succeeds, the system SHALL store one `contract_suppliers` row per distinct supplier `id` in each award's `suppliers[]`, taking `name`, `postcode`, `identifier_scheme` and `identifier_id` from the party's `name`, `address.postalCode`, `identifier.scheme` and `identifier.id`, storing null for a value that is absent.
- **REQ-CON-012:** IF an awarded supplier has no party in its release, THEN the system SHALL store its supplier row with the `name` given in `suppliers[]` and null postcode and identifiers.
- **REQ-CON-013:** WHEN a supplier's party has an entry with scheme `GB-COH` in `identifier` or `additionalIdentifiers`, the system SHALL store in `coh_number` that entry's `id`, with any leading `GB-COH-` removed, normalised as a company number, and otherwise null.
- **REQ-CON-014:** WHEN a supplier row is stored, the system SHALL set its `name_key` from `name` and its `postcode_key` from `postcode` by the same rules as for companies.
- **REQ-CON-015:** WHEN an award already stored is loaded again from a release dated the same or later, the system SHALL replace its `contracts`, `contract_suppliers` and `supplier_company_links` rows without creating duplicates, keeping all other awards.
- **REQ-CON-016:** IF an award appears in releases with different dates, whether within one result or already stored, THEN the system SHALL keep the content of the latest-dated release.
- **REQ-CON-017:** IF an award has no `id`, or its release has no `ocid`, THEN the system SHALL leave it out, count it as rejected and continue the load.
- **REQ-CON-018:** WHEN a contracts load succeeds, including one with an empty result, the system SHALL add one `load_runs` row with `feed` = `contracts`, `source_file` = `F..T` (the two dates given), `snapshot_date` = `T`, `rows` = the number of distinct awards in the result that were not rejected, `rejected_rows` = the number of rejected awards, `repaired_rows` = 0, and the start and finish times.
- **REQ-CON-019:** WHEN `links load contracts` is run and the database file or any table does not exist, the system SHALL create what is missing and keep all existing rows.
- **REQ-CON-020:** WHEN a contracts load succeeds, the system SHALL record in `supplier_company_links` exactly one row for every stored supplier row, including those from earlier loads, matched against the current `companies` table.
- **REQ-CON-021:** WHEN a supplier row's `coh_number` equals a `company_number` in `companies`, the system SHALL link it to that company with `method` = `company_number` and `confidence` = 1.0.
- **REQ-CON-022:** WHEN a supplier row is not linked under REQ-CON-021 and its `name_key` and `postcode_key` together match exactly one company, the system SHALL link it to that company with `method` = `name_postcode` and `confidence` = 0.8.
- **REQ-CON-023:** IF a supplier row is not linked under REQ-CON-021 and its `name_key` and `postcode_key` together match more than one company, THEN the system SHALL record it as unmatched with `unmatched_reason` = `ambiguous_name_postcode`, without trying a name-only match.
- **REQ-CON-024:** WHEN a supplier row is not linked under REQ-CON-021 or REQ-CON-022, is not ambiguous under REQ-CON-023, and its `name_key` matches exactly one company whose `status` begins with `Active`, the system SHALL link it to that company with `method` = `name` and `confidence` = 0.5.
- **REQ-CON-025:** IF no rule in REQ-CON-021 to REQ-CON-024 links a supplier row or records it under REQ-CON-023, THEN the system SHALL record it with `method` = `unmatched`, null `company_number` and `confidence`, and `unmatched_reason` = `no_name` where its `name_key` is null or empty, `ambiguous_name` where the name matches more than one active company, and `no_match` otherwise.
- **REQ-CON-026:** WHEN `links stats` is run on a database with a successful contracts load, the system SHALL print the lines `Contracts: <n>`, `Awarded suppliers: <n>`, `Linked by company_number: <n>`, `Linked by name_postcode: <n>`, `Linked by name: <n>` and `Unmatched: <n>`, counting `contracts` rows, supplier rows and links by method, with no names, numbers or postcodes, whether or not a company snapshot is loaded.
- **REQ-CON-027:** WHEN a contracts load succeeds, the system SHALL print `loaded <a> awards, <s> suppliers, rejected <r> awards`, where `<a>` and `<r>` are the `rows` and `rejected_rows` of REQ-CON-018 and `<s>` is the number of supplier rows stored by this load.
- **REQ-CON-028:** The system SHALL not print any value taken from a release (such as a title, name, postcode or identifier) in the output of `links load contracts`, including its error messages.

## 4. Non-functional requirements
- **REQ-NFR-003:** WHEN 10,000 awards are loaded and linked against 5.5 million companies on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 2 minutes, excluding time spent waiting for the search service, with peak resident memory below 4 GB.

## 5. Open questions
1. Should `links load companies` also re-link stored suppliers? As written, links are refreshed only by the next `links load contracts` (REQ-CON-020), so they can be out of date after a new snapshot.

### Decisions
Choices made where the request was silent, for review at Gate 1:
- `--to` includes the whole of that day.
- A `GB-COH` number that matches no company falls through to the name rules.
- Name and postcode matching more than one company is not retried by name alone.
- "Active" means a status beginning with `Active`, which includes `Active - Proposal to Strike off`.
- Confidence values are 1.0, 0.8 and 0.5.
- Awards of every status are stored and counted; `status` is kept for later reports.
- `load_runs` keeps its columns, so existing databases need no schema migration.
- The REQ-NFR-003 limits are proposed by the Analyst.

## 6. Changes to earlier features
- `specs/001-load-companies-house-basic-company/requirements.md`: the `links stats` requirement now takes the rejected and repaired counts from the latest successful `companies` load, since `load_runs` also records contracts loads.
- `specs/001-load-companies-house-basic-company/acceptance.feature`: added one scenario, under the same requirement, for stats after a contracts load.
