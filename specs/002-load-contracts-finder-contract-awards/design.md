---
id: 002-load-contracts-finder-contract-awards
title: Load Contracts Finder contract awards and link suppliers to companies: Design
status: implemented
owner:
approved_by: robjohnhill
supersedes:
---

# Load Contracts Finder contract awards and link suppliers to companies: Design

## 1. Overview
Two new CLI commands. `links load contracts` reads every page of the search
result with `urllib`, parses releases in Python, keeps the latest release of each
award in memory, then in one transaction replaces the affected awards, rebuilds
all supplier links and records the run. `links link suppliers` runs the same
rebuild on its own. Linking is set-based SQL over `companies`, using the matching
keys of feature 001. Contract tables are cumulative and links are derived
(ADR-0005).

## 2. Component view
```mermaid
flowchart LR
    CLI[__main__] --> LOAD[contracts.load]
    CLI --> LINK[contracts.link]
    CLI --> STATS[stats]
    CLI --> DB[db: connect + schema]
    LOAD --> HTTP[loaders.contracts_finder]
    HTTP -->|HTTP GET, one at a time| SVC[(Contracts Finder search)]
    LOAD --> PARSE[contracts.parse]
    LOAD --> LINK
    LOAD --> KEYS[companies.keys]
    LOAD --> DB
    LINK --> DB
    STATS --> DB
    DB --> FILE[(links.duckdb)]
```

### Modules (disjoint files for parallel tasks)
Paths are under `src/links/`. These signatures are internal seams between tasks;
acceptance tests use only section 4.

| File | Contents |
|---|---|
| `db.py` | three new tables; adds `load_runs.suppliers_without_id` |
| `loaders/contracts_finder.py` | `fetch_releases(base_url: str, date_from: date, date_to: date, *, sleep=time.sleep) -> Iterator[dict]` |
| `contracts/__init__.py`, `contracts/parse.py` | `parse_release(release: dict) -> tuple[list[Award], int]` (awards, rejected count); `rank(release_date: datetime \| None, release_id: str \| None) -> tuple`. No I/O |
| `contracts/load.py` | `load_contracts(db_path: Path, base_url: str, date_from: date, date_to: date) -> tuple[int, int, int]` (awards, suppliers, rejected) |
| `contracts/link.py` | `rebuild_links(con) -> tuple[int, int]` (linked, unmatched; the caller owns the transaction); `link_suppliers(db_path: Path) -> tuple[int, int]` |
| `stats.py` | `stats_lines(db_path)`, same signature |
| `__main__.py` | `load contracts`, `link suppliers`, date validation |

`parse.py` defines two frozen dataclasses:

| Type | Fields |
|---|---|
| `Supplier` | `supplier_id: str`, `name`, `postcode`, `identifier_scheme`, `identifier_id`, `coh_number` (each `str \| None`), `generated: bool` |
| `Award` | `ocid: str`, `award_id: str`, `release_id: str \| None`, `release_date: datetime \| None` (UTC, naive), `title`, `buyer_name`, `status` (`str \| None`), `award_date: date \| None`, `value_amount: Decimal \| None`, `value_currency: str \| None`, `suppliers: tuple[Supplier, ...]` |

## 3. Data model
Created with `CREATE TABLE IF NOT EXISTS`, columns in this order. No keys,
constraints or indexes.

**`contracts`** (one row per `ocid` + `award_id`)

| Column | Type |
|---|---|
| `ocid`, `award_id`, `release_id` | VARCHAR |
| `release_date` | TIMESTAMP (UTC, no zone) |
| `title`, `buyer_name`, `status` | VARCHAR |
| `award_date` | DATE |
| `value_amount` | DECIMAL(18,2) |
| `value_currency` | VARCHAR |

**`contract_suppliers`** (one row per `ocid` + `award_id` + `supplier_id`):
`ocid`, `award_id`, `supplier_id`, `name`, `postcode`, `identifier_scheme`,
`identifier_id`, `coh_number`, `name_key`, `postcode_key`, all VARCHAR.

**`supplier_company_links`** (one row per supplier row)

| Column | Type | Value |
|---|---|---|
| `ocid`, `award_id`, `supplier_id` | VARCHAR | the supplier row |
| `company_number` | VARCHAR | null if unmatched |
| `method` | VARCHAR | `company_number`, `name_postcode`, `name`, `unmatched` |
| `confidence` | DOUBLE | 1.0, 0.8, 0.5; null if unmatched |
| `unmatched_reason` | VARCHAR | `ambiguous_name_postcode`, `no_name`, `ambiguous_name`, `no_match`; null if linked |
| `companies_snapshot_date` | DATE | `max(companies.snapshot_date)`; null if `companies` is empty |

