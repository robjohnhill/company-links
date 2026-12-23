---
id: 001-load-companies-house-basic-company
title: Load Companies House basic company data into DuckDB: Design
status: implemented
owner:
approved_by: autopilot
supersedes:
---

# Load Companies House basic company data into DuckDB: Design

## 1. Overview
Four CLI commands over one DuckDB file. A standard-library loader downloads the
newest "as one file" zip. The load extracts the CSV, checks every row in one
streaming Python pass, reads it with **DuckDB's CSV reader** into a staging table,
validates and transforms it in SQL, and replaces `companies` in one transaction.
The Python pass only reads and checks; it never builds or inserts rows. Loading
stays in DuckDB, and either reader can reject the file (ADR-0003). The tables are
the interface for later features (ADR-0002).

## 2. Component view
```mermaid
flowchart LR
    CLI[__main__] --> CFG[config]
    CLI --> DB[db: connect + schema]
    CLI --> DL[loaders.companies_house]
    CLI --> LOAD[companies.load]
    CLI --> STATS[stats]
    DL -->|HTTP GET| SITE[(download site)]
    DL --> RAW[(raw directory)]
    RAW --> SNAP[companies.snapshot]
    LOAD --> SNAP
    LOAD --> KEYS[companies.keys]
    LOAD -->|every load| DIAG[companies.diagnose]
    LOAD --> DB
    STATS --> DB
    DB --> FILE[(links.duckdb)]
```

### Modules (disjoint files for parallel tasks)
All paths are under `src/links/`. These signatures are the seams between tasks.
The CLI and these modules are internal; tests of acceptance use only section 4.

| File | Contents |
|---|---|
| `__main__.py` | argparse, dispatch, error printing; `main(argv) -> int` |
| `errors.py` | `class LinksError(Exception)`: its message is safe to print |
| `config.py` | `db_path(cli_value: str \| None) -> Path`; `raw_dir() -> Path` |
| `db.py` | `connect(path: Path, *, read_only=False) -> DuckDBPyConnection`; `init_schema(con) -> None` |
| `loaders/__init__.py`, `loaders/companies_house.py` | `download_latest(base_url: str, raw_dir: Path) -> tuple[Path, bool]` (bool: fetched now) |
| `companies/__init__.py`, `companies/keys.py` | `name_key_sql(expr: str) -> str`; `postcode_key_sql(expr: str) -> str` |
| `companies/snapshot.py` | `snapshot_date(path: Path) -> date`; `open_csv(path: Path, work_parent: Path)` (context manager yielding the CSV `Path`); `read_header(csv_path: Path) -> list[str]` (stripped names) |
| `companies/diagnose.py` | `first_bad_row(csv_path: Path, columns: list[str]) -> tuple[int, str] \| None` (line, cause) |
| `companies/load.py` | `load_companies(db_path: Path, file: Path) -> tuple[int, int]` (rows, rejected) |
| `stats.py` | `stats_lines(db_path: Path) -> list[str]` |

## 3. Data model
One DuckDB file. `db.init_schema` uses `CREATE TABLE IF NOT EXISTS`. No primary
keys, constraints or indexes. No migration: this is the first schema.

**`companies`** (current snapshot only; columns in this order)

| Column | Type | Value |
|---|---|---|
| `company_number` | VARCHAR | normalised (REQ-CH-010) |
| `name` | VARCHAR | `CompanyName` as in the file; `''` if empty |
| `status` | VARCHAR | `CompanyStatus` as in the file; `''` if empty |
| `category` | VARCHAR | `CompanyCategory` as in the file; `''` if empty |
| `incorporation_date` | DATE | null if empty |
| `dissolution_date` | DATE | null if empty |
| `postcode` | VARCHAR | `RegAddress.PostCode` as in the file; null if empty |
| `sic_codes` | VARCHAR[] | codes as text, so `01110` keeps its zero; `[]` if none; never null |
| `snapshot_date` | DATE | from the file name |
| `name_key` | VARCHAR | see "Matching keys" |
| `postcode_key` | VARCHAR | null if not a UK postcode |

**`load_runs`** (append only)

| Column | Type | Value |
|---|---|---|
| `feed` | VARCHAR | `companies` |
| `source_file` | VARCHAR | base name of `--file`, no directory |
| `snapshot_date` | DATE | |
| `rows` | BIGINT | rows stored (quote as `"rows"` in SQL) |
| `rejected_rows` | BIGINT | rows with an empty company number |
| `started_at` | TIMESTAMP | UTC, no zone |
| `finished_at` | TIMESTAMP | UTC, no zone; `>= started_at` |

