# company-links

Links UK public-sector data feeds on real identifiers to surface integrity
insights, starting with: **disqualified directors still linked to active
companies, and which of those companies win public contracts.**

Built and delivered by the [software factory](https://github.com/robjohnhill/software-factory).

## Feeds (first set)

| Feed | Source | Links by |
|---|---|---|
| Basic company data | Companies House free monthly bulk CSV | company number |
| Disqualified officers | Companies House public data API (free key) | officer name + date of birth, company number |
| Contract awards | Contracts Finder OCDS API | supplier company number (often), else normalised name + postcode |

## Data protection

This repository holds **code and synthetic test fixtures only**. Real data and
reports stay on the machine that runs the pipeline (`data/`, git-ignored).
Disqualification records are personal data; a match is a lead to verify, never
a finding. See `CLAUDE.md`.
