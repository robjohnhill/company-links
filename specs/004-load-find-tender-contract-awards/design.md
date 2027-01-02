---
id: 004-load-find-tender-contract-awards
title: Load Find a Tender contract awards as a second contract source: Design
status: implemented
owner:
approved_by: Robert Hill
supersedes:
---

# Load Find a Tender contract awards as a second contract source: Design

## 1. Overview
A new command, `links load tenders`, reads Find a Tender's OCDS release packages
with the paging and retry code of the Contracts Finder loader, which moves to a
shared module. Awards go into the existing contract tables, which gain a `source`
column, so linking, officer loading and the report cover both services. Which
awards to write and delete (release rank, unsuccessful, republication) is decided
by one pure function, then applied with the re-linking and the `load_runs` row in
one transaction (ADR-0007). Existing databases are upgraded by additive columns.

## 2. Component view
```mermaid
flowchart LR
    CLI[__main__] --> TLOAD[tenders.load]
    CLI --> CLOAD[contracts.load]
    TLOAD --> FTL[loaders.find_tender]
    CLOAD --> CFL[loaders.contracts_finder]
    FTL --> OCDS[loaders.ocds: paging, retries]
    CFL --> OCDS
    OCDS -->|HTTP GET, one at a time| SVC[(Find a Tender / Contracts Finder)]
    TLOAD --> TPARSE[tenders.parse]
    TPARSE --> CPARSE[contracts.parse]
    TLOAD --> MERGE[tenders.merge: pure plan]
    TLOAD --> LINK[contracts.link]
    CLOAD --> LINK
    CLI --> STATS[stats]
    CLI --> REPORT[disqualified.report]
    STATS --> DB[db]
    REPORT --> DB
    TLOAD --> DB
    CLOAD --> DB
    LINK --> DB
    DB --> FILE[(links.duckdb)]
```

### Modules (disjoint files for parallel tasks)
Paths are under `src/links/`. These signatures are internal seams between tasks;
acceptance tests use only section 4.

| File | Contents |
|---|---|
| `db.py` | new columns (section 3); `insert_rows(con, table, types, rows, computed=None)`, moved from `contracts/load._insert`; `sourced(con, table) -> str` (section 3) |
| `loaders/ocds.py` (new) | `fetch_pages(first_url: str, base_url: str, *, sleep=time.sleep) -> Iterator[dict]` yielding releases: the request, retry, origin, repeat and body rules now in `contracts_finder.py`, and its error messages |
| `loaders/contracts_finder.py` | `fetch_releases(...)`, signature and behaviour unchanged; builds the first URL and calls `ocds` |
| `loaders/find_tender.py` (new) | `fetch_releases(base_url: str, date_from: date, date_to: date, *, sleep=time.sleep) -> Iterator[dict]` |
| `contracts/parse.py` | `Award` gains a last field `related_lots: str \| None = None`; the text, timestamp, day, amount, buyer-name and supplier helpers get public names for reuse (no behaviour change) |
| `tenders/__init__.py`, `tenders/parse.py` (new) | `parse_release(release: dict) -> tuple[list[Award], int]`. No I/O |
| `tenders/merge.py` (new) | `Copy`, `Plan`, `plan_load(stored, incoming) -> Plan` (section 4.4). No I/O |
| `tenders/load.py` (new) | `load_tenders(db_path: Path, base_url: str, date_from: date, date_to: date) -> tuple[int, int, int, int]` (awards, suppliers, rejected, republished) |
| `contracts/load.py` | sets `source`; its stored-rank lookup and deletes are limited to `Contracts Finder`; uses `db.insert_rows` |
| `contracts/link.py` | `source` in links; the unlabelled-number rule; `unlabelled_number_sql(identifier_scheme: str, identifier_id: str) -> str` (SQL expression, also used by stats) |
| `stats.py` | per-source blocks; same signature |
| `disqualified/report.py` | `source` per contract, the two notes, unmigrated databases |
| `__main__.py` | `load tenders` |

