# Add source and resolution-guide provenance to Conforma Jira tickets

Status: **PLAN READY — AWAITING IMPLEMENTATION**

## Context and problem

Conforma Jira descriptions currently use a branch-based source CSV link, and
the resolution-guide link is posted as a non-blocking comment after submission.
That does not preserve the exact commits used for the analysis and guide.

The source commit is available before Jira synchronization. The resolution
guide commit exists only after GitHub submission. The workflow therefore needs
two verification points and a deterministic post-submission Jira description
update.

The following Mermaid diagram is proposed in this document:

```mermaid
flowchart TD
    F[Fetch CSV] --> S[Persist source path and commit]
    S --> J[Jira dry-run and approved create/repair]
    J --> G[Submit resolution guide]
    G --> R[Persist guide path and commit]
    R --> U[Update affected Jira descriptions]
    U --> V[Re-fetch and verify both pinned links]
    V --> D[Complete workflow]
```

## Phase checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Define provenance contract](#phase-11--define-provenance-contract) | NOT STARTED |
| [Phase 1.2 — Add commit-pinned URL helpers](#phase-12--add-commit-pinned-url-helpers) | NOT STARTED |
| [Phase 1.3 — Test provenance formatting](#phase-13--test-provenance-formatting) | NOT STARTED |
| [Phase 2.1 — Persist source and guide commit metadata](#phase-21--persist-source-and-guide-commit-metadata) | NOT STARTED |
| [Phase 2.2 — Track all affected Jira tickets](#phase-22--track-all-affected-jira-tickets) | NOT STARTED |
| [Phase 2.3 — Test metadata and ticket-set persistence](#phase-23--test-metadata-and-ticket-set-persistence) | NOT STARTED |
| [Phase 3.1 — Update descriptions idempotently](#phase-31--update-descriptions-idempotently) | NOT STARTED |
| [Phase 3.2 — Verify after guide submission](#phase-32--verify-after-guide-submission) | NOT STARTED |

## Phase 1.1 — Define provenance contract

- The source URL uses the exact fetched CSV path and source commit SHA.
- The resolution-guide URL uses the exact submitted guide path and the commit
  SHA containing that path. Persist this separately from the Contents API
  file `blob_sha`; a blob SHA is not a commit SHA.
- Both links are stored in a marked description block, not only in comments.
- The block has stable start/end markers. Updates replace only the marked
  block and preserve all user text outside it.
- Exactly one block must remain after every successful update.
- Before guide submission, only the source link is required. Completion requires
  both links after guide submission and verification.
- The guide submission step persists `{repo, path, commit_sha, blob_sha}` in the
  active context. Source metadata persists `{repo, path, commit_sha}` from
  `fetch-metadata.json`.

### Definition of done

The contract defines exact fields, sequencing, markers, and failure behavior;
tests cover every formatting branch and modified scripts exceed 99% line,
branch, and callable coverage.

## Phase 1.2 — Add commit-pinned URL helpers

- Add shared helpers that reject missing or malformed commit/path metadata.
- Build GitHub blob URLs from explicit repository, commit, and path values.
- Do not fall back to branch URLs when a commit is missing.
- Update the existing fetched-report URL validation and all source-report call
  sites, including Jira creation, prefilled Jira URLs, and guide rendering, to
  use the commit-pinned helper.
- Reuse the helpers in Jira descriptions and resolution-guide rendering where
  the same provenance is displayed.

### Definition of done

The helpers produce stable URLs for source and guide paths and fail closed for
missing metadata, with strict coverage above 99%.

## Phase 1.3 — Test provenance formatting

Add tests for exact source and guide commit URLs, missing metadata, malformed
paths, stable markers, replacement of an existing block, and preservation of
text outside the block.

### Definition of done

Tests pin the exact URL strings and idempotent block behavior without relying
on network access.

## Phase 2.1 — Persist source and guide commit metadata

- During fetch, persist source path and commit SHA in the active context and
  include them in the Jira preview identity.
- During successful guide submission, persist the returned guide path and
  commit SHA in the active context. Resolve the containing commit explicitly if
  the GitHub Contents API returns only the file blob SHA.
- Treat missing or inconsistent metadata as a deterministic failure.

### Definition of done

Both metadata records survive process boundaries and are validated before
their corresponding workflow stage proceeds; modified scripts exceed 99%
line, branch, and callable coverage.

## Phase 2.2 — Track all affected Jira tickets

Persist an explicit `provenance_ticket_keys` list containing every created,
adopted, reopened, repaired, or already-managed ticket affected by the run.
Ambiguous or merely related candidates are excluded from this list and are
reported separately without description mutation. Define each outcome in the
persisted synchronization schema before implementation.

### Definition of done

The persisted ticket set is deterministic, deduplicated, and auditable, with
tests covering created, adopted, repaired, reopened, skipped, and ambiguous
cases.

## Phase 2.3 — Test metadata and ticket-set persistence

Add tests for source metadata persistence, guide metadata persistence, missing
metadata failures, multiple tickets receiving the same provenance, and exact
ticket-set membership.

### Definition of done

All success and error paths are covered above 99% line, branch, and callable
coverage for modified scripts.

## Phase 3.1 — Update descriptions idempotently

- Add the marked provenance block to every ticket in
  `provenance_ticket_keys`.
- Replace an existing marked block rather than appending a duplicate.
- Preserve text outside the markers.
- Re-fetch every updated ticket and require exactly one block containing both
  expected commit-pinned URLs.

### Definition of done

Description updates are automatically applied after the already-confirmed
guide submission because they add technical references, not substantive
violation content. They are idempotent, verified, and fail explicitly on any
partial or ambiguous result.

## Phase 3.2 — Verify after guide submission

- Before guide submission, verify the source URL and source commit.
- After guide submission, verify the returned guide commit and path.
- Update all affected Jira descriptions, then re-fetch and verify both links.
- Do not request a second user confirmation for this technical-reference
  update; report the exact updates and verification result deterministically.
- Only after post-submission verification succeeds may the workflow report
  completion and publish the final resolution guide status.
- Assert that the submitted guide's Jira columns contain the authoritative
  ticket-key set. Do not regenerate or resubmit the guide solely for this
  assertion.

### Definition of done

The end-to-end workflow proves both commit-pinned links in every affected Jira
description and preserves Jira identifiers in the final guide. Full affected
tests and the repository's greater-than-99% line, branch, and callable
coverage gate pass.

## Completion rule

Keep this document in `todo/` until implementation, strict validation, and the
user's explicit completion confirmation are complete. Then move it to the
adjacent `done/` directory and index the completed record.
