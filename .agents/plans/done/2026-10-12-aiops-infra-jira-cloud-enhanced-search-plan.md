# Jira Cloud Enhanced Search Migration Implementation Plan

> **For agentic workers:** Execute this plan phase by phase. Keep the checklist and handover current after each phase. Use a fresh worktree for implementation, preserve unrelated user changes, and obtain explicit user confirmation before treating the work as delivered.

**Goal:** Migrate all shared Jira issue searches from the removed numeric-offset endpoint to Jira Cloud enhanced search so Conforma discovery returns complete results without deprecated API failures.

**Architecture:** Centralize Jira Cloud page retrieval in `scripts/jira_ops.py`. The shared primitive will request raw enhanced-search pages, follow opaque `nextPageToken` values, normalize issues into the existing repository result fields, and fail closed on malformed pagination or search errors. Direct searches and the audit-oriented paginated search will share this implementation; no Jira Data Center branch or deprecated fallback remains.

**Tech Stack:** Python 3, `jira` Python client `>=3.10.5`, pytest, coverage.py with branch coverage, `uv.lock`, repository pre-commit checks, and the deterministic Conforma workflow.

**Spec:** The design decisions are restated in this document under “Decisions and Constraints”; this is a bounded change to the existing Jira search flow, so no separate design specification is required.

## Context and Problem

The active Conforma run for `rhoai-3.6-ea.2` failed while Jira discovery requested a later page through `JIRA.search_issues(startAt=...)`. The installed Jira client raises before making that request because Jira Cloud removed the legacy `/rest/api/3/search` endpoint. The repository still declares `jira>=3.8`, while enhanced search was introduced in version 3.10.0.

Several callers invoke `jira_ops.search_issues()` directly with large `max_results` values and assume the result is complete. `component_catalog_ops.py`, which is used by the Conforma analysis and exception workflows, also calls the Jira client directly. Migrating only `search_issues_paginated()` would therefore leave direct callers vulnerable to first-page truncation. Jira Data Center is no longer in scope.

The diagram is proposed in this plan and shows the intended shared flow:

```mermaid
flowchart TD
    A[search_issues or search_issues_paginated] --> B[Fetch enhanced Jira Cloud page]
    B --> C{Search error or malformed page?}
    C -->|Yes| D[Raise JiraSearchError]
    C -->|No| E[Normalize issues and record page audit]
    E --> F{isLast or no nextPageToken?}
    F -->|Yes| G[Return collected issues and complete true]
    F -->|No| H{Repeated token or no new issue identities?}
    H -->|Yes| D
    H -->|No| I[Fetch nextPageToken]
    I --> B
```