### Normalisation
- **Company number:** remove surrounding spaces, upper-case; if it matches
  `[0-9]+` and is shorter than 8, left-pad with `0` to 8. Longer values are never
  truncated (note that SQL `lpad` truncates). Empty afterwards: rejected row.
- **Dates:** remove surrounding spaces; empty is null; otherwise the value must
  match `[0-9]{2}/[0-9]{2}/[0-9]{4}` **and** be a real date (`%d/%m/%Y`).
- **SIC codes:** from each of `SICCode.SicText_1..4` in order, take the leading
  digits of the trimmed value; drop values with none.

### Matching keys (`companies/keys.py`)
`name_key`, in this order:
1. Upper-case.
2. `&` becomes ` AND `.
3. Hyphens and dashes (Unicode `\p{Pd}`) and `/` become a space.
4. Delete every character that is not a letter, combining mark, digit or white
   space (Unicode classes, so Welsh letters such as `Ŵ` survive).
5. Split on white space, drop empty tokens and tokens equal to `THE`, join with
   one space. (Do not use `\bTHE\b`: RE2 word boundaries are ASCII only.)
6. Replace a legal suffix at the end, once. A suffix matches whole words only
   (preceded by a space or the start of the name). Try longer phrases (more words)
   first. The suffix list is the table in REQ-CH-019, held as data in `keys.py`.

`postcode_key`: remove all spaces, upper-case; if it fully matches
`[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}`, insert one space before the last three
characters; otherwise null.

## 4. Interfaces

### 4.1 CLI
| Command | Success output (stdout) | Exit |
|---|---|---|
| `links db init [--db PATH]` | `database ready` | 0 |
| `links download companies [--base-url URL]` | `downloaded <name>` or `already downloaded <name>` | 0 |
| `links load companies --file PATH [--db PATH]` | `loaded <n> rows, rejected <m> rows` | 0 |
| `links stats [--db PATH]` | see 4.4 | 0 |

- `--db PATH` is also accepted before the command (`links --db x.duckdb stats`).
- Database: `--db`, else a non-empty `LINKS_DB`, else `data/links.duckdb`. Missing
  parent directories are created by `db init` and `load`.
- Raw directory: a non-empty `LINKS_DATA` (that directory itself), else `data/raw`.
  Relative paths are relative to the working directory.
- `--base-url` default: `https://download.companieshouse.gov.uk`.
- Failures print one line `error: <message>` to **stderr** and exit 1. Usage errors
  exit 2 (argparse). No traceback is ever printed.
- `links`, `links db` and `links download`/`load` with no sub-command print help;
  bare `links` exits 0 (current behaviour), the others exit 2.

### 4.2 Download
1. GET `<base-url without trailing slash>/en_output.html`.
2. Take every `<a href>`. A candidate is one whose path's last segment matches
   `BasicCompanyDataAsOneFile-YYYY-MM-DD.zip` exactly, with a real date. Choose the
   latest date. Resolve the href against the page URL; only `http`/`https`.
3. If `<raw>/<name>` exists: print `already downloaded`, make no request for it.
4. Otherwise stream to `<raw>/<name>.part`. It is complete only if the bytes
   written equal `Content-Length` (when sent) **and** the file opens as a zip.
   `http.client` does not reliably raise on a short chunked-size `read(n)`, so the
   length check is required. Then `os.replace` to `<name>`; on any failure delete
   the `.part` file.

Requests use a 60 s socket timeout. A fixture site must serve a **valid zip** with
relative links; anything else is an incomplete download.

### 4.3 Load
Order of work, each failure ending the run with nothing changed:

1. `--file` exists; its base name holds a valid `YYYY-MM-DD` (the last one if
   several). This is `snapshot_date`; names inside a zip are ignored.
2. Open the database, creating the file and schema if missing (a zero-byte file
   counts as missing). A failed first load may leave an empty schema.
3. Refuse if `snapshot_date < max(companies.snapshot_date)`.
4. A name ending `.zip` (any case) is a zip: exactly one member ending `.csv` (any
   case), streamed to a fixed file name in a temporary directory **beside the
   database** (not `/tmp`), removed afterwards. Never use the member name as a
   path. Any other file is read as CSV.
5. Read the header. Required (surrounding spaces ignored): `CompanyName`,
   `CompanyNumber`, `CompanyStatus`, `CompanyCategory`, `RegAddress.PostCode`,
   `IncorporationDate`, `DissolutionDate`, `SICCode.SicText_1` to `_4`.
6. Row check: `diagnose.first_bad_row` on the whole CSV (see below). A bad row
   ends the load here.
7. Staging: a temporary table from `read_csv` with `auto_detect=false`, header
   skipped, one VARCHAR column per header field, `delim=','`, `quote='"'`,
   `escape='"'`, `strict_mode=true`, `null_padding=false`, `ignore_errors=false`.
   Only the needed columns are kept, null read as `''`.
