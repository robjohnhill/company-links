---
id: 003-find-disqualified-directors-linked-contract
title: Find disqualified directors linked to contract-winning companies: Design
status: implemented
owner:
approved_by: robjohnhill
supersedes:
---

# Find disqualified directors linked to contract-winning companies: Design

## 1. Overview
Three new commands. `links load officers` reads the officer list of every linked
company, and `links load disqualifications` searches each officer name and reads
the details of candidates. Both use one throttled, retrying API client and a
cache of reduced responses (ADR-0006). Each fetches everything first, then in one
transaction replaces its tables, rebuilds `disqualification_matches` with one
set-based query and records the run. `links report disqualified` evaluates the
same query and writes Markdown and CSV. The new tables hold only the latest load;
matches are derived (table rules of ADR-0005).

## 2. Component view
```mermaid
flowchart LR
    CLI[__main__] --> LO[load_officers]
    CLI --> LD[load_disqualifications]
    CLI --> REP[report]
    CLI --> STATS[stats]
    LO --> FETCH[fetch: lists and details]
    LD --> FETCH
    FETCH --> CACHE[cache]
    FETCH --> API[loaders.companies_house_api]
    FETCH --> PARSE[parse]
    API -->|HTTP GET, one at a time| SVC[(Companies House API)]
    CACHE --> RAW[(raw/companies-house)]
    LO --> PARSE
    LD --> PARSE
    PARSE --> NAMES[names]
    LO --> MATCH[match]
    LD --> MATCH
    REP --> MATCH
    MATCH --> KEYS[companies.keys]
    LO & LD & REP & STATS --> DB[(links.duckdb)]
    REP --> OUT[(disqualified.md / .csv)]
```

### Modules (disjoint files for parallel tasks)
Paths are under `src/links/`. These signatures are internal seams between tasks;
acceptance tests use only section 4.

| File | Contents |
|---|---|
| `db.py` | five new tables |
| `loaders/companies_house_api.py` | `check_base_url(value: str) -> str`; `Client(base_url: str, key: str, *, sleep=time.sleep, clock=time.monotonic)` with `get(path: str, params: dict[str, str \| int] \| None = None) -> tuple[int, dict \| None]`: `(200, object)` or `(404, None)`, else `LinksError` |
| `disqualified/__init__.py`, `disqualified/names.py` | `person_name_key(text) -> str \| None`, `officer_name_key(name) -> str \| None`, `disqualified_name_key(forename, other_forenames, surname) -> str \| None` |
| `disqualified/parse.py` | no I/O. `reduce_officers_page(body) -> dict`, `reduce_search_page(body) -> dict`, `reduce_details(body) -> dict` (the allow-lists, 4.4); `officer_rows(company_number, page, fetched_at) -> tuple[list[OfficerRow], int]` (current rows, unreadable count); `candidate_ids(page, births: set[tuple[int, int]]) -> list[str]`; `disqualified_record(officer_id, body, fetched_at) -> Disqualified` |
| `disqualified/cache.py` | `ResponseCache(raw: Path, base_url: str, max_age_days: int, started_at: datetime)` with `get(kind, ident, start=0) -> Entry \| None`, `put(kind, ident, start, status, body) -> Entry`, `discard(kind, ident)`, `purge()`. `kind` is `officers`, `search` or `details`; `Entry(status, body, cached_at)` |
| `disqualified/fetch.py` | `read_officer_list(client, cache, company_number) -> ListResult`, `read_search(client, cache, name_key) -> ListResult`, `read_details(client, cache, officer_id) -> Entry`; `ListResult(found: bool, pages: list[Entry], truncated: bool)` |
| `disqualified/load_officers.py` | `load_officers(db_path, client, cache) -> tuple[int, int, int]` (officers, companies, not found) |
| `disqualified/load_disqualifications.py` | `load_disqualifications(db_path, client, cache) -> tuple[int, int, int, int, int]` (searched, found, matches, truncated, not found) |
| `disqualified/match.py` | `matches_sql() -> str` (4.6), `rebuild_matches(con) -> int` (the caller owns the transaction) |
| `disqualified/report.py` | `write_report(db_path: Path, out_dir: Path) -> tuple[int, int, int]` (matches, overlaps, permitted) |
| `stats.py` | `stats_lines(db_path)`, same signature |
| `__main__.py` | the three commands, option and key checks, output lines |

`OfficerRow` and `Disqualified` are frozen dataclasses whose fields are the
columns of section 3; `Disqualified` also holds its `disqualifications` and
`permissions`.

