---
id: 001-load-companies-house-basic-company
title: Load Companies House basic company data into DuckDB
status: approved
owner:
approved_by: Robert Hill
supersedes:
revised: 2027-01-02 by 004-load-find-tender-contract-awards, 2026-12-23 by 002-load-contracts-finder-contract-awards
---

# Load Companies House basic company data into DuckDB: Requirements

## 1. Purpose
This feature loads the monthly Companies House "Free Company Data Product" into the local DuckDB database, giving one record per live UK company, keyed by company number. It is the backbone that later feeds link to, for the person running the pipeline on their own machine.

## 2. Scope
### In scope
- The commands `db init`, `download companies`, `load companies --file PATH` and `stats`.
- The `companies` and `load_runs` tables, including the name and postcode matching keys.

### Out of scope
- Other feeds (disqualified officers, Contracts Finder awards) and any linking between feeds.
- Downloading or loading the split "part" zip files.
- History of earlier snapshots: `companies` holds one snapshot only.
- The Companies House API and its key (the bulk product needs no key).

## 3. Requirements (EARS)
In these requirements, `links <command>` is the CLI of the app contract in `CLAUDE.md`, and "raw directory" is its download cache (`data/raw/` by default, `LINKS_DATA`). Table and column names are part of the external interface, because later features and tests read the database file.

- **REQ-CH-001:** WHEN `links db init` is run, the system SHALL create a `companies` table with columns `company_number`, `name`, `status`, `category`, `incorporation_date`, `dissolution_date`, `postcode`, `sic_codes`, `snapshot_date`, `name_key` and `postcode_key`, and a `load_runs` table with columns `feed`, `source_file`, `snapshot_date`, `rows`, `rejected_rows`, `repaired_rows`, `started_at`, `finished_at`, `suppliers_without_id`, `unsuccessful_awards` and `republished_awards`, and exit 0.
- **REQ-CH-002:** WHEN `links db init` is run on a database that already has the schema, the system SHALL exit 0 and keep all existing rows.
- **REQ-CH-003:** The system SHALL use the database file given by `--db PATH`, otherwise by `LINKS_DB`, otherwise `data/links.duckdb`.
- **REQ-CH-004:** WHEN `links download companies` is run, the system SHALL read the page `en_output.html` under the base URL, select the linked file named `BasicCompanyDataAsOneFile-YYYY-MM-DD.zip` with the latest date, and save it under the same name in the raw directory.
- **REQ-CH-005:** WHERE `--base-url URL` is given to `links download companies`, the system SHALL download from that base URL instead of `https://download.companieshouse.gov.uk`.
- **REQ-CH-006:** IF the newest "as one file" zip is already in the raw directory, THEN the system SHALL leave it unchanged, not request it again, and exit 0.
- **REQ-CH-007:** IF the download page cannot be fetched or links no "as one file" zip, THEN the system SHALL print an error message and exit with a non-zero code.
- **REQ-CH-008:** IF the zip cannot be downloaded completely, THEN the system SHALL exit with a non-zero code and leave no file under the zip's name in the raw directory.
- **REQ-CH-009:** WHEN `links load companies --file PATH` is run with a snapshot CSV, or a zip containing one, the system SHALL store one `companies` row per CSV data row that has a company number, taking `name` from `CompanyName`, `company_number` from `CompanyNumber`, `status` from `CompanyStatus`, `category` from `CompanyCategory` and `postcode` from `RegAddress.PostCode`, matching header names with surrounding spaces ignored.
- **REQ-CH-010:** WHEN a company number is loaded, the system SHALL store it without surrounding spaces, in upper case, and, where it is wholly numeric, zero-padded on the left to 8 characters.
- **REQ-CH-011:** WHEN a snapshot is loaded, the system SHALL store `IncorporationDate` and `DissolutionDate`, read as DD/MM/YYYY, as the dates `incorporation_date` and `dissolution_date`, with an empty value stored as null.
- **REQ-CH-012:** WHEN a snapshot is loaded, the system SHALL store in `sic_codes` the list of numeric codes from the non-empty `SICCode.SicText_1` to `SICCode.SicText_4` values, in column order, giving an empty list where there is no code (including "None Supplied").
- **REQ-CH-013:** WHEN a snapshot is loaded, the system SHALL set each row's `snapshot_date` to the YYYY-MM-DD date in the name of the file given to `--file`.
- **REQ-CH-014:** WHEN the snapshot already in `companies` is loaded again, the system SHALL replace its rows without creating duplicates.
- **REQ-CH-015:** WHEN a snapshot newer than the one in `companies` is loaded, the system SHALL replace the whole table contents with the newer snapshot.
- **REQ-CH-016:** WHEN a load succeeds, the system SHALL add one `load_runs` row with `feed` = `companies`, the source file name, the snapshot date, the number of rows loaded, the number of rows rejected, the number of rows repaired, and the start and finish times.
- **REQ-CH-017:** IF a load fails for any reason (including a missing file, a file name with no date, a corrupt zip, a zip with no CSV, a snapshot with no loadable rows because it has only a header or every row is rejected, a missing column named in REQ-CH-009, REQ-CH-011 or REQ-CH-012, a date that is not valid DD/MM/YYYY, a malformed or truncated row, or a failure partway such as a full disk), THEN the system SHALL print an error message, exit with a non-zero code and leave `companies` and `load_runs` exactly as they were.
- **REQ-CH-018:** WHEN a company is loaded, the system SHALL store in `name_key` its name in upper case, with each "&" replaced by the word "AND" with a space on each side, then each hyphen and slash (`/`) replaced by a space, all other punctuation deleted, the whole word "THE" removed, repeated spaces collapsed to one and surrounding spaces removed.
- **REQ-CH-019:** WHEN the final word or words of a name, after the steps in REQ-CH-018, are a legal suffix listed in the table below, the system SHALL write that suffix in `name_key` as its short form, using the longest listed suffix that matches and leaving the same words elsewhere in the name unchanged.

