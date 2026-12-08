# Jira Discovery Pagination Hardening Implementation Plan

> **For agentic workers:** Execute this plan natively, phase by phase. Complete every checkbox and test cycle before moving to the next phase. Keep the plan updated with handover notes after each phase. Do not modify unrelated user changes.

**Goal:** Ensure Jira discovery retrieves every matching ticket even when Jira caps or misreports the result total at the page size, while failing explicitly if pagination makes no progress.

**Architecture:** Harden the existing shared `scripts/jira_ops.py::search_issues_paginated()` primitive rather than adding a Conforma-specific workaround. A full page always advances the cursor and triggers another request; a short or empty page ends the scan. A repeated full page that contributes no new issue keys raises the existing `JiraSearchError`, preventing infinite loops and preventing incomplete results from being reported as successful.

**Tech Stack:** Python 3, Jira Python client, pytest, coverage.py with branch coverage, repository pre-commit and dynamic per-script coverage checks.

**Spec:** Approved in chat on 2026-10-12. The observed failure was `RHAI-6496` being omitted from Conforma coverage because Jira returned a capped `total: 100`; direct ticket inspection confirmed the ticket matched the violation. The user approved native execution and the pagination/no-progress behavior.

## Context and Problem

The Conforma Jira coverage workflow uses paginated Jira searches. The current implementation stops when `start_at >= total`, even if Jira has capped `total` at `max_results`. In the affected run, Jira returned only the first 100 label matches, so the older matching ticket `RHAI-6496` was omitted even though it had the correct rule, component, release, labels, and an open status.

The fix must preserve normal pagination, avoid silently returning incomplete data, and avoid hanging if a Jira endpoint ignores the requested `startAt` cursor.

The diagram is proposed in this plan and describes the intended behavior after implementation.

```mermaid
flowchart TD
    A[search_issues_paginated JQL] --> B[Request page at start_at]
    B --> C{Page empty?}
    C -->|Yes| D[Return complete result set]
    C -->|No| E[Append issues and audit page]
    E --> F{Page shorter than max_results?}
    F -->|Yes| D
    F -->|No| G{Any new issue keys?}
    G -->|Yes| H[Advance start_at by page length]
    H --> B
    G -->|No| I[Raise JiraSearchError]
```

