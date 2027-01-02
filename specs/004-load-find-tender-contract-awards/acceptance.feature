# id: 004-load-find-tender-contract-awards
# title: Load Find a Tender contract awards as a second contract source: Acceptance scenarios
# status: implemented
# owner:
# approved_by: Robert Hill
# supersedes:

# All data is synthetic, except in the @realdata scenario. The "fixture tender
# service" is a local HTTP server that serves OCDS 1.1 release packages shaped
# like Find a Tender: releases[] with ocid (prefix "ocds-h6vhtk-"), id, date, tag,
# tender, buyer, parties[], awards[] (id, status, relatedLots, suppliers[]; no
# value or date) and contracts[] (awardID, status, dateSigned, value), and
# links.next (a cursor URL on the fixture server) when there are more pages.
# "links load tenders" is always run with --base-url set to it, except in the
# @realdata scenario.
# "The fixture tenders" means two pages linked by links.next, holding 3 active
# awards with contracts, 1 unsuccessful award without suppliers, and 4 awarded
# suppliers whose identifiers are: scheme "GB-COH"; another scheme; no id; and an
# id with no scheme. No fixture tender award republishes another.
# An award is a "republication" of another when it has the same ocid, comes from
# another release, and has the same supplier names (by name_key), lots,
# award_date, value and currency.

