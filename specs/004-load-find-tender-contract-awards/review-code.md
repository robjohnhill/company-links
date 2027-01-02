# Code review: 004-load-find-tender-contract-awards

## Attempt 1

Scope: `main...13ac523`, all of `src/`, `scripts/`, `docs/` and `tests/`. `specs/steps/` belongs to the test review (P7)
and was only checked for files outside the task lists.

Checks run:
- Unit tests: 487/487 pass.
- Acceptance suite (`cucumber` command): 324 scenarios pass, 0 fail, 8 skipped by tag.
- Lint and `factory_conformance.py`: clean.
- `spec_lint.py`: **3 problems** (first finding).
- Not run: the `@realdata` scenario (`phases/run-log.txt` records 1/1) and the two `@manual` scenarios (REQ-FTS-030,
  REQ-NFR-007).

Findings:

- BLOCKING: `specs/001-load-companies-house-basic-company/requirements.md:8` (REQ-CH-001, REQ-SPEC-010): this branch
  replaced `revised: 2026-12-23 by 002-load-contracts-finder-contract-awards` with `revised: 2027-01-02 by 004-...`.
  `revised_requirements` (`scripts/factory_lib.py:268`) uses that line to resolve feature 002's references to feature
  001, so they no longer resolve. `python3 scripts/spec_lint.py` now reports REQ004 at
  `specs/002-load-contracts-finder-contract-awards/tasks.md:18` and REQ003 at lines 57 and 113 of that file. The
  `spec-lint` job of `.github/workflows/factory-pr.yml:28` runs the same command, so the PR would fail. Suggested: name
  both features on the line, e.g. `revised: 2027-01-02 by 004-load-find-tender-contract-awards, 2026-12-23 by
  002-load-contracts-finder-contract-awards` (the lookup is a substring match), then run `spec_lint.py` with no
  arguments. This is a spec edit (analyst). No source change is needed.
- NON-BLOCKING: `src/links/tenders/merge.py:62` (REQ-FTS-032): differs from the wording of design 4.4 step 3 in one rare
  case. The design compares each copy only with the highest-ranked copy of its group. The code compares it with every
  higher-ranked copy. If release `rel-1` is used again at a later date, with another release between the two, the code
  also removes the oldest copy and the design text would keep it. The code is what REQ-FTS-032 asks for, and
  `tests/test_tenders_merge.py` (`test_release_id_used_again_at_a_later_date`) fixes it. No interface or data model
  differs, so this is not counted as design drift. Suggested: correct the design text.
- NON-BLOCKING: `scripts/measure_contracts.py:58` (REQ-NFR-007): no measurement of the 2 minute and 4 GB limits is
  recorded for this feature, and this review did not get one (loading the synthetic companies needed an approval that
  was not available). The linking SQL changed for both sources. Suggested: run the script with `--feed tenders` on a
  5.5 million company database before release and record the figures.
- NON-BLOCKING: `src/links/tenders/load.py:28` (REQ-FTS-016): the column type maps, `_utc_now`, the key-table deletes and
  the transaction with its `load_runs` insert largely repeat `src/links/contracts/load.py:23`. A column added to one
  loader can be missed in the other. Suggested: share the type maps and the run record when either file next changes.
- NON-BLOCKING: `specs/steps/contracts_link_steps.py:241` and `:276` (REQ-FTS-022): changed by T18 (`d1b76f8`) and T16
  (`b620866`), but in neither task's `Files:` list. Both edits are small and adapt shared steps. They merged cleanly.
- NON-BLOCKING: `README.md:15` and `CLAUDE.md:4` (REQ-FTS-001): both still name Contracts Finder as the only source of
  awards.

No other defects found:
- **Requests:** the paging and retry code moved to `loaders/ocds.py` with its rules and messages unchanged, and
  `tests/test_contracts_finder.py` passes unmodified. The origin check, repeated-page check, no redirects and fixed error
  texts apply to both services (REQ-FTS-003 to 007, 021).
- **Parsing:** dates and values come only from the award's own contracts, and a partial sum is never stored. Only the
  extracted postcode is kept from a street address, and no contact point is read (REQ-FTS-012 to 018, 034).
- **Merge and load:** rank, unsuccessful and republication rules hold in every load order tested. Deletes are limited to
  `Find a Tender`, and Contracts Finder deletes to their own source. The database is closed while fetching, and the write
  is one transaction that rolls back on any exception (REQ-FTS-007, 009 to 011, 015, 019, 020, 032, 033).
- **Linking:** one link per supplier row with its source. The unlabelled-number rule needs an equal non-empty name, no
  scheme and a Find a Tender row (REQ-FTS-022 to 024).
- **Existing databases:** additive columns in the designed order. Stats and the report read an unmigrated database
  without changing it (REQ-FTS-025, 026).
- **Stats, report and CLI:** output lines, the CSV column and both notes match design 4.1, 4.6 and 4.7 (REQ-FTS-008, 020,
  027 to 029, 035).