**`load_runs`** gains a last column `suppliers_without_id BIGINT DEFAULT 0`.
`init_schema` creates it in new databases and runs
`ALTER TABLE load_runs ADD COLUMN IF NOT EXISTS suppliers_without_id BIGINT DEFAULT 0`
for existing ones. Rows are kept. `links load companies` calls `init_schema`, so
it also upgrades the database; its behaviour is otherwise unchanged. Its value on
`companies` rows has no meaning.

## 4. Interfaces

### 4.1 CLI
| Command | Success output (stdout) | Exit |
|---|---|---|
| `links load contracts --from D --to D [--base-url URL] [--db PATH]` | `loaded <a> awards, <s> suppliers, rejected <r> awards` | 0 |
| `links link suppliers [--db PATH]` | `linked <l> suppliers, unmatched <u>` | 0 |
| `links db init` | `database ready` (unchanged) | 0 |
| `links stats` | see 4.6 | 0 |

- `--db`, `LINKS_DB` and the default path work as in feature 001.
- `--base-url` default: `https://www.contractsfinder.service.gov.uk`. A trailing
  slash is ignored. It must be `http` or `https` with a host.
- Failures print one line `error: <message>` to stderr and exit 1; no traceback.
- `--from` and `--to` are **not** `required=True` in argparse (that would exit with
  a usage message instead of an `error:` line). The handler checks them.
- A date must fully match `[0-9]{4}-[0-9]{2}-[0-9]{2}` and be a real date. All date
  checks happen before the database is opened or a request is sent.
- Bare `links link` prints help and exits 2.

| Condition | stderr line |
|---|---|
| Date option absent | `error: --from and --to are required` |
| Bad date | `error: --from is not a YYYY-MM-DD date` (or `--to`) |
| Order | `error: --from is later than --to` |
| Bad base URL | `error: --base-url is not an http or https URL` |
| Non-200 after any retries | `error: request failed with HTTP <status>` |
| Connection, timeout, cut-off body | `error: cannot read from the search service` |
| Not JSON, not an object, no `releases` list, a release that is not an object, a `links.next` that is not a string | `error: response is not a release package` |
| Other origin | `error: next page is on another server` |
| Repeated page | `error: next page repeats an earlier page` |
| Anything else | `error: load contracts failed (<class>)` or `error: link suppliers failed (<class>)` |

No message includes a URL from a response, a response body or a database
exception's text, and none is chained (REQ-CON-028).

### 4.2 Requests (`loaders/contracts_finder.py`)
- First request: `<base>/Published/Notices/OCDS/Search` with query
  `publishedFrom=<F>T00:00:00`, `publishedTo=<T>T23:59:59`, `stages=award`,
  encoded with `urlencode` (colons arrive as `%3A`). No other parameters.
- Next pages: `links.next`, resolved with `urljoin` against the current URL.
  Absent, null or empty ends the result.
- Before requesting it: the (scheme, lower-cased host, port with 80/443 filled in)
  must equal the base URL's, and the URL must not have been requested already in
  this run. Hosts compare as text: `127.0.0.1` and `localhost` differ.
- **Redirects are not followed**, so a 3xx is a failed non-200 response.
- 60 s socket timeout. The whole body is read and checked against `Content-Length`
  when sent, and the response is closed before the next request starts.
- HTTP 429 and 5xx: up to 5 attempts per page, waiting `max(1|2|4|8, Retry-After)`
  seconds via `sleep`. `Retry-After` may be seconds or an HTTP date (seconds from
  now); an unreadable value is ignored. A long value is honoured as sent; Ctrl-C
  ends the run with nothing changed. Connection failures are not retried.

### 4.3 Parsing (`contracts/parse.py`)
- **Text values:** a non-empty string is kept as is; a number becomes its string;
  anything else, `""` included, is null. This applies to ids too. A field whose
  parent is not the expected object or list is absent.
- **Timestamp:** `date` must be a string with a date and a time
  (`YYYY-MM-DDTHH:MM`, optional seconds, fraction, `Z` or offset). No zone means
  UTC. It is converted to UTC and stored naive. Anything else is null (unreadable).
