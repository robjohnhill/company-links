# id: 001-load-companies-house-basic-company
# title: Load Companies House basic company data into DuckDB: Acceptance scenarios
# status: approved
# owner:
# approved_by: Robert Hill
# supersedes:
# revised: 2027-01-02 by 004-load-find-tender-contract-awards

# All data is synthetic. Snapshot files use the real Companies House header layout,
# including leading spaces. Columns not shown in a table are left empty.

Feature: Load Companies House basic company data into DuckDB

  @smoke @REQ-CH-001
  Scenario: Initialising creates the schema
    When I run "links db init"
    Then the exit code is 0
    And the table "companies" has the columns "company_number, name, status, category, incorporation_date, dissolution_date, postcode, sic_codes, snapshot_date, name_key, postcode_key"
    And the table "load_runs" has the columns "feed, source_file, snapshot_date, rows, rejected_rows, repaired_rows, started_at, finished_at, suppliers_without_id, unsuccessful_awards, republished_awards"

  @REQ-CH-002
  Scenario: Initialising again keeps existing data
    Given a database with the snapshot dated 2026-12-01 of 3 companies loaded
    When I run "links db init"
    Then the exit code is 0
    And "companies" has 3 rows
    And "load_runs" has 1 row

  @REQ-CH-003
  Scenario Outline: The database location can be chosen
    When I run db init with the database chosen by <method>
    Then the exit code is 0
    And the database file "<path>" exists

    Examples:
      | method                                      | path               |
      | neither --db nor LINKS_DB                   | data/links.duckdb  |
      | LINKS_DB "env.duckdb"                       | env.duckdb         |
      | LINKS_DB "env.duckdb" and --db "opt.duckdb" | opt.duckdb         |

  @REQ-CH-004 @REQ-CH-005
  Scenario: The newest "as one file" zip is downloaded from the given base URL
    Given a fixture download site whose page links:
      | file                                        |
      | BasicCompanyDataAsOneFile-2026-12-01.zip    |
      | BasicCompanyDataAsOneFile-2026-11-01.zip    |
      | BasicCompanyData-2026-12-01-part1_7.zip     |
    When I run "links download companies" with --base-url set to the fixture site
    Then the exit code is 0
    And the raw directory contains only "BasicCompanyDataAsOneFile-2026-12-01.zip"
    And the downloaded file is identical to the one served

  @REQ-CH-006
  Scenario: An already downloaded zip is not fetched again
    Given a fixture download site offering "BasicCompanyDataAsOneFile-2026-12-01.zip"
    And that zip is already in the raw directory
    When I run "links download companies" with --base-url set to the fixture site
    Then the exit code is 0
    And the fixture site received no request for the zip
    And the file in the raw directory is unchanged

  @REQ-CH-007
  Scenario Outline: An unusable download page is an error
    Given a fixture download site where <problem>
    When I run "links download companies" with --base-url set to the fixture site
    Then the exit code is not 0
    And an error message is printed
    And the raw directory contains no zip

    Examples:
      | problem                           |
      | the page returns HTTP 500         |
      | the page links only the part zips |

  @REQ-CH-008
  Scenario: An interrupted download leaves no file behind
    Given a fixture download site that closes the connection halfway through the zip
    When I run "links download companies" with --base-url set to the fixture site
    Then the exit code is not 0
    And the raw directory has no file named "BasicCompanyDataAsOneFile-2026-12-01.zip"

  @smoke @REQ-CH-009 @REQ-CH-013
  Scenario Outline: A snapshot loads from a CSV or a zip
    Given an initialised database
    And a snapshot <format> file dated 2026-12-01 with companies:
      | CompanyName     | CompanyNumber | CompanyStatus | CompanyCategory         | RegAddress.PostCode |
      | ALPHA TEST LTD  | TS000001      | Active        | Private Limited Company | ZZ1 1ZZ             |
      | BETA TEST PLC   | TS000002      | Liquidation   | Public Limited Company  | ZZ2 2ZZ             |
    When I load the snapshot file
    Then the exit code is 0
    And "companies" contains exactly:
      | company_number | name           | status      | category                | postcode | snapshot_date |
      | TS000001       | ALPHA TEST LTD | Active      | Private Limited Company | ZZ1 1ZZ  | 2026-12-01    |
      | TS000002       | BETA TEST PLC  | Liquidation | Public Limited Company  | ZZ2 2ZZ  | 2026-12-01    |

    Examples:
      | format |
      | CSV    |
      | zip    |

  @REQ-CH-010
  Scenario Outline: Company numbers are normalised
    Given an initialised database
    And a snapshot with a company numbered "<source>"
    When I load the snapshot file
    Then the stored company number is "<stored>"

    Examples:
      | source   | stored   |
      | 1234     | 00001234 |
      | 00001234 | 00001234 |
      | ts000001 | TS000001 |

  @REQ-CH-011
  Scenario: Dates are read as day, month, year
    Given an initialised database
    And a snapshot with a company with IncorporationDate "03/04/2001" and DissolutionDate ""
    When I load the snapshot file
    Then its incorporation_date is 2001-04-03
    And its dissolution_date is null

  @REQ-CH-011
  Scenario: A dissolution date is stored
    Given an initialised database
    And a snapshot with a company with IncorporationDate "03/04/2001" and DissolutionDate "05/06/2020"
    When I load the snapshot file
    Then its dissolution_date is 2020-06-05

  @REQ-CH-012
  Scenario Outline: SIC codes are stored as a list of codes
    Given an initialised database
    And a snapshot with a company with SIC texts "<first>" and "<second>"
    When I load the snapshot file
    Then its sic_codes are "<codes>"

    Examples:
      | first                  | second                | codes       |
      | 62012 - Invented trade | 70229 - Another trade | 62012,70229 |
      | None Supplied          |                       |             |

  @REQ-CH-012
  Scenario: All four SIC columns are read in order
    Given an initialised database
    And a snapshot with a company with SIC texts "62012 - One", "70229 - Two", "47110 - Three" and "01110 - Four"
    When I load the snapshot file
    Then its sic_codes are "62012,70229,47110,01110"

  @REQ-CH-014
  Scenario: Reloading the same snapshot does not duplicate rows
    Given a database with the snapshot dated 2026-12-01 of 3 companies loaded
    When I load the same snapshot file again
    Then the exit code is 0
    And "companies" has 3 rows

  @REQ-CH-015
  Scenario: A newer snapshot replaces the table contents
    Given a database with a snapshot dated 2026-11-01 of companies "TS000001" and "TS000002" loaded
    And a snapshot file dated 2026-12-01 of companies "TS000002" and "TS000003"
    When I load the snapshot file
    Then "companies" holds only the company numbers "TS000002" and "TS000003"
    And every row has snapshot_date 2026-12-01

  @REQ-CH-016
  Scenario: Each successful load is recorded
    Given a database with the snapshot dated 2026-12-01 of 3 companies loaded
    When I load the same snapshot file again
    Then "load_runs" has 2 rows
    And each row has feed "companies", the snapshot file name, snapshot_date 2026-12-01 and rows 3
    And each row has rejected_rows 0
    And each row has repaired_rows 0
    And each row has a started_at that is not after its finished_at

  @REQ-CH-017
  Scenario Outline: A failed load changes nothing
    Given a database with the snapshot dated 2026-11-01 of 3 companies loaded
    When I load a snapshot file that <problem>
    Then the exit code is not 0
    And an error message is printed
    And "companies" is unchanged
    And "load_runs" has 1 row

    Examples:
      | problem                                    |
      | does not exist                             |
      | has no date in its name                    |
      | is a corrupt zip                           |
      | is a zip with no CSV                       |
      | has no CompanyNumber column                |
      | has IncorporationDate "31/02/2001"         |
      | has a last row with too few fields         |
      | has a last row with too many fields        |
      | is cut off inside a quoted field           |
      | has a header row and no data rows          |
      | has rows that all lack a company number    |

  @REQ-CH-028 @REQ-CH-029
  Scenario Outline: A bad row is reported by line number without its content
    Given a database with the snapshot dated 2026-11-01 of 3 companies loaded
    And a snapshot file dated 2026-12-01 whose line 3 <problem>
    When I load the snapshot file
    Then the exit code is not 0
    And the error message gives line 3 and the cause
    And the output contains no value from any data row of the snapshot

    Examples:
      | problem                          |
      | has IncorporationDate "31/02/2001" |
      | has too few fields               |
      | has too many fields              |
      | is cut off inside a quoted field |

  @REQ-CH-018
  Scenario Outline: Company names get a matching key
    Given an initialised database
    And a snapshot with a company named "<name>"
    When I load the snapshot file
    Then its name_key is "<key>"

    Examples:
      | name                                | key                         |
      | The Invented Widget Company Limited | INVENTED WIDGET COMPANY LTD |
      | INVENTED  WIDGETS (THEALE) LTD.     | INVENTED WIDGETS THEALE LTD |
      | Invented & Sons Limited             | INVENTED AND SONS LTD       |
      | Invented&Sons Limited               | INVENTED AND SONS LTD       |
      | SMITH-JONES INVENTED LIMITED        | SMITH JONES INVENTED LTD    |
      | SMITH JONES INVENTED LIMITED        | SMITH JONES INVENTED LTD    |
      | Smith/Jones Invented Ltd            | SMITH JONES INVENTED LTD    |

  @REQ-CH-019
  Scenario Outline: Legal suffixes are standardised only at the end of a name
    Given an initialised database
    And a snapshot with a company named "<name>"
    When I load the snapshot file
    Then its name_key is "<key>"

    Examples:
      | name                                                       | key                   |
      | Invented Widgets Limited                                   | INVENTED WIDGETS LTD  |
      | Invented Widgets Ltd                                       | INVENTED WIDGETS LTD  |
      | Teclynnau Dychmygol Cyfyngedig                             | TECLYNNAU DYCHMYGOL LTD |
      | Teclynnau Dychmygol Cyf.                                   | TECLYNNAU DYCHMYGOL LTD |
      | Invented Widgets Public Limited Company                    | INVENTED WIDGETS PLC  |
      | INVENTED WIDGETS P.L.C.                                    | INVENTED WIDGETS PLC  |
      | Teclynnau Dychmygol Cwmni Cyfyngedig Cyhoeddus             | TECLYNNAU DYCHMYGOL PLC |
      | Teclynnau Dychmygol CCC                                    | TECLYNNAU DYCHMYGOL PLC |
      | Invented Partners Limited Liability Partnership            | INVENTED PARTNERS LLP |
      | Invented Partners LLP                                      | INVENTED PARTNERS LLP |
      | Partneriaid Dychmygol Partneriaeth Atebolrwydd Cyfyngedig  | PARTNERIAID DYCHMYGOL LLP |
      | Partneriaid Dychmygol PAC                                  | PARTNERIAID DYCHMYGOL LLP |
      | Invented Garden Community Interest Company                 | INVENTED GARDEN CIC   |
      | Invented Garden C.I.C.                                     | INVENTED GARDEN CIC   |
      | Invented Fund Limited Partnership                          | INVENTED FUND LP      |
      | Invented Fund LP                                           | INVENTED FUND LP      |
      | Limited Editions Invented Group                            | LIMITED EDITIONS INVENTED GROUP |
      | Cyf Invented Trading                                       | CYF INVENTED TRADING  |

  @REQ-CH-020
  Scenario Outline: Postcodes get a matching key
    Given an initialised database
    And a snapshot with a company with postcode "<postcode>"
    When I load the snapshot file
    Then its postcode_key is "<key>"

    Examples:
      | postcode  | key      |
      | zz11zz    | ZZ1 1ZZ  |
      | ZZ1   1ZZ | ZZ1 1ZZ  |
      | zz9z 9zz  | ZZ9Z 9ZZ |

  @REQ-CH-023
  Scenario Outline: A value that is not a UK postcode has no matching key
    Given an initialised database
    And a snapshot with a company with postcode "<postcode>"
    When I load the snapshot file
    Then the exit code is 0
    And its postcode_key is null
    And its postcode is "<postcode>"

    Examples:
      | postcode     |
      | 99999        |
      | ZZ1          |
      | INVENTEDLAND |

  @REQ-CH-023
  Scenario: An empty postcode has no matching key
    Given an initialised database
    And a snapshot with a company with postcode ""
    When I load the snapshot file
    Then the exit code is 0
    And its postcode_key is null

  @smoke @REQ-CH-021
  Scenario: Stats print counts only
    Given a database with a snapshot dated 2026-12-01 loaded containing:
      | CompanyName    | CompanyNumber | CompanyStatus | RegAddress.PostCode |
      | ALPHA TEST LTD | TS000001      | Active        | ZZ1 1ZZ             |
      | BETA TEST LTD  | TS000002      | Active        | ZZ2 2ZZ             |
      | GAMMA TEST LTD | TS000003      | Liquidation   | ZZ3 3ZZ             |
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "Active: 2"
    And the output has the line "Liquidation: 1"
    And the output has the line "Latest snapshot: 2026-12-01"
    And the output has the line "Rejected rows: 0"
    And the output has the line "Repaired rows: 0"
    And the output contains no company name, number or postcode from the snapshot

  @REQ-CH-021
  Scenario: A contracts load does not change the company load counts
    Given a database with a snapshot dated 2026-12-01 loaded with 1 company and 2 rejected rows
    And a later successful contracts load from a local fixture search service with no releases
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "Latest snapshot: 2026-12-01"
    And the output has the line "Rejected rows: 2"

  @REQ-CH-022
  Scenario: An older snapshot is refused
    Given a database with the snapshot dated 2026-12-01 of 3 companies loaded
    And a snapshot file dated 2026-11-01 of companies "TS000008" and "TS000009"
    When I load the snapshot file
    Then the exit code is not 0
    And an error message is printed
    And "companies" is unchanged
    And "load_runs" has 1 row

  @REQ-CH-024
  Scenario: Loading creates the database and schema
    Given there is no database file
    And a snapshot file dated 2026-12-01 of companies "TS000001" and "TS000002"
    When I load the snapshot file
    Then the exit code is 0
    And "companies" has 2 rows
    And "load_runs" has 1 row

  @REQ-CH-025
  Scenario Outline: Stats with nothing loaded
    Given <database>
    When I run "links stats"
    Then the exit code is 0
    And the output has the line "no snapshot loaded"

    Examples:
      | database                |
      | there is no database file |
      | an empty database file  |
      | an initialised database |

  @REQ-CH-026 @REQ-CH-009 @REQ-CH-016 @REQ-CH-021
  Scenario: Rows without a company number are rejected and counted
    Given an initialised database
    And a snapshot file dated 2026-12-01 with companies:
      | CompanyName    | CompanyNumber | CompanyStatus |
      | ALPHA TEST LTD | TS000001      | Active        |
      | BETA TEST LTD  |               | Active        |
      | GAMMA TEST LTD |               | Active        |
    When I load the snapshot file
    Then the exit code is 0
    And "companies" holds only the company number "TS000001"
    And the latest "load_runs" row has rows 1 and rejected_rows 2
    When I run "links stats"
    Then the output has the line "Active: 1"
    And the output has the line "Rejected rows: 2"

  @REQ-CH-027 @REQ-CH-029
  Scenario: A duplicate company number fails the load
    Given a database with the snapshot dated 2026-11-01 of 3 companies loaded
    And a snapshot file dated 2026-12-01 of companies "1234" and "00001234"
    When I load the snapshot file
    Then the exit code is not 0
    And the error message names "00001234"
    And the output contains no company name from the snapshot
    And "companies" is unchanged
    And "load_runs" has 1 row

  # Snapshot headers have 55 fields. A "split" record is written as two physical
  # lines: the line break falls between two fields, outside quotes, and the second
  # line starts with the comma, so its first field is empty.

  @REQ-CH-030 @REQ-CH-009 @REQ-CH-016 @REQ-CH-021
  Scenario: A record split across two lines is repaired
    Given an initialised database
    And a snapshot file dated 2026-12-01 of companies "TS000001", "TS000002" and "TS000003"
    And the record of "TS000002" is split into a line of 52 fields and a line of 4 fields
    When I load the snapshot file
    Then the exit code is 0
    And "companies" holds only the company numbers "TS000001", "TS000002" and "TS000003"
    And every column of "TS000002" holds the same value as if its record had not been split
    And the latest "load_runs" row has rows 3, rejected_rows 0 and repaired_rows 1
    When I run "links stats"
    Then the output has the line "Repaired rows: 1"

  @REQ-CH-030 @REQ-CH-017 @REQ-CH-028 @REQ-CH-029
  Scenario Outline: A split record that cannot be repaired fails the load
    Given a database with the snapshot dated 2026-11-01 of 3 companies loaded
    And a snapshot file dated 2026-12-01 whose record starting on line 3 is split into a line of 52 fields and a line of <second> fields
    When I load the snapshot file
    Then the exit code is not 0
    And the error message gives line 3 and the cause
    And the output contains no value from any data row of the snapshot
    And "companies" is unchanged
    And "load_runs" has 1 row

    Examples:
      | second |
      | 3      |
      | 5      |

  @REQ-CH-030
  Scenario: A line starting with a comma inside a quoted field is not a split record
    Given an initialised database
    And a snapshot with a company whose quoted CompanyName contains a line break followed by a comma
    When I load the snapshot file
    Then the exit code is 0
    And its name keeps the line break and the comma
    And the latest "load_runs" row has rows 1, rejected_rows 0 and repaired_rows 0

  @REQ-CH-031
  Scenario: Empty lines are ignored
    Given an initialised database
    And a snapshot file dated 2026-12-01 of companies "TS000001" and "TS000002"
    And the file has an empty line between the two data rows and another at the end
    When I load the snapshot file
    Then the exit code is 0
    And "companies" holds only the company numbers "TS000001" and "TS000002"
    And the latest "load_runs" row has rows 2, rejected_rows 0 and repaired_rows 0

  @REQ-CH-028 @REQ-CH-030 @REQ-CH-031
  Scenario: Line numbers count physical lines
    Given a database with the snapshot dated 2026-11-01 of 3 companies loaded
    And a snapshot file dated 2026-12-01 with an empty line 2, a split record on lines 3 and 4, and a row with too few fields on line 5
    When I load the snapshot file
    Then the exit code is not 0
    And the error message gives line 5 and the cause
    And "companies" is unchanged
    And "load_runs" has 1 row

  @manual @REQ-NFR-001 @REQ-NFR-002
  Scenario: A full snapshot loads in time and in bounded memory
    Given the current full Companies House snapshot on a laptop with 4 CPU cores, 16 GB of memory and an SSD
    When I load it while measuring elapsed time and peak resident memory
    Then the load finishes in under 10 minutes
    And peak resident memory stays below 4 GB