## 3. Data model
New columns, appended in this order (names and order are asserted by the
scenarios). Each is in the `CREATE TABLE` and in an
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS ... DEFAULT ...` in `init_schema`, which
also fills existing rows with the default (REQ-FTS-025).

| Table | Column | Type and default |
|---|---|---|
| `contracts` | `source` | `VARCHAR DEFAULT 'Contracts Finder'` |
| `contracts` | `related_lots` (after `source`) | `VARCHAR`, null on Contracts Finder rows |
| `contract_suppliers` | `source` | `VARCHAR DEFAULT 'Contracts Finder'` |
| `supplier_company_links` | `source` | `VARCHAR DEFAULT 'Contracts Finder'` |
| `load_runs` | `unsuccessful_awards` (after `suppliers_without_id`) | `BIGINT DEFAULT 0` |
| `load_runs` | `republished_awards` | `BIGINT DEFAULT 0` |

- `source` is exactly `Contracts Finder` or `Find a Tender`.
- An award's key is (`source`, `ocid`, `award_id`); a supplier or link row adds
  `supplier_id`.
- `related_lots` holds JSON text:
  `json.dumps(sorted(set(lots)), separators=(",", ":"))`, e.g. `["2","3"]` or `[]`.
- Link `method` gains `unlabelled_number` (`confidence` 0.9).
- The loaders always set `source`; the default only serves the migration.
- `sourced(con, table)` returns `table` if it has a `source` column, otherwise
  `(SELECT *, 'Contracts Finder' AS source FROM <table>)`. The read-only commands
  (`stats`, `report disqualified`) read the three contract tables through it, so
  they work on an unmigrated database without changing it (REQ-FTS-026).

## 4. Interfaces

### 4.1 CLI
| Command | Success output (stdout, this line only) | Exit |
|---|---|---|
| `links load tenders --from D --to D [--base-url URL] [--db PATH]` | `loaded <a> awards, <s> suppliers, rejected <r> awards, republished <p> awards` | 0 |

- The words are not changed for a count of 1 (`republished 1 awards`).
- `--base-url` default: `https://www.find-tender.service.gov.uk`. A trailing
  slash is ignored.
- `--from`, `--to`, `--base-url`, `--db` and `LINKS_DB` are checked and behave
  exactly as for `load contracts` (same messages, same `_date` and `_base_url`,
  not `required=True`, all checks before the database or a request).
- Failures print one line `error: <message>` to stderr and exit 1. The messages
  are those of `load contracts` (feature 002 design 4.1); anything else is
  `error: load tenders failed (<class>)`. No message holds a value, URL or body
  from a response (REQ-FTS-021).
- All other commands keep their output lines, except `stats` (4.6).

### 4.2 Requests
- First request: `<base>/api/1.0/ocdsReleasePackages` with query, in this order,
  `updatedFrom=<F>T00:00:00`, `updatedTo=<T>T23:59:59`, `stages=award`,
  `limit=100` (`urlencode`; colons arrive as `%3A`). No other parameters, no key.
- Everything else is feature 002 design 4.2: `links.next` resolved with
  `urljoin`; same scheme, host and port as the base URL, never a repeated URL, no
  redirects; 60 s timeout; `Content-Length` checked; 429 and 5xx retried up to 5
  attempts waiting `max(1|2|4|8, Retry-After)`; connection failures not retried;
  JSON numbers read as `Decimal`.

### 4.3 Parsing (`tenders/parse.py`)
"Text value", "timestamp", "date as written", amount reading, rank, rejection,
first-entry-wins for a repeated award id, `title`, `buyer_name` and **all
supplier rules** (party lookup, generated id `<ocid>/<award id>/<position>`,
postcode from `streetAddress`, `coh_number`) are those of feature 002 design 4.3,
by reusing its functions. Differences:

- `status` from the award. Unsuccessful means the text is exactly `unsuccessful`;
  the award is still returned, so that it can be counted and can remove a stored
  one.
- The award's contracts are the objects in the same release's `contracts[]` whose
  `awardID` text equals the award id. Their `status` is ignored. The award's own
  `value` and `date` are ignored.
- `award_date`: the earliest readable `dateSigned` (date as written), else null.
- `value_amount`, `value_currency`: only if there is at least one contract and
  every one has a readable `value.amount` and `value.currency` and all currencies
  are equal. Each amount is rounded half up to 2 places, then summed. A sum of
  10^16 or more in size gives null. Otherwise both are null.
- `related_lots`: the distinct text values of `relatedLots`, sorted as strings,
  as in section 3. Not a list means `[]`.