- **Rank** (greater wins): `(has date, date, has id, id)`; ids compare as Python
  strings. Stored rows rank from `release_date` and `release_id`.
- **Rejection:** each `awards[]` entry that is not an object, has no `id`, or is in
  a release with no `ocid`, counts once.
- **Same award id twice in one release:** the first entry is kept.
- `title`: `tender.title`, else the award's `title`. `buyer_name`: `buyer.name`,
  else the name of the first party with role `buyer`.
- `award_date`: the date part **as written** (first 10 characters, a real date);
  no time zone conversion. Otherwise null.
- `value_amount`: a JSON number or numeric string, read as `Decimal` (not through
  `float`), rounded half up to 2 places; null if not finite, boolean or 10^16 or
  more in size. `value_currency` is independent of the amount.
- **Suppliers**, for each object in `suppliers[]` (position counts every entry,
  from 1):
  1. With an `id`: the party is the first entry of `parties[]` with that `id`.
  2. Without: if exactly one party has role `supplier`, the same `name` (exact)
     and an `id`, use that party and `id`. Otherwise
     `supplier_id = <ocid>/<award id>/<position>`, `generated = True`, no party.
  3. With a party: `name`, `identifier.scheme`, `identifier.id` come from it,
     and `postcode` as below. Without: `name` from the entry, the rest null.
  4. Repeated `supplier_id` in one award: the first is kept.
- **`postcode`** (REQ-CON-042): the text value of the party's
  `address.postalCode` if it is not null, unchanged, even when it is not a UK
  postcode (or is only spaces). Otherwise the street postcode of
  `address.streetAddress`: the last match of this `re` pattern, compiled with
  no flags, or null if there is none:

  ```
  (?<![^\W_])[A-Za-z]{1,2}[0-9][A-Za-z0-9]? ?[0-9][A-Za-z]{2}(?![^\W_])
  ```

  The matched text is stored as written (case and spacing kept). The lookarounds
  reject a match touching a letter or digit, including non-ASCII ones;
  punctuation and `_` are allowed. Only one ordinary space may separate the two
  parts (not two, a tab or a line break). Letter classes are explicit because
  `re.IGNORECASE` would also match some non-ASCII letters. No other address
  field is searched. The street address is not held in `Supplier`, stored or
  printed.
- **`coh_number`:** look at the party's `identifier`, then each of
  `additionalIdentifiers` in order. Take the first with `scheme` exactly `GB-COH`
  whose id is non-empty after: strip, upper-case, remove a leading `GB-COH-`,
  strip; then left-pad an all-digit value shorter than 8 with `0` (the feature 001
  rule; never truncate).

### 4.4 Load (`contracts/load.py`)
1. Note `started_at`. Open the database, `init_schema`, close it. A bad database
   fails here, before any request. A failed load may leave an upgraded, empty schema.
2. Fetch and parse all pages with the database closed. Keep, per
   (`ocid`, `award_id`), the highest-ranked `Award` (equal rank: either; they are
   copies). Only parsed fields are kept, not the raw JSON.
3. Open again, `BEGIN`. Drop each incoming award that ranks **below** the stored
   one. For the rest ("written"), delete their `contracts` and
   `contract_suppliers` rows and insert the new ones, with
   `name_key = name_key_sql(name)` and `postcode_key = postcode_key_sql(postcode)`
   from `companies/keys.py`. Insert in batches, not one autocommit per row.
4. `rebuild_links(con)`.
5. Insert the `load_runs` row: `feed='contracts'`, `source_file='F..T'`,
   `snapshot_date=T`, `rows` = distinct non-rejected awards in the result
   (written or not), `rejected_rows`, `repaired_rows=0`,
   `suppliers_without_id` = generated supplier rows **written**, times as in
   feature 001. `COMMIT`; any exception rolls back.

The printed `<a>` is `rows`, `<r>` is `rejected_rows` and `<s>` the supplier rows
written.

### 4.5 Linking (`contracts/link.py`)
`rebuild_links` deletes all links and inserts one per `contract_suppliers` row with
set-based SQL (no per-row queries, no Python matching). First rule that applies:

1. `coh_number` equals a `companies.company_number`: `company_number`, 1.0.
2. Non-empty `name_key` and non-null `postcode_key` both equal to exactly one
   company's: `name_postcode`, 0.8. More than one: unmatched,
   `ambiguous_name_postcode`.
3. Non-empty `name_key` equal to exactly one company with
   `starts_with(status, 'Active')`: `name`, 0.5.
