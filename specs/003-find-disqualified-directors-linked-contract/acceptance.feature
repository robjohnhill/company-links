# id: 003-find-disqualified-directors-linked-contract
# title: Find disqualified directors linked to contract-winning companies: Acceptance scenarios
# status: approved
# owner:
# approved_by: Robert Hill
# supersedes:
# revised: 2027-01-02 by 004-load-find-tender-contract-awards

# All data is synthetic, except in the @realdata scenario described at the end of
# this header. The "fixture API" is a local HTTP server that serves
# officer lists, disqualified officer searches and disqualification details
# shaped like the Companies House public data API, and records every request.
# Both loads are always run with --base-url set to it and with
# COMPANIES_HOUSE_API_KEY set to the invented key "test-key-0000".
# "Linked companies" are set up by loading a synthetic company snapshot and
# contract awards with the commands of features 001 and 002.
# "The fixture case" means: linked companies TS000001 and TS000002, each with
# contracts; current director "SAMPLE, Alex Quinn" born 3/1970 at TS000001,
# appointed 2020-01-01; and a disqualified officer "Alex Quinn SAMPLE" born
# 1970-03-15, disqualified from 2025-01-01 until 2030-01-01.
#
# The @realdata scenario calls the real Contracts Finder service and the real
# Companies House API, so neither load is given --base-url and the key is the
# real one. "The real sample" means: the awards of one fixed past period of 7
# days, and a stand-in company snapshot, with invented company names, holding the
# first 20 distinct values of contract_suppliers.coh_number (in ascending order)
# that are 8 digits, or 2 letters and 6 digits. The snapshot bounds the linked
# companies, which keeps the run to about 15 minutes within the rate limit.
# Everything stays in the scenario's temporary folder. Its steps and failure
# messages give counts only, never a name, date of birth, company number,
# officer ID or the key, and never echo command output or file content.