| Suffix in the name | Short form in `name_key` |
|---|---|
| LIMITED, LTD, CYFYNGEDIG, CYF | `LTD` |
| PUBLIC LIMITED COMPANY, PLC, CWMNI CYFYNGEDIG CYHOEDDUS, CCC | `PLC` |
| LIMITED LIABILITY PARTNERSHIP, LLP, PARTNERIAETH ATEBOLRWYDD CYFYNGEDIG, PAC | `LLP` |
| COMMUNITY INTEREST COMPANY, CIC | `CIC` |
| LIMITED PARTNERSHIP, LP | `LP` |

- **REQ-CH-020:** WHEN a company with a UK-format postcode is loaded, the system SHALL store in `postcode_key` the postcode in upper case with exactly one space, placed before the three-character inward code.
- **REQ-CH-021:** WHEN `links stats` is run on a database with a loaded snapshot, the system SHALL print one line `<status>: <count>` for each company status in `companies`, one line `Latest snapshot: YYYY-MM-DD`, one line `Rejected rows: <count>` and one line `Repaired rows: <count>`, the last two giving the rejected and repaired counts of the latest successful `companies` load, with no company names, numbers or postcodes.
- **REQ-CH-022:** IF the snapshot being loaded is older than the snapshot in `companies`, THEN the system SHALL print an error message, exit with a non-zero code and leave `companies` and `load_runs` unchanged.
- **REQ-CH-023:** IF a `RegAddress.PostCode` value is not in UK postcode format (including empty, partial and overseas values), THEN the system SHALL store null in `postcode_key` and keep the original value in `postcode` (an empty value may be stored as null).
- **REQ-CH-024:** WHEN `links load companies` is run and the database file or its schema does not exist, the system SHALL create them as `links db init` would and then load the snapshot.
- **REQ-CH-025:** IF `links stats` is run when the database file is missing or no snapshot has been loaded into it, THEN the system SHALL print `no snapshot loaded` and exit 0.
- **REQ-CH-026:** IF a CSV data row has an empty company number and the snapshot has at least one loadable row, THEN the system SHALL leave that row out of `companies`, count it as rejected and continue the load.
- **REQ-CH-027:** IF two rows in a snapshot have the same company number after the normalisation in REQ-CH-010, THEN the system SHALL fail the load as in REQ-CH-017, with an error message that names the normalised company number.
- **REQ-CH-028:** IF a load fails because of one data row (malformed, truncated or with an invalid date), THEN the system SHALL give in the error message the line number of that row and the cause.
- **REQ-CH-029:** IF a load fails, THEN the system SHALL print nothing taken from the content of any data row, apart from the company number required by REQ-CH-027.
- **REQ-CH-030:** WHEN a physical line starts with a comma, the line break before it is outside a quoted field, and joining it to the previous physical line without that line break gives a row with exactly the header's number of fields, the system SHALL load the joined row and count it as repaired.
- **REQ-CH-031:** WHEN a snapshot contains an empty line outside a quoted field, including at the end of the file, the system SHALL ignore that line without failing the load or counting it as a rejected or repaired row.

A "physical line" is the text between two line breaks in the CSV file, and an "empty line" is a physical line with no characters. A "data row" is a CSV record after the header; an empty line is not one, and two lines joined under REQ-CH-030 are one data row, to which the other requirements apply as to any other. A row that cannot be repaired under REQ-CH-030 and does not have the header's number of fields is malformed (REQ-CH-017).

A "loadable row" is a data row whose company number is not empty once surrounding spaces are removed. A line number is the physical line of the CSV file on which the row starts, counting the header as line 1 and counting empty lines.

"UK postcode format" means that, ignoring case and spaces, the value has one of the forms A9 9AA, A99 9AA, A9A 9AA, AA9 9AA, AA99 9AA or AA9A 9AA (A = letter, 9 = digit).

## 4. Non-functional requirements
- **REQ-NFR-001:** WHEN a full snapshot of 5.5 million rows is loaded on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 10 minutes.
- **REQ-NFR-002:** WHILE loading a full snapshot of 5.5 million rows, the system SHALL keep its peak resident memory below 4 GB.

## 5. Open questions
- None.

### Decisions
- **No schema migration (owner, Gate 1, 2026-12-23):** this feature has never been released or merged, and the only database with the earlier `load_runs` schema was a throwaway from a local test of this branch, since deleted. This feature defines the schema once, including `repaired_rows`, and has no migration requirements. Schema migrations start with the first released schema, in a later feature.