- Nothing from `contactPoint` or `streetAddress` is kept, except the extracted
  postcode (REQ-FTS-017). No raw release is cached or written.

### 4.4 Merge (`tenders/merge.py`)
```python
@dataclass(frozen=True)
class Copy:
    key: tuple[str, str]      # (ocid, award_id)
    release_id: str | None
    release_date: datetime | None
    unsuccessful: bool        # always False for a stored copy
    content: tuple            # (frozenset of supplier names, related_lots,
                              #  award_date, value_amount, value_currency)

@dataclass(frozen=True)
class Plan:
    delete: frozenset         # keys whose stored rows are removed
    write: frozenset          # keys whose incoming award is inserted
    rows: int
    unsuccessful: int
    republished: int
```
A supplier's name in `content` is its `name_key`, or its `name` where that is
null or empty, or `""` where both are. Null equals null.

`incoming` holds one copy per key: the highest-ranked release of the result,
unsuccessful ones included. `stored` holds every Find a Tender award of the
`ocid`s in `incoming` (only those can be affected).

1. `current[k]` = incoming[k] if k is not stored or
   `rank(incoming) >= rank(stored)`, else stored[k]. Keys only stored: stored[k].
2. Drop from `current` the incoming copies that are unsuccessful.
3. Group what is left by (`ocid`, `content`). With `top` the highest-ranked copy
   of a group, `R` = the copies that rank below `top` and have a different
   `release_id`. So identical awards of one release all stay.
4. `write` = keys whose `current` is the incoming copy, is successful and is not
   in `R`.
   `delete` = keys whose `current` is the incoming copy (successful or not), plus `R`.
5. `rows` = incoming keys that are not unsuccessful and not in `R`;
   `unsuccessful` = unsuccessful incoming copies; `republished` = `len(R)`.

A stored copy that survives and outranks the incoming one is counted in `rows`
and not written (as for Contracts Finder). An award already removed as a
republication and loaded again is not stored and is counted again.

### 4.5 Load and linking
`load_tenders`:
1. Note `started_at`; open, `init_schema`, close.
2. Fetch and parse all pages with the database closed, keeping the highest-ranked
   `Award` per (`ocid`, `award_id`).
3. Open, `BEGIN`. Insert the incoming supplier rows into a temporary table shaped
   like `contract_suppliers`, computing `name_key` and `postcode_key` with
   `companies/keys.py`. Read those keys and the stored Find a Tender awards of the
   affected `ocid`s; call `plan_load`.
4. Delete the `delete` keys from `contracts` and `contract_suppliers` where
   `source = 'Find a Tender'`; insert the `write` awards (batched).
5. `rebuild_links(con)`.
6. Insert `load_runs`: `feed='tenders'`, `source_file='F..T'`, `snapshot_date=T`,
   `rows`, `rejected_rows`, `repaired_rows=0`, `suppliers_without_id` =
   generated supplier rows inserted, `unsuccessful_awards`, `republished_awards`,
   times. `COMMIT`; any exception rolls back.

Printed: `<a>` = `rows`, `<s>` = supplier rows inserted, `<r>` = `rejected_rows`,
`<p>` = `republished_awards`.

`rebuild_links` stays set-based, makes one link per supplier row of both sources
and copies its `source`. Rules, first that applies: `company_number` (1.0);
**`unlabelled_number`** (0.9); then `name_postcode`, `name` and `unmatched` as in
feature 002 design 4.5.

The unlabelled number of a row is `identifier_id` with leading and trailing white
space removed and upper-cased, only if `source = 'Find a Tender'`,
`identifier_scheme` is null and the result fully matches
`[0-9]{8}|[A-Z]{2}[0-9]{6}`; otherwise null. It is never padded, and
`coh_number` is not changed. The rule links when a company has that
`company_number` and a `name_key` equal to the row's non-empty `name_key`.
Aggregate `companies` only for numbers and name keys that occur among suppliers.

### 4.6 Stats
Read-only. Company lines first and officer and disqualification lines last, as
now. Between them, one block per source that has a `load_runs` row (`contracts`
for Contracts Finder, then `tenders` for Find a Tender), each line ending in the
source, then the two link-age lines once:

```
Contracts (<s>): <n>
Awarded suppliers (<s>): <n>
Suppliers with a postcode (<s>): <n>
Linked by company_number (<s>): <n>
Linked by unlabelled_number (Find a Tender): <n>          <- Find a Tender only
Unlabelled number, different name (Find a Tender): <n>    <- Find a Tender only
Linked by name_postcode (<s>): <n>
Linked by name (<s>): <n>
Unmatched (<s>): <n>
Links made against snapshot: <YYYY-MM-DD|none>
links are older than the companies snapshot: run `links link suppliers`
```

- The link-age lines appear if either load has run, cover the links of both
  sources, and follow the existing rules. There are no totals across sources.
- `Unlabelled number, different name` counts Find a Tender supplier rows whose
  unlabelled number is the `company_number` of a company, where no company with
  that number has a `name_key` equal to the row's non-empty one, however the row
  is linked. It is computed against the current `companies`.

### 4.7 Report
- The contracts query joins links to contracts on (`source`, `ocid`,
  `award_id`), keeps one row per (company, `source`, `ocid`, `award_id`) and
  orders by `source`, `ocid`, `award_id`.
- Markdown: each contract line starts `Source: <source>; OCID: ...` (the source
  is written as plain text, not a code span).
- Markdown introduction, always written, including when there are no matches,
  adds these two sentences verbatim:
  `A contract may appear in both Contracts Finder and Find a Tender.`
  `A corrected notice may appear as a second award.`
- CSV: new last column `source`, after `link_confidence`.

### 4.8 Script
`bash scripts/refresh_tenders.sh FROM TO`: as `refresh_contracts.sh`
(`set -euo pipefail`, adds `src` to `PYTHONPATH`, honours `LINKS_DB`), running
`load tenders --from FROM --to TO` then `stats`. Any other number of arguments:
`usage: bash scripts/refresh_tenders.sh YYYY-MM-DD YYYY-MM-DD` on stderr, exit 2,
nothing run.

### 4.9 Notes for step definitions
- **Fixture service:** as feature 002 design 4.7, but the path is
  `/api/1.0/ocdsReleasePackages`; `links.next` is
  `<base>/api/1.0/ocdsReleasePackages?cursor=2` with the same host text and port.
- **Body shape:** `{"releases": [{"ocid", "id", "date", "tag": ["award"],
  "tender": {"title"}, "buyer": {"id", "name"}, "parties": [{"id", "name",
  "roles", "identifier": {"scheme", "id"}, "contactPoint": {...}, "address":
  {"locality", "postalCode", "streetAddress"}}], "awards": [{"id", "status",
  "relatedLots": [...], "suppliers": [{"id", "name"}]}], "contracts": [{"id",
  "awardID", "status", "dateSigned", "value": {"amount", "currency"}}]}],
  "links": {"next": url}}`. Omit `links` on the last page and a field that is
  "missing" or an empty table cell.
- "Loaded by two runs" is two `load tenders` commands on the same database, each
  against a service holding one release; the dates asked for do not matter to
  the fixture.
- Read types: `related_lots` is a `str` (compare with `json.loads`),
  `value_amount` a `Decimal`, `award_date` a `date`, `confidence` a `float`.
- **Schema before this feature:** create it with `duckdb` directly, using the DDL
  of `src/links/db.py` at commit `ef42979` (`load_runs` ends at
  `suppliers_without_id`). Do not build it by dropping columns from a new schema.
- "The database file is unchanged": compare its bytes.
- "No value from any release": use distinctive values that cannot occur in counts
  or messages.
- Keep `LINKS_DB` relative (`LINKS_CMD` runs the image in the scenario directory,
  with host networking).
- **Refresh script scenarios:** run `bash <repo>/scripts/refresh_tenders.sh` on
  the host with the scenario directory as working directory.
- Existing steps that change: the report CSV header gains `source`.

### 4.10 Real data (`@realdata`)
- **Source:** the real service, no key, Open Government Licence; releases updated
  on 2026-12-02 with an award stage.
- **Size:** about 30 to 60 releases (199 were seen in eight days), likely one
  page and a few hundred kilobytes. Later updates of a notice move it to another
  day, so the count can shrink over time.
- **Kept:** nowhere in the repository. The scenario's database is in its
  temporary directory and removed afterwards. To inspect a sample, use a database
  under the git-ignored `data/`:
  `LINKS_DB=data/tenders-sample.duckdb bash scripts/refresh_tenders.sh 2026-12-02 2026-12-02`.