Feature: Find disqualified directors linked to contract-winning companies

  @smoke @REQ-DISQ-001
  Scenario: Initialising creates the officer and disqualification tables
    When I run "links db init"
    Then the exit code is 0
    And the table "officers" has the columns "company_number, officer_id, name, officer_role, appointed_on, birth_month, birth_year, name_key, fetched_at"
    And the table "disqualified_officers" has the columns "officer_id, name, birth_month, birth_year, name_key, fetched_at"
    And the table "disqualifications" has the columns "officer_id, position, case_identifier, disqualified_from, disqualified_until, disqualified_until_unreadable, company_names"
    And the table "permissions_to_act" has the columns "officer_id, company_name, granted_on, expires_on, court_name"
    And the table "disqualification_matches" has the columns "company_number, appointment_officer_id, officer_role, appointed_on, disqualified_officer_id, position, name_key, birth_month, birth_year, method, status"

  @smoke @REQ-DISQ-002 @REQ-DISQ-006 @REQ-DISQ-015 @REQ-DISQ-017 @REQ-DISQ-019 @REQ-DISQ-028
  Scenario: Officers of linked companies are loaded
    Given the fixture case and a company TS000003 with no contracts
    When I load officers
    Then the exit code is 0
    And the fixture API received officer requests for TS000001 and TS000002 only, with items_per_page 100
    And every request used HTTP Basic with user "test-key-0000" and an empty password
    And the "officers" row for TS000001 has its officer_id, officer_role "director", appointed_on 2020-01-01, birth_month 3, birth_year 1970 and name_key "ALEX QUINN SAMPLE"
    And the output is the line "loaded 1 officers for 2 companies, not found 0"
    And the latest "load_runs" row has feed "officers", rows 1, today's snapshot_date and both times

  @REQ-DISQ-016 @REQ-DISQ-017
  Scenario: All pages are read and only current officers other than secretaries are kept
    Given a linked company with 150 officers, among them 20 resigned and 5 current secretaries
    When I load officers
    Then the fixture API received requests with start_index 0 and 100
    And "officers" has 125 rows

  @REQ-DISQ-017 @REQ-DISQ-029
  Scenario: Reloading officers replaces the earlier rows and matches
    Given the fixture case with both loads run
    And "disqualification_matches" has 1 row
    And the fixture API now lists the director as resigned
    When I load officers with --max-age 0
    Then "officers" has 0 rows
    And "disqualification_matches" has 0 rows

  @REQ-DISQ-055 @REQ-DISQ-028 @REQ-DISQ-062
  Scenario Outline: An officer with an unreadable resignation date is not current
    Given the fixture case where the director has resigned_on "<value>"
    When both loads are run
    Then "officers" has 0 rows
    And "disqualification_matches" has 0 rows
    And the "load_runs" row with feed "officers" has rejected_rows 1
    When I run "links stats"
    Then the output has the line "Unreadable dates: 1"

    Examples:
      | value      |
      | not-a-date |
      | 2024-13-45 |

  @REQ-DISQ-056 @REQ-DISQ-031 @REQ-DISQ-060
  Scenario: An unreadable disqualification end date is open-ended and labelled
    Given the fixture case with disqualification from "2015-01-01" until "not-a-date"
    When both loads are run and the report is written
    Then the match has status "appointment overlaps disqualification period: verify"
    And "disqualifications" has a null disqualified_until and disqualified_until_unreadable true
    And "reports/disqualified.md" contains "end date unreadable: verify"
    And every CSV row has disqualified_until "end date unreadable: verify"

  @REQ-DISQ-018
  Scenario: A company the API does not know is counted and skipped
    Given the fixture case where the officer list of TS000002 answers HTTP 404
    When I load officers
    Then the exit code is 0
    And the output is the line "loaded 1 officers for 1 companies, not found 1"

  @smoke @REQ-DISQ-020 @REQ-DISQ-023 @REQ-DISQ-025 @REQ-DISQ-027 @REQ-DISQ-028 @REQ-DISQ-029
  Scenario: Disqualifications are searched, stored and matched
    Given the fixture case with officers loaded
    When I load disqualifications
    Then the exit code is 0
    And the fixture API received one search, with q "ALEX QUINN SAMPLE" and items_per_page 100
    And "disqualified_officers" has 1 row with birth_month 3 and birth_year 1970
    And "disqualifications" has 1 row from 2025-01-01 until 2030-01-01
    And "disqualification_matches" has 1 row with method "name_birth_month_year" and status "appointment overlaps disqualification period: verify"
    And the output is the line "searched 1 names, found 1 disqualified officers, possible matches 1, truncated searches 0, not found 0"
    And the latest "load_runs" row has feed "disqualifications" and rows 1

  @REQ-DISQ-020
  Scenario: Each distinct officer name is searched once
    Given current officers "SAMPLE, Alex Quinn" at two linked companies, "EXAMPLE-TEST, Jo, Dr" born 4/1980, and one officer with no date of birth
    And officers are loaded
    When I load disqualifications
    Then the fixture API received exactly 2 searches, with q "ALEX QUINN SAMPLE" and "JO EXAMPLE TEST"

  @REQ-DISQ-021 @REQ-DISQ-022
  Scenario Outline: Searches are read up to five pages
    Given officers loaded and a fixture API whose search has <results> results
    When I load disqualifications
    Then the fixture API received <pages> search requests
    And the output contains "truncated searches <truncated>"

    Examples:
      | results | pages | truncated |
      | 150     | 2     | 0         |
      | 500     | 5     | 0         |
      | 501     | 5     | 1         |

  @REQ-DISQ-023 @REQ-DISQ-024
  Scenario Outline: Details are fetched only for likely candidates
    Given the fixture case with officers loaded
    And the search returns a <kind> result with date_of_birth <dob>
    When I load disqualifications
    Then the number of detail requests is <requests>

    Examples:
      | kind      | dob        | requests |
      | natural   | 1970-03-15 | 1        |
      | natural   | missing    | 1        |
      | natural   | 1971-03-15 | 0        |
      | corporate | 1970-03-15 | 0        |

  @REQ-DISQ-025 @REQ-DISQ-029 @REQ-DISQ-030
  Scenario Outline: A match needs the same full name and birth month and year
    Given the fixture case with officers loaded
    And the disqualified officer's details have name "<name>" and date_of_birth "<dob>"
    When I load disqualifications
    Then "disqualification_matches" has <rows> rows
    And "disqualified_officers" has <rows> rows

    Examples:
      | name                    | dob        | rows |
      | Alex Quinn Sample       | 1970-03-01 | 1    |
      | Alex Sample             | 1970-03-15 | 0    |
      | Alex Quinn Sample       | 1970-04-15 | 0    |
      | Alex Quinn Sample       | 1971-03-15 | 0    |
      | Alex Quinn Sample       |            | 0    |

  @REQ-DISQ-026
  Scenario: A disqualified officer whose details are not found is counted
    Given the fixture case with officers loaded and details that answer HTTP 404
    When I load disqualifications
    Then the exit code is 0
    And the output contains "not found 1"

  @REQ-DISQ-031 @REQ-DISQ-033 @REQ-DISQ-034
  Scenario Outline: A match is flagged when the appointment overlaps the disqualification
    Given a possible match appointed on "<appointed>" with disqualification from "<from>" until "<until>"
    When both loads are run
    Then the match has status "<status>"

    # An empty cell means the field is missing.
    Examples:
      | appointed  | from       | until      | status                                                |
      | 2020-01-01 | 2025-01-01 | 2030-01-01 | appointment overlaps disqualification period: verify |
      | 2020-01-01 | 2015-01-01 | 2020-01-01 | appointment overlaps disqualification period: verify |
      | 2020-01-01 | 2015-01-01 | 2019-12-31 | no overlap                                            |
      | 2020-01-01 | 2015-01-01 |            | appointment overlaps disqualification period: verify |
      |            | 2015-01-01 | 2018-01-01 | appointment overlaps disqualification period: verify |
      | 2020-01-01 | 2099-01-01 | 2105-01-01 | no overlap                                            |
      | 2020-01-01 |            | 2030-01-01 | start date unknown: verify                            |

  @REQ-DISQ-032 @REQ-DISQ-025
  Scenario Outline: Permission to act removes the lead only when it covers the whole overlap
    Given the fixture case with a permission to act for "<company>" granted on "<granted>" expiring on "<expires>"
    When both loads are run
    Then the match has status "<status>"

    # "same company" is TS000001's name written with "Limited" for "LTD".
    Examples:
      | company       | granted    | expires    | status                                                |
      | same company  | 2025-01-01 | 2030-01-01 | permission to act granted                             |
      | same company  | 2026-01-01 | 2030-01-01 | appointment overlaps disqualification period: verify |
      | same company  | 2025-01-01 |            | appointment overlaps disqualification period: verify |
      | other company | 2025-01-01 | 2030-01-01 | appointment overlaps disqualification period: verify |

  @REQ-DISQ-050 @REQ-DISQ-051 @REQ-DISQ-052 @REQ-DISQ-053 @REQ-DISQ-054 @REQ-DISQ-012
  Scenario Outline: An incomplete response fails the load and is not cached
    Given a database with the fixture case loaded
    And the raw directory is then emptied
    And the fixture API's <request> answers <problem>
    When I run "links load <what>"
    Then the exit code is not 0
    And an error message is printed
    And all database rows are unchanged
    When the problem is fixed and I run "links load <what>" again
    Then the exit code is 0
    And the failed list or details were requested again from the start

    Examples:
      | what             | request             | problem                                  |
      | officers         | officer list        | {}                                       |
      | officers         | officer list        | items that is not an array               |
      | officers         | officer list        | items but no total_results               |
      | officers         | officer list page 2 | no items before total_results is reached |
      | officers         | officer list page 2 | HTTP 404                                 |
      | disqualifications | name search        | {}                                       |
      | disqualifications | name search page 2 | no items before total_results is reached |
      | disqualifications | name search page 2 | HTTP 404                                 |
      | disqualifications | details            | {}                                       |

  @REQ-DISQ-050
  Scenario: A list that says it has no results needs no items
    Given the fixture case where every officer list and name search answers only total_results 0
    When both loads are run
    Then each exit code is 0
    And "officers" has 0 rows

  @REQ-DISQ-057 @REQ-DISQ-027
  Scenario: A name search answering 404 has no results
    Given the fixture case with officers loaded and a name search that answers HTTP 404
    When I load disqualifications
    Then the exit code is 0
    And the output is the line "searched 1 names, found 0 disqualified officers, possible matches 0, truncated searches 0, not found 0"

  @REQ-DISQ-049
  Scenario: A successful load deletes cache entries older than its maximum age
    Given the fixture case with both loads run
    And the fixture API now lists only a director "OTHER, Blake" at TS000001
    When I load officers with --max-age 0
    Then the exit code is 0
    And no file under the raw directory contains "Quinn" in any letter case, in its name or content

  @REQ-DISQ-048
  Scenario Outline: The key is not sent over plain HTTP to another host
    Given the fixture case
    When I run "links load <what> --base-url <url>"
    Then the exit code is not 0
    And the error names "--base-url"

    Examples:
      | what             | url                              |
      | officers         | http://api.example.invalid       |
      | officers         | http://127.0.0.1.example.invalid |
      | disqualifications | ftp://127.0.0.1                 |

  @REQ-DISQ-048 @REQ-DISQ-006
  Scenario: Plain HTTP to localhost is accepted
    Given the fixture case
    When I load officers with the fixture API addressed as "localhost"
    Then the exit code is 0

  @REQ-DISQ-003
  Scenario Outline: A load without an API key sends nothing
    Given the fixture case
    And COMPANIES_HOUSE_API_KEY is <state>
    When I run "links load <what>" against the fixture API
    Then the exit code is not 0
    And the error names "COMPANIES_HOUSE_API_KEY"
    And the fixture API received no request

    Examples:
      | what             | state |
      | officers         | unset |
      | disqualifications | empty |

  @REQ-DISQ-004
  Scenario: The API key is never written
    Given the fixture case with both loads run and the report written
    Then no output, database value, cache file or report contains "test-key-0000" or its Basic encoding

  @REQ-DISQ-005 @REQ-DISQ-012
  Scenario: A redirect to another server is not followed
    Given the fixture case with a fixture API that redirects to a second server
    When I load officers
    Then the exit code is not 0
    And the second server received no request

  @manual @REQ-DISQ-007
  Scenario: The rate limit is respected
    Given 700 linked companies and a fixture API that records request times
    When I load officers
    Then no two requests overlapped
    And no 300-second period held more than 600 requests

  @REQ-DISQ-007
  Scenario: Requests are made one at a time
    Given the fixture case with a fixture API that answers after a short delay
    When both loads are run
    Then no two requests overlapped

  @REQ-DISQ-008 @REQ-DISQ-009
  Scenario Outline: A throttled or failing request is retried
    Given the fixture case with a fixture API that answers <failures> and then succeeds
    When I load officers
    Then the exit code is 0
    And the gaps between the attempts were at least <gaps> seconds

    Examples:
      | failures                            | gaps |
      | HTTP 429 with "Retry-After: 2" once | 2    |
      | HTTP 429 without Retry-After once   | 10   |
      | HTTP 503 twice                      | 1, 2 |
      | a closed connection once            | 1    |

  @REQ-DISQ-008 @REQ-DISQ-009 @REQ-DISQ-012
  Scenario Outline: Retries stop
    Given the fixture case with a fixture API that always answers <answer>
    When I load officers
    Then the exit code is not 0
    And the service received <attempts> requests

    Examples:
      | answer                           | attempts |
      | HTTP 429 with "Retry-After: 0"   | 6        |
      | HTTP 503                         | 5        |

  @smoke @REQ-DISQ-010 @REQ-DISQ-011
  Scenario: Cached responses are not requested again
    Given the fixture case with both loads run
    When both loads are run again
    Then the fixture API received no new request
    And "disqualification_matches" has 1 row
    When both loads are run again with --max-age 0
    Then every request of the first run was made again

  @REQ-DISQ-010 @REQ-DISQ-012 @REQ-DISQ-014
  Scenario Outline: A failed load changes no rows and can be resumed
    Given a database with the fixture case loaded
    And a third linked company whose officer list <problem>
    When I load officers
    Then the exit code is not 0
    And an error message is printed
    And all database rows are unchanged
    And the output contains no name or company number
    When the problem is fixed and I load officers again
    Then the exit code is 0
    And only the third company's officer list is requested

    Examples:
      | problem            |
      | answers HTTP 401   |
      | is not JSON        |
      | is a JSON array    |

  @REQ-DISQ-013
  Scenario: Missing and unreadable fields are tolerated
    Given a fixture API whose list items and disqualification details lack or garble optional fields other than resigned_on and disqualified_until
    When both loads are run
    Then each exit code is 0
    And the affected columns are null

  @REQ-DISQ-014 @REQ-DISQ-019 @REQ-DISQ-027
  Scenario: Load output carries counts only
    Given the fixture case
    When both loads are run
    Then the outputs contain no name, date of birth, company number or officer ID

  @smoke @REQ-DISQ-035 @REQ-DISQ-036 @REQ-DISQ-037 @REQ-DISQ-038 @REQ-DISQ-040 @REQ-DISQ-043
  Scenario: The report shows each possible match with its evidence and contracts
    Given the fixture case where TS000001 has 2 contract awards, with both loads run
    When I run "links report disqualified --out reports/"
    Then the exit code is 0
    And the output is the line "reported 1 possible matches, 1 overlaps, 0 with permission to act"
    And "reports/disqualified.md" contains "possible match" and "appointment overlaps disqualification period: verify"
    And it contains every evidence item of the match and both contracts with their values and link method
    And it shows each of the 2 contracts with the source "Contracts Finder"
    And it does not contain the words "breach" or "offence"

  @REQ-DISQ-039
  Scenario: The CSV has one row per match and contract
    Given the fixture case where TS000001 has 2 contract awards, with both loads run
    When I run "links report disqualified"
    Then "reports/disqualified.csv" has the header of REQ-DISQ-039 and 2 rows with the fixture values
    And every row has match_label "possible match: appointment overlaps disqualification period: verify"
    And every row has source "Contracts Finder" in the last column
    And every row has empty permission_companies, permission_granted_on, permission_expires_on and permission_court

  @REQ-DISQ-061
  Scenario Outline: Every CSV row is labelled as a possible match
    Given the fixture case with disqualification from "<from>" until "<until>"
    When both loads are run and the report is written
    Then every CSV row has match_label "possible match"
    And every CSV row has status "<status>"

    # An empty cell means the field is missing.
    Examples:
      | from       | until      | status                     |
      | 2015-01-01 | 2019-12-31 | no overlap                 |
      |            | 2030-01-01 | start date unknown: verify |

  @smoke @REQ-DISQ-058 @REQ-DISQ-059 @REQ-DISQ-043 @REQ-DISQ-039 @REQ-DISQ-061
  Scenario: Matches with permission to act are reported separately with their evidence
    Given the fixture case with a permission to act for TS000001's company granted on "2025-01-01" expiring on "2030-01-01" by "Invented Court"
    And both loads are run
    When I run "links report disqualified --out reports/"
    Then the output is the line "reported 1 possible matches, 0 overlaps, 1 with permission to act"
    And "reports/disqualified.md" shows the match only in the section "Permission to act granted"
    And that section contains "possible match", the permission's company name, "2025-01-01", "2030-01-01" and "Invented Court"
    And every CSV row has match_label "possible match: permission to act granted"
    And every CSV row has the permission's company name, granted date, expiry date and court in the permission columns

  @REQ-DISQ-035 @REQ-DISQ-036
  Scenario: Overlaps come first and a re-run replaces the files
    Given possible matches with statuses "no overlap" and "appointment overlaps disqualification period: verify"
    And a report already written to "out/new"
    When I run "links report disqualified --out out/new"
    Then both files list the overlap first, with no repeated entries

  @REQ-DISQ-041 @REQ-DISQ-042
  Scenario: Source values cannot inject formulas or markup
    Given a matched company whose contract title is "=1+1 | <b>x</b> [y](http://invalid.test)"
    When I write the report
    Then the CSV title starts with "'="
    And the Markdown shows the title as text, adding no table cell, link or HTML

  @REQ-DISQ-044
  Scenario Outline: The report needs both loads
    Given a database with <loaded>
    When I run "links report disqualified --out reports/"
    Then the exit code is not 0
    And an error message is printed
    And "reports" holds no file

    Examples:
      | loaded                 |
      | only contracts loaded  |
      | only officers loaded   |

  @smoke @REQ-DISQ-045 @REQ-DISQ-046 @REQ-DISQ-062
  Scenario: Stats count officers and matches without naming anyone
    Given the fixture case with both loads run
    When I run "links stats"
    Then the output has the line "Officers: 1"
    And the output has the line "Officers without a date of birth: 0"
    And the output has the line "Companies with officers loaded: 1"
    And the output has the line "Linked companies without officers loaded: 1"
    And the output has the line "Unreadable dates: 0"
    And the output has the line "Disqualified officers: 1"
    And the output has the line "Possible matches: 1"
    And the output has the line "Appointments overlapping a disqualification: 1"
    And the output has the line "Permission to act granted: 0"
    And the output contains no name, number or date of birth

  @REQ-DISQ-047
  Scenario: Stats warn when officers are newer than disqualifications
    Given the fixture case with both loads run
    When I load officers
    And I run "links stats"
    Then the output has the line "officers are newer than disqualifications: run `links load disqualifications`"

  @REQ-NFR-005
  Scenario: Unused personal details are not stored
    Given the fixture case whose responses include addresses, nationality, occupation and country of residence
    When both loads are run and the report is written
    Then no database value, cache file or report contains any of them

  @realdata @needs:COMPANIES_HOUSE_API_KEY @REQ-DISQ-004 @REQ-DISQ-014 @REQ-DISQ-015 @REQ-DISQ-017 @REQ-DISQ-019 @REQ-DISQ-020 @REQ-DISQ-027 @REQ-DISQ-029 @REQ-DISQ-035 @REQ-DISQ-037 @REQ-DISQ-043
  Scenario: A small real sample loads, matches and reports
    Given the real sample's awards are loaded and linked to its stand-in company snapshot
    And there are between 1 and 20 linked companies
    When I load officers from the real API
    And I load disqualifications from the real API
    And I run "links report disqualified --out reports/"
    Then every command exited 0
    And the officer load's companies found and not found add up to the linked companies
    And not found is at most 20% of the linked companies
    And the officer load's officers are at least its companies found
    And "officers" has as many rows as the officer load reported
    And every "officers" row has an officer_id and a name_key
    And at least 70% of "officers" rows have a birth month and year
    And the names searched equal the distinct name keys of officers with a birth month and year
    And the report's possible matches equal the "disqualification_matches" rows
    And every possible match in the report has a row in "disqualifications"
    And no load output contains an officer name, company number or officer ID from the database
    And no output, database value, cache file or report contains the key or its Basic encoding

  @REQ-NFR-006
  Scenario: No CI or environment command runs real-data scenarios
    Given the cucumber command in ".claude/factory.json" and the staging tests and production smoke commands in "docs/deployment/deployment.md"
    When the scenarios each command's tag expression selects are listed
    Then none of them is tagged "@realdata"

  @manual @REQ-NFR-004
  Scenario: A large cached load runs in time and in bounded memory
    Given cached responses for 100,000 officers on a laptop with 4 CPU cores, 16 GB of memory and an SSD
    When I run both loads while measuring elapsed time and peak resident memory
    Then they finish in under 5 minutes in total
    And peak resident memory stays below 4 GB
