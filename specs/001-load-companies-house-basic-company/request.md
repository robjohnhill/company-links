---
issue: #1
---
# Request

Load Companies House basic company data into DuckDB

The backbone every other feed links to: every UK company, keyed by company number.

Source: Companies House "Free Company Data Product", a monthly bulk CSV of all live
companies (about 5.5 million rows), published as zip files on
https://download.companieshouse.gov.uk/en_output.html (one "as one file" zip, named
like BasicCompanyDataAsOneFile-YYYY-MM-01.zip, plus split parts). Free, no key.
The CSV header row has the documented column names, some with a leading space
(e.g. " CompanyNumber"), and dotted names such as "RegAddress.PostCode",
"SICCode.SicText_1", "Accounts.AccountCategory". Dates are DD/MM/YYYY.

What I want:
- `links db init` creates the database schema (idempotent).
- `links download companies` finds the newest "as one file" zip on the download page
  (base URL configurable for tests) and saves it under data/raw/, skipping it if
  already downloaded.
- `links load companies --file PATH` (zip or csv) loads the snapshot into a
  `companies` table: company number (normalised: upper case, zero-padded to 8 where
  numeric), name, status, category, incorporation and dissolution dates, registered
  postcode, SIC codes, and the snapshot date (from the file name). Reloading the same
  snapshot replaces it; a newer snapshot replaces the table contents. Each load is
  recorded in a `load_runs` provenance table (feed, source file, snapshot date,
  rows, started/finished).
- Matching keys for later features: a normalised name (upper case, punctuation and
  "THE" removed, LIMITED/LTD, PUBLIC LIMITED COMPANY/PLC, LIMITED LIABILITY
  PARTNERSHIP/LLP and similar suffixes standardised) and a normalised postcode
  (upper case, single space before the inward code).
- `links stats` prints counts only: companies by status, and the latest snapshot date.
- The full file must load in well under 10 minutes on a laptop with bounded memory:
  use DuckDB's CSV reader, not row-by-row Python.

Tests use a small synthetic CSV and zip with the real header layout and a local
fixture HTTP server for the download page. Follow the app contract and data
protection rules in CLAUDE.md.