## 3. Data model
Created with `CREATE TABLE IF NOT EXISTS` in `db.init_schema`, columns in this
order. No keys, constraints or indexes. Quote `"position"` and `"rows"`. No
existing table changes. All times are naive UTC.

| Table | Columns (type) | One row per |
|---|---|---|
| `officers` | `company_number`, `officer_id`, `name`, `officer_role` (VARCHAR), `appointed_on` (DATE), `birth_month`, `birth_year` (INTEGER), `name_key` (VARCHAR), `fetched_at` (TIMESTAMP) | current officer item |
| `disqualified_officers` | `officer_id`, `name` (VARCHAR), `birth_month`, `birth_year` (INTEGER), `name_key` (VARCHAR), `fetched_at` (TIMESTAMP) | disqualified officer matching an officer |
| `disqualifications` | `officer_id` (VARCHAR), `position` (INTEGER, from 1 in response order), `case_identifier` (VARCHAR), `disqualified_from`, `disqualified_until` (DATE), `disqualified_until_unreadable` (BOOLEAN), `company_names` (VARCHAR[]) | disqualification |
| `permissions_to_act` | `officer_id`, `company_name` (VARCHAR), `granted_on`, `expires_on` (DATE), `court_name` (VARCHAR) | company named in a permission |
| `disqualification_matches` | `company_number`, `appointment_officer_id`, `officer_role` (VARCHAR), `appointed_on` (DATE), `disqualified_officer_id` (VARCHAR), `position` (INTEGER), `name_key` (VARCHAR), `birth_month`, `birth_year` (INTEGER), `method`, `status` (VARCHAR) | possible match |

`load_runs` rows of the two feeds: `source_file` null, `repaired_rows` 0,
`suppliers_without_id` 0; the rest as REQ-DISQ-028.

## 4. Interfaces

### 4.1 CLI
| Command | Success stdout (exactly one line) |
|---|---|
| `links load officers [--base-url URL] [--max-age DAYS] [--db PATH]` | `loaded <o> officers for <c> companies, not found <n>` |
| `links load disqualifications [--base-url URL] [--max-age DAYS] [--db PATH]` | `searched <s> names, found <d> disqualified officers, possible matches <m>, truncated searches <t>, not found <n>` |
| `links report disqualified [--out DIR] [--db PATH]` | `reported <m> possible matches, <o> overlaps, <p> with permission to act` |

- Success exits 0. Words are not made singular (`loaded 1 officers`).
- `--db`/`LINKS_DB` as before. The cache is under `LINKS_DATA` (default
  `data/raw`). `--out` defaults to `reports`, relative to the working directory.
- `--base-url` default: `https://api.company-information.service.gov.uk`. A
  trailing slash is ignored.
- `--max-age` default 30; it must match `[0-9]+` (values above 36500 mean 36500).
- Failures print one line `error: <message>` to stderr, exit 1, no traceback.
- All checks happen in this order before the database is opened or a request is
  sent: `--base-url`, `--max-age`, key.
- `links report` alone prints help and exits 2.

| Condition | stderr line |
|---|---|
| Base URL refused | `error: --base-url must be https, or http to localhost or 127.0.0.1` |
| Bad `--max-age` | `error: --max-age is not a whole number of days` |
| Key unset or empty | `error: COMPANIES_HOUSE_API_KEY is not set` |
| Status other than 200/404 after retries (3xx included) | `error: request failed with HTTP <status>` |
| Connection failure or timeout after retries | `error: cannot read from the Companies House API` |
| 200 that is not a JSON object | `error: response is not a JSON object` |
| REQ-DISQ-050, 051, 053 | `error: a list response is incomplete` |
| REQ-DISQ-052 | `error: details response has no disqualifications list` |
| Report without both loads (also no database) | `error: load officers and disqualifications before writing the report` |
| Anything else | `error: <command> failed (<class>)`, e.g. `error: load officers failed (IOException)` |

No message holds a URL, response text, exception text or chained exception.

**Base URL check** (`check_base_url`, new loads only; `load contracts` keeps its
own): parse with `urlsplit`; require a host, a valid port, no `@` in the netloc,
no query or fragment, and either scheme `https`, or scheme `http` with
`hostname` exactly `localhost` or `127.0.0.1`.

### 4.2 Requests
| Purpose | Request |
|---|---|
| Officer list | `GET <base>/company/{company_number}/officers?items_per_page=100&start_index=N` |
| Name search | `GET <base>/search/disqualified-officers?q=<name key>&items_per_page=100&start_index=N` |
| Details | `GET <base>/disqualified-officers/natural/{officer_id}` |