8. Validate: dates; at least one loadable row; no duplicate normalised number.
9. One transaction: `DELETE FROM companies`, `INSERT ... SELECT` from staging,
   insert the `load_runs` row, `COMMIT`. Any exception rolls back.

CSV dialect: UTF-8 (a BOM is allowed), LF or CRLF, quoted fields may hold commas,
newlines and doubled quotes. Wholly empty lines are ignored.

Connection settings: `memory_limit='2GB'`, `threads` at most 4,
`preserve_insertion_order=false`, extension auto-install and auto-load off.
DuckDB spills to its default `<db>.tmp` directory.

**Row check.** On every load, successful or not, `diagnose.first_bad_row`
streams the file with `csv.reader(strict=True)`, decoding with
`errors="surrogateescape"`, and returns the first bad row. Its line number is the
line on which the row **starts** (`reader.line_num` after the previous row, plus
1; header is line 1). The load fails if either this check or the strict
`read_csv` rejects the file: DuckDB alone accepts some bad rows.

- A row must have exactly as many fields as the header, even if the surplus field
  is empty (an unquoted comma in a name otherwise shifts every column).
- A space after a closing quote (`"B" ,`) is `malformed quoting`.

If the check finds nothing but `read_csv` or date validation still fails, the
error is the "Anything else" line below.

**Error messages.** `<...>` is substituted; nothing else from a data row appears.

| Condition | stderr line |
|---|---|
| Bad row | `error: line <n>: <cause>` |
| Causes | `too few fields`, `too many fields`, `unterminated quoted field`, `malformed quoting`, `field too large`, `invalid UTF-8`, `invalid date in IncorporationDate`, `invalid date in DissolutionDate` |
| Duplicate | `error: duplicate company number <normalised number>` |
| No loadable rows | `error: no loadable rows` |
| Missing column | `error: missing column <name>` |
| Older snapshot | `error: snapshot <new> is older than the loaded snapshot <current>` |
| File missing | `error: file not found: <path>` |
| No date in name | `error: no YYYY-MM-DD date in file name: <name>` |
| Bad zip | `error: corrupt zip`, `error: zip holds no CSV`, `error: zip holds more than one CSV` |
| Anything else | `error: <command> failed (<exception class name>)` |

The last row covers DuckDB and unexpected errors: **never** print or chain their
message. A row cut off inside a quoted field reports `unterminated quoted field`
when it is the last row in the file; if more lines follow, the line number is the
same but the cause may be `malformed quoting`.

### 4.4 Stats
Opens read-only. If the file is missing or zero bytes, has no schema, or
`companies` is empty, print exactly `no snapshot loaded` and exit 0 (and create
nothing). Otherwise, in this order:

```
<status>: <count>          one per distinct status, sorted by status; '' is shown as (none)
Latest snapshot: YYYY-MM-DD
Rejected rows: <count>     from the load_runs row with the latest finished_at
```

### 4.5 Notes for step definitions
- In pre-prod and prod the CLI sees only the scenario directory. Write every
  snapshot file into `context.workdir` and pass a **relative** `--file`; keep
  `LINKS_DB` and `LINKS_DATA` relative. Do not pass paths under `context.fixtures`.
- Pass `LINKS_DB`, `LINKS_DATA` through `context.run(..., env=...)`.
- Serve fixture sites on `127.0.0.1` from a thread on a free port.
- Read the database with `duckdb.connect(path, read_only=True)` after the command
  has exited, and close it before the next command (DuckDB locks the file).
- For REQ-CH-029 use distinctive data values, so a match in the output is real.

## 5. Deployment impact
None. `duckdb==1.5.6` is already in `requirements.txt`, the `Dockerfile` copies all
of `src/`, `deploy/env.sh cmd` already passes `LINKS_DB`, `LINKS_DATA` and host
networking, and there are no new secrets. `docs/deployment/deployment.md` is
unchanged.

