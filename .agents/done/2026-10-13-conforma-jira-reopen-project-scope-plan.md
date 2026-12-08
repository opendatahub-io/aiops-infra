# Conforma Jira Reopen Project Scope Implementation Plan

> **For agentic workers:** Read the linked TODO record before implementation. Execute the checked tasks in order, preserving the repository's deterministic workflow and coverage gates.

**Goal:** Guarantee that every Conforma-created or successfully reopened Jira ticket carries `conforma`, while reconciliation never reopens PSX or OCPEXCEPT tickets and only a closed, eligible RHAI ticket may transition to `Refinement`.

**Architecture:** Keep the existing exception workflow transition decision in `skills/conforma-exception/scripts/create_jira_ticket.py`, but make project identity, label readiness, status normalization, and final verification explicit gates before a RHAI transition. Update its `create_exception.py` caller so the supported RHAI project is actually used. Include the ordinary Conforma violation workflow in `scripts/conforma_jira_ticket_ops.py` in the acceptance contract: it already supplies and verifies `conforma`, so it remains regression-tested and is changed only if that contract is demonstrated to be incomplete. Ownership-marker and canonical-identity eligibility remain governed by the broader Jira identity TODO.

**Tech Stack:** Python 3.11+, `jira_ops`, `conforma_constants`, pytest, Ruff, coverage.py, repository script-coverage analyzer.

**Spec:** [skills/conforma-analyze/todo/conforma-jira-reopen-project-scope.md](../../skills/conforma-analyze/todo/conforma-jira-reopen-project-scope.md)

## Global Constraints

- Closed RHAI reconciliation transitions only to `Refinement`.
- Every Conforma-created ticket in `RHAI`, `PSX`, or `OCPEXCEPT` includes the `conforma` label alongside its existing labels.
- Every ticket undergoing this reconciliation/reopen path must have the `conforma` label before a successful RHAI reopen is allowed; missing labels are appended without removing unrelated labels.
- A successful creation means the create payload and final read-back verification both contain `conforma`; a failed or ambiguous label verification is not reported as successful creation.
- A creation result is `created` only when a non-empty ticket key exists and a
  verification dictionary exists with `verified == True` and `conforma` in its
  verified labels. Missing ticket keys, `verification is None`, missing
  `verified`, or `verified == False` return the existing structured failure
  result and never claim successful creation.
- A successful RHAI reopen requires the conjunction
  `transition_result.ok is True` and final verification of both `conforma` and
  `Refinement`; a later read-back showing `Refinement` does not make a failed
  transition successful. Failed or partial reconciliation remains non-success.
- PSX and OCPEXCEPT tickets must never be passed to `jira_ops.transition_issue` by this workflow, regardless of current status.
- The reconciled Jira project's actual project field must match the caller-supplied supported project before any mutation; mismatch fails closed.
- Already-open RHAI tickets preserve their current status.
- The status guarantee means no `transition_issue` call, no `reopen` operation, and no status mutation by this workflow for PSX/OCPEXCEPT; normal reconciliation of labels, links, descriptions, components, and authorized-party fields remains unchanged.
- Generic Jira automation and `scripts/update_jira_issue.py` remain out of scope. Every ticket created by the two in-scope Conforma creators must carry `conforma`; the ordinary creator is regression-tested and changed only if its existing contract is demonstrated to be incomplete.
- Every modified Python script must exceed 99% line, branch, and callable coverage.
- Tests must not perform external Jira writes.
- The active Target Version resolver changes and related footer/Jira changes already in the worktree are inherited baseline changes and must be preserved, not duplicated or reverted.

This plan covers the `conforma-exception` creation/reconciliation workflow,
its `create_exception.py` caller, and the ordinary Conforma violation creator's
existing creation-label contract. “Every ticket” means every ticket created by
either in-scope Conforma creator and every ticket successfully reopened by the
exception workflow. The ordinary creator is not refactored unless its
regression tests demonstrate a missing or unverifiable `conforma` contract.

## Review Focus