- `start_index` is always sent, starting at 0; the next page's value is the
  number of items received so far. Path segments use `quote(x, safe="")`.
- Header `Authorization: Basic base64("<key>:")`.
- No redirect is followed, same origin or not. A plain-HTTP (localhost) base URL
  uses no proxy (`ProxyHandler({})`).
- 60 s socket timeout. The body is read whole, checked against `Content-Length`
  when sent, and closed before anything else happens.
- **Rate limit:** keep the completion times of the last 600 attempts (retries
  included); before an attempt, if 600 are held and the oldest is less than 300 s
  old, sleep the difference. It applies per run. Back-to-back runs rely on 429
  retries, whose default waits total 310 s.
- **Retries**, by attempt number `n` of this request (from 1):
  - 429: give up when `n >= 6`; else wait `Retry-After` (seconds or HTTP date,
    negative as 0) if readable, otherwise `(10,20,40,80,160)[n-1]`.
  - 5xx, connection failure, timeout, cut-off body: give up when `n >= 5`; else
    wait `(1,2,4,8)[n-1]`.
- Not retried: other statuses, invalid JSON.

### 4.3 Lists (`fetch.py`)
Per page, from the cache if fresh, else the API:

1. 404 on the first page: cache it; list not found (`found=False`). 404 later:
   fail (053).
2. `total_results` 0: a missing or bad `items` counts as empty (050).
3. Otherwise `items` must be an array of objects (050), and `total_results` a
   JSON integer >= 0, not a boolean (051).
4. Stop when items received >= the latest `total_results`. A page with no items
   before that fails (051).
5. A name search stops after page 5; if still short, `truncated=True`.

A page is written to the cache only after it passes these checks, and before the
next request. On a 050, 051 or 053 failure, `cache.discard(kind, ident)` removes
every page of that list. Any other failure keeps cached pages. Details: a 200
needs a `disqualifications` array of objects (052), else nothing is cached; a 404
is cached and counted in "not found". Within one run each details response is
read once, even with `--max-age 0`.

### 4.4 Reduced form and cache (ADR-0006)
Only these fields are written. **Text:** a non-empty string as is, a number as a
string, anything else null. **Date:** null if absent or null, `YYYY-MM-DD` if
valid, else the literal `"unreadable"`. A field whose parent is not the expected
object or list is absent.

| Response | Kept |
|---|---|
| Officer page | `total_results`; per item `name`, `officer_role` (text), `appointed_on`, `resigned_on` (date), `date_of_birth.month`, `.year` (integers, month 1-12, year 1-9999, else null), `links.officer.appointments` (text) |
| Search page | `total_results`; per item `links.self` (text), `birth` = `"YYYY-MM"` from a valid `date_of_birth`, else null |
| Details | `forename`, `other_forenames`, `surname` (text), `birth` as above; `disqualifications[]`: `case_identifier`, `disqualified_from`, `disqualified_until`, `company_names`; `permissions_to_act[]`: `company_names`, `granted_on`, `expires_on`, `court_name` |

`total_results` stays null if it is not an integer. `items` stays null if it is
not an array of objects. `company_names` keeps its text entries, or is null if not
an array. A missing or non-array `permissions_to_act` means none, and non-objects
in it are dropped.

- Path: `<raw>/companies-house/v1/<sha256(base_url)>/<kind>/<h[:2]>/<h>-<start>.json`,
  `h = sha256(ident)`; ident is the company number, name key or officer ID.
- Content: `{"cached_at": ISO UTC, "status": 200|404, "body": ...}`. Write to a
  temporary file in the same directory, then `os.replace`.
- Usable if `max_age_days > 0` and `cached_at >= now - max_age_days`. An
  unreadable entry is treated as absent.
- `purge()`, after a successful commit only: under every base-URL directory,
  delete entries with `cached_at < started_at - max_age_days`, unreadable entries,
  leftover temporary files and empty directories. It never leaves
  `<raw>/companies-house/`. A deletion error prints
  `warning: cannot delete old cache entries` to stderr and the load still exits 0.

### 4.5 Parsing and loads
- **Person name key:** NFC, upper case, every `Pd` character to a space, delete
  every character that is not a letter, combining mark, decimal digit or white
  space, then collapse and strip spaces. Empty is null. Officer names are split at
  commas as the requirements define. A disqualified officer's key and `name` are
  `forename other_forenames surname`, non-null parts joined with one space.
