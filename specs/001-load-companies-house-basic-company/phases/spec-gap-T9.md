---
phase: P4
name: Spec gap T9
scope: feature 001-load-companies-house-basic-company
owner: developer
result: FAIL
started: 2026-12-23T21:23:17Z
finished: 2026-12-23T21:24:58Z
input: 
gate: 
link: 
---
## Summary
T9 stopped and reported a SPEC GAP, with no code change or commit.

## Metrics
- none

## Issues and follow-ups
The report as saved is below; its beginning is cut off.

s stored:** on the real 55-column layout, a row with an unquoted comma in the company name shifts every value one column to the right. If its last column is empty, the row is accepted. In my test it gave the name `INVENTED` and the company number `WIDGET`.
- **Acceptance tests won't catch it:** their surplus field is not empty, and DuckDB correctly rejects that.
- **Second mismatch:** DuckDB accepts a space after a closing quote (`"B" ,`), while `diagnose.first_bad_row` calls it `malformed quoting`. The design doesn't say which is right.

The other bad rows I tried were all rejected, with the same line number as `first_bad_row`: too few fields, non-empty surplus fields, cut-off quotes, text after a closing quote and invalid UTF-8.

## Options for the design revision

| Option | Result |
|---|---|
| **Always run `first_bad_row` as well as the strict `read_csv` (recommended)** | Catches both mismatches. It took 3.5 s for 400,000 rows, so roughly 50 s for 5.5 million against the 10-minute limit. |
| Python check of field counts only | Catches surplus fields. It took 1.9 s for 400,000 rows, so roughly 26 s for 5.5 million. |
| Extra DuckDB column with `null_padding` | Not usable. In parallel it rejects valid multi-line fields; in serial it silently drops a row cut off inside quotes. |

Either Python option means changing the "no row-by-row Python on a successful load" rule in design section 1 and ADR-0001. That is why I didn't add one myself.

The revision should also:
- say whether a space after a closing quote is malformed;
- add an acceptance example for an empty surplus field.

With the recommended option, no other module's interface changes and T9 can go ahead as planned.

## Report
- **Task:** T9, stopped
- **Files changed:** none; my test scripts are outside the repo
- **Tests added:** none
- **Unit, lint and typecheck:** not run, as there is no code change
- **Commit:** none
- **Phase summary:** not filled in, because there is no P4 summary file in this worktree