4. Unmatched: `no_name` if `name_key` is null or empty, else `ambiguous_name` if
   more than one active company has it, else `no_match`.

Aggregate `companies` only for keys that occur among suppliers (semi-join), to
bound memory. `link_suppliers`: connect, `init_schema`, `BEGIN`, rebuild,
`COMMIT`, rolling back on any exception. It adds no `load_runs` row.

### 4.6 Stats
Read-only; creates and upgrades nothing. It must work on a feature 001 database
with no contract tables and no `suppliers_without_id`.

1. Missing or zero-byte file: `no snapshot loaded` only.
2. Company block, as in feature 001: if `companies` has rows, its lines, with
   rejected and repaired counts from the latest `load_runs` row **with
   `feed = 'companies'`**; otherwise `no snapshot loaded`.
3. Contracts block, only if `load_runs` has a row with `feed = 'contracts'`, in
   this order:

```
Contracts: <n>
Awarded suppliers: <n>
Suppliers with a postcode: <n>
Linked by company_number: <n>
Linked by name_postcode: <n>
Linked by name: <n>
Unmatched: <n>
Links made against snapshot: <YYYY-MM-DD|none>
links are older than the companies snapshot: run `links link suppliers`
```

`Suppliers with a postcode` counts `contract_suppliers` rows whose `postcode` is
neither null nor empty, whether or not it is a UK postcode (REQ-CON-043).

The date is `none` if there are no links or any has a null date, else the minimum.
The last line appears only if `companies` has a snapshot date and some link's
`companies_snapshot_date` is null or earlier.

### 4.7 Notes for step definitions
- **Fixture service:** `ThreadingHTTPServer` on `127.0.0.1`, free port, in a
  thread (needed for the overlap scenario). `--base-url http://127.0.0.1:<port>`;
  `links.next` must use the same host text and port, e.g.
  `.../Published/Notices/OCDS/Search?cursor=2`. The "second server" is another port.
- **Body shape:** `{"releases": [{"ocid", "id", "date", "tag": ["award"],
  "tender": {"title"}, "buyer": {"name"}, "parties": [{"id", "name", "roles",
  "identifier": {"scheme", "id"}, "additionalIdentifiers": [...],
  "address": {"postalCode", "streetAddress"}}], "awards": [{"id", "status", "date",
  "value": {"amount", "currency"}, "suppliers": [{"id", "name"}]}]}],
  "links": {"next": url}}`. Omit `links` on the last page.
- Addresses: a `postalCode` of "missing" (or an empty table cell) omits the key;
  "empty" sends `""`. An empty expected `postcode` or `postcode_key` means null.
- "Closes the connection halfway": send the full `Content-Length`, half the body,
  then close.
- "Received no request" and "gaps" are checked from the server's own log; time
  each request on arrival with `time.monotonic()`. The retry scenarios really wait
  (the five-attempt one about 15 s).
- "No value from any release": check stdout and stderr, using distinctive values
  (not `a1` or `p1`) that cannot occur in counts or messages.
- Keep `LINKS_DB` relative; write snapshot files into `context.workdir`
  (`support.write_snapshot`). With `LINKS_CMD` the image uses host networking, so
  127.0.0.1 fixtures work.
- Read types: `release_date` is a naive UTC `datetime`, `award_date` a `date`,
  `value_amount` a `Decimal`, `confidence` a `float`. Empty cells in the linking
  examples mean null. A supplier with no name has a null or empty `name_key`.
- "Database of the earlier schema": create it with `duckdb` directly, using the
  feature 001 DDL (the `companies` and `load_runs` tables without
  `suppliers_without_id`), or create it with the CLI and then
  `ALTER TABLE load_runs DROP COLUMN suppliers_without_id`.

### 4.8 Unit tests required
| Area | Cases |
|---|---|
| Requests | refused connection; failure on the first page; 3xx not followed; repeated `links.next`; `Retry-After` as seconds, HTTP date and rubbish (fake `sleep`); cut-off body |
| Parsing | date-only and offset timestamps; offset award date; bad and huge amounts; repeated award id and supplier id; two no-id entries resolving to one party; party without an `id`; several `GB-COH` entries |
| Street postcode | all six outward forms; mixed case; no space; two spaces, tab and line break do not match; letter or digit touching either end (non-ASCII too); `_` and punctuation allowed; last of several; `streetAddress` missing or not text; `postalCode` of only spaces or a number wins |
| Load | write failure partway rolls everything back; skipped older award is in `rows` but not in `<s>` or `suppliers_without_id` |
| Linking | re-link failing after the delete keeps the old links; null and empty keys never match |
| Schema and stats | upgrade keeps rows; upgraded and new column order match; stats on a feature 001 database, file unchanged |

