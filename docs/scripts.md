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
| `scripts/refresh_companies.sh` | Monthly real-data run on the owner's machine: download, load the newest zip in the raw directory, show stats; honours `LINKS_DB`, `LINKS_DATA` | `bash scripts/refresh_companies.sh` |
