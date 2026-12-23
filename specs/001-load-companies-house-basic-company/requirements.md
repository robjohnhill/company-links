---
id: 001-load-companies-house-basic-company
title: Load Companies House basic company data into DuckDB
status: draft
owner:
approved_by:
supersedes:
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

- **REQ-CH-001:** WHEN `links db init` is run, the system SHALL create a `companies` table with columns `company_number`, `name`, `status`, `category`, `incorporation_date`, `dissolution_date`, `postcode`, `sic_codes`, `snapshot_date`, `name_key` and `postcode_key`, and a `load_runs` table with columns `feed`, `source_file`, `snapshot_date`, `rows`, `started_at` and `finished_at`, and exit 0.
- **REQ-CH-002:** WHEN `links db init` is run on a database that already has the schema, the system SHALL exit 0 and keep all existing rows.
- **REQ-CH-003:** The system SHALL use the database file given by `--db PATH`, otherwise by `LINKS_DB`, otherwise `data/links.duckdb`.
- **REQ-CH-004:** WHEN `links download companies` is run, the system SHALL read the page `en_output.html` under the base URL, select the linked file named `BasicCompanyDataAsOneFile-YYYY-MM-DD.zip` with the latest date, and save it under the same name in the raw directory.
- **REQ-CH-005:** WHERE `--base-url URL` is given to `links download companies`, the system SHALL download from that base URL instead of `https://download.companieshouse.gov.uk`.
- **REQ-CH-006:** IF the newest "as one file" zip is already in the raw directory, THEN the system SHALL leave it unchanged, not request it again, and exit 0.
- **REQ-CH-007:** IF the download page cannot be fetched or links no "as one file" zip, THEN the system SHALL print an error message and exit with a non-zero code.
- **REQ-CH-008:** IF the zip cannot be downloaded completely, THEN the system SHALL exit with a non-zero code and leave no file under the zip's name in the raw directory.
- **REQ-CH-009:** WHEN `links load companies --file PATH` is run with a snapshot CSV, or a zip containing one, the system SHALL store one `companies` row per CSV data row, taking `name` from `CompanyName`, `company_number` from `CompanyNumber`, `status` from `CompanyStatus`, `category` from `CompanyCategory` and `postcode` from `RegAddress.PostCode`, matching header names with surrounding spaces ignored.
- **REQ-CH-010:** WHEN a company number is loaded, the system SHALL store it without surrounding spaces, in upper case, and, where it is wholly numeric, zero-padded on the left to 8 characters.
- **REQ-CH-011:** WHEN a snapshot is loaded, the system SHALL store `IncorporationDate` and `DissolutionDate`, read as DD/MM/YYYY, as the dates `incorporation_date` and `dissolution_date`, with an empty value stored as null.
- **REQ-CH-012:** WHEN a snapshot is loaded, the system SHALL store in `sic_codes` the list of numeric codes from the non-empty `SICCode.SicText_1` to `SICCode.SicText_4` values, in column order, giving an empty list where there is no code (including "None Supplied").
- **REQ-CH-013:** WHEN a snapshot is loaded, the system SHALL set each row's `snapshot_date` to the YYYY-MM-DD date in the name of the file given to `--file`.
- **REQ-CH-014:** WHEN the snapshot already in `companies` is loaded again, the system SHALL replace its rows without creating duplicates.
- **REQ-CH-015:** WHEN a snapshot newer than the one in `companies` is loaded, the system SHALL replace the whole table contents with the newer snapshot.
- **REQ-CH-016:** WHEN a load succeeds, the system SHALL add one `load_runs` row with `feed` = `companies`, the source file name, the snapshot date, the number of rows loaded, and the start and finish times.
- **REQ-CH-017:** IF a load fails because the file is missing, its name has no date, a required column is absent or a date is not valid DD/MM/YYYY, THEN the system SHALL print an error message, exit with a non-zero code and leave `companies` and `load_runs` unchanged.
- **REQ-CH-018:** WHEN a company is loaded, the system SHALL store in `name_key` its name in upper case, with punctuation removed, the whole word "THE" removed, repeated spaces collapsed to one and surrounding spaces removed.
- **REQ-CH-019:** WHEN a company name ends with the legal suffix "LIMITED" or "LTD", "PUBLIC LIMITED COMPANY" or "PLC", or "LIMITED LIABILITY PARTNERSHIP" or "LLP", the system SHALL write that suffix in `name_key` as `LTD`, `PLC` or `LLP` respectively.
- **REQ-CH-020:** WHEN a company with a UK-format postcode is loaded, the system SHALL store in `postcode_key` the postcode in upper case with exactly one space, placed before the three-character inward code.
- **REQ-CH-021:** WHEN `links stats` is run, the system SHALL print one line `<status>: <count>` for each company status in `companies` and one line `Latest snapshot: YYYY-MM-DD`, with no company names, numbers or postcodes.

## 4. Non-functional requirements
- **REQ-NFR-001:** WHEN a full snapshot of 5.5 million rows is loaded on a laptop with 4 CPU cores, 16 GB of memory and an SSD, the system SHALL finish in under 10 minutes.
- **REQ-NFR-002:** WHILE loading a full snapshot of 5.5 million rows, the system SHALL keep its peak resident memory below 4 GB.

## 5. Open questions
1. What should happen when the file being loaded is **older** than the snapshot already in `companies`: refuse it, or replace the table anyway? The request covers only the same and newer snapshots.
2. Which "similar suffixes" besides Limited, PLC and LLP should be standardised (for example CYFYNGEDIG/CYF, CIC, LP, "AND"/"&")? Only the three named are specified.
3. What should `postcode_key` hold for a value that is not a UK-format postcode (overseas or partial): null, or the upper-cased value?
4. Is 4 GB an acceptable memory limit (REQ-NFR-002)? The request says "bounded memory" without a figure; 4 GB and the laptop size in REQ-NFR-001 are the Analyst's proposals.
