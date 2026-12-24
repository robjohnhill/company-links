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
newest "as one file" zip. The load checks every row in one streaming Python pass,
which also joins records split over two lines and extracts a zip's CSV. DuckDB's
**CSV reader** then reads the file (or its repaired copy) into a staging table,
SQL validates and transforms it, and `companies` is replaced in one transaction.
The Python pass never converts or inserts values, and either reader can reject the
file (ADR-0004). The tables are the interface for later features (ADR-0002).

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
    RAW -->|read only| SNAP[companies.snapshot]
    LOAD --> SNAP
    SNAP --> CHECK[companies.diagnose: check + repair]
    SNAP -->|extracted or repaired CSV| TMP[(temporary directory beside the database)]
    LOAD --> KEYS[companies.keys]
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
| `companies/snapshot.py` | `snapshot_date(path: Path) -> date`; `require_columns(names: list[str]) -> None`; `prepare_csv(path: Path, work_parent: Path)` (context manager yielding `Prepared`) |
| `companies/diagnose.py` | `check_rows(lines: Iterable[str], *, on_header: Callable[[list[str]], None], out: TextIO \| None = None) -> RowCheck` |
| `companies/load.py` | `load_companies(db_path: Path, file: Path) -> tuple[int, int, int]` (rows, rejected, repaired) |
| `stats.py` | `stats_lines(db_path: Path) -> list[str]` |

`RowCheck` (in `diagnose.py`) and `Prepared` (in `snapshot.py`) are frozen
dataclasses:

| Type | Fields |
|---|---|
| `RowCheck` | `columns: list[str]` (stripped header names), `header_line: int`, `bad_row: tuple[int, str] \| None` (line, cause), `repaired: int` |
| `Prepared` | `csv_path: Path` (what DuckDB reads), `columns: list[str]`, `header_line: int`, `repaired: int` |

`prepare_csv` replaces `open_csv` and `read_header`, and `check_rows` replaces
`first_bad_row`; the old functions are removed. `diagnose.py` does not import
`snapshot.py`.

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

**`load_runs`** (append only; columns in this order)