- **Officer rows:** skip if `officer_role` contains `secretary` (any case). Then
  if `resigned_on` is `"unreadable"`, count it and skip; if it is a date, skip.
  `officer_id` is from `^/officers/([^/]+)/appointments$`, else null. An
  unreadable `appointed_on` is null. `fetched_at` is that page's `cached_at`.
- **Candidates:** `links.self` fully matches
  `/disqualified-officers/natural/([^/?#]+)` (not `.` or `..`), and `birth` is
  null or among the births of the officers with the searched name.
- **Disqualification:** `disqualified_until` `"unreadable"` gives null and the
  flag true; other `"unreadable"` dates give null.
- **Load officers:** `init_schema`; read
  `SELECT DISTINCT company_number FROM supplier_company_links WHERE company_number IS NOT NULL`,
  in order; close the database; fetch all. Then `BEGIN`, replace `officers`,
  `rebuild_matches`, insert `load_runs`, `COMMIT`; roll back on any exception.
- **Load disqualifications:** the same shape. Search the distinct non-null keys
  of officers with a birth month and year, in order. In the transaction replace
  the three tables with the fetched officers whose (key, month, year) equals an
  `officers` row, then rebuild and record.
- Insert in batches, not one autocommit per row.

### 4.6 Matching (`match.py`)
`matches_sql()` is one `SELECT` giving, per possible match, the eleven match
columns plus the report's evidence (officer name and fetched time; company name;
disqualification dates, flag, case identifier and companies; disqualified
officer's fetched time; the covering permission). `rebuild_matches` deletes and
inserts the eleven columns from it; the report selects from it, so status and
permission evidence always agree. The report therefore never joins the match
table back to `officers`, which has no unique key.

- Join: `officers` to `disqualified_officers` on equal non-null `name_key`,
  `birth_month`, `birth_year`; then to `disqualifications` on `officer_id`.
  `method` = `name_birth_month_year`.
- Shared period: `s = greatest(coalesce(appointed_on, disqualified_from), disqualified_from)`,
  `e = least(fetched date of the officer, coalesce(disqualified_until, 'infinity'))`.
- `status`, first that applies:
  1. `disqualified_from` null: `start date unknown: verify`
  2. `s > e`: `no overlap`
  3. a permission with `granted_on <= s` and `expires_on >= e` (both non-null),
     naming a company whose `name_key_sql(company_name)` is non-empty and equals
     `companies.name_key` of the officer's company: `permission to act granted`
  4. else `appointment overlaps disqualification period: verify`
- Covering permission: among those meeting rule 3, the earliest `granted_on`,
  then `expires_on`, then `court_name`. Its company names are all names of that
  permission group (officer, granted, expires, court), distinct and sorted. One
  permission must cover the whole period.

### 4.7 Report
Read-only on the database. It first checks that `load_runs` has both feeds; if
not, it creates and writes nothing. Included: matches whose company has at least
one row in `supplier_company_links` joined to `contracts` on (`ocid`,
`award_id`). Per company each award appears once, with the link of highest
confidence. Order: status (overlap, start date unknown, no overlap, permission to
act granted), then company number, officer ID, disqualified officer ID,
position, appointed date, role, name (nulls last); contracts by `ocid`,
`award_id`. Files are written to a temporary name and renamed.

**`disqualified.md`** (UTF-8). No tables. The permission section comes last and
only when it has entries.

```
# Disqualified officers report

Each entry is a possible match to be verified. It is not a finding of wrongdoing.

## Possible matches

### Possible match 1: <status>
- Status: <status>
- Match method: name_birth_month_year
- Company number: `TS000001`
- Company name: `...`
- Officer name: `SAMPLE, Alex Quinn`
- Officer role: `director`
- Officer ID: `...`
- Birth month and year: 3/1970
- Appointed on: 2020-01-01
- Disqualified officer ID: `...`
- Case identifier: `...`
- Disqualified from: 2025-01-01
- Disqualified until: 2030-01-01
- Companies named in the disqualification: `A`; `B`
- Officer record fetched on: 2026-12-23
- Disqualification record fetched on: 2026-12-23

Contracts:
- OCID: `...`; Award ID: `...`; Title: `...`; Buyer: `...`; Award status: `...`; Award date: 2026-01-15; Value: 1000.00 `GBP`; Link method: name; Link confidence: 0.5

## Permission to act granted

### Possible match 2: permission to act granted
(the same lines, then)
- Permission companies: `...`
- Permission granted on: 2025-01-01
- Permission expires on: 2030-01-01
- Permission court: `Invented Court`
```

