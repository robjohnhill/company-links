# id: 002-load-contracts-finder-contract-awards
# title: Load Contracts Finder contract awards and link suppliers to companies: Acceptance scenarios
# status: approved
# owner:
# approved_by: Robert Hill
# supersedes:
# revised: 2027-01-02 by 004-load-find-tender-contract-awards

# All data is synthetic. The "fixture search service" is a local HTTP server that
# serves OCDS 1.1 release packages shaped like the real service: releases[] with
# ocid, id, date, tag, tender, buyer, parties[] and awards[], and links.next (a
# cursor URL on the fixture server) when there are more pages. "links load
# contracts" is always run with --base-url set to the fixture service.
# "The fixture awards" means two pages linked by links.next, holding 3 awards and
# 4 awarded suppliers, among them one without a postcode and one without GB-COH.

Feature: Load Contracts Finder contract awards and link suppliers to companies

  @smoke @REQ-CON-001
  Scenario: Initialising creates the contract tables
    When I run "links db init"
    Then the exit code is 0
    And the table "contracts" has the columns "ocid, award_id, release_id, release_date, title, buyer_name, status, award_date, value_amount, value_currency, source, related_lots"
    And the table "contract_suppliers" has the columns "ocid, award_id, supplier_id, name, postcode, identifier_scheme, identifier_id, coh_number, name_key, postcode_key, source"
    And the table "supplier_company_links" has the columns "ocid, award_id, supplier_id, company_number, method, confidence, unmatched_reason, companies_snapshot_date, source"

  @REQ-CON-002 @REQ-CON-003
  Scenario: The date range is requested from the given base URL
    Given a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And the first request is for "/Published/Notices/OCDS/Search"
    And it has publishedFrom "2026-12-01T00:00:00", publishedTo "2026-12-02T23:59:59" and stages "award"

  @smoke @REQ-CON-004 @REQ-CON-010 @REQ-CON-011 @REQ-CON-027
  Scenario: All pages of a result are loaded
    Given a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And the service received one request for each of the 2 pages
    And "contracts" has 3 rows
    And "contract_suppliers" has 4 rows
    And the output has the line "loaded 3 awards, 4 suppliers, rejected 0 awards"

  @REQ-CON-010 @REQ-CON-011
  Scenario: Award and supplier fields are stored
    Given a fixture search service with one release "ocds-test-1" with id "rel-1" dated "2026-12-01T09:00:00Z"
    And its tender title is "Invented cleaning" and its buyer is "Invented Borough Council"
    And it has award "a1" with status "active", date "2026-11-20T00:00:00Z" and value 12500.50 "GBP"
    And award "a1" has supplier "Invented Widgets Ltd" with postcode "ZZ1 1ZZ" and identifier "GB-COH" "TS000001"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the contract "ocds-test-1" award "a1" has release_id "rel-1", title "Invented cleaning", buyer_name "Invented Borough Council" and status "active"
    And it has award_date 2026-11-20, value_amount 12500.50 and value_currency "GBP"
    And its supplier has name "Invented Widgets Ltd", postcode "ZZ1 1ZZ", identifier_scheme "GB-COH" and identifier_id "TS000001"
    And the contract, its supplier and its link have source "Contracts Finder"

  @REQ-CON-010 @REQ-CON-011
  Scenario: Fallback and missing fields
    Given a fixture search service with a release that has no tender title, no buyer object and an award with title "Invented supply", no date and no value
    And it has a party "Invented Borough Council" with the role "buyer"
    And the award's supplier party has only a name and a street address
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the contract has title "Invented supply" and buyer_name "Invented Borough Council"
    And it has null award_date, value_amount and value_currency
    And its supplier has null postcode, identifier_scheme, identifier_id, coh_number and postcode_key

  @REQ-CON-042 @REQ-CON-014
  Scenario Outline: A postcode is taken from the street address when postalCode is not given
    Given a fixture search service with a supplier whose postalCode is <postal_code> and streetAddress is "<street>"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the supplier row has postcode "<postcode>" and postcode_key "<key>"

    # An empty "postcode" or "key" cell means null.
    Examples:
      | postal_code | street                                    | postcode | key      |
      | missing     | 1 Invented Street, Exampletown, ZZ1 1ZZ   | ZZ1 1ZZ  | ZZ1 1ZZ  |
      | empty       | 1 Invented Street, Exampletown, ZZ1 1ZZ   | ZZ1 1ZZ  | ZZ1 1ZZ  |
      | missing     | 1 Invented Street, ZZ1 1ZZ, Exampleland   | ZZ1 1ZZ  | ZZ1 1ZZ  |
      | missing     | 1 Invented Street, Exampletown, zz11zz    | zz11zz   | ZZ1 1ZZ  |
      | missing     | 1 Invented Street, Exampletown ZZ1A 1AA.  | ZZ1A 1AA | ZZ1A 1AA |
      | missing     | PO Box ZZ1 1ZZ, Exampletown, ZZ2 2ZZ      | ZZ2 2ZZ  | ZZ2 2ZZ  |
      | missing     | 1 Invented Street, Exampletown            |          |          |
      | missing     | 1 Invented Street, Exampletown, ZZ1       |          |          |
      | missing     | Unit REFZZ1 1ZZ, Exampletown              |          |          |
      | missing     | Unit ZZ1 1ZZA, Exampletown                |          |          |

  @REQ-CON-011 @REQ-CON-042
  Scenario Outline: A given postalCode wins over the street address
    Given a fixture search service with a supplier whose postalCode is "<postal_code>" and streetAddress is "1 Invented Street, Exampletown, ZZ2 2ZZ"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the supplier row has postcode "<postal_code>" and postcode_key "<key>"

    Examples:
      | postal_code | key     |
      | ZZ1 1ZZ     | ZZ1 1ZZ |
      | 99999       |         |

  @smoke @REQ-CON-042 @REQ-CON-022
  Scenario: A postcode in the street address links a supplier by name and postcode
    Given a loaded company snapshot with "ALPHA TEST LTD", number "TS000001", postcode "ZZ1 1ZZ"
    And a fixture search service with a supplier "Alpha Test Limited" with no postalCode, no GB-COH and streetAddress "1 Invented Street, Exampletown, ZZ1 1ZZ"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then its link has method "name_postcode" and company_number "TS000001"

  @REQ-CON-043 @REQ-CON-042
  Scenario: Stats count the suppliers that have a postcode
    Given a fixture search service with one award of 4 suppliers:
      | postalCode | streetAddress                           |
      | ZZ1 1ZZ    | 1 Invented Street                       |
      |            | 2 Invented Street, Exampletown, ZZ2 2ZZ |
      |            | 3 Invented Street, ZZ3 3ZZ, Exampleland |
      |            | 4 Invented Street, Exampletown          |
    When I load contracts from "2026-12-01" to "2026-12-01"
    And I run "links stats"
    Then the exit code is 0
    And the output has the line "Awarded suppliers (Contracts Finder): 4"
    And the output has the line "Suppliers with a postcode (Contracts Finder): 3"
    And the output contains no name or postcode from the releases

  @REQ-CON-012
  Scenario: A supplier with no party keeps its name
    Given a fixture search service with an award whose supplier "Invented Ghost Ltd" has no entry in parties
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the supplier row has name "Invented Ghost Ltd" and null postcode and identifiers

  @REQ-CON-029 @REQ-CON-031
  Scenario: A supplier entry with no id takes the one supplier party of the same name
    Given a fixture search service with an award whose supplier "Invented Widgets Ltd" has no id
    And exactly one party "Invented Widgets Ltd" has the role "supplier", with id "p1" and postcode "ZZ1 1ZZ"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the supplier row has supplier_id "p1", name "Invented Widgets Ltd" and postcode "ZZ1 1ZZ"
    And the latest "load_runs" row has suppliers_without_id 0

  @REQ-CON-030 @REQ-CON-031
  Scenario Outline: A supplier entry that cannot be given an id is stored and counted
    Given a fixture search service with an award "a1" of release ocid "ocds-test-1" whose second supplier "Invented Widgets Ltd" has no id
    And <parties> named "Invented Widgets Ltd" with the role "supplier"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And "contract_suppliers" has 2 rows
    And the second supplier row has supplier_id "ocds-test-1/a1/2", name "Invented Widgets Ltd" and null postcode and identifiers
    And the latest "load_runs" row has suppliers_without_id 1

    Examples:
      | parties        |
      | no party is    |
      | two parties are |

  @REQ-CON-013
  Scenario Outline: The Companies House number is taken from GB-COH identifiers
    Given a fixture search service with a supplier whose <field> has scheme "<scheme>" and id "<id>"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the supplier row has coh_number "<number>"

    Examples:
      | field                 | scheme | id              | number   |
      | identifier            | GB-COH | 1234            | 00001234 |
      | identifier            | GB-COH | GB-COH-ts000001 | TS000001 |
      | additionalIdentifiers | GB-COH | TS000002        | TS000002 |
      | identifier            | GB-SRS | 1234            |          |

  @REQ-CON-014
  Scenario: Supplier matching keys use the company rules
    Given a fixture search service with a supplier named "The Invented & Sons Limited" with postcode "zz11zz"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the supplier row has name_key "INVENTED AND SONS LTD" and postcode_key "ZZ1 1ZZ"

  @REQ-CON-005 @REQ-CON-008
  Scenario: A next page on another server is not followed
    Given a fixture search service whose first page has a links.next on a second fixture server
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is not 0
    And the second fixture server received no request
    And "contracts" has 0 rows

  @REQ-CON-006
  Scenario: Requests are made one at a time
    Given a fixture search service with 3 pages, each answered after a short delay
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then no two requests overlapped

  @REQ-CON-007
  Scenario Outline: A throttled or failing request is retried
    Given a fixture search service that answers <failures> and then succeeds
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the gaps between the attempts were at least <gaps> seconds

    Examples:
      | failures                                  | gaps |
      | HTTP 429 twice                            | 1, 2 |
      | HTTP 503 once                             | 1    |
      | HTTP 429 with "Retry-After: 3" once       | 3    |

  @REQ-CON-007 @REQ-CON-008
  Scenario: Retries stop after five attempts
    Given a fixture search service that always answers HTTP 503
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is not 0
    And an error message is printed
    And the service received 5 requests

  @REQ-CON-008 @REQ-CON-028
  Scenario Outline: A failed load changes nothing
    Given a database with the fixture awards loaded
    And a fixture search service whose second page <problem>
    When I load contracts from "2026-12-03" to "2026-12-03"
    Then the exit code is not 0
    And an error message is printed
    And "contracts", "contract_suppliers", "supplier_company_links" and "load_runs" are unchanged
    And the output contains no value from any release

    Examples:
      | problem                        |
      | returns HTTP 404               |
      | is not JSON                    |
      | has no releases array          |
      | closes the connection halfway  |

  @REQ-CON-009
  Scenario Outline: Bad dates are refused before any request
    Given a fixture search service with the fixture awards
    When I run load contracts with <arguments>
    Then the exit code is not 0
    And an error message is printed
    And the service received no request

    Examples:
      | arguments                             |
      | no --from                             |
      | no --to                               |
      | --from "2026-02-30" --to "2026-03-01" |
      | --from "01/12/2026" --to "2026-12-02" |
      | --from "2026-12-02" --to "2026-12-01" |

  @REQ-CON-015 @REQ-CON-020
  Scenario: Re-running a range does not duplicate rows
    Given a database with the fixture awards loaded
    When I load the same range again
    Then the exit code is 0
    And "contracts" has 3 rows
    And "contract_suppliers" has 4 rows
    And "supplier_company_links" has 4 rows
    And "load_runs" has 2 rows with feed "contracts"

  @REQ-CON-015
  Scenario: Loading another range keeps earlier awards
    Given a database with the fixture awards loaded
    And a fixture search service with 1 other award
    When I load contracts from "2026-12-03" to "2026-12-03"
    Then "contracts" has 4 rows

  @REQ-CON-016
  Scenario Outline: The latest release of an award wins
    Given an award released with value 100 on "2026-12-01" and with value 200 on "2026-12-02"
    When the releases are loaded <order>
    Then "contracts" has 1 row with value_amount 200

    Examples:
      | order                                     |
      | in one result, older first                |
      | in one result, newer first                |
      | by two runs, the older release loaded last |

  @smoke @REQ-CON-015
  Scenario: A newer release loaded by a later run replaces the award
    Given a loaded company snapshot and an award with value 100 and two linked suppliers, loaded from a release dated "2026-12-01T09:00:00Z"
    And a fixture search service with a release of that award dated "2026-12-02T09:00:00Z" with value 200 and only the first supplier
    When I load contracts from "2026-12-02" to "2026-12-02"
    Then "contracts" has 1 row with value_amount 200
    And "contract_suppliers" has 1 row, for the first supplier
    And "supplier_company_links" has 1 row, for the first supplier

  @REQ-CON-016 @REQ-CON-032 @REQ-CON-033
  Scenario Outline: Releases are ranked by full timestamp, then by id
    Given an award released by release "<id_a>" dated "<date_a>" with value 100
    And the same award released by release "<id_b>" dated "<date_b>" with value 200
    When the releases are loaded <order>
    Then "contracts" has 1 row with value_amount <value>

    Examples:
      | id_a  | date_a               | id_b  | date_b               | order                            | value |
      | rel-9 | 2026-12-01T09:00:00Z | rel-1 | 2026-12-01T17:00:00Z | in one result, value 100 first   | 200   |
      | rel-9 | 2026-12-01T09:00:00Z | rel-1 | 2026-12-01T17:00:00Z | by two runs, value 100 last      | 200   |
      | rel-9 |                      | rel-1 | 2026-12-01T09:00:00Z | in one result, value 100 first   | 200   |
      | rel-9 | not a date           | rel-1 | 2026-12-01T09:00:00Z | by two runs, value 100 last      | 200   |
      | rel-9 | 2026-12-01T09:00:00Z | rel-1 |                      | by two runs, value 200 last      | 100   |
      | rel-1 | 2026-12-01T09:00:00Z | rel-2 | 2026-12-01T09:00:00Z | in one result, value 100 first   | 200   |
      | rel-1 | 2026-12-01T09:00:00Z | rel-2 | 2026-12-01T09:00:00Z | in one result, value 200 first   | 200   |
      | rel-1 | 2026-12-01T09:00:00Z | rel-2 | 2026-12-01T09:00:00Z | by two runs, value 100 last      | 200   |
      | rel-1 |                      | rel-2 |                      | in one result, value 200 first   | 200   |

    # "value 100 last" means the release with value 200 is received first, and
    # "value 200 last" means the release with value 100 is received first.

  @REQ-CON-017 @REQ-CON-018 @REQ-CON-027
  Scenario: Awards without an identifier are rejected and counted
    Given a fixture search service with 1 good award, 1 award with no id and 1 award in a release with no ocid
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And "contracts" has 1 row
    And the latest "load_runs" row has rows 1 and rejected_rows 2
    And the output has the line "loaded 1 awards, 1 suppliers, rejected 2 awards"

  @REQ-CON-018
  Scenario: A contracts load is recorded
    Given a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the latest "load_runs" row has feed "contracts", source_file "2026-12-01..2026-12-02", snapshot_date 2026-12-02, rows 3, rejected_rows 0 and repaired_rows 0
    And its started_at is not after its finished_at

  @REQ-CON-018
  Scenario: An empty result is a successful load
    Given a fixture search service with no releases
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then the exit code is 0
    And the latest "load_runs" row has feed "contracts" and rows 0

  @REQ-CON-019 @REQ-CON-034
  Scenario: Loading contracts upgrades an earlier database and keeps data
    Given a database that has only the "companies" and "load_runs" tables, with a snapshot of 3 companies loaded
    And its "load_runs" table has no "suppliers_without_id" column
    And a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And "companies" has 3 rows
    And "contracts" has 3 rows
    And "load_runs" has 2 rows
    And "load_runs" has the column "suppliers_without_id"

  @REQ-CON-034
  Scenario Outline: Other commands add the missing load_runs column
    Given a database of the earlier schema, with 1 "load_runs" row and no "suppliers_without_id" column
    When I run "<command>"
    Then the exit code is 0
    And "load_runs" has 1 row
    And "load_runs" has the column "suppliers_without_id"

    Examples:
      | command              |
      | links db init        |
      | links link suppliers |

  @REQ-CON-019
  Scenario: Loading contracts creates the database
    Given there is no database file
    And a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the exit code is 0
    And "contracts" has 3 rows

  @REQ-CON-021 @REQ-CON-022 @REQ-CON-023 @REQ-CON-024 @REQ-CON-025
  Scenario Outline: Suppliers are linked to companies
    Given a loaded company snapshot:
      | CompanyName           | CompanyNumber | CompanyStatus                 | RegAddress.PostCode |
      | ALPHA TEST LTD        | TS000001      | Active                        | ZZ1 1ZZ             |
      | TWIN TEST LTD         | TS000002      | Active                        | ZZ2 2ZZ             |
      | TWIN TEST LTD         | TS000003      | Dissolved                     | ZZ2 2ZZ             |
      | PAIR TEST LTD         | TS000004      | Active                        | ZZ4 4ZZ             |
      | PAIR TEST LTD         | TS000005      | Active                        | ZZ5 5ZZ             |
      | SOLO TEST LTD         | TS000006      | Active - Proposal to Strike off | ZZ6 6ZZ           |
      | SOLO TEST LTD         | TS000007      | Dissolved                     | ZZ7 7ZZ             |
      | GONE TEST LTD         | TS000008      | Liquidation                   | ZZ8 8ZZ             |
    And a fixture search service with a supplier named "<name>" with postcode "<postcode>" and GB-COH "<coh>"
    When I load contracts from "2026-12-01" to "2026-12-01"
    Then its link has method "<method>", company_number "<number>", confidence "<confidence>" and unmatched_reason "<reason>"

    Examples:
      | name                   | postcode | coh      | method         | number   | confidence | reason                  |
      | Something Else Limited | ZZ9 9ZZ  | TS000001 | company_number | TS000001 | 1.0        |                         |
      | Alpha Test Limited     | zz11zz   |          | name_postcode  | TS000001 | 0.8        |                         |
      | Alpha Test Limited     | ZZ1 1ZZ  | TS999999 | name_postcode  | TS000001 | 0.8        |                         |
      | Twin Test Ltd          | ZZ2 2ZZ  |          | unmatched      |          |            | ambiguous_name_postcode |
      | Alpha Test Ltd         | ZZ9 9ZZ  |          | name           | TS000001 | 0.5        |                         |
      | Solo Test Ltd          |          |          | name           | TS000006 | 0.5        |                         |
      | Pair Test Ltd          |          |          | unmatched      |          |            | ambiguous_name          |
      | Gone Test Ltd          |          |          | unmatched      |          |            | no_match                |
      | Nobody Test Ltd        | ZZ1 1ZZ  |          | unmatched      |          |            | no_match                |
      |                        | ZZ1 1ZZ  |          | unmatched      |          |            | no_name                 |

  @REQ-CON-020
  Scenario: A later load re-links earlier suppliers against the current companies
    Given contracts loaded before any company snapshot, with every supplier unmatched
    And a company snapshot matching one of those suppliers is then loaded
    And a fixture search service with no releases
    When I load contracts from "2026-12-03" to "2026-12-03"
    Then that supplier's link has a company_number
    And "supplier_company_links" has one row for each row of "contract_suppliers"

  @smoke @REQ-CON-035 @REQ-CON-036 @REQ-CON-039 @REQ-CON-040 @REQ-CON-041
  Scenario: Links are rebuilt against a newer companies snapshot
    Given a company snapshot dated 2026-11-01 matching none of the fixture suppliers, and the fixture awards loaded
    And a company snapshot dated 2026-12-01 matching one of those suppliers is then loaded
    When I run "links stats"
    Then the output has the line "Links made against snapshot: 2026-11-01"
    And the output has the line "links are older than the companies snapshot: run `links link suppliers`"
    When I run "links link suppliers"
    Then the exit code is 0
    And the output is the line "linked 1 suppliers, unmatched 3"
    And "supplier_company_links" has 4 rows, all with companies_snapshot_date 2026-12-01
    When I run "links stats"
    Then the output has the line "Links made against snapshot: 2026-12-01"
    And the output has no line starting "links are older"

  @REQ-CON-039 @REQ-CON-040 @REQ-CON-041
  Scenario: Links made before any snapshot are reported as out of date once one is loaded
    Given a database with only the fixture awards loaded
    When I run "links stats"
    Then the output has the line "Links made against snapshot: none"
    And the output has no line starting "links are older"
    When a company snapshot dated 2026-12-01 is loaded
    And I run "links stats"
    Then the output has the line "links are older than the companies snapshot: run `links link suppliers`"

  @REQ-CON-037
  Scenario: A failed re-link reports an error and changes nothing
    Given the database file is not a DuckDB database
    When I run "links link suppliers"
    Then the exit code is not 0
    And an error message is printed
    And the database file is unchanged

  @REQ-CON-038
  Scenario: Linking suppliers with no database creates it
    Given there is no database file
    When I run "links link suppliers"
    Then the exit code is 0
    And the output is the line "linked 0 suppliers, unmatched 0"
    And "supplier_company_links" has 0 rows

  @REQ-CON-028 @REQ-CON-036
  Scenario: Re-link output carries counts only
    Given a loaded company snapshot and the fixture awards loaded, with one supplier linked by each method and one unmatched
    When I run "links link suppliers"
    Then the output is the line "linked 3 suppliers, unmatched 1"
    And the output contains no title, name, postcode or identifier from any release

  @smoke @REQ-CON-026
  Scenario: Stats count contracts and link coverage
    Given a loaded company snapshot and the fixture awards loaded, with one supplier linked by each method and one unmatched
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "Contracts (Contracts Finder): 3"
    And the output has the line "Awarded suppliers (Contracts Finder): 4"
    And the output has the line "Linked by company_number (Contracts Finder): 1"
    And the output has the line "Linked by name_postcode (Contracts Finder): 1"
    And the output has the line "Linked by name (Contracts Finder): 1"
    And the output has the line "Unmatched (Contracts Finder): 1"
    And the output contains no name, number or postcode from the snapshot or the releases

  @REQ-CON-026
  Scenario: Stats show contracts without a company snapshot
    Given a database with only the fixture awards loaded
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "no snapshot loaded"
    And the output has the line "Contracts (Contracts Finder): 3"
    And the output has the line "Unmatched (Contracts Finder): 4"

  @REQ-CON-028
  Scenario: Load output carries counts only
    Given a fixture search service with the fixture awards
    When I load contracts from "2026-12-01" to "2026-12-02"
    Then the output contains no title, name, postcode or identifier from any release

  @manual @REQ-NFR-003
  Scenario: A large load links in time and in bounded memory
    Given the full Companies House snapshot loaded on a laptop with 4 CPU cores, 16 GB of memory and an SSD
    And a local fixture search service with 10,000 awards
    When I load them while measuring elapsed time and peak resident memory
    Then the load finishes in under 2 minutes
    And peak resident memory stays below 4 GB
