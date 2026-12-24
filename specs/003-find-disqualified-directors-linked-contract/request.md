---
issue: #3
---
# Request

Find disqualified directors linked to contract-winning companies

The first insight: possible disqualified directors still appointed to companies,
and which of those companies hold public contracts.

Sources (Companies House public data API, free key in COMPANIES_HOUSE_API_KEY,
600 requests per 5 minutes):
- company officers: /company/{company_number}/officers
- disqualified officer search: /search/disqualified-officers?q=NAME (there is no
  public bulk list of all disqualified officers, so search by name)
- disqualification details: /disqualified-officers/natural/{officer_id}, with
  disqualification start and end dates and the companies named.
A disqualified officer's ID is not the same as an appointment officer ID, so the
link is a possible match on name plus date of birth (month and year).

What I want:
- `links load officers` fetches officers for companies linked to contracts (from
  feature 002), caching responses, throttled, resumable.
- `links load disqualifications` searches each distinct officer name, fetches the
  details of candidates, and stores disqualifications.
- Matching: officer ↔ disqualification on normalised full name and birth month/year,
  recorded with method and evidence.
- Flag where an appointment overlaps a disqualification period.
- `links report disqualified --out reports/` writes a local Markdown and CSV report:
  each possible match with evidence (source IDs, dates, match method), the company,
  and its contracts and values. Wording per CLAUDE.md: "possible match",
  "appointment overlaps disqualification period: verify". Stats print counts only.

Tests use synthetic API responses from a local fixture server; never the real API.

Facts from the Companies House public data API reference (no key was available to sample real responses,
so verify field names against the reference when designing, and keep the parsers tolerant of missing fields):
- Authentication: HTTP Basic, the API key as the user name and an empty password. Base URL
  https://api.company-information.service.gov.uk.
- `GET /company/{company_number}/officers?items_per_page=100&start_index=N` returns `items[]`,
  `total_results`, `items_per_page`, `start_index`. Each item has `name` ("SURNAME, Forename Middle"),
  `officer_role`, `appointed_on`, `resigned_on` (absent while active), `date_of_birth` {`month`, `year`}
  (natural persons only) and `links.officer.appointments` ("/officers/{officer_id}/appointments").
- `GET /search/disqualified-officers?q=NAME&items_per_page=100&start_index=N` returns `items[]` with
  `title` ("Forename Middle SURNAME"), `date_of_birth` (a date string), `kind` and `links.self`
  ("/disqualified-officers/natural/{officer_id}" or ".../corporate/...").
- `GET /disqualified-officers/natural/{officer_id}` returns `forename`, `other_forenames`, `surname`,
  `date_of_birth`, `disqualifications[]` (each with `disqualified_from`, `disqualified_until`,
  `reason` {`description_identifier`, `act`, `section`}, `company_names[]`, `case_identifier`) and
  `permissions_to_act[]` (each with `company_names[]`, `granted_on`, `expires_on`, `court_name`).
- A court can give permission to act despite a disqualification: an overlapping appointment at a company
  named in `permissions_to_act` during the permission period is not a lead; report it separately as
  "permission to act granted".
- Name order differs between the two sources ("SURNAME, Forenames" vs "Forenames SURNAME"): normalise both
  to the same key (forenames then surname, upper case, punctuation removed).

This feature builds on features 001 (companies, PR #4) and 002 (contracts and supplier links, PR #5).

## Clarification from @robjohnhill (owner, via Claude under R17) 2026-12-23 23:37 UTC

Answers to Gate 1 (owner, via Claude under R17):

1. Retention: take the suggested default. Each successful load deletes officer, search and disqualification
   cache entries older than its `--max-age` (30 days by default); the database keeps only the latest load.
2. Incomplete responses: a missing or unreadable `items` list fails the load and is not cached, unless the
   response says there are no results (`total_results` is 0). A list that ends before `total_results` is
   reached fails the load and is not cached. Tolerance applies only to fields inside an item.
3. Dates: a `resigned_on` that is present but unreadable means the officer is NOT current (counted as
   "unreadable dates" in stats). An unreadable `disqualified_until` is treated as open-ended, and the report
   labels it "end date unreadable: verify".
4. HTTP 404: on a name search it means no results for that name (not a failure); on a later page of any
   list it fails the load.
5. Permission to act: the report lists these matches in a separate section "Permission to act granted",
   with the permission's company names, granted and expiry dates and court; the CSV has the same columns;
   the counts line shows how many. Add a report scenario with a non-zero count.
6. CSV label: add a `match_label` column with exactly one of "possible match",
   "possible match: appointment overlaps disqualification period: verify", or
   "possible match: permission to act granted", and check it in the CSV scenario.
7. Testability: start "Reloading officers replaces the earlier rows" from the fixture case with both loads
   run, so `disqualification_matches` goes from 1 row to 0.
8. Risks accepted: (a) privacy: processing officer names and birth month/year for linked companies is
   needed for the purpose, with the retention in answer 1, possible-match wording and counts-only output;
   (b) secrets: the key is sent only over HTTPS; with `--base-url` it is sent over plain HTTP only to
   localhost/127.0.0.1 (tests), and any other non-HTTPS base URL is refused with an error before any request.

## Change after the feature passed P7 (2026-12-24 18:19 UTC)

Factory rule R23 (REQ-RDC-001): a feature that reads external data needs at least one `@realdata` acceptance scenario that runs it on a small real sample, checks counts and invariants only (never names, dates of birth or company numbers), and is tagged `@needs:COMPANIES_HOUSE_API_KEY`. This feature calls the Companies House API and has none, so its real-data check cannot run.

Add `@realdata @needs:COMPANIES_HOUSE_API_KEY` scenarios that, against the real API and real Contracts Finder awards for one short window (for example one day): load the awards and links, run `links load officers`, `links load disqualifications` and the report, and check invariants such as: every command exits 0; the officers count is at least the number of linked companies found; "not found" is a small share of linked companies; every possible match in the report has a disqualification; the report and the output contain no key. Keep the sample small enough to finish in about 15 minutes within the API rate limit (REQ-DISQ-007); if the CLI has no way to bound the sample, add one. The data stays in the scenario's temporary folder, never in git. The normal suite excludes `@realdata`; the project's `realdata` command runs them.
