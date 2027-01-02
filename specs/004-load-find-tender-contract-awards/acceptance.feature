# id: 004-load-find-tender-contract-awards
# title: Load Find a Tender contract awards as a second contract source: Acceptance scenarios
# status: draft
# owner:
# approved_by:
# supersedes:

# Rules:
# - At least one scenario per functional REQ-ID, tagged @REQ-<AREA>-<NNN>.
# - Tag production-critical, side-effect-safe scenarios @smoke (they run in production, P15).
# - Tag scenarios that cannot be automated @manual (excluded from CI runs).
# - A feature that reads external data has a @realdata scenario on a small real sample
#   (counts and invariants only), tagged @needs:<ENV_VAR> for each variable it needs.
#   The cucumber command excludes @realdata; the realdata command runs it (REQ-RDC-002).
# - Describe behaviour through the interfaces in design.md, never internal code.

Feature: Load Find a Tender contract awards as a second contract source

  @REQ-XXX-001
  Scenario: <behaviour in one line>
    Given <context>
    When <action>
    Then <observable outcome>