## Plan Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Establish baseline and reconcile worktree](#phase-11--establish-baseline-and-reconcile-worktree) | Complete |
| [Phase 1.2 — Raise the Jira dependency floor](#phase-12--raise-the-jira-dependency-floor) | Complete |
| [Phase 1.3 — Define enhanced-search page fixtures](#phase-13--define-enhanced-search-page-fixtures) | Complete |
| [Phase 2.1 — Implement one enhanced-search page](#phase-21--implement-one-enhanced-search-page) | Complete |
| [Phase 2.2 — Implement token pagination](#phase-22--implement-token-pagination) | Complete |
| [Phase 2.3 — Remove deprecated and Data Center search paths](#phase-23--remove-deprecated-and-data-center-search-paths) | Complete |
| [Phase 2.4 — Update shared Jira search tests](#phase-24--update-shared-jira-search-tests) | Complete |
| [Phase 2.5 — Run focused coverage](#phase-25--run-focused-coverage) | Complete |
| [Phase 2.6 — Migrate Conforma catalog audit search](#phase-26--migrate-conforma-catalog-audit-search) | Complete |
| [Phase 3.1 — Run repository verification](#phase-31--run-repository-verification) | Complete |
| [Phase 3.2 — Review the implementation in fresh context](#phase-32--review-the-implementation-in-fresh-context) | Complete |
| [Phase 3.3 — Rerun the failed Conforma workflow stage](#phase-33--rerun-the-failed-conforma-workflow-stage) | Deferred |
| [Phase 3.4 — Complete handover and request confirmation](#phase-34--complete-handover-and-request-confirmation) | Complete |

## Decisions and Constraints

- Use Jira Cloud enhanced search through `JIRA.enhanced_search_issues(jql_str=..., nextPageToken=..., maxResults=..., fields=..., json_result=True)`.
- Fetch all pages in the shared primitive; callers must not receive an unmarked first-page-only result.
- Follow only Jira’s opaque `nextPageToken`; remove numeric `startAt` handling from this search flow.
- Remove the Jira Data Center search branch because no Data Center Jira is used by this repository.
- Do not fall back to the removed legacy search endpoint.
- Set normalized `total` to the number of collected issues; set `complete` from the terminal enhanced-search state.
- Require a dictionary response with a list-valued `issues`, an optional boolean `isLast`, and an optional non-empty string `nextPageToken`.
- Fail on Jira errors, missing required response fields, invalid token types, contradictory terminal state, repeated tokens, duplicate identities, or an empty/non-progressing page carrying a token. Never turn an unknown search result into an empty successful result.
- Preserve existing normalized issue fields and explicit `field_errors` behavior for unavailable fields.
- Raise the dependency floor to `jira>=3.10.5`; update `uv.lock` and verify it remains at the tested `jira==3.10.5` resolution. The higher floor avoids known field-list behavior concerns in the first enhanced-search release.
- Modify only the Jira primitive, the Conforma catalog caller, their owner tests and directly affected downstream fixtures, dependency metadata, lockfile, and this plan unless verification identifies another directly necessary caller.
- Every modified Python script must exceed 99% line, branch, and callable coverage. No coverage pragmas may hide executable behavior.
- Do not create Jira tickets, update Jira data, publish anything, or rerun the complete Conforma report until implementation verification is complete.
- Do not use `--no-verify`; the repository-managed hook is part of the quality gate.
- Record each completed phase’s commands, outcomes, coverage, review notes, and residual risks in a `### Phase N Handover` subsection under this plan’s `## Handover`; never rely on chat history for continuation.

## Review Focus

- A first enhanced page with a continuation token must cause another request and return all issues. Test in Phase 2.2.
- A terminal page with `isLast: true` and no token must return `complete: true`. Test in Phase 2.2.
- A response without a numeric `total` must use the collected issue count rather than inventing a server total. Test in Phase 2.1.
- A repeated continuation token or repeated full issue page must raise `JiraSearchError` rather than loop. Test in Phase 2.2.
- An enhanced-search Jira error must propagate as `JiraSearchError` with the query and status when available. Test in Phase 2.1.
- Every currently supported requested field must retain its normalized output or explicit unavailable-field error. Test in Phase 2.4.
- Direct callers using `max_results=500` must receive all enhanced-search pages, not only the first page. Test in Phase 2.4.
- An installation resolving Jira below 3.10.5 must be rejected by dependency metadata. Verify in Phase 1.2.

## Files and Interfaces

**Modify:** `scripts/jira_ops.py`

- Replace the legacy `client.search_issues()` call with enhanced-search page retrieval.
- Add the explicitly defined private helpers for page retrieval, issue normalization, page validation, and shared collection; keep each helper independently testable.
- Use these explicit helper boundaries: `_search_issues_page(client, jql, max_results, fields, next_page_token) -> dict`; `_normalize_search_issue(client, raw_issue, requested_fields) -> dict`; `_collect_search_pages(jql, max_results, fields) -> tuple[list[dict], list[dict], bool]`; and `_validate_search_page(payload, jql) -> tuple[list[dict], bool | None, str | None]`. Helper names may vary only if the same input/output contracts remain.
- Keep `JiraSearchError` as the hard-failure type.
- Keep `search_issues(jql, max_results, fields)` as the caller-facing normalized search interface, but remove its numeric `start_at` parameter. `max_results` is the per-request page size; the function always returns all pages.
- Keep `search_issues_paginated(jql, max_results, fields)` for callers requiring audit metadata; its page metadata must describe page number, issue count, terminal state, and token presence rather than numeric offsets.
- Preserve the existing normalized issue keys: `key`, `url`, `summary`, `status`, `type`, `assignee`, `created`, `description`, `labels`, `fix_versions`, `priority`, `components`, `target_versions`, `affected_versions`, `links`, and `field_errors` where requested. The exact raw mappings, aliases, null behavior, and hard-failure rules are defined in the Enhanced Search Contract and Search Field Alias Contract below; do not infer alternate behavior from the old Jira resource-object implementation.

**Modify:** `scripts/component_catalog_ops.py`

- Replace its direct `client.search_issues()` call in `audit_jira_components()` with `jira_ops.search_issues()`.
- Consume normalized dictionaries rather than Jira resource objects while preserving the audit result schema and optional update behavior.

**Modify:** `tests/unit/test_component_catalog_ops.py`

- Add owner coverage proving the catalog audit uses the shared enhanced-search primitive and preserves current audit output and failure behavior.

**Modify:** `tests/unit/test_conforma_jira_ticket_ops.py`

- Update mocked `search_issues_paginated()` page metadata to the new page-number/token-presence schema while preserving incomplete-result and missing-key assertions.

**Modify:** `tests/unit/test_jira_ops.py`

- Replace legacy resource-result mocks with raw enhanced-search response fixtures where search behavior is under test.
- Preserve distinct field, empty-result, and error-path coverage.
- Add token-pagination, terminal-page, repeated-token, repeated-page, malformed-response, direct-search completeness, and dependency-contract coverage.

**Modify:** `pyproject.toml`

- Change the Jira dependency floor from `jira>=3.8` to `jira>=3.10.5`.

**Modify:** `uv.lock`

- Regenerate the lock metadata with `uv lock`; verify it resolves `jira==3.10.5` for this implementation unless a deliberate dependency update is separately reviewed. Do not hand-edit hashes.

### Enhanced Search Contract

The implementation must use this exact contract so a fresh implementer does not infer behavior from the old client:

| Area | Contract |
|---|---|
| Client call | `client.enhanced_search_issues(jql_str=jql, nextPageToken=token_or_none, maxResults=max_results, fields=comma_separated_fields, json_result=True)` |
| Raw response | A dictionary with `issues` as a list; optional boolean `isLast`; optional `nextPageToken` that is either null/absent or a non-empty string. |
| Terminal state | Missing token is terminal only when `isLast` is absent or true. `isLast: false` without a token and `isLast: true` with a token are hard failures. |
| Continuation | A non-empty token continues only when the page has at least one new issue identity. An empty page carrying a token is an immediate hard failure. The token must not repeat. |
| Issue identity | A non-empty string `key` is required; missing, blank, non-string, or keyless issues are malformed and are rejected with `JiraSearchError`. Any key repeated within or across pages is a hard failure. |
| `search_issues()` output | `{"issues": list[dict], "total": int, "complete": bool, "max_results": int}`; `total` is `len(issues)`, and `complete` is true only after a valid terminal page. |
| `search_issues_paginated()` output | The same keys plus `pages`, where each page is `{"page": int, "count": int, "is_last": bool, "has_next_page_token": bool}`. Page numbers start at 0; opaque tokens are never returned. |
| Page size | `max_results` must be a positive integer that is not a boolean. Zero, negative, boolean, and non-integral values raise `ValueError`; large values remain a page-size request, while the collector still follows every returned token. |
| Jira failures | `JIRAError`, malformed responses, normalization failures, and pagination contradictions raise `JiraSearchError`; no partial result is returned. |

### Search Field Alias Contract

Callers may use the existing semantic names below. The helper must translate them to the wire field and retain the exact unavailable-field error name shown here:

| Caller field | Jira wire field | Normalized output | Missing-field error |
|---|---|---|---|
| `key` | `key` | `key` | Missing, blank, or non-string key is a hard `JiraSearchError`; it is never a field error. |
| `summary` | `summary` | `summary` | `summary unavailable` |
| `status` | `status` | `status` | `status unavailable` |
| `issuetype` | `issuetype` | `type` | `issuetype unavailable` |
| `assignee` | `assignee` | `assignee` / `Unassigned` for null | `assignee unavailable` |
| `created` | `created` | `created` | `created unavailable` |
| `description` | `description` | `description` | `description unavailable` |
| `labels` | `labels` | `labels` | `labels unavailable` |
| `fixVersions` or `fix_versions` | `fixVersions` | `fix_versions` | `fixVersions unavailable` |
| `priority` | `priority` | `priority` / null for null | `priority unavailable` |
| `components` | `components` | `components` | `components unavailable` |
| `target_versions` | `customfield_10855` | `target_versions` | `customfield_10855 unavailable` |
| `affected_versions` or `versions` | `versions` | `affected_versions` | `versions unavailable` |
| `issuelinks` or `links` | `issuelinks` | `links` | `issuelinks unavailable` |

Missing requested fields produce the listed `field_errors` entry and omit that normalized field. The `fields` container must always be a dictionary. Raw shapes are exact: `labels` is `list[str]`; `fixVersions`, `components`, `customfield_10855`, and `versions` are `list[dict{name: str}]`; `issuelinks` is a list of dictionaries containing a type dictionary with a string `name` and exactly one inward/outward issue dictionary with a string `key`; `status`, `issuetype`, `assignee`, and `priority` are dictionaries with their named string property; `summary` and `created` are strings; and `description` is a string or Jira document dictionary. Present null values use these exact rules: `assignee` → `Unassigned`; `created`, `description`, and `priority` → `None`; list-valued fields → empty lists. `summary`, `status`, and `issuetype` cannot be null. Wrong types, malformed nested objects, missing `fields`, or a missing/blank/non-string key raise `JiraSearchError` instead of being coerced. The `issuelinks` normalized shape is exactly `{"type": str, "direction": "outward"|"inward", "key": str}`.

**Create:** no new implementation or test files.

## Phase 1 — Baseline, Dependency, and Test Contract

### Phase 1.1 — Establish baseline and reconcile worktree

**Files:**

- Review: `scripts/jira_ops.py`.
- Review: `tests/unit/test_jira_ops.py`.
- Review: all callers found by `rg 'search_issues\\(|search_issues_paginated\\(' scripts skills tests`.
- Review: existing uncommitted changes and `.agents/plans/done/2026-10-12-jira-discovery-pagination-plan.md`.

**Steps:**

- [ ] Create or select a fresh implementation worktree without discarding the current worktree’s uncommitted changes.
- [ ] Create the implementation worktree from the current repository commit, then reapply only the in-scope Jira pagination diff after inspection; keep the original worktree untouched and exclude `.local/` and unrelated changes.
- [ ] Copy this untracked plan and `.agents/plans/done/2026-10-12-jira-discovery-pagination-plan.md` into the fresh worktree for implementation review; keep the completed record unmodified.
- [ ] If an existing external repository clone is needed for inspection, run `git fetch` first and abort on any fetch failure; never use stale clone data. Use the deterministic component-catalog workflow for its runtime clone.
- [ ] Run the existing Jira owner tests and record the baseline result.
- [ ] Confirm every direct caller that depends on complete results and every caller that depends on pagination metadata.
- [ ] Reconcile the existing numeric-pagination diff in place: retain its safety-test intent through token guards, replace its numeric cursor implementation and offset-shaped fixtures, and leave the separate older plan document unchanged.
- [ ] Confirm the installed client exposes `enhanced_search_issues` and that `get_server_info=True` remains enabled by the current client construction.
- [ ] Append `### Phase 1 Handover` under this plan’s `## Handover` section with baseline commands, caller inventory, worktree reconciliation, and remaining risks.

**Definition of Done:** Baseline tests, caller inventory, worktree boundaries, and the replacement contract are recorded; no unrelated changes are discarded. The modified-script coverage target remains above 99% for lines, branches, and callables.

### Phase 1.2 — Raise the Jira dependency floor

**Files:**

- Modify: `pyproject.toml` dependency declaration.
- Regenerate: `uv.lock`.

**Steps:**

- [ ] Change the minimum dependency to `jira>=3.10.5`.
- [ ] Regenerate the lockfile with `uv lock`.
- [ ] Verify the locked version exposes enhanced search.
- [ ] Run `uv lock --check` and `uv run --locked python -c 'from importlib.metadata import version; assert version("jira") == "3.10.5"'`.

**Definition of Done:** Metadata and lockfile require a client version that supports enhanced search and avoids the known first-release field-list behavior, with no hand-edited lock hashes. The owner test suite still collects successfully and the modified-script coverage target remains above 99%.

### Phase 1.3 — Define enhanced-search page fixtures

**Files:**

- Modify: `tests/unit/test_jira_ops.py` in the existing Jira search test area.

**Steps:**

- [ ] Add raw response fixtures containing `issues`, `isLast`, and `nextPageToken` values.
- [ ] Include issue field payloads for every supported requested field and for unavailable custom fields.
- [ ] Add terminal empty and terminal non-empty pages.
- [ ] Add malformed responses with missing `issues` and invalid token state.
- [ ] Add a fake enhanced client that records calls and proves the legacy `search_issues` method is never used.
- [ ] Pass requested fields in the form supported by the pinned client and assert the exact `jql_str`, `nextPageToken`, `maxResults`, `fields`, and `json_result=True` arguments.

**Definition of Done:** The fixtures model the documented enhanced-search response and all required failure modes without network access; initial tests fail only where the old implementation lacks the new behavior. The owner test suite is still designed to exceed 99% line, branch, and callable coverage.

## Phase 2 — Implement and Test the Shared Search Flow

### Phase 2.1 — Implement one enhanced-search page

**Files:**

- Modify: `scripts/jira_ops.py`.
- Test: `tests/unit/test_jira_ops.py`.

**Steps:**

- [ ] Add a private page-fetching helper that calls `client.enhanced_search_issues` with the query, requested field list, page size, continuation token, and `json_result=True`.
- [ ] Translate repository semantic field names before the client call according to the alias table: `target_versions` → `customfield_10855`, `affected_versions`/`versions` → `versions`, `fixVersions`/`fix_versions` → `fixVersions`, and `issuelinks`/`links` → `issuelinks`; pass ordinary Jira field names unchanged; deduplicate the resulting comma-separated request list.
- [ ] Wrap `get_client()` failures as `JiraSearchError`; catch `JIRAError` and unexpected page-fetch exceptions and raise `JiraSearchError` with the query and status when available, extracting status from `exc.status_code` first and `exc.response.status_code` second.
- [ ] Validate that the raw response contains a list-valued `issues`; raise a hard search error for malformed payloads.
- [ ] Validate that the raw response is a dictionary, every issue entry is a dictionary, `isLast` is boolean when present, and `nextPageToken` is either absent/null or a non-empty string.
- [ ] Normalize raw issue dictionaries into the existing repository result format, including URLs based on the configured client server.
- [ ] Reject any raw issue without a non-empty `key`; keyless issues are invalid for this repository’s normalized ticket contract and must not be accepted merely for pagination identity tracking.
- [ ] Preserve explicit field errors rather than converting missing fields to silent empty results.
- [ ] Add tests for one-page success, empty results, every field alias, every exact unavailable-field error name, Jira errors, unexpected errors, and malformed payloads.

**Definition of Done:** One enhanced page produces the same normalized issue contract as the old successful path, all failure paths raise explicitly, and the focused owner tests plus per-file coverage exceed 99% for lines, branches, and callables.

### Phase 2.2 — Implement token pagination

**Files:**

- Modify: `scripts/jira_ops.py`.
- Test: `tests/unit/test_jira_ops.py`.

**Steps:**

- [ ] Add a shared collector that starts without a token and requests subsequent pages only with the returned opaque `nextPageToken`.
- [ ] Use `isLast` when present and treat the absence of a continuation token as terminal; do not use or derive numeric offsets. Record page metadata `is_last` as `True` for explicit `isLast: true` or an absent-token terminal page, and `False` only for a page with a valid continuation token.
- [ ] Treat `isLast: false` without a non-empty token and `isLast: true` with a non-empty token as contradictory hard failures. If `isLast` is absent, a missing token is terminal and a non-empty token continues.
- [ ] Set `total` to the number of collected issues and `complete` to the deterministic terminal result.
- [ ] Apply guards in this order: validate response and terminal-state contradiction; reject a repeated token; normalize and require every issue key; reject duplicate keys within the page or against prior pages; reject an empty page carrying a token; then accept a page with new keys and continue or terminate.
- [ ] Reject a page containing both an old key and a new key, rather than silently returning duplicate results or treating the new key as sufficient progress.
- [ ] Record audit metadata as page number, issue count, `is_last`, and whether a continuation token was present; do not expose opaque tokens in output.
- [ ] Make `search_issues()` use the shared collector and return the complete normalized result.
- [ ] Make `search_issues_paginated()` use the same collector and add page audit metadata.
- [ ] Remove `start_at` from the shared search interface and all internal calls.
- [ ] Add tests for multiple pages, terminal page, missing numeric total, repeated token, repeated page, and complete direct searches.
- [ ] Add tests for duplicate identities within one page, an empty page carrying a token, missing `isLast` with and without a token, contradictory `isLast`/token combinations, invalid token types, and a mixed old/new-key page; assert the deterministic guard-order error.

**Definition of Done:** Both public search functions use enhanced token pagination, return complete results, fail closed on no progress or contradictory state, and have no numeric-offset or deprecated fallback path. The owner tests exceed 99% line, branch, and callable coverage.

### Phase 2.3 — Remove deprecated and Data Center search paths

**Files:**

- Modify: `scripts/jira_ops.py`.
- Modify: `tests/unit/test_jira_ops.py`.

**Steps:**

- [ ] Remove calls to `client.search_issues` from the shared Jira search flow.
- [ ] Remove the `start_at` parameter and any numeric-offset page metadata.
- [ ] Remove the Jira Data Center branch from this search implementation.
- [ ] Pass `get_server_info=True` explicitly when constructing the Jira client so the enhanced Cloud capability detection is intentional rather than relying on the library default.
- [ ] Remove or update tests that assert legacy-client behavior.
- [ ] Add an assertion that the legacy client method is not called during direct or paginated search.
- [ ] Search the repository for remaining shared-flow `start_at` calls and update only callers that belong to this interface.
- [ ] Treat the current uncommitted numeric-pagination changes in `scripts/jira_ops.py` and `tests/unit/test_jira_ops.py` as superseded in place: preserve their regression intent where applicable, but replace their numeric loop and offset-shaped fixtures with the token contract. Do not implement the separate older plan independently.

**Definition of Done:** The shared search flow contains only enhanced Jira Cloud behavior, all callers compile against the new interface, and no deprecated method or Data Center branch remains reachable. An accidental non-Cloud or unsupported client is a hard `JiraSearchError`, not a silent empty result. Coverage remains above 99% for lines, branches, and callables.

### Phase 2.4 — Update shared Jira search tests

**Files:**

- Modify: `tests/unit/test_jira_ops.py`.
- Modify: `tests/unit/test_conforma_jira_ticket_ops.py` for downstream page-schema fixtures.

**Steps:**

- [ ] Convert existing search success, empty, field, and error tests to enhanced raw response fixtures.
- [ ] Preserve distinct tests for every field extraction branch and every error handler.
- [ ] Test direct callers requesting `max_results=500` against more than one enhanced page.
- [ ] Test `search_issues_paginated()` audit metadata without asserting numeric offsets.
- [ ] Update every mocked `search_issues_paginated()` result in `tests/unit/test_conforma_jira_ticket_ops.py`: replace every `pages[].start_at`/`pages[].total` entry with the exact page schema in this plan, and replace `pages: []` on successful complete results with a valid page entry. Retain `pages: []` only in tests intentionally modeling an incomplete/failed pass, and label those fixtures as intentional in the test.
- [ ] Test that an empty first page is a valid complete zero-result response.
- [ ] Test that all Jira search failures remain hard failures and never become empty issue lists.
- [ ] Consolidate only tests proven equivalent; record any consolidation in the phase handover.

**Definition of Done:** The owner test file exercises the new contract, retains all distinct input and error paths, and passes with more than 99% line, branch, and callable coverage for `scripts/jira_ops.py`.

### Phase 2.5 — Run focused coverage

**Files:**

- Review: `scripts/jira_ops.py` coverage.
- Review: `tests/unit/test_jira_ops.py` results.

**Steps:**

- [ ] Run `pytest -q tests/unit/test_jira_ops.py`.
- [ ] Run `python3 tests/check_script_coverage.py --min 99 --strict`.
- [ ] Confirm line, branch, and callable coverage for `scripts/jira_ops.py` each exceed 99%.
- [ ] Add behavior-focused tests for every uncovered executable branch; do not add coverage pragmas.
- [ ] Run the direct Jira discovery owner tests that consume `search_issues()` and `search_issues_paginated()`.
- [ ] Verify `max_results` rejects `bool`, zero, negative, and non-integral values with `ValueError`; positive integers remain valid page sizes.
- [ ] Record commands, results, coverage values, and residual risks in the phase handover.
- [ ] Append `### Phase 2 Handover` under this plan’s `## Handover`, including any test consolidation and the exact coverage values.

**Definition of Done:** Focused and downstream Jira tests pass and the strict per-script coverage gate exceeds 99% for lines, branches, and callables.

### Phase 2.6 — Migrate Conforma catalog audit search

**Files:**

- Modify: `scripts/component_catalog_ops.py` in `audit_jira_components()`.
- Test: `tests/unit/test_component_catalog_ops.py`.

**Steps:**

- [ ] Replace the direct `get_client().search_issues()` call with `jira_ops.search_issues()` using the existing query and requested fields.
- [ ] Preserve the existing `maxResults=200` behavior as `max_results=200` so catalog audits still request the same page size while the shared collector follows every continuation token.
- [ ] Convert normalized issue dictionaries into the existing audit fields: key, summary, current components, labels, and description.
- [ ] Treat any returned ticket with `field_errors` for `summary`, `components`, `labels`, or `description` as a hard `JiraSearchError`; do not substitute empty values during catalog auditing.
- [ ] Preserve optional component updates through `_apply_jira_components_rest()` and preserve hard failures from shared Jira search.
- [ ] Add tests that mock `jira_ops.search_issues()` with complete normalized results, empty results, and a raised `JiraSearchError`.
- [ ] Assert the catalog module never invokes the Jira client’s legacy `search_issues()` method directly.
- [ ] Run `pytest -q tests/unit/test_component_catalog_ops.py` and the strict per-script coverage gate for the modified scripts.

**Definition of Done:** The Conforma-related catalog audit uses the shared enhanced-search path, preserves its output and update behavior, and has more than 99% line, branch, and callable coverage for every modified Python script.

## Phase 3 — Verification, Review, and Workflow Recovery

### Phase 3.1 — Run repository verification

**Files:**

- Review: final implementation and test diff.

**Steps:**

- [ ] Run `git diff --check`.
- [ ] Run `python3 -m pytest` with the repository’s default configuration.
- [ ] Run `ruff check scripts/jira_ops.py scripts/component_catalog_ops.py tests/unit/test_jira_ops.py tests/unit/test_component_catalog_ops.py tests/unit/test_conforma_jira_ticket_ops.py`.
- [ ] Run `ruff format --check scripts/jira_ops.py scripts/component_catalog_ops.py tests/unit/test_jira_ops.py tests/unit/test_component_catalog_ops.py tests/unit/test_conforma_jira_ticket_ops.py`.
- [ ] Run `python3 tests/check_test_coverage.py scripts/jira_ops.py scripts/component_catalog_ops.py`.
- [ ] Run the strict script coverage gate again.
- [ ] Run `python3 tests/check_no_internal_refs.py`, `python3 tests/check_no_secrets_in_examples.py`, `python3 tests/check_no_dotwork_paths.py`, `python3 tests/check_path_references.py`, and `python3 tests/check_workflow_determinism.py`.
- [ ] Run `git config --get core.hooksPath` and verify it reports `.githooks`.
- [ ] Verify `.githooks/pre-commit` remains unchanged and active for the implementation worktree.
- [ ] Confirm only intended implementation, test, dependency, lockfile, downstream-fixture, and plan files are changed.

**Definition of Done:** The default suite, strict coverage gate, lint, ownership checks, and whitespace checks pass with no unrelated changes. All modified Python scripts remain above 99% line, branch, and callable coverage.

### Phase 3.2 — Review the implementation in fresh context

**Files:**

- Review: final diff and this plan.

**Steps:**

- [ ] Dispatch one fresh-context reviewer with no prior conversation context.
- [ ] Ask the reviewer to check enhanced endpoint usage, token pagination, direct-call completeness, dependency floor, removed Data Center path, error handling, compatibility of normalized fields, and test coverage.
- [ ] Fix every Critical or Important finding and rerun affected tests.
- [ ] Record Minor findings, accepted risks, and any test consolidation in the handover.

**Definition of Done:** The fresh reviewer finds no unresolved blocking ambiguity or correctness issue, and all fixes are covered by passing tests with more than 99% line, branch, and callable coverage.

### Phase 3.3 — Rerun the failed Conforma workflow stage

**Files:**

- Review: active Conforma run state and coverage output under `~/.conforma/`.

**Steps:**

- [ ] Verify the active run context and write access to `~/.conforma/` before execution; do not create a new run unless the active context is unavailable.
- [ ] Run the exact deterministic command `~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch coverage skills/conforma-analyze/scripts/violations_coverage.py`.
- [ ] Run each exact `next_command` emitted by the launcher until the status is `done` or `failed`; do not improvise polling.
- [ ] Confirm Jira discovery reaches all expected pages without the deprecated-search error.
- [ ] Confirm the coverage result is persisted and includes Jira cross-reference data.
- [ ] If the stage fails for a new deterministic reason, preserve its exact display/log output, report the exact interrupted step, and offer the three repository-required choices: fix and retry, file a maintainer issue, or explicitly approve manual exploration with its incompleteness warning.

**Definition of Done:** The original interrupted Conforma coverage stage completes successfully, or its new deterministic failure is recorded for a separate plan; no partial report is presented as complete.

### Phase 3.4 — Complete handover and request confirmation

**Files:**

- Modify: this plan under `## Handover`.

**Steps:**

- [ ] Mark completed checklist entries and phase statuses.
- [ ] Record changed files, final interface behavior, dependency version, and test commands.
- [ ] Record fresh-review findings and resolutions.
- [ ] Record the Conforma rerun result and active run path.
- [ ] Keep the plan in `.agents/plans/` so it remains portable with the repository; include it in the same implementation commit when implementation begins.
- [ ] Leave completion as awaiting user confirmation until the user explicitly confirms delivery.

**Definition of Done:** A fresh agent can continue or audit the work from this plan alone, and the user receives a compact summary of completed work, verification, and remaining attention items. All modified scripts remain above 99% line, branch, and callable coverage.

## Handover

### Implementation Handover — 2026-10-13

- Implemented Jira Cloud enhanced search in `scripts/jira_ops.py`; all search pages use opaque `nextPageToken` pagination and `search_issues()` now collects every page.
- Removed numeric-offset search behavior and updated page metadata to zero-based page numbers with count, terminal state, and token-presence flags. Added strict validation for malformed responses, contradictory tokens, duplicate issue keys, missing fields containers, and normalization errors.
- Preserved semantic aliases and normalized fields, including `versions`/`affected_versions`, `target_versions`, `fixVersions`, and issue links. Client construction and Jira status fallback failures are surfaced as `JiraSearchError`.
- Migrated `component_catalog_ops.audit_jira_components()` to the shared search primitive and made incomplete normalized search results fail closed.
- Raised the dependency floor to `jira>=3.10.5`; regenerated `uv.lock` without hand-editing package hashes.
- Updated Jira owner tests, component catalog tests, and downstream Conforma pagination fixtures. The independent review found six contract issues; all were fixed and covered by tests.
- Verification: repository-managed commit hook passed; `4469 passed, 5 skipped`; Ruff passed; strict per-script coverage passed with `scripts/jira_ops.py` at line 99.80%, branch 100.00%, callable 100.00% (repository threshold is strictly above 99%).
- Phase 3.3 is deferred: no live Conforma rerun was authorized or performed in this implementation session. The exact deterministic rerun remains the next operational step.
- Unrelated runtime state under `.local/` and the user's existing plan-directory changes were preserved and excluded from the implementation scope.

### Planning Handover — 2026-10-12

- Design decisions confirmed by the user: enhanced Jira Cloud search; no Jira Data Center support; no deprecated fallback; complete direct and paginated searches; collected-count totals; Jira dependency floor `>=3.10.5`; numeric `startAt` removed; strict malformed and contradictory pagination failures.
- Existing completed plan: `.agents/plans/done/2026-10-12-jira-discovery-pagination-plan.md` covers earlier numeric-pagination hardening. Its implementation changes must be reconciled, not blindly layered onto this token-based plan.
- Existing worktree changes: `scripts/jira_ops.py`, `tests/unit/test_jira_ops.py`, and the existing pagination plan are already modified or untracked. Preserve them until scope and reconciliation are reviewed in Phase 1.1.
- Conforma scope confirmed from repository usage: `component_catalog_ops.py` is used by `conforma-analyze` and `conforma-exception`, so its direct Jira search is included in Phase 2.6.
- External contract evidence: Atlassian documents `/rest/api/3/search` as removed and `/rest/api/3/search/jql` as the replacement; the `jira` client added `enhanced_search_issues` in version 3.10.0.
- User attention remaining: none for design; implementation should begin only in a fresh worktree and after the plan review is accepted.

## Plan Self-Review

- Scope: limited to the shared Jira search primitive, its owner tests, dependency metadata, lockfile, and Conforma coverage recovery.
- Cross-check: direct callers using large `max_results` are explicitly covered; migrating only the paginated helper is prohibited.
- Contract: no numeric offset appears in the proposed runtime path or page audit metadata; continuation tokens remain internal.
- Error policy: malformed responses, Jira errors, repeated tokens, and repeated pages are hard failures, never empty successful results.
- Dependency: the declared floor is `3.10.5`, the currently locked and tested enhanced-search client release, avoiding known field-list concerns in 3.10.0.
- Test policy: each changed executable branch and error handler must be covered, with line, branch, and callable coverage above 99%.
- Pagination contract: raw payload shape, field mappings, terminal-state contradictions, token validation, duplicate identities, result schemas, and page audit keys are explicit in the phases above.
- Repository policy: the plan is stored in `.agents/plans/`, does not add a new hook, does not use `--no-verify`, and leaves final completion pending user confirmation.
- Review gap closed: a fresh-context reviewer is an explicit implementation phase, and this plan is written so that reviewer can assess the final diff without relying on conversation history.