- With nothing to list, `## Possible matches` is followed by `None.`
- A missing value is `not known`; a missing (not unreadable) end date is
  `not given`; an unreadable one is `end date unreadable: verify`.
- **Escaping (REQ-DISQ-042):** every *string* from a data source is an inline code
  span: line breaks and control characters become spaces; the fence is one
  backtick longer than the longest run in the value, padded with a space if the
  value starts or ends with a backtick. So the value appears verbatim. Dates,
  numbers and fixed text are plain.

**`disqualified.csv`:** `csv` module, UTF-8 without BOM, comma, standard quoting,
header in the order of REQ-DISQ-039, one row per match and award. Dates
`YYYY-MM-DD`; `value_amount` with 2 decimals (`1000.00`); `link_confidence` as
`1.0`, `0.8`, `0.5`; null is empty. `disqualification_companies` and
`permission_companies` are joined with `; `. The formula prefix (REQ-DISQ-041)
applies to every data cell.

### 4.8 Stats
Read-only, as today. After the existing blocks, if `load_runs` has a row with
`feed = 'officers'`, in this order (`Unreadable dates` from the latest such row):

```
Officers: <n>
Officers without a date of birth: <n>
Companies with officers loaded: <n>
Linked companies without officers loaded: <n>
Unreadable dates: <n>
```

"Without a date of birth" means a null birth month or year. If there is a
`disqualifications` row:

```
Disqualified officers: <n>
Possible matches: <n>
Appointments overlapping a disqualification: <n>
Permission to act granted: <n>
officers are newer than disqualifications: run `links load disqualifications`
```

The last line only when `max(finished_at)` of officers is later than that of
disqualifications.

### 4.9 Notes for step definitions
- **Fixture API:** `ThreadingHTTPServer` on `127.0.0.1`, free port, in a thread.
  Record per request: arrival (`time.monotonic()`), path, query, `Authorization`.
- **Bodies:**
  - Officer list: `{"total_results": 1, "items": [{"name": "SAMPLE, Alex Quinn", "officer_role": "director", "appointed_on": "2020-01-01", "date_of_birth": {"month": 3, "year": 1970}, "links": {"officer": {"appointments": "/officers/OFF1/appointments"}}}]}`
    (`resigned_on` omitted while active).
  - Search: `{"total_results": 1, "items": [{"title": "Alex Quinn SAMPLE", "kind": "searchresults#disqualified-officer", "date_of_birth": "1970-03-15", "links": {"self": "/disqualified-officers/natural/DQ1"}}]}`
    (corporate results use `/disqualified-officers/corporate/...`).
  - Details: `{"forename": "Alex", "other_forenames": "Quinn", "surname": "SAMPLE", "date_of_birth": "1970-03-15", "disqualifications": [{"case_identifier": "CASE1", "disqualified_from": "2025-01-01", "disqualified_until": "2030-01-01", "company_names": ["..."]}], "permissions_to_act": [{"company_names": ["..."], "granted_on": "...", "expires_on": "...", "court_name": "..."}]}`
- Serve pages of 100 by `start_index`. A company with no officers answers
  `{"total_results": 0, "items": []}`. In the fixture case TS000002 does so.
- The permission company "same company" is TS000001's snapshot name with
  `LIMITED` in place of `LTD`.
- "Redirects": answer 302 with `Location` on a second server on another port.
- "Closed connection": close the socket without a response.
- Pass the key with `context.run(..., env={"COMPANIES_HOUSE_API_KEY": "test-key-0000"})`.
  For "unset", remove it from `os.environ` for that step and restore it after; for
  "empty", pass `""`. `LINKS_CMD` already forwards the variable.
- Leave `LINKS_DATA` at its default, so the cache is `<workdir>/data/raw`.
- Retry and limit scenarios really wait (10 s and 15 s cases).
- "All database rows unchanged": compare all tables, `load_runs` included.
- Linked companies need a company snapshot and `load contracts` against a
  contracts fixture (existing support modules).

### 4.10 Unit tests required
| Area | Cases |
|---|---|
| Client | 600-in-300 s with fake clock; retry counts and waits for 429 and 5xx; `Retry-After` date and rubbish; 3xx; cut-off body; base URL refusals (including `http://localhost@other.host`) open no connection; proxy variables ignored for localhost; key absent from errors |
| Names, parsing | hyphens, apostrophes, accents, two commas, no comma; search result with null or unreadable birth is a candidate; garbled types in every field |
| Cache | age just inside and outside the limit; purge after each load type; downloads elsewhere under raw untouched; corrupt entry; hashed paths; no unused field written |
| Loads | database write failure rolls back; page smaller than 100; one details read per officer per run |
| Matching and report | end-day boundaries; two permissions; partial cover; duplicate officer rows; award with two suppliers listed once; CSV prefix; backticks in Markdown values |

