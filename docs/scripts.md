# Project scripts

Every repeatable operation in this project is a script, listed here
(REQ-SCR-009). Agents and people check this catalog before doing anything by
hand, and use the script if one exists. Add a row whenever you add a script;
the spec lint checks that every path exists (CAT001).

| Script | Purpose | Usage |
|---|---|---|
| `deploy/env.sh` | Environment for the batch CLI image: deploy (pull), health, test command, rollback, mark the last good image | `bash deploy/env.sh deploy\|health\|ensure\|cmd\|rollback\|mark-good` (needs the FACTORY_* variables from `scripts/dspec.py run`) |
| `scripts/factory_cmd.py` | Run a project command from `.claude/factory.json` | `python3 scripts/factory_cmd.py unit\|lint\|typecheck\|cucumber` |
| `scripts/make_snapshot.py` | Write a synthetic company snapshot (invented names, numbers `T0000001` up, real header layout) as CSV or zip, streaming, repeatable | `python3 scripts/make_snapshot.py --rows 5500000 --out data/synthetic/BasicCompanyDataAsOneFile-2026-01-01.zip` |
| `scripts/measure_load.py` | Load a snapshot into a new temporary database beside it; print rows, seconds and peak resident memory only; exit 1 if the load fails, takes 600 s or more, or reaches 4 GB (Linux) | `python3 scripts/measure_load.py --file PATH` |
| `scripts/serve_awards.py` | Local fixture award service: synthetic awards in pages of 100, as the Contracts Finder search or (on `/api/1.0/ocdsReleasePackages`) Find a Tender releases, whose suppliers come from `make_snapshot.py` companies (every link method and unmatched; Find a Tender also an unknown id with no scheme); prints the base URL and serves until Ctrl-C | `python3 scripts/serve_awards.py --awards 10000 [--companies 5500000] [--port 8000]` |
| `scripts/measure_contracts.py` | Load served awards into a temporary copy of a database with synthetic companies loaded; print counts, seconds and peak resident memory only; exit 1 if the load fails, takes 120 s or more, or reaches 4 GB (Linux) | `python3 scripts/measure_contracts.py --db data/synthetic/links.duckdb [--awards 10000]` |
| `scripts/refresh_companies.sh` | Monthly real-data run on the owner's machine: download, load the newest zip in the raw directory, re-link suppliers, show stats; stops at the first failure; honours `LINKS_DB`, `LINKS_DATA` | `bash scripts/refresh_companies.sh` |
| `scripts/refresh_contracts.sh` | Real-data contracts run on the owner's machine: load the awards published in the date range, show stats; stops at the first failure; exit 2 with a usage line unless given two arguments; honours `LINKS_DB` | `bash scripts/refresh_contracts.sh 2026-12-01 2026-12-31` |
| `scripts/refresh_tenders.sh` | Real-data Find a Tender run on the owner's machine: load the awards of the date range, show stats; stops at the first failure; exit 2 with a usage line unless given two arguments; honours `LINKS_DB` | `bash scripts/refresh_tenders.sh 2026-12-01 2026-12-07` |
| `scripts/refresh_disqualified.sh` | Real-data disqualification run on the owner's machine: load officers, load disqualifications, write the report, show stats; stops at the first failure; exit 2 with a usage line for more than one argument; needs `COMPANIES_HOUSE_API_KEY`; honours `LINKS_DB`, `LINKS_DATA` | `bash scripts/refresh_disqualified.sh [OUT_DIR]` (default `reports`) |
| `scripts/check_rate_limit.py` | Manual check of REQ-DISQ-007: run `load officers` on a temporary database of linked companies against its own fixture server; print the requests, the most in any 300 s and the overlap count only; exit 1 on a breach or a failed load. Takes over 5 minutes at the default | `python3 scripts/check_rate_limit.py [--companies 700]` |
| `scripts/measure_disqualified.py` | REQ-NFR-004: run both disqualification loads from a warm synthetic cache (10,000 linked companies, dummy key, no requests) in a temporary directory under `data/`; print counts, seconds and peak resident memory only; exit 1 if a load fails, the two take 300 s or more in total, or memory reaches 4 GB (Linux) | `python3 scripts/measure_disqualified.py [--officers 100000]` |
