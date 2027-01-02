---
id: 003-find-disqualified-directors-linked-contract
title: Find disqualified directors linked to contract-winning companies
status: approved
owner:
approved_by: Robert Hill
supersedes:
revised: 2027-01-02 by 004-load-find-tender-contract-awards
---

# Find disqualified directors linked to contract-winning companies: Requirements

## 1. Purpose
This feature finds officers of contract-winning companies who possibly match a disqualified officer, and reports each match with its evidence. It gives the person running the pipeline leads to verify, never findings of wrongdoing.

## 2. Scope
### In scope
- The commands `links load officers`, `links load disqualifications` and `links report disqualified`.
- The `officers`, `disqualified_officers`, `disqualifications`, `permissions_to_act` and `disqualification_matches` tables.
- Officer, disqualification and match counts in `links stats`.

### Out of scope
- Matching corporate officers or corporate disqualified officers. A corporate officer of a linked company has no date of birth, so it is stored and counted like any current officer but never matched.
- Matching on anything other than full name and birth month and year (such as addresses, nationality or similar names).
- Officers who have resigned, and secretaries.
- Publishing or sending reports anywhere, and running against the real API in CI.

## 3. Requirements (EARS)
Table and column names are part of the external interface. In these requirements:
- A "linked company" is a distinct, non-null `company_number` in `supplier_company_links`.
- The "API" is the service at the base URL of the run. The "key" is the value of `COMPANIES_HOUSE_API_KEY`.
- A "list" is a company's officer list or the results of a name search, read in one or more pages.
- A date field is "unreadable" when it is present, not null and not a valid `YYYY-MM-DD` date.
- A "current officer" is an item of a company's officer list with `resigned_on` absent or null and an `officer_role` that does not contain `secretary`.
- A "person name key" is a name's forenames then surname, in upper case, with hyphens replaced by spaces, all other punctuation deleted, repeated spaces collapsed and surrounding spaces removed. For an officer `name` "SURNAME, Forenames", the surname is the text before the first comma and the forenames are the text between it and any second comma; a name with no comma is used as written. For a disqualified officer it is built from `forename`, `other_forenames` and `surname`.
- A "name search" is the requests to `/search/disqualified-officers` for one person name key.
- A "possible match" is one current officer row paired with one disqualification of a disqualified officer with the same person name key, birth month and birth year.
- A "permission" is the `permissions_to_act` rows of one disqualified officer with the same `granted_on`, `expires_on` and `court_name`.
- A "load" is `links load officers` or `links load disqualifications`.