Existing tests that must change: `tests/test_db.py` and `tests/test_cli.py` (new
tables).

### 4.11 Real-data check (change after P7, factory rule R23)
No source, CLI, schema or `specs/environment.py` change. The sample is bounded by
the stand-in snapshot, because suppliers link only to rows of `companies`. The new
steps go in `specs/steps/disqualified_realdata_steps.py`.

**Sample**

| | |
|---|---|
| Source | The real Contracts Finder and Companies House API (neither gets `--base-url`); key from `COMPANIES_HOUSE_API_KEY` |
| Period | Fixed: `--from 2026-11-02 --to 2026-11-08` (7 days) |
| Size | At most 20 linked companies; their officers, searches and details |
| Kept in | The scenario's temporary folder (`context.workdir`: system temp, outside the repository), with `LINKS_DB` and `LINKS_DATA` at their defaults. `after_scenario` deletes it, so every run starts with an empty cache |
| Duration | About 5 to 15 minutes. An estimate, not yet measured |

**Setup** (the Given step, in this order):
1. `links load contracts --from 2026-11-02 --to 2026-11-08`.
2. Read the distinct `contract_suppliers.coh_number`, keep full matches of
   `[0-9]{8}|[A-Z]{2}[0-9]{6}`, sort ascending, take the first 20.
3. `support.write_snapshot(context, "2026-11-08", [support.company(n) for n in numbers])`,
   then `links load companies --file <context.snapshot_file>`.
4. `links link suppliers` (`load companies` does not re-link).

Linked companies are then the distinct non-null
`supplier_company_links.company_number`.

**Running commands**
- Use `context.run` with `env={"LINKS_DB": "", "LINKS_DATA": ""}` and an explicit
  `timeout`: 900 s for `load contracts`, 1500 s for each API load. The default of
  300 s is too short, since one rate-limit wait can take that long. `support.run`
  passes no timeout.
- Keep every result, for "every command exited 0" and the output checks.
- Read `<c>`, `<n>` and `<o>`, and `<s>`, from the load lines of 4.1.

**No values in failures.** Behave output goes to `.factory/out/realdata.log`, so:
- Do not use `run_ok`, `load_database`, `assert_succeeded` or any other helper
  that echoes stdout, stderr or values.
- Assert on counts and booleans, with fixed messages. Print nothing.
- Catch exceptions from subprocesses, parsing, files and DuckDB, and raise a
  fixed message with the class name only, `from None`.

**Checks** that need care: the report's possible matches are the distinct
(`company_number`, `officer_id`, `officer_role`, `appointed_on`,
`disqualified_officer_id`, `case_identifier`) rows of the CSV, and their number
also equals `<m>` of the report line. The key check covers the key and its Basic
encoding in all output, every value of every table, every file under `data/raw`
and both report files.

**REQ-NFR-006 step** (normal suite): read the `cucumber` command from
`.claude/factory.json` and the staging `tests` and production `smoke` commands
from the TOML block of `docs/deployment/deployment.md`; take each `--tags`
expression and list the scenarios it selects with behave's own tag matching. It
must fail if a command has no `--tags`.

## 5. Deployment impact
No change to build, image, dependencies, environments, CI secrets or the TOML of
the deployment spec: only the standard library is used, and `deploy/env.sh cmd`
already forwards `COMPANIES_HOUSE_API_KEY`. CI uses a fixture API and an invented
key.

**One change:** real runs on the owner's machine now need a new secret.
`docs/deployment/deployment.md` gains a "Runtime configuration" section saying
so, and is back at `status: draft` for approval at Gate 2.

**Change after P7:** the staging `tests` command in
`docs/deployment/deployment.md` now selects `not @manual and not @realdata`
(REQ-NFR-006), and the spec is `status: draft` again for Gate 2. The production
`smoke` command is unchanged: the `@realdata` scenario has no `@smoke` tag. The
real key is still not a CI or release secret.

`CLAUDE.md` says acceptance tests never call the real services. One task should
add the exception: `@realdata` scenarios, run only by the `realdata` command.

Existing databases gain the tables on the next `db init` or load. No manual step.

