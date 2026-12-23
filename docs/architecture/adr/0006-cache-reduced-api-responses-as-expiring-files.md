---
id: ADR-0006
title: Cache Companies House API responses as reduced, expiring files
status: approved
owner:
approved_by: robjohnhill
supersedes:
date: 2026-12-23
---

# ADR-0006: Cache Companies House API responses as reduced, expiring files

## Context and problem statement
The officer and disqualification loads make many rate-limited requests, so
accepted responses are cached and reused (REQ-DISQ-010, 011). The responses hold
personal data that no report needs (address, nationality, occupation), which must
not be stored (REQ-NFR-005), and what is stored must expire (REQ-DISQ-049).

## Considered options
1. Cache the raw response bodies as files.
2. Cache only the fields the requirements use, one JSON file per response.
3. Cache in tables of the DuckDB database.

## Decision outcome
**Chosen: option 2.** Option 1 stores data we must not keep. Option 3 mixes
short-lived copies with the data and needs a commit after every request.

- Every response is reduced by an allow-list before it is written. The loads read
  only the reduced form, so a fresh and a cached response behave the same.
  Dates of birth keep year and month only; search results keep no name.
- File and directory names are SHA-256 hashes of the base URL and of the request
  identity, so no name, number or ID appears in a path, and fixture responses are
  never used for the real service.
- Each file records when the response was received. Expiry and `fetched_at` use
  that time, not the file's modification time.
- Everything sits under `<raw>/companies-house/`; purging touches nothing else.

### Consequences
- Good: no unused personal data at rest; expiry is a file deletion; the cache can
  be deleted at any time.
- Bad: a later feature that needs another field must add it to the allow-list and
  change the cache format version, then fetch everything again. Raw responses are
  not available to debug a parsing problem.