| Column | Type | Value |
|---|---|---|
| `feed` | VARCHAR | `companies` |
| `source_file` | VARCHAR | base name of `--file`, no directory (never the copy's name) |
| `snapshot_date` | DATE | |
| `rows` | BIGINT | rows stored (quote as `"rows"` in SQL) |
| `rejected_rows` | BIGINT | rows with an empty company number |
| `repaired_rows` | BIGINT `DEFAULT 0` | records joined from two lines (REQ-CH-030), including any then rejected |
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
| `links load companies --file PATH [--db PATH]` | `loaded <n> rows, rejected <m> rows`, followed by `, <r> repaired` only when `r > 0` | 0 |
| `links stats [--db PATH]` | see 4.4 | 0 |

For example: `loaded 3 rows, rejected 0 rows, 1 repaired`.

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
4. `prepare_csv` (below): check the header and every row, join split records and,
   for a zip, extract.
5. Staging: a temporary table from `read_csv` on `Prepared.csv_path` with
   `auto_detect=false`, `skip = header_line - 1`, `header=true`, one VARCHAR column
   per header field, `delim=','`, `quote='"'`, `escape='"'`, `strict_mode=true`,
   `null_padding=false`, `ignore_errors=false`, `parallel=false`. Only the needed
   columns are kept, null read as `''`.
6. Validate: dates; at least one loadable row; no duplicate normalised number.
7. One transaction: `DELETE FROM companies`, `INSERT ... SELECT` from staging,
   insert the `load_runs` row (with `repaired_rows`), `COMMIT`. Any exception rolls
   back.

The temporary directory of step 4 stays until step 5 has finished.

**CSV dialect:** UTF-8 (a BOM is allowed), LF or CRLF, quoted fields may hold
commas, newlines and doubled quotes. An **empty line** (no characters, outside a
quoted field) is ignored anywhere in the file. The **header is the first non-empty
line**. Line numbers are always physical lines of the source file, empty lines
included; the first line of the file is line 1.

**`prepare_csv`.** The source file is only ever opened for reading.

| Input | Work | `csv_path` |
|---|---|---|
| Plain CSV, no split | one checking pass, nothing written | the source file |
| Plain CSV with a split | checking pass, then a second pass of `check_rows` with `out` writing the repaired copy | copy in a temporary directory |
| Zip (name ends `.zip`, any case) | **one** pass: the member is streamed through `check_rows` with `out` writing the CSV, repaired where needed | that CSV, in a temporary directory |

- The temporary directory is `links-load-*` **beside the database** (not `/tmp`),
  the file in it has a fixed name (never the member's), and it is removed on
  success and on failure. At most one CSV is ever in it.
- A zip holds exactly one member ending `.csv` (any case). If the check finds a
  bad row or a missing column, read the rest of the member **before** raising, so
  that a damaged archive is reported as `corrupt zip`.
- Both ends are text streams with `newline=""` and `errors="surrogateescape"`
  (input `utf-8-sig`, output `utf-8`), so bytes are kept apart from the joins and
  the BOM. Nothing is read or written whole: both passes stream.
- `bad_row` becomes `LinksError("line <n>: <cause>")`.

**`check_rows`.** Reads `lines` with `csv.reader(strict=True)`, keeping the raw
text the reader consumed for each row (wrap the line iterator), and returns at the
first bad row. A row's line number is the line on which it **starts**.

1. A row with no fields (empty line) is skipped by every rule below. It is still
   written to `out`, unless a join removes it.
2. The first non-empty row is the header. It must be valid CSV and UTF-8;
   `on_header` is then called with the stripped names (`require_columns`, which
   raises `missing column <name>`). A file with no rows calls it with `[]`.
3. A row with **fewer** fields than the header is held, not yet judged.
4. The next non-empty row is **joined** to the held row if its raw text starts
   with `,` and `len(held) + len(next) - 1` equals the header width. The joined
   row is `held + next[1:]`; its text is the held text without its line ending,
   followed by the next text (empty lines between them are dropped); its line
   number is the held row's; `repaired` increases by 1.
5. Otherwise (no join, end of file, or a CSV error while reading the next row) the
   held row is bad: `too few fields` at **its** line.
6. Every complete row, joined or not, gets the same checks: exact width (an empty
   surplus field counts), UTF-8, then both dates.

So the line break of a join is never inside a quoted field (the reader has ended
the held row there); a line starting with `,` inside quotes is part of its own
row; a record split over three lines fails; and an empty line before a complete
row that starts with `,` (empty name) is not a repair, because that row is not
joined to a complete one. A space after a closing quote (`"B" ,`) is `malformed
quoting`.

The load fails if this check or the strict `read_csv` rejects the file. If the
check finds nothing but `read_csv` or date validation still fails, the error is
the "Anything else" line below.

Connection settings: `memory_limit='2GB'`, `threads` at most 4,
`preserve_insertion_order=false`, extension auto-install and auto-load off.
DuckDB spills to its default `<db>.tmp` directory.

**Error messages.** `<...>` is substituted; nothing else from a data row appears.

| Condition | stderr line |
|---|---|
| Bad row or header | `error: line <n>: <cause>` |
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

Required header names (surrounding spaces ignored): `CompanyName`,
`CompanyNumber`, `CompanyStatus`, `CompanyCategory`, `RegAddress.PostCode`,
`IncorporationDate`, `DissolutionDate`, `SICCode.SicText_1` to `_4`.

### 4.4 Stats
Opens read-only. If the file is missing or zero bytes, has no schema, or
`companies` is empty, print exactly `no snapshot loaded` and exit 0 (and create
nothing). Otherwise, in this order:

```
<status>: <count>          one per distinct status, sorted by status; '' is shown as (none)
Latest snapshot: YYYY-MM-DD
Rejected rows: <count>     from the load_runs row with the latest finished_at
Repaired rows: <count>     from the same row; always printed, also when 0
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
- **Split record** (55-column header): the first line is the record's first 52
  fields, joined by commas, with no trailing comma; then a line ending; the second
  line is `,` followed by the remaining 3 fields. That is 4 fields, the first
  empty. For the unrepairable cases, the second line has one field fewer (3) or
  one more (5); the expected stderr is `error: line 3: too few fields`.
- "Line numbers count physical lines" (empty line 2, split on 3 and 4, short row
  on 5) expects `error: line 5: too few fields`.

### 4.6 Unit tests required
No scenario covers these; test each with LF and CRLF where lines are involved.

| Case | Expected |
|---|---|
| Record split over three lines | `too few fields` at its first line |
| Joined row with an invalid date | `invalid date in <column>` at the first line |
| Joined row with an empty company number | rejected 1, repaired 1 |
| Complete row starting with `,` (empty name), also after an empty line | loaded, repaired 0 |
| Half record, empty line, other half | repaired 1 |
| Empty lines before the header; then a bad row | header found; error gives the physical line |
| Empty lines before the header, in the data and at the end, loaded through DuckDB, plain CSV and zip | loads |
| Plain CSV needing a repair, on success and on a later failure | source bytes unchanged; no `links-load-*` left |
| Plain CSV without a split | no temporary directory is created |
| Zip with a split | one pass, one CSV in the temporary directory, removed afterwards |
| Damaged zip member that also yields a bad row | `corrupt zip` |
| Empty surplus field; space after a closing quote | fail |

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
| REQ-CH-016 | `db.py`, `companies/load.py` |
| REQ-CH-017 | `companies/load.py`, `companies/snapshot.py`, `companies/diagnose.py`, `__main__.py` |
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
| REQ-CH-028 | `companies/diagnose.py`, `companies/snapshot.py` |
| REQ-CH-029 | `errors.py`, `__main__.py`, `companies/diagnose.py` |
| REQ-CH-030 | `companies/diagnose.py`, `companies/snapshot.py`, `companies/load.py`, `db.py`, `stats.py`, `__main__.py` |
| REQ-CH-031 | `companies/diagnose.py`, `companies/snapshot.py`, `companies/load.py` |
| REQ-NFR-001 | `companies/diagnose.py`, `companies/load.py`, `scripts/measure_load.py` |
| REQ-NFR-002 | `db.py` (settings), `companies/diagnose.py`, `companies/load.py`, `scripts/measure_load.py` |

## 7. Risks
| Risk | Mitigation |
|---|---|
| DuckDB 1.5.6 might not skip empty lines, or might count them differently in `skip` (not yet shown) | Test first (4.6). If either fails, `prepare_csv` also leaves empty lines out of the CSV it gives DuckDB (a plain CSV then gets a copy, as for a split); they are not counted as repairs and error line numbers still refer to the source |
| A join makes a wrong row from two damaged lines that happen to add up to the header width | Only the exact REQ-CH-030 pattern; date checks, strict DuckDB and the duplicate check still apply; the count is stored and printed for review |
| DuckDB 1.5.6 strict parsing accepts a row the spec calls bad (known: an empty surplus field, a space after a closing quote) | The row check runs on every load. If both readers accept a bad case, stop and revise this design |
| The row check adds about 50 s for 5.5 million rows (extrapolated), plus writing the CSV for a zip, plus a second pass for a plain CSV with a split | Inside the 10-minute limit; `scripts/measure_load.py` times the whole load, and the real file (a zip with one split) is run on the owner's machine |
| Disk use. Zip: one extracted or repaired CSV (several GB). Plain CSV with a split: a full second copy of the file. Also spill files and a database holding old and new rows during replacement | At most one CSV beside the database, removed on success and failure; a full disk rolls the load back |
| A killed process leaves its `links-load-*` directory | It is beside the database under a recognisable name and can be deleted |
| Performance and memory limits are only checked manually | Run `scripts/measure_load.py` on a synthetic 5.5 million row file before release, and on the real file on the owner's machine |
| `memory_limit` does not bound all process memory | Limit of 2 GB leaves headroom under 4 GB; the check holds one row; measured by the script |
| A failure after `COMMIT` (checkpoint on close) would report an error for a load that is kept | Data is committed and in the write-ahead log; `load.py` does not treat a close error after commit as a failed load |
| Companies House changes headers or the download page | Named-column check and clear errors; fixtures follow the documented layout |
| A failure partway has no acceptance scenario | Unit test that forces an exception between the `DELETE` and the `COMMIT` |
| Date comparison for "newest" could pass by link order | Unit test with the newest link in the middle of the page |

## 8. Project scripts
Reused: `scripts/factory_cmd.py` (unit, lint, cucumber), `deploy/env.sh` and the
scripts this feature has already added. The repair happens inside
`links load companies`, so no new script is needed.

| Script | Purpose | Usage | New? |
|---|---|---|---|
| `scripts/factory_cmd.py` | Unit, lint and acceptance checks | `python3 scripts/factory_cmd.py unit\|lint\|cucumber` | existing |
| `deploy/env.sh` | Run and deploy the release image | `bash deploy/env.sh ...` | existing |
| `scripts/refresh_companies.sh` | Monthly real-data run on the owner's machine: download, load the newest zip in the raw directory, show stats. Honours `LINKS_DB`, `LINKS_DATA`; stops at the first failure | `bash scripts/refresh_companies.sh` | built by this feature; unchanged |
| `scripts/make_snapshot.py` | Write a synthetic snapshot (invented names, numbers `T0000001` up, real header layout) as CSV or zip, streaming, repeatable | `python3 scripts/make_snapshot.py --rows 5500000 --out data/synthetic/BasicCompanyDataAsOneFile-2026-01-01.zip` | built by this feature; unchanged |
| `scripts/measure_load.py` | Load a file into a new temporary database; print row counts, seconds and peak resident memory only; exit 1 if the load fails, takes 600 s or more, or reaches 4 GB (Linux) | `python3 scripts/measure_load.py --file PATH` | built by this feature; **must change** |

`measure_load.py` matches the load success line exactly, so it would report "no
row counts" for a repaired file. It must accept the optional `, <r> repaired`
suffix and print `rows repaired: <r>` when present, with a unit test in
`tests/test_measure_load.py`.

## 9. ADRs
- [ADR-0004](../../docs/architecture/adr/0004-check-and-repair-rows-in-one-streaming-pass.md): check and repair rows in one streaming Python pass; load with DuckDB's CSV reader and set-based SQL. Supersedes ADR-0003 (which superseded ADR-0001).
- [ADR-0002](../../docs/architecture/adr/0002-duckdb-tables-as-shared-interface.md): tables as the shared interface, one snapshot, no constraints.