## 6. Requirement mapping
| REQ-ID | Components |
|---|---|
| REQ-DISQ-001 | `db.py` |
| REQ-DISQ-002 | `loaders/companies_house_api.py` |
| REQ-DISQ-003 | `__main__.py` |
| REQ-DISQ-004 | `loaders/companies_house_api.py`, `cache.py`, `__main__.py` |
| REQ-DISQ-005 | `loaders/companies_house_api.py` |
| REQ-DISQ-006 | `__main__.py`, `loaders/companies_house_api.py` |
| REQ-DISQ-007 | `loaders/companies_house_api.py`, `scripts/check_rate_limit.py` |
| REQ-DISQ-008 | `loaders/companies_house_api.py` |
| REQ-DISQ-009 | `loaders/companies_house_api.py` |
| REQ-DISQ-010 | `cache.py`, `fetch.py` |
| REQ-DISQ-011 | `cache.py`, `__main__.py` |
| REQ-DISQ-012 | `fetch.py`, `load_officers.py`, `load_disqualifications.py`, `__main__.py` |
| REQ-DISQ-013 | `parse.py` |
| REQ-DISQ-014 | `__main__.py`, `loaders/companies_house_api.py` |
| REQ-DISQ-015 | `load_officers.py`, `fetch.py` |
| REQ-DISQ-016 | `fetch.py` |
| REQ-DISQ-017 | `load_officers.py`, `parse.py`, `names.py` |
| REQ-DISQ-018 | `fetch.py`, `load_officers.py` |
| REQ-DISQ-019 | `__main__.py`, `load_officers.py` |
| REQ-DISQ-020 | `load_disqualifications.py`, `names.py` |
| REQ-DISQ-021 | `fetch.py` |
| REQ-DISQ-022 | `fetch.py`, `load_disqualifications.py` |
| REQ-DISQ-023 | `parse.py`, `load_disqualifications.py` |
| REQ-DISQ-024 | `parse.py` |
| REQ-DISQ-025 | `load_disqualifications.py`, `parse.py` |
| REQ-DISQ-026 | `fetch.py`, `load_disqualifications.py` |
| REQ-DISQ-027 | `__main__.py`, `load_disqualifications.py` |
| REQ-DISQ-028 | `load_officers.py`, `load_disqualifications.py` |
| REQ-DISQ-029 | `match.py`, both loads |
| REQ-DISQ-030 | `match.py` |
| REQ-DISQ-031 | `match.py` |
| REQ-DISQ-032 | `match.py`, `companies/keys.py` |
| REQ-DISQ-033 | `match.py` |
| REQ-DISQ-034 | `match.py` |
| REQ-DISQ-035 | `report.py`, `__main__.py` |
| REQ-DISQ-036 | `report.py` |
| REQ-DISQ-037 | `report.py`, `match.py` |
| REQ-DISQ-038 | `report.py` |
| REQ-DISQ-039 | `report.py` |
| REQ-DISQ-040 | `report.py` |
| REQ-DISQ-041 | `report.py` |
| REQ-DISQ-042 | `report.py` |
| REQ-DISQ-043 | `__main__.py`, `report.py` |
| REQ-DISQ-044 | `report.py` |
| REQ-DISQ-045 | `stats.py` |
| REQ-DISQ-046 | `stats.py` |
| REQ-DISQ-047 | `stats.py` |
| REQ-DISQ-048 | `loaders/companies_house_api.py`, `__main__.py` |
| REQ-DISQ-049 | `cache.py`, both loads |
| REQ-DISQ-050 | `fetch.py`, `parse.py` |
| REQ-DISQ-051 | `fetch.py`, `parse.py` |
| REQ-DISQ-052 | `fetch.py`, `parse.py` |
| REQ-DISQ-053 | `fetch.py` |
| REQ-DISQ-054 | `fetch.py`, `cache.py` |
| REQ-DISQ-055 | `parse.py` |
| REQ-DISQ-056 | `parse.py` |
| REQ-DISQ-057 | `fetch.py` |
| REQ-DISQ-058 | `report.py` |
| REQ-DISQ-059 | `match.py`, `report.py` |
| REQ-DISQ-060 | `report.py` |
| REQ-DISQ-061 | `report.py` |
| REQ-DISQ-062 | `stats.py`, `load_officers.py` |
| REQ-NFR-004 | `cache.py`, both loads, `match.py`, `scripts/measure_disqualified.py` |
| REQ-NFR-005 | `parse.py`, `cache.py` |
| REQ-NFR-006 | `.claude/factory.json` (already excludes `@realdata`), `docs/deployment/deployment.md`, `specs/steps/disqualified_realdata_steps.py` |

Unqualified module names are under `disqualified/`.