Feature: Load Find a Tender contract awards as a second contract source

  @smoke @REQ-FTS-001 @REQ-FTS-002
  Scenario: The date range is requested from the given base URL
    Given a fixture tender service with the fixture tenders
    When I load tenders from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And the first request is for "/api/1.0/ocdsReleasePackages"
    And it has updatedFrom "2026-12-01T00:00:00", updatedTo "2026-12-02T23:59:59", stages "award" and limit "100"

  @smoke @REQ-FTS-003 @REQ-FTS-009 @REQ-FTS-016 @REQ-FTS-020 @REQ-FTS-022
  Scenario: All pages are loaded into the shared tables with their source
    Given a fixture tender service with the fixture tenders
    When I load tenders from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And the service received one request for each of the 2 pages
    And "contracts" has 3 rows
    And "contract_suppliers" has 4 rows
    And "supplier_company_links" has 4 rows
    And every row of those three tables has source "Find a Tender"
    And the output is the line "loaded 3 awards, 4 suppliers, rejected 0 awards, republished 0 awards"

  @REQ-FTS-004 @REQ-FTS-007
  Scenario: A next page on another server is not followed
    Given a fixture tender service whose first page has a links.next on a second fixture server
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the exit code is not 0
    And the second fixture server received no request
    And "contracts" has 0 rows

  @REQ-FTS-005
  Scenario: Requests are made one at a time
    Given a fixture tender service with 3 pages, each answered after a short delay
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then no two requests overlapped

  @REQ-FTS-006
  Scenario Outline: A throttled or failing request is retried
    Given a fixture tender service that answers <failures> and then succeeds
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the gaps between the attempts were at least <gaps> seconds

    Examples:
      | failures                            | gaps |
      | HTTP 429 twice                      | 1, 2 |
      | HTTP 503 once                       | 1    |
      | HTTP 429 with "Retry-After: 3" once | 3    |

  @REQ-FTS-006 @REQ-FTS-007
  Scenario: Retries stop after five attempts
    Given a fixture tender service that always answers HTTP 503
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the exit code is not 0
    And an error message is printed
    And the service received 5 requests

  @REQ-FTS-007 @REQ-FTS-021
  Scenario Outline: A failed load changes nothing and prints no release value
    Given a database with the fixture tenders loaded
    And a fixture tender service whose second page <problem>
    When I load tenders from "2026-12-03" to "2026-12-03"
    Then the exit code is not 0
    And an error message is printed
    And "contracts", "contract_suppliers", "supplier_company_links" and "load_runs" are unchanged
    And the output contains no value from any release

    Examples:
      | problem                       |
      | returns HTTP 404              |
      | is not JSON                   |
      | has no releases array         |
      | closes the connection halfway |

  @REQ-FTS-008
  Scenario Outline: Bad dates are refused before any request
    Given a fixture tender service with the fixture tenders
    When I run load tenders with <arguments>
    Then the exit code is not 0
    And an error message is printed
    And the service received no request

    Examples:
      | arguments                             |
      | no --from                             |
      | no --to                               |
      | --from "2026-02-30" --to "2026-03-01" |
      | --from "2026-12-02" --to "2026-12-01" |

  @smoke @REQ-FTS-009 @REQ-FTS-032 @REQ-FTS-034
  Scenario Outline: A second release with different lots keeps both awards
    Given release "rel-1" of one ocid dated "2026-12-01T09:00:00Z" with award "a1" for lots "1"
    And release "rel-2" of the same ocid dated "2026-12-02T09:00:00Z" with award "a2" for lots "3" and "2", with the same suppliers, date and value
    When the tender releases are loaded <order>
    Then "contracts" has 2 rows: award "a1" with release_id "rel-1" and award "a2" with release_id "rel-2"
    And their related_lots are the JSON arrays '["1"]' and '["2","3"]'
    And "contract_suppliers" and "supplier_company_links" have rows for both awards

    Examples:
      | order                               |
      | in one result, older first          |
      | in one result, newer first          |
      | by two runs, the older loaded first |
      | by two runs, the older loaded last  |

  @smoke @REQ-FTS-032 @REQ-FTS-019 @REQ-FTS-020 @REQ-FTS-022
  Scenario Outline: An exact republication keeps one award in every load order
    Given release "rel-1" of one ocid dated "2026-12-01T09:00:00Z" with award "a1" to "Alpha Test Limited" for lots "1" and "2"
    And release "rel-2" of the same ocid dated "2026-12-02T09:00:00Z" with award "a2" to "ALPHA TEST LTD" for lots "2" and "1", with the same date, value and currency
    When the tender releases are loaded <order>
    Then "contracts" has 1 row, for award "a2" with release_id "rel-2"
    And "contract_suppliers" and "supplier_company_links" have rows for award "a2" only
    And the last "load_runs" row has rows <rows> and republished_awards 1
    And the last output is the line "loaded <rows> awards, <rows> suppliers, rejected 0 awards, republished 1 awards"

    Examples:
      | order                               | rows |
      | in one result, older first          | 1    |
      | in one result, newer first          | 1    |
      | by two runs, the older loaded first | 1    |
      | by two runs, the older loaded last  | 0    |

  @REQ-FTS-032
  Scenario: Awards with no date or value can be republications
    Given two releases of one ocid, each with one award of another id to the same supplier and lots, neither with a contract
    When the tender releases are loaded in one result, older first
    Then "contracts" has 1 row, for the award of the newer release

  @REQ-FTS-032
  Scenario Outline: Awards that differ in any compared field are all kept
    Given two releases of one ocid, each with one award of another id, alike except for <difference>
    When the tender releases are loaded by two runs, the older loaded first
    Then "contracts" has 2 rows
    And the last "load_runs" row has republished_awards 0

    Examples:
      | difference            |
      | the supplier names    |
      | the lots              |
      | the award date        |
      | the value             |
      | the currency          |
      | one having no value   |

  @REQ-FTS-033
  Scenario: Identical awards within one release are both kept
    Given a fixture tender service with one release holding two awards with the same suppliers, lots, date and value
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then "contracts" has 2 rows
    And the latest "load_runs" row has republished_awards 0

  @REQ-FTS-032 @REQ-FTS-033
  Scenario Outline: Identical awards of the newest release replace an older copy
    Given release "rel-1" of one ocid with award "a1"
    And a newer release "rel-2" of the same ocid with awards "a2" and "a3", all three alike in suppliers, lots, date and value
    When the tender releases are loaded <order>
    Then "contracts" has 2 rows, for awards "a2" and "a3"

    Examples:
      | order                               |
      | by two runs, the older loaded first |
      | by two runs, the older loaded last  |

  @REQ-FTS-010 @REQ-FTS-011
  Scenario Outline: The release rank decides between two copies of an award id
    Given release "rel-1" of one ocid dated "2026-12-01T09:00:00Z" with award "a1" titled "Old title"
    And release "rel-2" of the same ocid dated "2026-12-02T09:00:00Z" with award "a1" titled "New title"
    When the tender releases are loaded <order>
    Then "contracts" has 1 row, for award "a1" with release_id "rel-2"
    And "contract_suppliers" and "supplier_company_links" have 1 row

    Examples:
      | order                               |
      | in one result, older first          |
      | in one result, newer first          |
      | by two runs, the older loaded first |
      | by two runs, the older loaded last  |

  @REQ-FTS-010
  Scenario: A later release with no award does not remove stored awards
    Given a database with one Find a Tender award loaded
    And a later release of the same ocid with no awards
    When I load tenders from "2026-12-02" to "2026-12-02"
    Then "contracts" has 1 row

  @REQ-FTS-011
  Scenario: Loading the same range again does not duplicate rows
    Given a database with the fixture tenders loaded
    When I load the same tender range again
    Then the exit code is 0
    And "contracts" has 3 rows
    And "contract_suppliers" has 4 rows
    And "supplier_company_links" has 4 rows
    And "load_runs" has 2 rows with feed "tenders"

  @smoke @REQ-FTS-012 @REQ-FTS-013 @REQ-FTS-014
  Scenario Outline: An award's value and date come from its contracts
    Given a fixture tender service with one award whose contracts are "<contracts>"
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the contract has value_amount "<amount>", value_currency "<currency>" and award_date "<date>"

    # Each contract is "amount currency dateSigned"; "-" is a missing field.
    # An empty cell means null.
    Examples:
      | contracts                                             | amount  | currency | date       |
      | 100.50 GBP 2026-11-20                                 | 100.50  | GBP      | 2026-11-20 |
      | 100 GBP 2026-11-20; 200 GBP 2026-11-10                | 300.00  | GBP      | 2026-11-10 |
      | 100 GBP 2026-11-20; 200 EUR 2026-11-25                |         |          | 2026-11-20 |
      | 100 GBP 2026-11-20; - - 2026-11-10                    |         |          | 2026-11-10 |
      | - - -                                                 |         |          |            |
      |                                                       |         |          |            |

  @REQ-FTS-015 @REQ-FTS-019
  Scenario: Unsuccessful awards are counted and not stored
    Given a fixture tender service with the fixture tenders
    When I load tenders from "2026-12-01" to "2026-12-02"
    Then "contracts" has no row with status "unsuccessful"
    And the latest "load_runs" row has feed "tenders", source_file "2026-12-01..2026-12-02", snapshot_date 2026-12-02, rows 3, rejected_rows 0, unsuccessful_awards 1 and repaired_rows 0
    And its suppliers_without_id is 0 and its started_at is not after its finished_at

  @REQ-FTS-016
  Scenario Outline: Supplier identifiers of every form are stored
    Given a fixture tender service with a supplier whose identifier has scheme "<scheme>" and id "<id>"
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the supplier row has identifier_scheme "<scheme>", identifier_id "<id>" and coh_number "<number>"

    # An empty cell means null or missing.
    Examples:
      | scheme | id       | number   |
      | GB-COH | TS000001 | TS000001 |
      | GB-CHC | 123456   |          |
      |        |          |          |
      |        | 99000001 |          |
      |        | ZZ000001 |          |

  @REQ-FTS-017
  Scenario: Contact points and street addresses are not stored
    Given a fixture tender service whose parties have contactPoint values and street addresses
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then no database value or file in the working directory contains a contactPoint or streetAddress value

  @REQ-FTS-018 @REQ-FTS-019
  Scenario: Awards without an identifier are rejected and counted
    Given a fixture tender service with 1 good award, 1 award with no id and 1 award in a release with no ocid
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the latest "load_runs" row has rows 1 and rejected_rows 2
    And the output is the line "loaded 1 awards, 1 suppliers, rejected 2 awards, republished 0 awards"

  @REQ-FTS-019
  Scenario: An empty result is a successful load
    Given a fixture tender service with no releases
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the latest "load_runs" row has feed "tenders" and rows 0

  @REQ-FTS-021
  Scenario: Load output carries counts only
    Given a fixture tender service with the fixture tenders
    When I load tenders from "2026-12-01" to "2026-12-02"
    Then the output contains no title, name, postcode or identifier from any release

  @REQ-FTS-022
  Scenario: A tenders load keeps Contracts Finder awards and re-links every supplier
    Given contract awards loaded from Contracts Finder before any company snapshot
    And a company snapshot matching one of those suppliers is then loaded
    And a fixture tender service with a release that has the same ocid and award id as one of those awards
    When I load tenders from "2026-12-03" to "2026-12-03"
    Then "contracts" holds both awards of that ocid and award id, one for each source
    And that Contracts Finder supplier's link has a company_number
    And "supplier_company_links" has one row for each row of "contract_suppliers", with the same source

  @smoke @REQ-FTS-023 @REQ-FTS-024
  Scenario Outline: A number with no scheme links only when the name agrees
    Given a loaded company snapshot:
      | CompanyName    | CompanyNumber | CompanyStatus | RegAddress.PostCode |
      | ALPHA TEST LTD | 99000001      | Active        | ZZ1 1ZZ             |
      | BETA TEST LTD  | ZZ000002      | Active        | ZZ2 2ZZ             |
    And a fixture tender service with a supplier "<name>" with postcode "<postcode>" and identifier id "<id>" with no scheme
    When I load tenders from "2026-12-01" to "2026-12-01"
    Then its link has method "<method>", company_number "<number>" and confidence "<confidence>"

    # An empty cell means null.
    Examples:
      | name               | postcode | id       | method            | number   | confidence |
      | Alpha Test Limited | ZZ9 9ZZ  | 99000001 | unlabelled_number | 99000001 | 0.9        |
      | Beta Test Ltd      |          | zz000002 | unlabelled_number | ZZ000002 | 0.9        |
      | Beta Test Ltd      | ZZ2 2ZZ  | 99000001 | name_postcode     | ZZ000002 | 0.8        |
      | Beta Test Ltd      |          | 99000001 | name              | ZZ000002 | 0.5        |
      | Gamma Test Ltd     |          | 99000001 | unmatched         |          |            |
      | Gamma Test Ltd     |          | 99999999 | unmatched         |          |            |

  @REQ-FTS-022 @REQ-FTS-023
  Scenario: Officer loading uses companies linked from tenders
    Given a company linked only through a Find a Tender award by "unlabelled_number"
    When I load officers from a fixture Companies House API
    Then the exit code is 0
    And the fixture API received an officer request for that company

  @smoke @REQ-FTS-025
  Scenario Outline: An existing database is migrated without losing rows
    Given a database of the schema before this feature, holding companies, contract awards, suppliers, links and load runs
    When I run "<command>"
    Then the exit code is 0
    And every earlier row of "contracts", "contract_suppliers" and "supplier_company_links" is kept with source "Contracts Finder"
    And every earlier row of "companies" and "load_runs" is kept
    And "load_runs" has the columns "unsuccessful_awards" and "republished_awards"
    And "contracts" has the column "related_lots"

    # "links link suppliers" rebuilds the links, so they are compared by key.
    Examples:
      | command              |
      | links db init        |
      | links link suppliers |

  @REQ-FTS-025
  Scenario: Loading tenders migrates an existing database
    Given a database of the schema before this feature, holding companies, contract awards, suppliers, links and load runs
    And a fixture tender service with the fixture tenders
    When I load tenders from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And every earlier row of "contracts" and "contract_suppliers" is kept with source "Contracts Finder"

  @REQ-FTS-026
  Scenario Outline: Read-only commands work on a database not yet migrated
    Given a database of the schema before this feature with contracts, officers and disqualifications loaded
    When I run "<command>"
    Then the exit code is 0
    And <outcome>
    And the database file is unchanged

    Examples:
      | command                   | outcome                                                  |
      | links stats               | the output has the line "Contracts (Contracts Finder): 3" |
      | links report disqualified | every CSV row has source "Contracts Finder"              |

  @smoke @REQ-FTS-027 @REQ-FTS-028
  Scenario: Stats count each source separately
    Given a loaded company snapshot, the Contracts Finder fixture awards and the fixture tenders loaded
    And one tender supplier is linked by "unlabelled_number" and one has an unlabelled number of a company with a different name
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "Contracts (Contracts Finder): 3"
    And the output has the line "Contracts (Find a Tender): 3"
    And the output has the line "Awarded suppliers (Contracts Finder): 4"
    And the output has the line "Awarded suppliers (Find a Tender): 4"
    And the output has the line "Linked by unlabelled_number (Find a Tender): 1"
    And the output has the line "Unlabelled number, different name (Find a Tender): 1"
    And the output has no line starting "Contracts:" or "Awarded suppliers:"
    And the output contains no name, number or postcode from the snapshot or the releases

  @REQ-FTS-029
  Scenario: The report shows sources and warns of contracts on both services
    Given the disqualified fixture case where one company has a contract from each service, with both officer loads run
    When I run "links report disqualified --out reports/"
    Then the exit code is 0
    And "reports/disqualified.md" states that a contract may appear in both Contracts Finder and Find a Tender
    And it lists both contracts, one with source "Contracts Finder" and one with source "Find a Tender"
    And "reports/disqualified.csv" has one row for each of the 2 contracts with its source

  @REQ-FTS-035
  Scenario: The report warns that a corrected notice may appear twice
    Given the disqualified fixture case where one company has a contract from each service, with both officer loads run
    When I run "links report disqualified --out reports/"
    Then the exit code is 0
    And "reports/disqualified.md" states that a corrected notice may appear as a second award

  @manual @REQ-FTS-030
  Scenario: The refresh script loads tenders and shows stats
    Given LINKS_DB names a database in a temporary directory
    When I run "bash scripts/refresh_tenders.sh" with a one-day range against the real service
    Then it exits 0 after printing the load line and then the stats of that database

  @REQ-FTS-031
  Scenario Outline: The refresh script needs two dates
    When I run the refresh tenders script with <count> arguments
    Then the exit code is 2
    And a usage line is printed
    And no database is created

    Examples:
      | count |
      | 0     |
      | 1     |
      | 3     |

  @realdata @REQ-FTS-001 @REQ-FTS-003 @REQ-FTS-009 @REQ-FTS-012 @REQ-FTS-016 @REQ-FTS-019 @REQ-FTS-020 @REQ-FTS-021 @REQ-FTS-022
  Scenario: A one-day real sample loads
    When I load tenders from "2026-12-02" to "2026-12-02" from the real service
    Then the exit code is 0
    And at least 1 award was loaded
    And "contracts" has as many rows as the output and the "load_runs" row report
    And every "contracts" row has an ocid, an award_id and source "Find a Tender"
    And at least 90% of "contracts" rows have an award_date
    And at least 50% of "contracts" rows have a value_amount
    And every "contract_suppliers" row has a supplier_id and a name
    And at least 50% of "contract_suppliers" rows have a postcode
    And "supplier_company_links" has one row for each row of "contract_suppliers"
    And the output contains no name, postcode or identifier from the database

  @manual @REQ-NFR-007
  Scenario: A large tenders load links in time and in bounded memory
    Given the full Companies House snapshot loaded on a laptop with 4 CPU cores, 16 GB of memory and an SSD
    And a local fixture tender service with 10,000 awards
    When I load them while measuring elapsed time and peak resident memory
    Then the load finishes in under 2 minutes
    And peak resident memory stays below 4 GB