Existing tests that must change: `tests/test_db.py` (`load_runs` columns),
`tests/test_cli.py` (table set after `db init`), `tests/test_stats.py` (inserted
`load_runs` rows need `feed = 'companies'`).

For the street postcode change: `tests/test_stats.py` (expected contract lines
gain `Suppliers with a postcode`) and `tests/test_serve_awards.py` (the postcode
is now in `streetAddress`).

## 5. Deployment impact
None. No new dependency, secret, environment or build step: `urllib` and `json`
are standard library, the image already copies `src/`, the service needs no key,
and `deploy/env.sh cmd` already passes `LINKS_DB` and uses host networking.
`docs/deployment/deployment.md` is unchanged.

The existing local database is upgraded in place by the first `db init`,
`load contracts`, `link suppliers` or `load companies`. No manual step.

Street postcodes need no schema change. Awards already stored gain them only when
loaded again (street addresses are not kept, so `link suppliers` cannot add
them): after release, re-run `scripts/refresh_contracts.sh` for each range
already loaded. An equally ranked release replaces the stored award
(REQ-CON-015), so the same range is enough.

## 6. Requirement mapping
| REQ-ID | Components |
|---|---|
| REQ-CON-001 | `db.py` |
| REQ-CON-002 | `loaders/contracts_finder.py` |
| REQ-CON-003 | `__main__.py`, `loaders/contracts_finder.py` |
| REQ-CON-004 | `loaders/contracts_finder.py` |
| REQ-CON-005 | `loaders/contracts_finder.py` |
| REQ-CON-006 | `loaders/contracts_finder.py` |
| REQ-CON-007 | `loaders/contracts_finder.py` |
| REQ-CON-008 | `loaders/contracts_finder.py`, `contracts/load.py`, `__main__.py` |
| REQ-CON-009 | `__main__.py` |
| REQ-CON-010 | `contracts/parse.py`, `contracts/load.py` |
| REQ-CON-011 | `contracts/parse.py`, `contracts/load.py` |
| REQ-CON-012 | `contracts/parse.py` |
| REQ-CON-013 | `contracts/parse.py` |
| REQ-CON-014 | `contracts/load.py`, `companies/keys.py` |
| REQ-CON-015 | `contracts/load.py` |
| REQ-CON-016 | `contracts/parse.py`, `contracts/load.py` |
| REQ-CON-017 | `contracts/parse.py`, `contracts/load.py` |
| REQ-CON-018 | `contracts/load.py` |
| REQ-CON-019 | `contracts/load.py`, `db.py` |
| REQ-CON-020 | `contracts/load.py`, `contracts/link.py` |
| REQ-CON-021 | `contracts/link.py` |
| REQ-CON-022 | `contracts/link.py` |
| REQ-CON-023 | `contracts/link.py` |
| REQ-CON-024 | `contracts/link.py` |
| REQ-CON-025 | `contracts/link.py` |
| REQ-CON-026 | `stats.py` |
| REQ-CON-027 | `__main__.py`, `contracts/load.py` |
| REQ-CON-028 | `__main__.py`, `loaders/contracts_finder.py`, `errors.py` |
| REQ-CON-029 | `contracts/parse.py` |
| REQ-CON-030 | `contracts/parse.py` |
| REQ-CON-031 | `contracts/load.py`, `db.py` |
| REQ-CON-032 | `contracts/parse.py` |
| REQ-CON-033 | `contracts/parse.py` |
| REQ-CON-034 | `db.py`, `contracts/load.py`, `contracts/link.py` |
| REQ-CON-035 | `contracts/link.py`, `__main__.py` |
| REQ-CON-036 | `__main__.py`, `contracts/link.py` |
| REQ-CON-037 | `contracts/link.py`, `__main__.py` |
| REQ-CON-038 | `contracts/link.py`, `db.py` |
| REQ-CON-039 | `contracts/link.py` |
| REQ-CON-040 | `stats.py` |
| REQ-CON-041 | `stats.py` |
| REQ-CON-042 | `contracts/parse.py`, `scripts/serve_awards.py` |
| REQ-CON-043 | `stats.py` |
| REQ-NFR-003 | `contracts/load.py`, `contracts/link.py`, `scripts/serve_awards.py`, `scripts/measure_contracts.py` |