### Common to both loads
- **REQ-DISQ-001:** WHEN `links db init` or a load is run, the system SHALL create, where missing, the tables `officers` (`company_number`, `officer_id`, `name`, `officer_role`, `appointed_on`, `birth_month`, `birth_year`, `name_key`, `fetched_at`), `disqualified_officers` (`officer_id`, `name`, `birth_month`, `birth_year`, `name_key`, `fetched_at`), `disqualifications` (`officer_id`, `position`, `case_identifier`, `disqualified_from`, `disqualified_until`, `disqualified_until_unreadable`, `company_names`), `permissions_to_act` (`officer_id`, `company_name`, `granted_on`, `expires_on`, `court_name`) and `disqualification_matches` (`company_number`, `appointment_officer_id`, `officer_role`, `appointed_on`, `disqualified_officer_id`, `position`, `name_key`, `birth_month`, `birth_year`, `method`, `status`), keeping all existing rows.
- **REQ-DISQ-002:** The system SHALL authenticate every API request with HTTP Basic, using the key as the user name and an empty password.
- **REQ-DISQ-003:** IF `COMPANIES_HOUSE_API_KEY` is unset or empty when a load is run, THEN the system SHALL print an error message naming that variable, exit with a non-zero code and send no request.
- **REQ-DISQ-004:** The system SHALL never write the key, or its encoded form, to its output, the database, the cache or a report.
- **REQ-DISQ-005:** IF the API redirects a request to a different scheme, host or port from the base URL, THEN the system SHALL send nothing to that address and SHALL fail the load as in REQ-DISQ-012.
- **REQ-DISQ-006:** WHERE `--base-url URL` is given to a load, the system SHALL use that base URL instead of `https://api.company-information.service.gov.uk`.
- **REQ-DISQ-048:** IF the base URL of a load is not HTTPS and is not plain HTTP to the host `localhost` or `127.0.0.1`, THEN the system SHALL print an error message naming `--base-url`, exit with a non-zero code and send no request.
- **REQ-DISQ-007:** The system SHALL send API requests one at a time, with no more than 600 in any period of 300 seconds within one run.
- **REQ-DISQ-008:** IF a request returns HTTP 429, THEN the system SHALL retry it, up to 6 attempts in total, waiting at least the `Retry-After` number of seconds where given, and otherwise 10, 20, 40, 80 and 160 seconds before the successive retries.
- **REQ-DISQ-009:** IF a request returns HTTP 5xx or its connection fails, THEN the system SHALL retry it, up to 5 attempts in total, waiting at least 1, 2, 4 and 8 seconds before the successive retries.
- **REQ-DISQ-010:** WHEN a load accepts a response (an HTTP 200 JSON object that does not fail the load, or an HTTP 404 that does not fail the load), the system SHALL cache it under the raw directory before making the next request, and SHALL cache no other response.
- **REQ-DISQ-011:** WHEN a load needs a response that was cached no more than D days ago, the system SHALL use the cached one and send no request, where D is the value of `--max-age DAYS` (default 30) and `--max-age 0` uses no cached response.
- **REQ-DISQ-049:** WHEN a load succeeds, the system SHALL delete every officer list, name search and disqualification details cache entry that was cached more than D days before the load started, with D as in REQ-DISQ-011.
- **REQ-DISQ-012:** IF a load fails (including a request still failing after its retries, any other status than 200 or 404, a response that is not a JSON object, a failure under REQ-DISQ-050 to REQ-DISQ-053, or a database write failure), THEN the system SHALL print an error message, exit with a non-zero code, leave all database rows as they were and keep the responses already cached, except as in REQ-DISQ-054.
- **REQ-DISQ-050:** IF a page of a list has no `items` array of objects and its `total_results` is not 0, THEN the system SHALL fail the load.
- **REQ-DISQ-051:** IF a list ends before its `total_results` is reached (a page has no items, or `total_results` is missing or not a whole number), THEN the system SHALL fail the load, except where a name search stops at its fifth page under REQ-DISQ-021.
- **REQ-DISQ-052:** IF a disqualified officer's details response has no `disqualifications` array of objects, THEN the system SHALL fail the load.
- **REQ-DISQ-053:** IF the API answers HTTP 404 for any page of a list after its first, THEN the system SHALL fail the load.
- **REQ-DISQ-054:** IF a load fails under REQ-DISQ-050, REQ-DISQ-051 or REQ-DISQ-053, THEN the system SHALL keep no page of that list in the cache.
- **REQ-DISQ-013:** IF a field inside an item of a list, or a field of a disqualified officer's details other than the `disqualifications` array, is missing or unreadable, THEN the system SHALL treat it as null and continue the load, except as in REQ-DISQ-055 and REQ-DISQ-056.
- **REQ-DISQ-014:** The system SHALL not print any name, date of birth, company number or other value taken from an API response or a contract in the output of a load, including its error messages.

### Loading officers
- **REQ-DISQ-015:** WHEN `links load officers` is run, the system SHALL request `/company/{company_number}/officers` with `items_per_page=100` for every linked company and no other company.
- **REQ-DISQ-016:** WHEN an officer list has more officers than one response holds, the system SHALL request further pages by `start_index` until it has all `total_results`.
- **REQ-DISQ-017:** WHEN `links load officers` succeeds, the system SHALL replace all rows of `officers` with one row per current officer of the linked companies, taking `officer_id` from `links.officer.appointments`, `birth_month` and `birth_year` from `date_of_birth`, and `name_key` as the person name key of `name`.
- **REQ-DISQ-055:** IF an officer's `resigned_on` is unreadable, THEN the system SHALL treat the officer as not current.
- **REQ-DISQ-018:** IF the API answers HTTP 404 for the first page of a company's officer list, THEN the system SHALL store no officers for it, count it as not found and continue the load.
- **REQ-DISQ-019:** WHEN `links load officers` succeeds, the system SHALL print only the line `loaded <o> officers for <c> companies, not found <n>`, where `<c>` counts the linked companies whose list was found.

