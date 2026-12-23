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