## 7. Risks
| Risk | Mitigation |
|---|---|
| A possible match is wrong (same name, birth month and year) | Fixed "possible match" wording, full evidence, counts-only output; the reader verifies |
| Real field names or shapes differ from the reference (never sampled), e.g. `total_results` missing on a search, or birth dates not `YYYY-MM-DD` | A missing list field fails loudly. A different birth date shape would silently match nothing: on the first real run check that stored births are not null and that searches return results |
| `q` without apostrophes or with accents may not find the real record ("OBRIEN"), so leads are missed | As required; check on the first real run |
| A report after officers were reloaded but not disqualifications looks complete while new names were never searched; truncated searches are not shown in it | `links stats` warns; `refresh_disqualified.sh` always runs both loads. Suggested follow-up: a requirement for a warning in `disqualified.md` |
| A first real run is long (600 requests per 5 minutes) | Cached pages make it resumable; re-run after a failure |
| `links load companies` after the loads changes a company name, so stored match status differs from the report | Both use one query; re-running either load brings the table up to date |
| Personal data in the cache and reports | Reduced cache with expiry (ADR-0006), hashed paths, `data/` and `reports/` git-ignored. Entries expire only when a load runs; delete `data/raw/companies-house` to remove all |
| The key is sent to any HTTPS `--base-url` | Accepted at Gate 1; redirects are never followed |
| REQ-NFR-004 and the rate limit have manual scenarios only | `measure_disqualified.py`, `check_rate_limit.py` and unit tests before release |
| Retry scenarios slow the acceptance run by about a minute | Accepted |
| The real-data check takes much longer than 15 minutes: the number of companies is bounded, but not their officers | Rate limiting and retries still apply; a load that passes 1500 s fails the check. Then shrink the sample in the spec |
| The fixed week yields no usable company number, or the real services are down or have changed their data | The scenario fails with counts only. Run it again, or change the period in the spec |
| The sample holds no possible match or no candidate, so match and details parsing go unchecked on real data | Accepted in the requirements |
| The real-data run leaves personal data behind if the process is killed | It is only in a `links-*` system temporary folder, outside git; delete it by hand |

## 8. Project scripts
| Script | Purpose | Usage | New? |
|---|---|---|---|
| `scripts/factory_cmd.py` | Unit, lint and acceptance checks, and the real-data check (no new script needed) | `python3 scripts/factory_cmd.py unit\|lint\|cucumber`; `FACTORY_FEATURE=specs/003-find-disqualified-directors-linked-contract python3 scripts/factory_cmd.py realdata` | existing |
| `scripts/factory_run.py` | Rerun only the real-data check and record it in P5 | `python3 scripts/factory_run.py specs/003-find-disqualified-directors-linked-contract --realdata` | existing |
| `scripts/refresh_companies.sh`, `scripts/refresh_contracts.sh` | Real-data inputs, run first | as in `docs/scripts.md` | existing |
| `scripts/refresh_disqualified.sh` | Real-data run on the owner's machine: load officers, load disqualifications, write the report, show stats; stops at the first failure; exit 2 with a usage line for more than one argument; honours `LINKS_DB`, `LINKS_DATA` | `bash scripts/refresh_disqualified.sh [OUT_DIR]` (default `reports`) | new |
| `scripts/measure_disqualified.py` | REQ-NFR-004: in a temporary directory, make a database with 10,000 linked companies and a warm cache for `--officers` synthetic officers (written with `ResponseCache`, base URL `http://127.0.0.1:9`, so any request fails), run both loads with a dummy key; print counts, seconds and peak memory only; exit 1 if a load fails, the total is 300 s or more, or memory reaches 4 GB (Linux). Reuses `measure_load.run_load` | `python3 scripts/measure_disqualified.py [--officers 100000]` | new |
| `scripts/check_rate_limit.py` | Manual REQ-DISQ-007 scenario: temporary database with N linked companies, own fixture server, run `load officers`; print requests, the most in any 300 s and the overlap count; exit 1 on a breach. Takes over 5 minutes at the default | `python3 scripts/check_rate_limit.py [--companies 700]` | new |

Each new script has unit tests (small sizes, fake command or clock) and a row in
`docs/scripts.md`.

## 9. ADRs
- [ADR-0006](../../docs/architecture/adr/0006-cache-reduced-api-responses-as-expiring-files.md):
  reduced, hashed, expiring response cache.
- [ADR-0005](../../docs/architecture/adr/0005-snapshot-and-cumulative-feed-tables.md)
  is followed unchanged.