### Loading disqualifications
- **REQ-DISQ-020:** WHEN `links load disqualifications` is run, the system SHALL make exactly one name search, with the key as `q` and `items_per_page=100`, for each distinct non-empty person name key of the `officers` rows that have a birth month and year.
- **REQ-DISQ-021:** WHEN a name search has more results than one page holds, the system SHALL request further pages by `start_index`, up to 5 pages in total.
- **REQ-DISQ-022:** IF a name search has results beyond its fifth page, THEN the system SHALL count it as truncated.
- **REQ-DISQ-057:** IF the API answers HTTP 404 for the first page of a name search, THEN the system SHALL treat that name as having no results and continue the load.
- **REQ-DISQ-023:** WHEN a search result's `links.self` is under `/disqualified-officers/natural/` and its `date_of_birth` is absent or has the birth month and year of an officer with the searched name, the system SHALL request its details.
- **REQ-DISQ-024:** The system SHALL request no details for any other search result.
- **REQ-DISQ-025:** WHEN `links load disqualifications` succeeds, the system SHALL replace all rows of `disqualified_officers`, `disqualifications` and `permissions_to_act` with those of the fetched disqualified officers whose person name key, birth month and birth year equal those of an `officers` row, with one `permissions_to_act` row per company named in a permission.
- **REQ-DISQ-056:** IF a disqualification's `disqualified_until` is unreadable, THEN the system SHALL store a null `disqualified_until` with `disqualified_until_unreadable` true (false for every other disqualification).
- **REQ-DISQ-026:** IF the API answers HTTP 404 for a disqualified officer's details, THEN the system SHALL count it as not found and continue the load.
- **REQ-DISQ-027:** WHEN `links load disqualifications` succeeds, the system SHALL print only the line `searched <s> names, found <d> disqualified officers, possible matches <m>, truncated searches <t>, not found <n>`, where `<n>` counts details not found.
- **REQ-DISQ-028:** WHEN a load succeeds, the system SHALL add one `load_runs` row with `feed` = `officers` or `disqualifications`, `snapshot_date` = the UTC date the load started, `rows` = the number of `officers` or `disqualified_officers` rows stored, `rejected_rows` = for an officers load the number of non-secretary officers left out under REQ-DISQ-055 and otherwise 0, and the start and finish times.

### Matching
- **REQ-DISQ-029:** WHEN a load succeeds, the system SHALL replace all rows of `disqualification_matches` with exactly one row for every possible match among the stored rows, with `method` = `name_birth_month_year`.
- **REQ-DISQ-030:** IF an officer or a disqualified officer has no person name key, birth month or birth year, THEN the system SHALL make no possible match for it.
- **REQ-DISQ-031:** WHEN a possible match's appointment period (from `appointed_on`, or any earlier date where null, to the date the officer list was fetched) shares at least one day with its disqualification period (from `disqualified_from` to `disqualified_until`, or any later date where null, including where unreadable), the system SHALL set its `status` to `appointment overlaps disqualification period: verify`, unless REQ-DISQ-032 applies.
- **REQ-DISQ-032:** IF every shared day under REQ-DISQ-031 is within the `granted_on` to `expires_on` period (both given) of one permission of that disqualified officer that names a company with the same `name_key`, by the company rules, as the officer's company, THEN the system SHALL set `status` to `permission to act granted`.
- **REQ-DISQ-033:** IF a possible match has no `disqualified_from`, THEN the system SHALL set its `status` to `start date unknown: verify`.
- **REQ-DISQ-034:** WHEN neither REQ-DISQ-031, REQ-DISQ-032 nor REQ-DISQ-033 applies to a possible match, the system SHALL set its `status` to `no overlap`.