- **Time:** under 1 minute, more if the service throttles.
- **Command:** `FACTORY_FEATURE=specs/004-load-find-tender-contract-awards python3 scripts/factory_cmd.py realdata`.
- Steps report counts and percentages only on failure, never values.

### 4.11 Unit tests required
| Area | Cases |
|---|---|
| Requests | query parameters; `Retry-After` (fake `sleep`); existing Contracts Finder request tests pass unchanged after the move |
| Parsing | contracts for another award; mixed currencies; missing amount or currency; sum rounding and overflow; `relatedLots` unsorted, repeated, absent |
| Merge | every load order of three releases; equal content within one release; a stored higher rank against an incoming unsuccessful and the reverse; null `release_id`; suppliers with no name |
| Load | write failure rolls everything back; a Contracts Finder award with the same key is untouched, in both directions |
| Linking | number shapes, lower case and surrounding space; scheme present; Contracts Finder row never uses the rule |
| Schema, stats, report | upgrade keeps rows and column order, and is repeatable; stats and report on an unmigrated database leave the file unchanged |

Existing tests that must change: `tests/test_db.py` (columns),
`tests/test_stats.py` (line names), `tests/test_disqualified_report.py` (CSV
column, source, notes), `tests/test_measure_contracts.py` and
`tests/test_serve_awards.py` if their subjects' output changes.
`tests/test_load_officers.py` builds its own `load_runs` table with a `CHECK`;
it must still pass when `init_schema` alters that table.

## 5. Deployment impact
None. No new dependency, secret, environment or build step: standard library
only, the image already copies `src/`, the service needs no key, and CI already
excludes `@realdata`. `docs/deployment/deployment.md` is unchanged.

An existing local database is upgraded by the first `db init`, load or
`link suppliers`. No manual step and no reload. After a rollback, the previous
image's inserts name no `source`, so its Contracts Finder rows get the right
default. It keys awards by (`ocid`, `award_id`) alone, though, so its
`load contracts` could replace a Find a Tender award that has the same key, and
its re-link labels every link `Contracts Finder`.

## 6. Requirement mapping
| REQ-ID | Components |
|---|---|
| REQ-FTS-001 | `loaders/find_tender.py` |
| REQ-FTS-002 | `__main__.py`, `loaders/find_tender.py` |
| REQ-FTS-003 | `loaders/ocds.py` |
| REQ-FTS-004 | `loaders/ocds.py` |
| REQ-FTS-005 | `loaders/ocds.py` |
| REQ-FTS-006 | `loaders/ocds.py` |
| REQ-FTS-007 | `loaders/ocds.py`, `tenders/load.py`, `__main__.py` |
| REQ-FTS-008 | `__main__.py` |
| REQ-FTS-009 | `tenders/parse.py`, `tenders/load.py`, `db.py` |
| REQ-FTS-010 | `tenders/load.py`, `tenders/merge.py` |
| REQ-FTS-011 | `tenders/merge.py`, `tenders/load.py` |
| REQ-FTS-012 | `tenders/parse.py` |
| REQ-FTS-013 | `tenders/parse.py` |
| REQ-FTS-014 | `tenders/parse.py` |
| REQ-FTS-015 | `tenders/parse.py`, `tenders/merge.py` |
| REQ-FTS-016 | `tenders/parse.py`, `contracts/parse.py`, `tenders/load.py` |
| REQ-FTS-017 | `tenders/parse.py`, `contracts/parse.py` |
| REQ-FTS-018 | `tenders/parse.py` |
| REQ-FTS-019 | `tenders/load.py`, `tenders/merge.py`, `db.py` |
| REQ-FTS-020 | `__main__.py`, `tenders/load.py` |
| REQ-FTS-021 | `__main__.py`, `loaders/ocds.py` |
| REQ-FTS-022 | `contracts/link.py`, `tenders/load.py` |
| REQ-FTS-023 | `contracts/link.py` |
| REQ-FTS-024 | `contracts/link.py` |
| REQ-FTS-025 | `db.py`, `contracts/load.py`, `contracts/link.py` |
| REQ-FTS-026 | `db.py`, `stats.py`, `disqualified/report.py` |
| REQ-FTS-027 | `stats.py` |
| REQ-FTS-028 | `stats.py`, `contracts/link.py` |
| REQ-FTS-029 | `disqualified/report.py` |
| REQ-FTS-030 | `scripts/refresh_tenders.sh` |
| REQ-FTS-031 | `scripts/refresh_tenders.sh` |
| REQ-FTS-032 | `tenders/merge.py`, `tenders/load.py` |
| REQ-FTS-033 | `tenders/merge.py` |
| REQ-FTS-034 | `tenders/parse.py`, `db.py` |
| REQ-FTS-035 | `disqualified/report.py` |
| REQ-NFR-007 | `tenders/load.py`, `contracts/link.py`, `scripts/serve_awards.py`, `scripts/measure_contracts.py` |