1. A closed PSX ticket must not transition even though it is in a terminal status; test the transition mock remains untouched.
2. A closed OCPEXCEPT ticket must not transition; test this separately from PSX so project-specific workflow preservation cannot regress.
3. An open RHAI ticket must not transition; test status preservation and the absence of an expected reopened status.
4. A closed RHAI transition must still target exactly `Refinement`; test both successful and failed transition results.
5. Missing or malformed project/status values must fail before any mutation; distinguish valid open status `{"name": "In Progress"}` from malformed values such as `"In Progress"`, `{}`, or `{"name": None}`.
6. A failed or unverifiable `conforma` label repair must block RHAI reopening; a successful repair must preserve unrelated labels.
7. A successful creation requires final label verification, not only an in-memory payload; test failed post-creation verification as non-success.
8. A caller-supplied `RHAI` project must not override a Jira response identifying another project; test project mismatch as fail-closed.
9. A malformed status such as `{"name": None}` must produce a structured failure before mutation, not an unstructured exception.

```mermaid
flowchart TD
    R[Reconcile existing Jira ticket] --> P{Project}
    P -->|RHAI| I{Actual Jira project matches?}
    I -->|No| F[Fail closed; no mutation]
    I -->|Yes| L{conforma label ready?}
    L -->|No or unverifiable| F
    L -->|Yes| S{Current status closed?}
    S -->|Yes| T[Transition to Refinement and verify]
    S -->|No| K[Preserve current status]
    P -->|PSX| X[Never transition; preserve workflow and labels]
    P -->|OCPEXCEPT| Y[Never transition; preserve workflow and labels]
    T --> V[Verify final status and labels]
    K --> V
    X --> V
    Y --> V
```

*The diagram is proposed in this document.*

## Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Inspect current contract and attached requirements](#phase-11--inspect-current-contract-and-attached-requirements) | DONE |
| [Phase 1.2 — Record the explicit project matrix](#phase-12--record-the-explicit-project-matrix) | DONE |
| [Phase 2.1 — Add project-specific regression tests](#phase-21--add-project-specific-regression-tests) | DONE |
| [Phase 2.2 — Close demonstrated creation and reconciliation gaps](#phase-22--close-demonstrated-creation-and-reconciliation-gaps) | DONE |
| [Phase 2.3 — Update durable handover and TODO status](#phase-23--update-durable-handover-and-todo-status) | DONE — AWAITING USER CONFIRMATION |
| [Phase 3.1 — Run independent review and strict validation](#phase-31--run-independent-review-and-strict-validation) | DONE |

## Phase 1.1 — Inspect current contract and attached requirements

- Read `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, the attached planning instructions, the existing footer/Jira plan, and `skills/conforma-analyze/todo/conforma-jira-violation-identity.md`.
- Inspect `reconcile_ticket()` and its owner test before editing.
- Confirm the current implementation's transition branch is explicitly limited to `project == "RHAI"`.

**Definition of Done:** The plan identifies the inherited implementation branch, owner test, complete project/status matrix, failure paths, validation commands, and identity-plan boundary. No code is changed before plan review.

## Phase 1.2 — Record the explicit project matrix

The durable contract is:

| Project | Closed status | Open status | Transition permitted | Label contract |
|---|---|---|---|---|
| `RHAI` | transition to `Refinement` and verify | preserve current status | only when closed and label/project gates pass | create and successful reopen require `conforma` |
| `PSX` | no transition or status mutation | no transition or status mutation | never | creation and reconciliation require `conforma` |
| `OCPEXCEPT` | no transition or status mutation | no transition or status mutation | never | creation and reconciliation require `conforma` |

The implementation must use this order for every supported project:

1. Request the Jira `project` and `status` fields in the initial REST read.
2. Validate `fields.project` as a dictionary whose `key` is a supported
   project string and require it to match the caller-supplied project. Validate
   `fields.status`
   as a dictionary with a string `name`; missing, empty, non-dictionary, or
   `{"name": None}` status data returns structured `status: "failed"` before
   any write.
3. Only after those validations, perform label, link, description, component,
   watcher, or authorized-party mutations.
4. If `conforma` was absent initially, read it back after the label write;
   initial presence is sufficient for the label-enforcement gate, but final
   verification is still mandatory for a successful creation or reopen.
5. Only then allow the RHAI closed-status transition, followed by final
   verification.

The transition decision is therefore:

```python
if actual_project != project:
    # Return the structured failed result before any mutation.
if not conforma_label_verified:
    # Return the structured failed result without reopening.
if project == "RHAI":
    status_value = fields["status"]
    if not isinstance(status_value, dict) or not isinstance(status_value.get("name"), str) or not status_value["name"].strip():
        # Return the structured failed result before any mutation.
    current_status = status_value["name"]
    if current_status.strip().lower() in conforma_constants.CLOSED_STATUS_NAMES:
        transition_result = jira_ops.transition_issue(ticket_key, REFINEMENT_STATUS)
```

The actual implementation must return the repository's structured `status:
"failed"` result for missing or malformed project/status data; it must not
raise an unstructured exception after earlier mutations. No PSX or OCPEXCEPT
branch may call `transition_issue`.

**Definition of Done:** The project matrix and exact transition boundary are recorded in this plan and the skill TODO; any code change is limited to closing a demonstrated test or documentation gap.

## Phase 2.1 — Add project-specific regression tests

**Files:**

- Test: `tests/unit/test_conforma_exception_create_jira_ticket.py`
- Test: `tests/unit/test_conforma_exception_create_exception.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Modify if required: `skills/conforma-exception/scripts/create_exception.py`
- Modify if required: `scripts/conforma_jira_ticket_ops.py`

**Interfaces:**

- Consumes: `create_jira_ticket.reconcile_ticket`, `jira_ops.transition_issue`, and `conforma_constants.CLOSED_STATUS_NAMES`.
- Produces: regression evidence that PSX and OCPEXCEPT never transition and RHAI retains its existing behavior.
- Also produces: regression evidence that the end-to-end exception caller uses the supported `RHAI` project and that all supported creation payloads include `conforma`.
- Also produces: regression evidence that the ordinary Conforma violation
  creator's create and update paths retain `conforma` through final
  verification.

- [x] **Step 1: Add the complete project/status matrix.**

  Parameterize `PSX` and `OCPEXCEPT` across `Closed`, `Done`, `Canceled`, and `Cancelled`. Use a complete mocked Jira field payload so label, link, description, component, and authorized-party reconciliation has no unrelated write to perform. Invoke `reconcile_ticket()` for every case, patch `jira_ops.transition_issue`, and assert `assert_not_called()` plus no operation with `action == "reopen"`.

- [x] **Step 2: Add open, missing, empty, and non-dictionary status cases.**

  For `RHAI`, cover valid open `{"name": "In Progress"}` and separately
  malformed missing, empty, non-dictionary, `{}`, and `{"name": None}` status
  values. Malformed cases must return `status == "failed"` before any write;
  the valid open case must preserve status and perform no transition. For PSX
  and OCPEXCEPT, include at least one valid open-status case and assert no
  transition or reopen operation. Apply the same structured fail-closed
  behavior to malformed status data for all supported projects.

- [x] **Step 3: Retain closed-RHAI success and failure cases.**

  Assert a closed RHAI ticket with `conforma` already present calls `transition_issue(ticket_key, "Refinement")`; separately assert a failed transition is recorded as an unsuccessful `reopen` operation and produces a partial result when final verification fails. Cover every configured closed-status name for RHAI, not only `Closed`.

- [x] **Step 4: Guard the mandatory `conforma` label.**

  For dry-run creation of each supported project (`RHAI`, `PSX`, and `OCPEXCEPT`), assert `CONFORMA_LABEL` is in the initial label payload. For reconciliation with a missing `conforma` label, assert the label repair appends it and preserves an unrelated existing label. For a closed RHAI ticket whose label repair fails or whose successful write cannot be verified by a read-back, assert that `transition_issue` is not called and the result is not reported as a successful reopen. For a successful repair, assert label verification occurs before the transition and the final result contains both verified `conforma` and `Refinement`. For creation, cover missing ticket key, `verification is None`, missing `verified`, false `verified`, and a verified success; only the last is `created`.

- [x] **Step 5: Guard the end-to-end exception caller.**

  Capture every generated argument list for the implicit violation-report,
  remediation, and approval Jira invocations from `create_exception.py` and
  assert all three pass `--project RHAI`; assert no supported creation call
  passes `--project RHOAIENG`. Preserve PSX and OCPEXCEPT as their own project
  branches. Keep legacy RHOAIENG ticket URLs and human-readable historical
  references only where they are link context or prior evidence, not as
  supported creation-project arguments.

- [x] **Step 6: Add Jira-read and no-write failure assertions.**

  Assert a Jira read failure, missing/malformed `fields.project`, project
  mismatch, and malformed status return `status == "failed"` before any write
  and do not call `jira_ops.transition_issue`. For complete PSX/OCPEXCEPT
  fixtures, patch `_jira_rest_put`, `_enforce_labels`, `_link_tickets`,
  `_fill_psx_template`, `_set_jira_components`, and
  `_set_authorized_party_field` and assert none is called by malformed
  project/status cases. Valid open status cases may retain their normal
  reconciliation mutations, but must never transition.

- [x] **Step 7: Run the owner tests.**

  Run:

  ```bash
  python3 -m pytest -q tests/unit/test_conforma_exception_create_jira_ticket.py
  ```

  Expected: all tests pass and no external Jira write is made.

  ```bash
  python3 -m pytest -q tests/unit/test_conforma_exception_create_exception.py
  ```

  Expected: all caller-project assertions pass and no external Jira write is
  made.

  ```bash
  python3 -m pytest -q tests/unit/test_conforma_jira_ticket_ops.py
  ```

  Expected: the ordinary Conforma creator's existing `conforma` label contract
  remains covered and no external Jira write is made.

**Definition of Done:** PSX and OCPEXCEPT each cover all four terminal statuses and an open status; RHAI covers every configured closed status plus closed success/failure and open/missing/empty/non-dictionary status cases; every supported exception creation project and the ordinary Conforma creator are guarded for the `conforma` label; creation final verification is guarded; label repair preserves unrelated labels, is read-back verified, and blocks reopen on failure; project mismatch, malformed status, Jira-read, and no-write failure paths are covered; the owner suites pass; and every modified script remains above 99% line, branch, and callable coverage.

## Phase 2.2 — Close demonstrated creation and reconciliation gaps

**Files:**

- Modify only if required: `skills/conforma-exception/scripts/create_jira_ticket.py`
- Modify only if required: `skills/conforma-exception/scripts/create_exception.py`
- Modify only if required: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_exception_create_jira_ticket.py`
- Test: `tests/unit/test_conforma_exception_create_exception.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**

- Consumes: the existing `reconcile_ticket()` project and status inputs, plus
  the Jira project/status fields returned by the initial REST read.
- Produces: the existing structured `operations` and `verification` result
  shape; do not add a second reopen API. A successful reopen means the
  transition returned success and final verification confirms both
  `conforma` and `Refinement`; any failed, partial, or ambiguous result is not
  reported as a successful reopen.

- [x] **Step 1: Compare the failing test with the current project gate.**

  If a test fails because PSX or OCPEXCEPT can reach `transition_issue`, narrow the existing condition to `if project == "RHAI"` and preserve the current closed-status normalization and `Refinement` verification.

- [x] **Step 2: Make label enforcement a hard gate.**

  Make `_enforce_labels()` return success only when `conforma` is present in a
  post-write read-back when it was missing initially; initial presence is
  sufficient for this gate, while final verification remains mandatory.
  Preserve
  unrelated labels and return a structured failure when the read, write, or
  read-back fails. In `reconcile_ticket()`, capture the result even when the
  label was missing, append it to `operations`, and do not call
  `transition_issue` for closed RHAI unless the result is verified successful.

- [x] **Step 3: Make creation success depend on final verification.**

  Ensure the create result is not reported as successful when its final
  verification is false or ambiguous. The create payload must contain
  `conforma`, and the final read-back must verify it before returning
  `status: "created"`. Missing ticket keys, `verification is None`, missing
  `verified`, or `verified == False` return the existing structured failure
  result. Keep the existing result shape and expose the verification failure
  rather than silently treating it as created.

- [x] **Step 4: Fail closed on Jira identity and malformed status.**

  Request and validate the actual Jira project in the initial reconciliation
  read as `fields.project.key`. Missing `fields`, missing or non-dictionary
  `project`, missing/non-string `project.key`, and project mismatch must return
  a structured failure before any mutation. Normalize missing, empty,
  non-dictionary, and malformed status values into structured fail-closed
  results; `{"name": None}` must not cause an unstructured `.strip()` error.

- [x] **Step 5: Update the exception caller's supported project.**

  Change all implicit violation-report, remediation, and approval invocations
  in `create_exception.py` from the obsolete `RHOAIENG` project argument to
  `RHAI`. Keep legacy names only for link context, historical descriptions, or
  workflow step identifiers that are explicitly retained for compatibility.

- [x] **Step 6: Add only the minimal implementation assertion or branch fix.**

  Do not alter PSX/OCPEXCEPT description filling, watcher behavior, links, components, or status fields. Preserve unrelated labels and ensure `conforma` repair completes and is read-back verified before a closed RHAI transition. Do not change generic Jira automation. Modify the ordinary creator only if its owner tests demonstrate a missing or unverifiable label contract.

- [x] **Step 7: Re-run the owner tests.**

  Run the command from Phase 2.1 and require a passing result before documentation updates.

**Definition of Done:** The implementation contains one unambiguous RHAI-only transition gate, a verified `conforma` label gate for both in-scope creators, a fail-closed project/status read, and a final creation/reopen success contract; or the inherited behavior is proven sufficient and no product code is changed. The plan does not claim ownership-marker, canonical-identity, or Target Version eligibility; those remain a dependency of the broader identity TODO. All project-specific tests pass.

The `conforma` label is mandatory on every supported creation payload and on
every successfully reopened ticket. If reconciliation cannot add or verify the
label, it must not transition a closed RHAI ticket.

## Phase 2.3 — Update durable handover and TODO status

**Files:**

- Modify: `skills/conforma-analyze/todo/conforma-jira-reopen-project-scope.md`
- Modify: `skills/conforma-analyze/todo/README.md`
- Modify: this plan's checklist and Handover section.

- [x] **Step 1: Record implementation evidence.**

  Record the inherited baseline files, changed files, exact test commands, pass counts, coverage results, and whether product code required modification. State that normal reconciliation mutations remain unchanged.

- [x] **Step 2: Keep the TODO in `todo/` until user confirmation.**

  Mark implementation and validation complete only after evidence exists; do not move the document to `done/` based solely on green tests.

**Definition of Done:** A fresh agent can resume from the handover without chat history, and the outstanding item remains correctly indexed until explicit user confirmation.

## Phase 3.1 — Run independent review and strict validation

- [x] **Step 1: Ask a fresh, no-context reviewer to inspect the rewritten plan.**

  The reviewer must identify ambiguous project/status behavior, missing tests, scope creep, or contradictions with the attached instructions. The parent agent records the findings and resolutions in the Handover before implementation.

- [x] **Step 2: Run formatting and repository checks.**

  ```bash
  ruff check skills/conforma-exception/scripts/create_jira_ticket.py skills/conforma-exception/scripts/create_exception.py scripts/conforma_jira_ticket_ops.py tests/unit/test_conforma_exception_create_jira_ticket.py tests/unit/test_conforma_exception_create_exception.py tests/unit/test_conforma_jira_ticket_ops.py
  git diff --check
  ```

- [x] **Step 3: Run the full affected tests.**

  ```bash
  python3 -m pytest -q tests/unit/test_conforma_exception_create_jira_ticket.py tests/unit/test_conforma_exception_create_exception.py tests/unit/test_conforma_jira_ops.py tests/unit/test_conforma_jira_ticket_ops.py
  ```

- [x] **Step 4: Run the default full suite at the phase boundary.**

  ```bash
  python3 -m pytest -q
  ```

- [x] **Step 5: Run strict per-script coverage.**

  ```bash
  python3 tests/check_script_coverage.py --strict --scope-prefix skills/conforma-exception/scripts
  python3 tests/check_script_coverage.py --strict --scope-prefix scripts
  ```

**Definition of Done:** Independent review findings are recorded and resolved; all affected tests, Ruff, diff checks, and strict line/branch/callable coverage pass above 99%.

## Self-review against the attached instructions

- Spec coverage: project-specific no-reopen behavior, RHAI-only inherited behavior, complete status matrix, test guards, documentation, handover, independent review, and strict coverage each have an assigned phase.
- Placeholder scan: no implementation step depends on an unspecified file, function, command, or expected result.
- Type consistency: the plan uses the existing `reconcile_ticket()` result shape, `jira_ops.transition_issue(issue_key, transition_name)`, and `expected_status` verification parameter.
- Review focus: each of the five listed failure modes has a concrete owner-test action.
- Repository conflict resolved: the attachment's suggestion to store plans in a home-profile directory is superseded by this repository's AGENTS.md requirement for durable plans in lifecycle folders; the skill-specific outstanding item remains in `skills/conforma-analyze/todo/`. The repository's `ARCHITECTURE.md` and `CONTRIBUTING.md` requirements are included in Phase 1.1.

## Handover

Plan created and self-reviewed against the attached instructions. The first
fresh independent review found baseline, status-preservation, matrix, no-write,
identity-boundary, and handover gaps; those findings were incorporated. A
second fresh review then identified the need for explicit label read-back and
transition ordering, creation final-verification semantics, actual-project
validation, malformed-status handling, all RHAI terminal statuses, and the
obsolete `RHOAIENG` caller arguments. A source review then identified
implementation gaps: the ordinary creator accepted malformed transition or
verification results, exception component/watcher failures occurred after the
only verification gate, and malformed labels or issue links could raise during
verification. The final review also identified noncanonical Target Version
candidates, malformed link/component operation results, malformed verification
orchestration, and missing component read-back gates. Phase 2 closed all of
these with explicit fail-closed guards and regression tests.

Implementation evidence:

- `create_exception.py` now sends all implicit violation-report, remediation,
  and approval creations to `RHAI`; retained `RHOAIENG` strings are historical
  step or link context.
- `create_jira_ticket.py` supports only `RHAI`, `PSX`, and `OCPEXCEPT`, adds
  `conforma` to every creation payload, validates project/status before
  reconciliation writes, read-back verifies label repairs, transitions only
  closed RHAI tickets to `Refinement`, never transitions PSX/OCPEXCEPT, and
  requires successful final verification plus successful post-creation
  component/watcher operations.
- `conforma_jira_ticket_ops.py` now fails closed on malformed ordinary-creator
  create, transition, ticket-key, component, and verification results.
  Obsolete generic Target Version canonicalization helpers were removed, the
  default project is `RHAI`, and candidate filtering accepts only the `x.y
  EA1/EA2/GA RHOAI RELEASE` family.
- Exception verification now fails closed on malformed verification data,
  issue links, component operations, and link operations. Both exception
  reconciliation and ordinary creation verify component state before reporting
  success, including the empty-component case.
- PSX/OCPEXCEPT descriptions, links, components, watchers, and workflow
  handling remain project-specific and unchanged except for the mandatory
  label gate.

Validation evidence:

- Focused exception and Target Version suites: 131 + 130 tests passed.
- Affected Jira regression suite: 569 tests passed.
- Full default suite: 4585 passed, 5 skipped.
- Ruff and `git diff --check`: passed.
- Strict script coverage for `skills/conforma-exception/scripts`: passed;
  strict repository `scripts` scope: passed, including
  `conforma_jira_ops.py` and `conforma_jira_ticket_ops.py`.

A fresh final read-only code review found no product-code findings. The only
documentation correction was updating these validation counts and status. The
TODO remains in `skills/conforma-analyze/todo/` with implementation complete
and awaiting explicit user confirmation; do not move it to `done/` yet.