### Report
- **REQ-DISQ-035:** WHEN `links report disqualified --out DIR` is run, the system SHALL write `DIR/disqualified.md` and `DIR/disqualified.csv`, creating `DIR` if missing, replacing earlier files, and using `reports` where `--out` is not given.
- **REQ-DISQ-036:** WHEN the report is written, the system SHALL include every possible match whose company is a linked company with a contract, labelled "possible match", with overlaps listed first.
- **REQ-DISQ-058:** WHEN the report includes matches with status `permission to act granted`, the system SHALL list them in `disqualified.md` only in a separate section headed "Permission to act granted".
- **REQ-DISQ-059:** WHEN the report shows a match with status `permission to act granted`, the system SHALL give the company names, granted date, expiry date and court of the permission that covers it (the earliest granted, where several do).
- **REQ-DISQ-037:** WHEN the report shows a possible match, the system SHALL give its evidence: status, match method, company number and name, officer name, role, ID, birth month and year, appointment date, disqualified officer ID, case identifier, disqualification dates, companies named in the disqualification, and the dates both records were fetched.
- **REQ-DISQ-060:** WHERE a match's disqualification has `disqualified_until_unreadable` true, the system SHALL show `end date unreadable: verify` as its end date in `disqualified.md` and in the `disqualified_until` column of the CSV.
- **REQ-DISQ-038:** WHEN the report shows a possible match, the system SHALL list each contract award of each source linked to its company once, with `source`, `ocid`, award id, title, buyer, award status, award date, value, currency, and the company link's method and confidence.
- **REQ-DISQ-039:** The system SHALL write `disqualified.csv` as UTF-8 with a header row and one row per possible match and contract award, with the columns `match_label`, `status`, `match_method`, `company_number`, `company_name`, `officer_id`, `officer_name`, `officer_role`, `birth_month`, `birth_year`, `appointed_on`, `disqualified_officer_id`, `case_identifier`, `disqualified_from`, `disqualified_until`, `disqualification_companies`, `permission_companies`, `permission_granted_on`, `permission_expires_on`, `permission_court`, `officers_fetched_on`, `disqualification_fetched_on`, `ocid`, `award_id`, `title`, `buyer_name`, `award_status`, `award_date`, `value_amount`, `value_currency`, `link_method`, `link_confidence` and `source`, leaving the four `permission_` columns empty for every other status than `permission to act granted`.
- **REQ-DISQ-061:** The system SHALL set `match_label` to `possible match: appointment overlaps disqualification period: verify` for the status `appointment overlaps disqualification period: verify`, to `possible match: permission to act granted` for the status `permission to act granted`, and to `possible match` for every other status.
- **REQ-DISQ-040:** The system SHALL state in `disqualified.md` that each entry is a possible match to be verified, and SHALL not use the words "breach" or "offence" in any text it writes itself.
- **REQ-DISQ-041:** IF a value from a data source starts with `=`, `+`, `-`, `@`, a tab or a carriage return, THEN the system SHALL write it in the CSV prefixed with `'`.
- **REQ-DISQ-042:** The system SHALL write values from data sources in `disqualified.md` so that they cannot add headings, table cells, links or HTML.
- **REQ-DISQ-043:** WHEN the report succeeds, the system SHALL print only the line `reported <m> possible matches, <o> overlaps, <p> with permission to act`, counting distinct possible matches in the report.
- **REQ-DISQ-044:** IF the database has no successful officers load or no successful disqualifications load, THEN `links report disqualified` SHALL print an error message, exit with a non-zero code and write no file.

### Stats
- **REQ-DISQ-045:** WHEN `links stats` is run after a successful officers load, the system SHALL print the lines `Officers: <n>`, `Officers without a date of birth: <n>`, `Companies with officers loaded: <n>` and `Linked companies without officers loaded: <n>`, the last two counting linked companies that do and do not have an `officers` row.
- **REQ-DISQ-062:** WHEN `links stats` is run after a successful officers load, the system SHALL print the line `Unreadable dates: <n>`, giving the `rejected_rows` of the latest successful officers load.
- **REQ-DISQ-046:** WHEN `links stats` is run after a successful disqualifications load, the system SHALL print the lines `Disqualified officers: <n>`, `Possible matches: <n>`, `Appointments overlapping a disqualification: <n>` and `Permission to act granted: <n>`, the last three counting `disqualification_matches` rows.
- **REQ-DISQ-047:** IF the latest successful officers load finished after the latest successful disqualifications load, THEN `links stats` SHALL print the line ``officers are newer than disqualifications: run `links load disqualifications` `` and exit 0.

