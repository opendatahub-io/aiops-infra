# Conforma Reporter Freshness Gate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the Conforma analysis workflow continue without confirmation when any matching `conforma-reporter` run is no older than 72 hours, while retaining the health warning and confirmation when no such run exists.

**Architecture:** Keep the decision in `check_tooling_health.py`. Health classification will calculate freshness from the parsed matching workflow runs using an injectable reference time, and `check_all_tools()` will add the blocking question only when a problematic tool has no fresh run. The JSON keeps the latest-run health status and adds freshness evidence for deterministic downstream behavior.

**Tech Stack:** Python 3, `datetime`, `pytest`, `unittest.mock`, YAML catalog.

**Spec:** Approved bounded design in the conversation; durable TODO record: `skills/conforma/todo/conforma-reporter-freshness-gate.md`.

## Global Constraints

- Use a 72-hour freshness window, equivalent to three days.
- Match only workflow runs already filtered for the requested release and environment.
- Do not hide an unhealthy latest run; preserve its status, warning, and failure classification.
- Do not create or update Jira tickets, labels, Merge Requests, or external reports.
- Add or update the conventionally derived owner test file for every modified script.

## Review Focus

- A failed latest run with a successful run 72 hours or less old must not create a confirmation question; test the exact boundary.
- A failed latest run with its most recent run older than 72 hours must still create the existing question; test the stale boundary.
- A recent in-progress run must count as fresh without changing the existing `in_progress` health status or creating a confirmation question; test it independently.
- Invalid or missing run timestamps must not make the workflow silently bypass the gate; test deterministic stale handling.
- Healthy, no-token, and API-error behavior must remain unchanged; retain and run the existing regression tests.

---

### Task 1: Add deterministic freshness classification

**Files:**
- Modify: `skills/conforma-tooling-health/scripts/check_tooling_health.py`
- Test: `tests/unit/test_conforma_tooling_health_check_tooling_health.py`

**Interfaces:**
- `check_tooling_health._classify_health(runs, now=None, freshness_window=timedelta(hours=72)) -> dict` exposes `recent_run_within_window` and `recent_run_cutoff` while retaining existing health fields.
- `check_tooling_health._run_is_recent(run, now, freshness_window) -> bool` returns `False` for missing or invalid timestamps and `True` for timestamps on or after the cutoff.

- [x] **Step 1: Write the failing tests**

Add tests for successful, failed, in-progress, exactly-at-cutoff, stale, and invalid timestamp cases. Assert the freshness fields and existing status values.

- [x] **Step 2: Run the focused tests to verify failure**

Run: `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -k 'recent or freshness or cutoff or invalid_timestamp' -v`

Expected: FAIL because the freshness helper and fields do not yet exist.

- [x] **Step 3: Implement the minimal freshness logic**

Parse `updated_at` for completed runs and `created_at` for non-completed runs with timezone-aware ISO parsing. Use `datetime.now(timezone.utc)` only when `now` is omitted. Add `recent_run_within_window` and an ISO cutoff to the health result without changing the status calculation.

- [x] **Step 4: Run the focused tests to verify they pass**

Run: `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -k 'recent or freshness or cutoff or invalid_timestamp' -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add skills/conforma-tooling-health/scripts/check_tooling_health.py tests/unit/test_conforma_tooling_health_check_tooling_health.py
git commit -m "feat(conforma): record reporter run freshness"
```

The change remains uncommitted in this shared workspace because the user did
not request a commit.

### Task 2: Make the confirmation gate freshness-aware

**Files:**
- Modify: `skills/conforma-tooling-health/scripts/check_tooling_health.py`
- Test: `tests/unit/test_conforma_tooling_health_check_tooling_health.py`

**Interfaces:**
- `check_tooling_health.check_all_tools(...) -> dict` continues to return `question_text` and `question_options` for stale unhealthy/error/in-progress results, and omits them when every problematic tool has `recent_run_within_window=True`.

- [x] **Step 1: Write the failing tests**

Add `check_all_tools()` tests using fixed run timestamps for: recent failure with no question, stale failure with question, recent in-progress run with no question, stale in-progress run with the existing question, and API error retaining its existing error behavior.

- [x] **Step 2: Run the focused tests to verify failure**

Run: `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -k 'confirmation or question or unhealthy_result or in_progress_result' -v`

Expected: FAIL for the new recent-failure no-question assertion.

- [x] **Step 3: Implement the gate change**

When constructing the unhealthy/error/in-progress question, inspect the tool health freshness field. Skip the question only when every problematic tool has a matching fresh run; retain each health status, display warning, failure classification, and all other output fields.

- [x] **Step 4: Run the full owner test file**

Run: `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -v`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add skills/conforma-tooling-health/scripts/check_tooling_health.py tests/unit/test_conforma_tooling_health_check_tooling_health.py
git commit -m "feat(conforma): bypass stale-report prompt for fresh runs"
```

The change remains uncommitted in this shared workspace because the user did
not request a commit.

### Task 3: Record the TODO and validate repository coverage

**Files:**
- Create: `skills/conforma/todo/conforma-reporter-freshness-gate.md`
- Modify: `skills/conforma/todo/README.md`

**Interfaces:**
- The completed TODO record documents the original prompt behavior, the 72-hour decision, required tests, and completion evidence under `skills/conforma/done/`.

- [x] **Step 1: Write the TODO record and index entry**

Document the problem, deterministic requirements, scope, acceptance criteria, and validation commands. Add the item to the active TODO table and execution order without changing unrelated entries.

- [x] **Step 2: Run the owner tests and coverage gate**

Run: `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -v`

Run: `python3 tests/check_script_coverage.py --min 99 --strict`

Expected: both commands pass; the modified script remains above the repository’s line, branch, and callable coverage threshold.

- [x] **Step 3: Review the diff and status**

Run: `git diff --check && git status --short && git diff -- skills/conforma-tooling-health/scripts/check_tooling_health.py tests/unit/test_conforma_tooling_health_check_tooling_health.py skills/conforma/todo/README.md skills/conforma/todo/conforma-reporter-freshness-gate.md`

Expected: only the requested implementation, tests, plan, and TODO documentation are present; existing user changes remain untouched.
