SPEC GAP: T14's `Files:` list leaves out files that `design.md` requires changing, so the planner needs to widen it (REQ-CH-001, 016, 021, 030).

I stopped T14 without changing or committing anything. Its "Done when" says repairs are counted in `load_runs` and `links stats`, and that can't be done within its four files. Nothing in `src/` handles `repaired_rows` yet, and the other open task, T15, only covers step definitions.

| File to add | What the design needs there | Its tests |
|---|---|---|
| `src/links/db.py` | `load_runs.repaired_rows BIGINT DEFAULT 0` (section 3, REQ-CH-001) | `tests/test_db.py` |
| `src/links/stats.py` | the `Repaired rows: <count>` line (4.4, REQ-CH-021) | `tests/test_stats.py` |
| `src/links/__main__.py` | `load_companies` returns three values, and the output gains `, <r> repaired` (4.1) | `tests/test_cli.py` |
| `src/links/companies/snapshot.py` | `prepare_csv` and `require_columns` replace `open_csv` and `read_header` (section 2) | `tests/test_snapshot.py` |
| `scripts/measure_load.py` | accept the `, <r> repaired` suffix and print `rows repaired: <r>` (section 8, "must change") | `tests/test_measure_load.py` |

**Suggested fix:** add these ten files to T14's `Files:` list, alongside the four it already has. T15 only touches `specs/steps/load_steps.py`, so the two tasks still wouldn't overlap. The design itself looks complete for this, so only `tasks.md` needs to change.

**Report**
- **Task:** T14, stopped
- **Files changed:** none
- **Tests added:** none
- **Unit, lint and typecheck:** not run, as there is no code change
- **Commit SHA:** none
- **Phase summary:** not filled in, because I found no P4 summary file for T14 in this worktree