Changes to earlier features (requirements section 6):

| Change | Components |
|---|---|
| `load_runs` columns (feature 001) | `db.py` |
| `source`, `related_lots`, key by source, per-source stats (feature 002) | `db.py`, `contracts/load.py`, `contracts/link.py`, `stats.py` |
| Source per contract and CSV column (feature 003) | `disqualified/report.py` |

## 7. Risks
| Risk | Mitigation |
|---|---|
| A removed republication is not restored if the award that replaced it later changes content, so load order can matter (ADR-0007) | Re-loading the older date range restores it; the report warns that notices can be corrected |
| Republication matching is a heuristic: two real, identical call-offs in different releases are kept once | Owner's Gate 1 decision; counted in `republished_awards` and the printed line |
| A real `links.next` on another host or port fails every multi-page load, and a one-day real sample is probably one page | Before release, run `refresh_tenders.sh` over a week (2 pages seen) |
| Real shapes differ from fixtures | Tolerant parsing; `@realdata` invariants (date, value and postcode shares) |
| A missed `source` condition lets one service overwrite the other | Key rule in section 3; unit and acceptance tests with the same `ocid` and award id |
| First migration of a real database; six `ALTER`s are not one transaction | Each is additive and repeatable, so a re-run completes it |
| Rollback to the previous image after loading tenders (section 5) | Do not run old `load contracts` on an upgraded database; Find a Tender data can be reloaded |
| `updatedFrom` is by update time, so a range also returns old notices edited in it | Idempotent, rank-based replacement |
| A change to the shared loader breaks Contracts Finder | Signature unchanged; existing tests and scenarios must pass unchanged |
| Suppliers can be sole traders (personal data) | As feature 002: only listed fields stored, output is counts only |

## 8. Project scripts
| Script | Purpose | Usage | New? |
|---|---|---|---|
| `scripts/factory_cmd.py` | Unit, lint, acceptance and real-data checks | `python3 scripts/factory_cmd.py unit\|lint\|cucumber\|realdata` | existing |
| `scripts/refresh_tenders.sh` | Real-data tenders run on the owner's machine: load the range, then stats (4.8) | `bash scripts/refresh_tenders.sh 2026-12-01 2026-12-07` | new |
| `scripts/serve_awards.py` | **Change:** also answer `/api/1.0/ocdsReleasePackages` (the format follows the requested path) with Find a Tender releases: one award and one contract each, 100 to a page, relative `links.next`, a distinct `ocid` each (so no republications). Suppliers in five equal parts: the existing four, and an id with no scheme of number shape that no company has | `python3 scripts/serve_awards.py --awards 10000 [--companies 5500000] [--port 8000]` | existing, changes |
| `scripts/measure_contracts.py` | **Change:** `--feed contracts\|tenders` (default `contracts`) for REQ-NFR-007, same limits; with `tenders` it runs `load tenders` and also prints `awards republished` | `python3 scripts/measure_contracts.py --db data/synthetic/links.duckdb --feed tenders [--awards 10000]` | existing, changes |
| `scripts/make_snapshot.py` | Synthetic company snapshot for the measurement | as in `docs/scripts.md` | existing |

Each new or changed script has unit tests and an up-to-date row in
`docs/scripts.md`. `scripts/refresh_companies.sh` already re-links both sources.

## 9. ADRs
- [ADR-0007](../../docs/architecture/adr/0007-contract-awards-from-several-sources.md):
  one set of contract tables keyed by source, and destructive removal of exact
  republications. Supersedes ADR-0005.