- **Security:** values from releases reach SQL only as parameters. SQL text is built only from fixed names.
- **Design drift:** none in components, tables, signatures or output lines.
- **Traceability and files:** every task commit cites REQ-IDs, and every dev task stays within its `Files:` list.
- **Unit tests:** all 12 dev tasks have unit tests that check behaviour.
- **Script-first (REQ-SCR-012):** the new script and the two changed ones exist, are tested and have current rows in
  `docs/scripts.md`.

VERDICT: FAIL

## Attempt 2

Scope: `main...cd3b60e`, all of `src/`, `scripts/`, `docs/` and `tests/`, read again in full. Since attempt 1 the only
change outside the review and log files is a test in `tests/test_contracts_link.py` (`2822d17`).

Checks run:
- Unit tests: 487/487 pass.
- Acceptance suite (`cucumber` command): 324 scenarios pass, 0 fail, 8 skipped by tag.
- Lint and `factory_conformance.py`: clean.
- `spec_lint.py`: exit 1, **the same 3 problems as in attempt 1**.
- Not run: the `@realdata` scenario, the two `@manual` scenarios (REQ-FTS-030, REQ-NFR-007), and a trial of the fix
  below in a scratch copy (it needed an approval that was not available).

Findings:

- BLOCKING: `specs/001-load-companies-house-basic-company/requirements.md:8` (REQ-CH-001, REQ-SPEC-010): **not fixed
  since attempt 1.** The line still names only feature 004, so feature 002's references to feature 001 do not resolve.
  `spec_lint.py` reports REQ004 at `specs/002-load-contracts-finder-contract-awards/tasks.md:18` and REQ003 at lines 57
  and 113 of that file. `.github/workflows/factory-pr.yml:28` runs the same command, so the PR check would fail.
  - Needed: change the line to `revised: 2027-01-02 by 004-load-find-tender-contract-awards, 2026-12-23 by
    002-load-contracts-finder-contract-awards`, on one line, then run `python3 scripts/spec_lint.py` with no arguments
    and expect exit 0. From reading `scripts/factory_lib.py:276` (a substring match on the feature name), this should
    resolve both features; it was not tried.
  - Who: the P6 fix was given to the `developer` agent, and `.claude/factory.json` denies that role `specs/**`. That
    probably explains why nothing changed. The `analyst` role may edit this file. Another developer run is likely to
    leave it unfixed again, and attempt 3 is the last one allowed (`max_review_attempts`).
- NON-BLOCKING: `src/links/tenders/merge.py:76` (REQ-FTS-032): still differs from the wording of design 4.4 step 3 when
  a release id is used again at a later date. The code is what REQ-FTS-032 asks for, so the design text should be
  corrected (see attempt 1).
- NON-BLOCKING: `scripts/measure_contracts.py:58` (REQ-NFR-007): still no recorded measurement of the 2 minute and 4 GB
  limits. Suggested: run it with `--feed tenders` on a 5.5 million company database before release.
- NON-BLOCKING: `src/links/tenders/load.py:28` (REQ-FTS-016): the column type maps and the transaction with its
  `load_runs` insert still largely repeat `src/links/contracts/load.py:23`.
- NON-BLOCKING: `specs/steps/contracts_link_steps.py:241` and `:276` (REQ-FTS-022): changed by T18 and T16, but in
  neither task's `Files:` list. Small and harmless.
- NON-BLOCKING: `README.md:15` and `CLAUDE.md:4` (REQ-FTS-001): both still name Contracts Finder as the only source of
  awards.

The new test (REQ-FTS-023, REQ-FTS-024): `tests/test_contracts_link.py:202` adds a supplier with the name of the company
that owns the number, which makes that company a candidate. By reading, `S1` to `S3` would now link wrongly if the name
condition were removed from `src/links/contracts/link.py`, so the test covers the gap found in P7. That fault was not
injected here.

No other defects found. The source is unchanged since attempt 1, and the second reading confirmed its conclusions: the
behaviour meets the REQ-IDs, there is no design drift in components, data model or interfaces, all 12 dev tasks have
unit tests of behaviour, and the scripts and their `docs/scripts.md` rows are in order (REQ-SCR-012).

VERDICT: FAIL

## Attempt 3

Scope: `main...4164fca`: all of `src/`, `scripts/` and `docs/scripts.md` read again; `tests/` checked by test name and
by running it. No file in `src/`, `scripts/`, `docs/`, `tests/` or `specs/steps/` has changed since attempt 2 (the last
such commit is `2822d17`). The fix commit `8bfe704` holds only review and log files.

Checks run:
- Unit tests: 487/487 pass.
- Acceptance suite (`cucumber` command): 324 scenarios pass, 0 fail, 8 skipped by tag.
- Lint and `factory_conformance.py`: clean.
- `spec_lint.py`: exit 1, **the same 3 problems as in attempts 1 and 2**.
- Not run: the `@realdata` scenario (`phases/run-log.txt` records 1/1) and the two `@manual` scenarios (REQ-FTS-030,
  REQ-NFR-007).