## Plan Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Confirm current contract and test seam](#phase-11--confirm-current-contract-and-test-seam) | Complete |
| [Phase 1.2 — Add capped-total regression test](#phase-12--add-capped-total-regression-test) | Complete |
| [Phase 1.3 — Add no-progress regression test](#phase-13--add-no-progress-regression-test) | Complete |
| [Phase 1.4 — Implement robust pagination](#phase-14--implement-robust-pagination) | Complete |
| [Phase 1.5 — Run focused tests and coverage](#phase-15--run-focused-tests-and-coverage) | Complete |
| [Phase 2.1 — Run repository verification](#phase-21--run-repository-verification) | Complete |
| [Phase 2.2 — Perform independent review](#phase-22--perform-independent-review) | Complete |
| [Phase 2.3 — Record final handover](#phase-23--record-final-handover) | Complete |

## Global Constraints

- Modify only `scripts/jira_ops.py`, `tests/unit/test_jira_ops.py`, and this plan unless verification identifies a directly necessary test fixture change.
- Keep `search_issues_paginated()` importable and CLI-compatible; do not change its signature or JSON result schema.
- Continue after a full page even when Jira reports `total == max_results` or another capped total.
- Stop successfully on an empty page or a page shorter than `max_results`.
- Raise `JiraSearchError` when a full page produces no new issue keys, rather than returning a partial result or looping indefinitely.
- Preserve page audit metadata and the existing `complete` field semantics.
- Do not add Jira-specific hardcoded ticket keys, release names, project names, or result limits.
- Do not modify the existing pre-commit hook; verify that the repository-managed hook remains sufficient.
- Do not create Jira tickets, update Jira data, or rerun the Conforma report as part of implementation.
- Every modified Python script must exceed 99% line, branch, and callable coverage under the repository’s strict coverage gate.

## Review Focus

- Jira reports a capped total equal to the page size while additional pages exist: the search must retrieve the older ticket instead of treating the first page as complete. Test in Phase 1.2.
- The result count is an exact multiple of the page size: the search must make the terminating empty-page request and return all issues without dropping the final page. Test in Phase 1.2.
- Jira ignores `startAt` and returns the same full page repeatedly: the search must raise `JiraSearchError` instead of hanging. Test in Phase 1.3.
- Jira returns a normal short final page: the search must stop fetching, while `complete` retains the existing count-vs-total meaning; a short page with a larger reported total remains `complete is False`. Preserve and run the existing test in Phase 1.5.
- Jira returns an empty first page: the search must return an empty result without advancing the cursor; `complete` is true only when the reported total is zero, preserving the existing count-vs-total meaning. Add explicit coverage in Phase 1.5.

## Files and Interfaces

**Modify:** `scripts/jira_ops.py`

- Existing interface: `search_issues_paginated(jql: str, max_results: int = 100, fields: list[str] | None = None) -> dict`.
- Existing error type: `JiraSearchError(message: str, jql: str, status: int | None = None)`.
- Required output shape remains `{"issues": list[dict], "total": int, "complete": bool, "pages": list[dict]}`.

**Modify:** `tests/unit/test_jira_ops.py`

- Extend the existing pagination tests with capped-total, exact-multiple, empty-page, and no-progress behavior.
- Use monkeypatched `jira_ops.search_issues`; do not contact Jira from unit tests.

**Create:** no implementation or test files.

## Phase 1 — Implement and Unit-Test the Pagination Contract

### Phase 1.1 — Confirm current contract and test seam

**Files:**

- Review: `scripts/jira_ops.py:503-525`.
- Review: `tests/unit/test_jira_ops.py:642-680` and adjacent Jira search tests.

**Interfaces:**

- Consumes: current pagination implementation and existing monkeypatched search tests.
- Produces: confirmed test names, fixture shapes, and unchanged return/error contracts for the next steps.

- [ ] Confirm the current implementation stops based on `total` before probing beyond a capped total.
- [ ] Confirm the existing tests already cover one-page short results and normal multi-page pagination.
- [ ] Confirm no unrelated uncommitted changes touch either target file.
- [ ] Record any discrepancy in the Phase 1 handover before editing.

**Definition of Done:** The implementation seam, return schema, error type, and existing test expectations are confirmed from source and tests; no unrelated target-file changes are present.

### Phase 1.2 — Add capped-total regression test

**Files:**

- Modify: `tests/unit/test_jira_ops.py` in the existing pagination test section.

**Interfaces:**

- Consumes: `jira_ops.search_issues_paginated()` and a monkeypatched `search_issues` function.
- Produces: a failing regression test proving that a capped Jira total cannot terminate pagination early.

- [ ] Add a test named `test_search_issues_paginated_continues_when_total_is_capped`.
- [ ] Have the fake search return two full pages containing four issues total with `total: 2` on every response, then return an empty page at the third cursor.
- [ ] Assert the result contains all four issue keys, `complete is True`, page starts are `[0, 2, 4]` for `max_results=2`, and page metadata records counts `[2, 2, 0]`.
- [ ] Update the existing exact-multiple pagination fixture to include the terminating empty-page response required by the new page-driven loop.
- [ ] Run only the new test and confirm it fails against the current implementation because only the first page is returned.

Example test shape:

```python
def test_search_issues_paginated_continues_when_total_is_capped(monkeypatch):
    responses = {
        0: {"issues": [{"key": "A-1"}, {"key": "A-2"}], "total": 2},
        2: {"issues": [{"key": "A-3"}, {"key": "A-4"}], "total": 2},
        4: {"issues": [], "total": 2},
    }
    calls = []

    def fake_search(jql, max_results, fields, start_at):
        calls.append(start_at)
        return responses[start_at]

    monkeypatch.setattr(jira_ops, "search_issues", fake_search)

    result = jira_ops.search_issues_paginated("project = A", max_results=2)

    assert [issue["key"] for issue in result["issues"]] == ["A-1", "A-2", "A-3", "A-4"]
    assert result["complete"] is True
    assert calls == [0, 2, 4]
```

**Definition of Done:** The regression test is committed to the working tree, fails for the old implementation for the intended reason, and does not use live Jira data.

### Phase 1.3 — Add no-progress regression test

**Files:**

- Modify: `tests/unit/test_jira_ops.py` in the existing pagination test section.

**Interfaces:**

- Consumes: `jira_ops.search_issues_paginated()` and `JiraSearchError`.
- Produces: a failing regression test proving repeated full pages are rejected.

- [ ] Add a test named `test_search_issues_paginated_rejects_repeated_full_page`.
- [ ] Make the fake search return the same full page for every cursor while reporting a capped total.
- [ ] Assert `pytest.raises(jira_ops.JiraSearchError, match="no pagination progress")`.
- [ ] Assert the fake search was called only through the first repeated page needed to detect no progress.
- [ ] Add a second full-page case where the repeated page contains only keys seen on an earlier non-adjacent page, proving progress is measured against the accumulated identity set rather than only the immediately previous page.
- [ ] Add a keyless-issue case using distinct JSON objects and then a repeated object. Define the identity as canonical `json.dumps(issue, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`; identical keyless objects are intentionally treated as the same logical result for loop protection.
- [ ] Add a test proving a `JiraSearchError` raised by the underlying `search_issues()` call on a later page propagates unchanged rather than returning a partial successful result.
- [ ] Run the new test and confirm it fails because the current implementation either returns a partial result or does not reach the guard.

**Definition of Done:** The no-progress behavior is pinned by a deterministic unit test with no network access and a clear structured exception expectation.

### Phase 1.4 — Implement robust pagination

**Files:**

- Modify: `scripts/jira_ops.py` in `search_issues_paginated()`.

**Interfaces:**

- Consumes: page dictionaries returned by `search_issues()`.
- Produces: the same result schema, with all full pages retrieved despite a capped total and `JiraSearchError` on no progress.

- [ ] Replace the `while total is None or start_at < total` termination condition with a page-driven loop.
- [ ] Preserve the first observed Jira total for the returned `total` field and page-level totals in `pages`; later totals are audit metadata only and do not change the first observed `total`.
- [ ] Use canonical JSON identity for issues without a non-empty `key`: `json.dumps(issue, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`. A repeated keyless object is treated as the same result for no-progress detection.
- [ ] Check progress before appending a full page that contains no new identities. Raise `JiraSearchError` with no successful return; page metadata accumulated before the failure is intentionally unavailable to callers because the function raises.
- [ ] Append every non-empty page with at least one new identity before deciding whether to continue.
- [ ] Terminate the fetch when a page is empty or contains fewer than `max_results` issues.
- [ ] For a full page, calculate the next cursor from the number of returned issues, not from Jira’s reported total.
- [ ] Track identities already seen. If a full page contributes no new identities, raise `JiraSearchError("Jira pagination made no pagination progress", jql)` before advancing again.
- [ ] Keep `complete` equal to the existing `total is not None and len(all_issues) >= total` contract. A short or empty page stops fetching but does not override an inconsistent larger reported total; a capped total is considered complete once all fetched pages meet or exceed that reported total.
- [ ] Run the two new tests and the existing pagination tests until all pass.

**Definition of Done:** The capped-total and no-progress tests pass; normal short-page pagination remains unchanged; the public function signature and return schema remain compatible.

### Phase 1.5 — Run focused tests and coverage

**Files:**

- Review: `scripts/jira_ops.py` coverage report.
- Review: `tests/unit/test_jira_ops.py` results.

- [ ] Run `pytest -q tests/unit/test_jira_ops.py`.
- [ ] Run `python3 tests/check_script_coverage.py --min 99 --strict` and verify the `scripts/jira_ops.py` owner report.
- [ ] Confirm line, branch, and callable coverage for the modified script each exceed 99%.
- [ ] If the coverage gate identifies an uncovered executable branch, add a behavior-focused test; do not add a coverage pragma.
- [ ] Confirm downstream `tests/unit/test_conforma_jira_ops.py` and `tests/unit/test_conforma_jira_ticket_ops.py` coverage remains green because both consume this shared primitive.
- [ ] Add `test_search_issues_paginated_handles_empty_first_page` with a fake `{\"issues\": [], \"total\": 0}` response, assert `complete is True`, assert one call at cursor `0`, and confirm the test covers `search_issues_paginated()` rather than only the lower-level `search_issues()` helper.
- [ ] Run the relevant downstream Jira discovery tests and confirm a later-page `JiraSearchError` remains a hard failure rather than becoming an empty coverage result.
- [ ] Record the test command, result, coverage values, and any remaining risk in the Phase 1 handover.

**Definition of Done:** Focused tests pass and `scripts/jira_ops.py` exceeds 99% line, branch, and callable coverage with no pragmas added.

## Phase 2 — Repository Verification and Review

### Phase 2.1 — Run repository verification

**Files:**

- Review: `git diff --check` output.
- Review: repository pre-commit and test configuration.

- [ ] Run `git diff --check`.
- [ ] Run the complete default test suite with `python3 -m pytest`.
- [ ] Run the repository’s strict script coverage gate for the modified owner script.
- [ ] Verify the repository-managed `.githooks/pre-commit` hook remains unchanged and applicable.
- [ ] Verify only the intended plan, implementation, and test files are changed; preserve unrelated `.local/` user changes.

**Definition of Done:** The complete default test suite, strict coverage gate, and whitespace checks pass, with no unrelated file modifications.

### Phase 2.2 — Perform independent review

**Files:**

- Review: the final diff for `scripts/jira_ops.py` and `tests/unit/test_jira_ops.py`.

- [ ] Dispatch one fresh-context code review of the final diff, focused on capped totals, exact-multiple page sets, no-progress detection, return-schema compatibility, and test quality.
- [ ] Provide the reviewer with the base and head commits, the approved behavior, and the exact test commands run.
- [ ] Fix every Critical or Important finding before completion.
- [ ] Record Minor findings and accepted residual risks in the final handover.

**Definition of Done:** A fresh reviewer has assessed the final change; all blocking findings are resolved and the focused suite is green after any fixes.

### Phase 2.3 — Record final handover

**Files:**

- Modify: this plan under `## Handover`.

- [ ] Mark completed checklist items with `[x]` and update their status values.
- [ ] Record changed files and the final behavior in concise bullets.
- [ ] Record all test and coverage commands with their outcomes.
- [ ] Record reviewer feedback, fixes, and remaining risks.
- [ ] Keep this plan in `.agents/done/`; do not move it to a skill `done/` directory because this is shared Jira infrastructure work rather than a skill-specific TODO.
- [ ] Do not mark the work as user-confirmed complete until the user explicitly confirms the result; green tests alone are insufficient under the attached guidelines.

**Definition of Done:** The plan is a complete continuation document that lets a fresh agent resume from the last completed phase without relying on hidden conversation context.

## Handover

### Phase 1 Handover

- Status: Complete.
- Files changed: `scripts/jira_ops.py`, `tests/unit/test_jira_ops.py`.
- Implementation: `search_issues_paginated()` now follows full pages beyond the reported total, terminates on empty or short pages, preserves the existing `complete` calculation, and raises `JiraSearchError` when a full page contains no new keyed or canonical keyless identities.
- Tests run: `pytest -q tests/unit/test_jira_ops.py -k paginated` (8 passed); `pytest -q tests/unit/test_jira_ops.py` (105 passed).
- Coverage: `python3 tests/check_script_coverage.py --min 99 --strict` passed; `scripts/jira_ops.py` reported line 100.00%, branch 99.39%, callable 100.00%.
- Open risks: Jira API pagination metadata may remain capped or inconsistent, but result retrieval no longer trusts the cap as a termination signal. A backend that repeats a full page now fails explicitly.

### Phase 2 Handover

- Status: Complete; awaiting explicit user confirmation of final delivery.
- Reviewer: Fresh-context plan reviewer identified and the plan corrected for completion semantics, exact-multiple fixtures, keyless identity, empty-first-page coverage, later-page error propagation, and the explicit coverage command. Fresh-context code reviewer found no Critical, Important, or Minor findings.
- Tests run: `python3 -m pytest` (4432 passed, 5 skipped in 69.73 seconds); `git diff --check` passed.
- Coverage: Strict repository coverage gate passed as recorded above.
- User confirmation: The user instructed `go build`; implementation and verification completed, but explicit confirmation of final delivery remains pending under the attached guideline.

## Self-Review

- Spec coverage: The plan covers capped totals, exact-multiple result sets, short and empty pages, no-progress failure, focused tests, strict coverage, full-suite verification, and fresh review.
- Placeholder scan: No `TBD`, unspecified edge-case instruction, or “write tests for the above” placeholder remains.
- Interface consistency: The existing `search_issues_paginated()` signature, `JiraSearchError` constructor, result keys, and test module path are used consistently throughout the plan.
- Scope check: The change remains confined to one shared Jira primitive and its existing owner tests; no new subsystem or plan document is required.
- Attached-guideline reconciliation: The repository’s `.agents/todo/`, `.agents/in_progress/`, and `.agents/done/` lifecycle is used; the existing pre-commit hook and 99% coverage enforcement are verified rather than recreated; no unrelated documentation or hook changes are planned.