## 4. Non-functional requirements
- **REQ-NFR-004:** WHEN both loads are run with every response already cached for 100,000 officers, the system SHALL finish both in under 5 minutes in total on a laptop with 4 CPU cores, 16 GB of memory and an SSD, with peak resident memory below 4 GB.
- **REQ-NFR-005:** The system SHALL keep in its cache only the response fields these requirements use, so that no address, nationality, occupation or country of residence from a response is stored anywhere.
- **REQ-NFR-006:** The system SHALL run 0 `@realdata` scenarios in CI test commands and in environment test and smoke commands (including staging and production), each of which excludes the `@realdata` tag or selects only tags that no `@realdata` scenario carries.

## 5. Open questions
None.

### Decisions at Gate 1 (owner, 2026-12-23)
- **Retention:** each successful load deletes officer, search and disqualification cache entries older than its `--max-age` (30 days by default); the database keeps only the latest load.
- **Incomplete responses:** they fail the load and are not cached. Tolerance applies only to fields inside an item.
- **Dates:** an unreadable `resigned_on` means not current; an unreadable `disqualified_until` is open-ended and labelled.
- **HTTP 404:** no results on a name search; a failure on a later page of a list.
- **Permission to act:** a separate report section with its evidence, and a `match_label` CSV column.
- **Privacy risk accepted:** processing officer names and birth month and year for linked companies is needed for the purpose, with the retention above, possible-match wording and counts-only output.
- **Secrets risk accepted:** the key is sent only over HTTPS, or over plain HTTP to `localhost` or `127.0.0.1` for tests.

### Choices for review at Gate 1
Made where the request and the answers were silent:
- Only current officers are matched, secretaries are left out, and every other role (including LLP members) is matched. Name-only company links are included, and the report shows the link method.
- Full names must be equal: a missing or extra middle name means no match.
- A name search stops at 500 results; truncated searches are counted, so a match could be missed for very common names.
- Disqualified officers who match no stored officer are not stored in the database.
- Only the birth month and year of a disqualified officer are stored.
- The disqualification reason (act and section) is not stored or reported.
- Periods include both end days. A permission with a missing date covers nothing, and partial cover leaves the match flagged.
- A details response without a readable `disqualifications` list fails the load, like a list without `items`. A missing `permissions_to_act` means no permission.
- `Unreadable dates` counts officers left out for an unreadable `resigned_on` only; an unreadable `disqualified_until` is shown in the report instead.
- A match row carries the officer's role and appointment date, so that two appointments of one person at one company stay distinct.
- A company the API does not know (404) does not fail the load.
- Contract values are listed per award and not totalled, since an award can have several suppliers.
- The REQ-NFR-004 limits are proposed by the Analyst.

### Real-data check (change after P7, 2026-12-24, rule R23)
One `@realdata` scenario runs the feature against the real services and checks counts and invariants only. It is excluded from every CI and environment run (REQ-NFR-006), so as part of this change the staging `tests` command in `docs/deployment/deployment.md` changes from `--tags='not @manual'` to `--tags='not @manual and not @realdata'`. Choices for review:
- The sample is bounded without a new CLI option: a stand-in company snapshot holds at most 20 company numbers taken from the suppliers of one past week of awards, so only those companies can be linked. The full Companies House snapshot is not downloaded, and name-based linking is not checked on real data.
- "A small share" not found is taken as at most 20% of linked companies.
- The floor of 70% of officers with a birth month and year is proposed by the Analyst; corporate officers have none.
- A sample this small may hold no possible match, or no search result worth fetching. The match and disqualification details invariants then pass without testing anything, so the real shape of those details can remain unchecked.

## 6. Changes to earlier features
- none: this feature adds tables, commands and `links stats` lines without changing earlier behaviour.
