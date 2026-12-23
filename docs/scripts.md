# Project scripts

Every repeatable operation in this project is a script, listed here
(REQ-SCR-009). Agents and people check this catalog before doing anything by
hand, and use the script if one exists. Add a row whenever you add a script;
the spec lint checks that every path exists (CAT001).

| Script | Purpose | Usage |
|---|---|---|
| `deploy/env.sh` | Environment for the batch CLI image: deploy (pull), health, test command, rollback, mark the last good image | `bash deploy/env.sh deploy\|health\|ensure\|cmd\|rollback\|mark-good` (needs the FACTORY_* variables from `scripts/dspec.py run`) |
| `scripts/factory_cmd.py` | Run a project command from `.claude/factory.json` | `python3 scripts/factory_cmd.py unit\|lint\|typecheck\|cucumber` |