Findings:

- BLOCKING: `specs/001-load-companies-house-basic-company/requirements.md:8` (REQ-CH-001, REQ-SPEC-010): **still not
  fixed.** This branch replaced feature 002 with feature 004 on the `revised:` line, so feature 002's references to
  feature 001 do not resolve. `spec_lint.py` reports REQ004 at
  `specs/002-load-contracts-finder-contract-awards/tasks.md:18` and REQ003 at lines 57 and 113 of that file.
  `.github/workflows/factory-pr.yml:28` runs the same command, so the PR check would fail.
  - Needed, this one line: `revised: 2027-01-02 by 004-load-find-tender-contract-awards, 2026-12-23 by
    002-load-contracts-finder-contract-awards` (on a single line in the file).
  - Now tried: with that line substituted in memory, `spec_lint.py` reports `spec lint: clean` and exits 0. No file was
    changed.
  - Who: the `analyst` role or the owner. `.claude/factory.json` denies `specs/**` to the `developer` role, which was
    given this fix twice and changed nothing. This was the last attempt allowed (`max_review_attempts` is 3), so the
    edit has to be made outside the normal fix loop.
- NON-BLOCKING: `src/links/tenders/merge.py:76` (REQ-FTS-032): differs from the wording of design 4.4 step 3 when a
  release id is used again at a later date. The code is what REQ-FTS-032 asks for; correct the design text.
- NON-BLOCKING: `scripts/measure_contracts.py:58` (REQ-NFR-007): still no recorded measurement of the 2 minute and 4 GB
  limits. Run it with `--feed tenders` on a 5.5 million company database before release.
- NON-BLOCKING: `src/links/tenders/load.py:28` (REQ-FTS-016): the column type maps and the transaction with its
  `load_runs` insert largely repeat `src/links/contracts/load.py:23`.
- NON-BLOCKING: `specs/steps/contracts_link_steps.py:241` and `:276` (REQ-FTS-022): changed by T18 and T16, but in
  neither task's `Files:` list. Small and harmless.
- NON-BLOCKING: `README.md:15` and `CLAUDE.md:4` (REQ-FTS-001): both still name Contracts Finder as the only source of
  awards.

No other defects found. The code meets the REQ-IDs, with no design drift in components, data model or interfaces. All 12
dev tasks have unit tests of behaviour, and the scripts and their `docs/scripts.md` rows are in order (REQ-SCR-012). The
blocking line is the only thing between this feature and a PASS.

VERDICT: FAIL

## Attempt 4

Scope: `main...7a283c4`. Read again: all of the `src/`, `scripts/` and `docs/scripts.md` changes, and the tests for merge,
load, linking, schema, stats and report. Since attempt 3 the only change outside review and log files is the `revised:`
line of feature 001 (`7a283c4`).

Checks run:
- Unit tests: 487/487 pass.
- Acceptance suite (`cucumber` command): 324 scenarios pass, 0 fail, 8 skipped by tag.
- Lint and `factory_conformance.py`: clean.
- `spec_lint.py`: **clean** (3 problems in attempts 1 to 3).
- Not run: the `@realdata` scenario and the two `@manual` scenarios (REQ-FTS-030, REQ-NFR-007).

Blocking finding of attempts 1 to 3: **fixed.**
`specs/001-load-companies-house-basic-company/requirements.md:8` (REQ-CH-001, REQ-SPEC-010) now names both features 004
and 002, and feature 002's references to feature 001 resolve.

Findings, all carried over:

- NON-BLOCKING: `scripts/measure_contracts.py:58` (REQ-NFR-007): no measurement of the 2 minute and 4 GB limits is
  recorded for this feature. Run it with `--feed tenders` on a 5.5 million company database before release.
- NON-BLOCKING: `src/links/tenders/merge.py:76` (REQ-FTS-032): differs from the wording of design 4.4 step 3 when a
  release id is used again at a later date. The code is what REQ-FTS-032 asks for; correct the design text.
- NON-BLOCKING: `src/links/tenders/load.py:28` (REQ-FTS-016): the column type maps and the transaction with its
  `load_runs` insert largely repeat `src/links/contracts/load.py:23`.
- NON-BLOCKING: `specs/steps/contracts_link_steps.py:241` and `:276` (REQ-FTS-022): changed by T18 and T16, but in
  neither task's `Files:` list. Small and harmless.
- NON-BLOCKING: `README.md:15` and `CLAUDE.md:4` (REQ-FTS-001): both still name Contracts Finder as the only source of
  awards.

No other defects found. The code meets the REQ-IDs, with no design drift in components, data model or interfaces. Every
task commit cites REQ-IDs, all 12 dev tasks have unit tests of behaviour, and the scripts and their `docs/scripts.md`
rows are in order (REQ-SCR-012).

VERDICT: PASS