## 6. Requirement mapping
| REQ-ID | Components |
|---|---|
| REQ-CH-001 | `db.py`, `__main__.py` |
| REQ-CH-002 | `db.py` |
| REQ-CH-003 | `config.py`, `__main__.py` |
| REQ-CH-004 | `loaders/companies_house.py` |
| REQ-CH-005 | `__main__.py`, `loaders/companies_house.py` |
| REQ-CH-006 | `loaders/companies_house.py` |
| REQ-CH-007 | `loaders/companies_house.py`, `__main__.py` |
| REQ-CH-008 | `loaders/companies_house.py` |
| REQ-CH-009 | `companies/snapshot.py`, `companies/load.py` |
| REQ-CH-010 | `companies/load.py` |
| REQ-CH-011 | `companies/load.py` |
| REQ-CH-012 | `companies/load.py` |
| REQ-CH-013 | `companies/snapshot.py`, `companies/load.py` |
| REQ-CH-014 | `companies/load.py` |
| REQ-CH-015 | `companies/load.py` |
| REQ-CH-016 | `companies/load.py` |
| REQ-CH-017 | `companies/load.py`, `companies/snapshot.py`, `__main__.py` |
| REQ-CH-018 | `companies/keys.py` |
| REQ-CH-019 | `companies/keys.py` |
| REQ-CH-020 | `companies/keys.py` |
| REQ-CH-021 | `stats.py` |
| REQ-CH-022 | `companies/load.py` |
| REQ-CH-023 | `companies/keys.py`, `companies/load.py` |
| REQ-CH-024 | `companies/load.py`, `db.py` |
| REQ-CH-025 | `stats.py` |
| REQ-CH-026 | `companies/load.py` |
| REQ-CH-027 | `companies/load.py` |
| REQ-CH-028 | `companies/diagnose.py`, `companies/load.py` |
| REQ-CH-029 | `errors.py`, `__main__.py`, `companies/diagnose.py` |
| REQ-NFR-001 | `companies/load.py`, `scripts/measure_load.py` |
| REQ-NFR-002 | `db.py` (settings), `companies/load.py`, `scripts/measure_load.py` |

## 7. Risks
| Risk | Mitigation |
|---|---|
| DuckDB 1.5.6 strict parsing accepts a row the spec calls bad (known: an empty surplus field, a space after a closing quote) | The row check runs on every load. Unit tests for each case with LF and CRLF, including an unquoted comma in the name with an empty surplus field, and a space after a closing quote. If both readers accept a bad case, stop and revise this design |
| The row check adds about 50 s for 5.5 million rows (extrapolated), and could reject a valid row that DuckDB reads | Inside the 10-minute limit; `scripts/measure_load.py` times the whole load, and the real file is run on the owner's machine |
| Performance and memory limits are only checked manually | Run `scripts/measure_load.py` on a synthetic 5.5 million row file before release, and on the real file on the owner's machine |
| `memory_limit` does not bound all process memory | Limit of 2 GB leaves headroom under 4 GB; measured by the script |
| Disk use: zip, extracted CSV (several GB), spill files and a database holding old and new rows during replacement | Temporary files sit beside the database and are removed; a full disk rolls the load back |
| A failure after `COMMIT` (checkpoint on close) would report an error for a load that is kept | Data is committed and in the write-ahead log; `load.py` does not treat a close error after commit as a failed load |
| Companies House changes headers or the download page | Named-column check and clear errors; fixtures follow the documented layout |
| A failure partway has no acceptance scenario | Unit test that forces an exception between the `DELETE` and the `COMMIT` |
| Date comparison for "newest" could pass by link order | Unit test with the newest link in the middle of the page |

## 8. Project scripts
Reused: `scripts/factory_cmd.py` (unit, lint, cucumber) and `deploy/env.sh`.
The developer creates the new scripts and adds each to `docs/scripts.md`.

| Script | Purpose | Usage | New? |
|---|---|---|---|
| `scripts/factory_cmd.py` | Unit, lint and acceptance checks | `python3 scripts/factory_cmd.py unit\|lint\|cucumber` | existing |
| `deploy/env.sh` | Run and deploy the release image | `bash deploy/env.sh ...` | existing |
| `scripts/refresh_companies.sh` | Monthly real-data run on the owner's machine: download, load the newest zip in the raw directory, show stats. Honours `LINKS_DB`, `LINKS_DATA`; stops at the first failure | `bash scripts/refresh_companies.sh` | new |
| `scripts/make_snapshot.py` | Write a synthetic snapshot (invented names, numbers `T0000001` up, real header layout) as CSV or zip, streaming, repeatable | `python3 scripts/make_snapshot.py --rows 5500000 --out data/synthetic/BasicCompanyDataAsOneFile-2026-01-01.zip` | new |
| `scripts/measure_load.py` | Load a file into a new temporary database; print rows, seconds and peak resident memory only; exit 1 if the load fails, takes 600 s or more, or reaches 4 GB (Linux) | `python3 scripts/measure_load.py --file PATH` | new |

## 9. ADRs
- [ADR-0003](../../docs/architecture/adr/0003-check-every-row-in-python-before-loading.md): check every row in Python on every load; load with DuckDB's CSV reader and set-based SQL. Supersedes ADR-0001.
- [ADR-0002](../../docs/architecture/adr/0002-duckdb-tables-as-shared-interface.md): tables as the shared interface, one snapshot, no constraints.
