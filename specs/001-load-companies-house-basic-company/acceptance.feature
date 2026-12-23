# id: 001-load-companies-house-basic-company
# title: Load Companies House basic company data into DuckDB: Acceptance scenarios
# status: draft
# owner:
# approved_by:
# supersedes:

# Rules:
# - At least one scenario per functional REQ-ID, tagged @REQ-<AREA>-<NNN>.
# - Tag production-critical, side-effect-safe scenarios @smoke (they run in production, P15).
# - Tag scenarios that cannot be automated @manual (excluded from CI runs).
# - Describe behaviour through the interfaces in design.md, never internal code.

Feature: Load Companies House basic company data into DuckDB

  @REQ-XXX-001
  Scenario: <behaviour in one line>
    Given <context>
    When <action>
    Then <observable outcome>