## 7. Risks
| Risk | Mitigation |
|---|---|
| The real service may throttle with a status other than 429 (possibly 403; not verified), which fails the load (REQ-CON-008) | Nothing is changed by a failure; load shorter ranges and re-run. Check on the first real run; if confirmed, change the requirement |
| The real page size is small, so a long range means many requests and a late failure loses the whole run | Re-runs are idempotent; load shorter ranges |
| Real field shapes differ from the fixtures (OCDS 1.0 and 1.1 mix) | Tolerant parsing: unexpected types become null or a rejected award, never a crash. Check counts on the first real run |
| A street address may hold a reference or another site's code that looks like a postcode | Whole-token match, last one taken; a name + postcode link also needs the name to match, at confidence 0.8 |
| Postcodes change some earlier results: a name-only link can become `name_postcode`, or unmatched as `ambiguous_name_postcode` | Intended (REQ-CON-022, 023); compare the `links stats` counts after reloading |
| Name-only links can be wrong | Confidence 0.5, method stored; later reports must say "possible match" |
| Suppliers can be sole traders (personal data) | Accepted at Gate 1; only the listed fields are kept, output is counts only, `data/` is git-ignored |
| First schema migration, on a real local database | One additive `ALTER TABLE`; rows kept; unit and acceptance tests |
| Re-linking and memory grow with stored history and range size | Set-based SQL, semi-join on supplier keys, only parsed fields held |
| Row-by-row inserts in DuckDB are slow | Batch inserts; `measure_contracts.py` checks the limit |
| REQ-NFR-003 has only a manual scenario | Run `measure_contracts.py` before release. It counts the whole run, including the local service's response time, so it is stricter than the requirement |

## 8. Project scripts
| Script | Purpose | Usage | New? |
|---|---|---|---|
| `scripts/factory_cmd.py` | Unit, lint and acceptance checks | `python3 scripts/factory_cmd.py unit\|lint\|cucumber` | existing |
| `scripts/make_snapshot.py` | Synthetic company snapshot | `python3 scripts/make_snapshot.py --rows 5500000 --out data/synthetic/BasicCompanyDataAsOneFile-2026-01-01.zip` | existing |
| `scripts/refresh_companies.sh` | Monthly company run; **change:** run `links link suppliers` after the load, before stats, stopping on failure | `bash scripts/refresh_companies.sh` | existing, changes |
| `scripts/refresh_contracts.sh` | Real-data contracts run on the owner's machine: load the range, then stats. Honours `LINKS_DB`; stops at the first failure; exit 2 with a usage line unless given two arguments | `bash scripts/refresh_contracts.sh 2026-12-01 2026-12-31` | new; also used for the postcode reload (section 5), unchanged |
| `scripts/serve_awards.py` | Local fixture search service with N synthetic awards in pages of 100, whose suppliers are drawn from `make_snapshot.row(n)` so every link method and unmatched occur; repeatable; no real data. **Change:** suppliers with an address give only `streetAddress`, ending in the postcode (`<i> Invented Street, Exampletown, <postcode>`), as the real service does, so end-to-end runs and the measurement exercise the extraction | `python3 scripts/serve_awards.py --awards 10000 [--companies 5500000] [--port 8000]` (prints the base URL, serves until Ctrl-C) | new |
| `scripts/measure_contracts.py` | REQ-NFR-003: copy a database with companies loaded to a temporary directory beside it, serve awards, load them; print counts, seconds and peak resident memory only; exit 1 if the load fails, takes 120 s or more, or reaches 4 GB (Linux). Reuses `measure_load.run_load`; the source database is not changed | `python3 scripts/measure_contracts.py --db data/synthetic/links.duckdb [--awards 10000]` | new |

Each new or changed script has unit tests and a row in `docs/scripts.md`. The
synthetic database for the measurement is made with `make_snapshot.py`, then
`PYTHONPATH=src python3 -m links load companies --file <zip> --db data/synthetic/links.duckdb`.

## 9. ADRs
- [ADR-0005](../../docs/architecture/adr/0005-snapshot-and-cumulative-feed-tables.md):
  contract tables accumulate the latest release per award, links are derived, and
  schema upgrades are additive statements in `init_schema`. Supersedes ADR-0002.
- [ADR-0004](../../docs/architecture/adr/0004-check-and-repair-rows-in-one-streaming-pass.md)
  is unchanged and applies to the company load only.
