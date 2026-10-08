# Conforma Analyze RHAI Jira Creation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use the repository's task-by-task execution workflow to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `conforma-analyze` create newly generated Conforma violation tickets in `RHAI`, transition them to `Refinement`, and set their team to `Rakesh's Team+`, while retaining `RHOAIENG` in Jira discovery and coverage queries.

**Architecture:** Keep creation configuration separate from discovery/coverage configuration. The creation payload will include the project, team field, and any fields required to create a ticket; creation will then perform deterministic status/team verification and fail the individual result when the requested post-create state cannot be confirmed. Target-version resolution must use the creation project, while discovery and coverage continue to use their existing project list and `RHOAIENG`-specific coverage behavior.

The Jira Components field remains derived from the discovered Konflux-component-to-Jira-component mapping. The fixed `Rakesh's Team+` value applies only to the Jira Team field and must not replace or alter the discovered Jira Components.

**Tech Stack:** Python, `jira` library, existing `jira_ops.py` and `conforma_jira_ticket_ops.py` primitives, pytest, repository coverage gates.

**Spec:** User request in Jira ticket [RHAIENG-7627 — Show released versions by default in ORG Pulse](https://redhat.atlassian.net/browse/RHAIENG-7627); the referenced [RHAI-6499](https://redhat.atlassian.net/browse/RHAI-6499) is the live Jira-field example to inspect during implementation.

## Context and Problem Statement

`conforma-analyze` currently creates Conforma violation tickets in `RHOAIENG`. The requested behavior is to create them in `RHAI`, while retaining `RHOAIENG` in the existing discovery and coverage/query scope. Every newly created ticket must receive the fixed Jira Team value `Rakesh's Team+` and must end in status `Refinement`. A create that succeeds but cannot be transitioned or verified must remain an uncertain, reconciliable result keyed by the created Jira key; it must not trigger duplicate creation.

The diagram below is proposed in this document and describes the intended flow after implementation:

```mermaid
flowchart TD
    A[Conforma discovery and coverage] --> B[Existing project scope includes RHOAIENG]
    A --> C[Confirmed new-ticket creation]
    C --> D[Create in RHAI with fixed Team value]
    D --> E[Transition to Refinement]
    E --> F[Read back project, Team, status, and required fields]
    F --> G{All verified?}
    G -->|Yes| H[Record created ticket as successful]
    G -->|No| I[Record created key as uncertain and reconcile]
    I --> J[Do not create a duplicate]
```

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Separate creation and discovery configuration](#phase-11--separate-creation-and-discovery-configuration) | DONE |
| [Phase 1.2 — Preserve RHOAIENG query and coverage behavior](#phase-12--preserve-rhoai-eng-query-and-coverage-behavior) | DONE |
| [Phase 2.1 — Confirm and add the RHAI Team field](#phase-21--confirm-and-add-the-rhai-team-field) | DONE |
| [Phase 2.2 — Transition and verify Refinement status](#phase-22--transition-and-verify-refinement-status) | DONE |
| [Phase 3.1 — Update workflow documentation and TODO handover](#phase-31--update-workflow-documentation-and-todo-handover) | IN PROGRESS |
| [Phase 3.2 — Run complete validation and archive the TODO](#phase-32--run-complete-validation-and-archive-the-todo) | NOT STARTED |

## Global Constraints

- Newly created Conforma violation tickets use Jira project `RHAI`.
- `RHOAIENG` remains in Jira discovery and coverage/query scope.
- Newly created tickets reach status `Refinement`, not `New`.
- Newly created tickets have team value `Rakesh's Team+`.
- Newly created tickets retain the discovered Konflux-component-to-Jira-component mapping in the Jira Components field.
- Existing tickets are not mutated by the creation workflow.
- Creation remains confirmation-gated and deterministic; no automatic submission outside the existing confirmed path.
- Every modified script has its conventionally derived owner test and exceeds the repository line, branch, and callable coverage gates.

## Review Focus

- Creation versus discovery scope: a new ticket must use `RHAI`, while a prior `RHOAIENG` ticket remains discoverable and usable for coverage; test both paths in the owning Jira workflow tests.
- Target-version lookup: creation must resolve versions from `RHAI`, while unrelated `RHOAIENG` query/coverage behavior remains unchanged; test the project argument at the boundary.
- Jira team-field representation: use the exact field identifier and value shape accepted by `RHAI`, with the value `Rakesh's Team+`; test the serialized create payload and post-create verification.
- Jira Components mapping: preserve the discovered Konflux-component-to-Jira-component mapping independently of the fixed Team field; test mapped, multiple-component, and unmapped-component cases.
- Status transition behavior: a successful create must transition to `Refinement`; missing or unavailable transitions must produce a deterministic failure/result rather than silently leaving `New`; test success and failure.
- Partial failure and retry semantics: a create that succeeds but cannot be verified or transitioned must be represented as uncertain/failed according to the existing workflow and must not be blindly duplicated; test reconciliation and persisted result behavior.

---

### Phase 1.1 — Separate creation and discovery configuration

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Modify: `scripts/conforma_jira_ops.py`
- Modify: `scripts/conforma_constants.py` only if the implementation needs a named creation constant distinct from discovery constants
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ops.py`

**Interfaces:**
- Produces named creation constants/configuration used by payload construction, target-version resolution, prefill URLs, and create calls.
- Preserves `conforma_constants.CONFORMA_DISCOVERY_PROJECTS`, including `RHOAIENG`, for discovery and coverage callers.

- [ ] **Step 1: Add failing tests for the scope split.** Assert that create fields use `RHAI`, that target-version resolution receives `RHAI`, and that discovery/coverage defaults still contain `RHOAIENG`.
- [ ] **Step 2: Run the focused tests and confirm they fail against the current `RHOAIENG` creation default.**
- [ ] **Step 3: Replace the creation default with `RHAI` and thread the creation project through target-version resolution, component normalization, create payloads, and prefilled URLs without changing discovery project defaults.**
- [ ] **Step 4: Run the focused tests and then the existing Conforma Jira ticket tests.**
- [ ] **Step 5: Commit the isolated configuration change with a message referencing `RHAIENG-7627`.**

**Definition of Done:** Creation payloads, target-version lookup, component normalization, and prefilled URLs use `RHAI`; no discovery or coverage default loses `RHOAIENG`; focused tests pass; every modified script remains above 99% line, branch, and callable coverage.

### Phase 1.2 — Preserve RHOAIENG query and coverage behavior

**Files:**
- Modify: `scripts/conforma_constants.py` only if a regression fix is needed
- Modify: `scripts/conforma_jira_ticket_ops.py` only where creation and discovery scopes are currently coupled
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: the conventionally derived coverage owner test for `skills/conforma-analyze/scripts/violations_coverage.py` (`tests/unit/test_conforma_analyze_violations_coverage.py`), plus its existing extended coverage test when that script is touched

- [ ] **Step 1: Add regression tests proving default discovery searches retain `RHOAIENG` and that coverage still evaluates `RHOAIENG` tickets.**
- [ ] **Step 2: Run the regression tests against the separated configuration.**
- [ ] **Step 3: Remove only accidental creation-target coupling; do not narrow or replace the existing discovery project list.**
- [ ] **Step 4: Run the discovery and coverage owner tests.**

**Definition of Done:** Existing `RHOAIENG` discovery and coverage use cases remain covered and pass without changing historical-ticket mutation behavior; modified scripts remain above 99% line, branch, and callable coverage.

### Phase 2.1 — Confirm and add the RHAI Team field

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Modify: `scripts/conforma_jira_ops.py` only if shared create-field handling needs a narrowly scoped field helper
- Modify: `scripts/jira_ops.py` to expose the RHAI Team custom field in the existing generic issue-read contract
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ops.py` if the shared helper changes
- Test: `tests/unit/test_jira_ops.py`

**Interfaces:**
- Produces a create payload containing the exact RHAI team custom field and the Jira value for `Rakesh's Team+`.
- Keeps team assignment independent of the descriptive `Owning team/org` text generated from component catalog data.

- [ ] **Step 1: Inspect the authenticated Jira metadata for project `RHAI` and compare the field identifier/value shape with [RHAI-6499](https://redhat.atlassian.net/browse/RHAI-6499); record the identifier in the implementation and plan handover.** The external Jira page was not accessible to the planning tool, so this live metadata check is required rather than guessing the custom field.
- [ ] **Step 1a: Record the RHAI project ID, RHAI Task issue-type ID, Team custom-field ID, exact `Rakesh's Team+` value shape, `Refinement` transition name or ID, and required Jira permissions in the TODO handover before coding.**
- [ ] **Step 2: Add a failing payload test asserting the exact team field value is `Rakesh's Team+` for every new ticket, while Jira Components remain the discovered Konflux-component-to-Jira-component mapping and catalog-derived description text does not override either field.**
- [ ] **Step 3: Add a generic `custom_fields` read option to `jira_ops.get_issue()` and test it with a mocked Jira issue; return the requested field value without hard-coding RHAI semantics in the generic primitive.**
- [ ] **Step 4: Add the team field to the deterministic create fields and pass it through the real Jira create call.**
- [ ] **Step 5: Add verification fields to the post-create read and return `team_ok`, `observed_team`, and `verification_error` only when the exact requested team is present or an explicit read failure occurs.**
- [ ] **Step 6: Include project, issue type, team field/value, target version, and intended status in the persisted dry-run preview and confirmation display.**
- [ ] **Step 7: Run focused payload, create, preview, and verification tests, including a Jira response with a missing or different team value.**
- [ ] **Step 8: Commit the team-field change with a message referencing `RHAIENG-7627`.**

**Definition of Done:** The exact RHAI project/issue-type/team/status metadata is recorded, every new payload sets `Rakesh's Team+` unconditionally while preserving the discovered Jira Components mapping, generic readback exposes the required custom field, the confirmation preview shows all intended writes, and focused tests plus `python3 tests/check_script_coverage.py --min 99 --strict` pass.

### Phase 2.2 — Transition and verify Refinement status

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes the created Jira key from `create_violation_ticket()`.
- Produces a creation result containing the observed status and a `status_ok` flag, with deterministic error details when the transition or verification fails.

- [ ] **Step 1: Add failing tests for a successful `New` to `Refinement` transition followed by status verification.**
- [ ] **Step 2: Add failing tests for unavailable transitions, transition errors, and a post-transition status that is not `Refinement`.**
- [ ] **Step 3: Call the existing `jira_ops.transition_issue()` primitive after create, requesting `Refinement`, then fetch the ticket status and verify the final state.**
- [ ] **Step 4: Integrate status failure with the existing retry, ambiguity, and persisted `jira_sync.json` result contract so the created key is preserved as uncertain and no duplicate create is attempted.**
- [ ] **Step 4a: Define and test the persisted result schema: success includes `created.key`, `created.team_ok`, `created.status_ok`, `created.observed_team`, `created.observed_status`, and `related_links`; uncertain includes the created key, attempts, observed fields, `verification_error`, and a reconciliation marker.**
- [ ] **Step 5: Run focused tests, the complete Conforma Jira ticket test file, and the script coverage gate for modified scripts.**
- [ ] **Step 6: Commit the status-transition change with a message referencing `RHAIENG-7627`.**

**Definition of Done:** Successful new tickets are verified in `Refinement`; transition or verification failures preserve the created key as uncertain, stop duplicate creation, and expose the defined persisted result schema and deterministic reconciliation details; focused tests and `python3 tests/check_script_coverage.py --min 99 --strict` pass.

### Phase 3.1 — Update workflow documentation and TODO handover

**Files:**
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/conforma-analyze/SKILL.md` only if its user-facing behavior description names the old project or status
- Modify: `skills/conforma-analyze/todo/README.md` when the item is completed
- Modify: user-facing module/help text in `scripts/conforma_jira_ticket_ops.py` that still names `RHOAIENG` as the creation target
- Test: `tests/check_path_references.py`, `tests/check_workflow_determinism.py`, and the repository's Conforma test/coverage commands documented in `CONTRIBUTING.md`

- [ ] **Step 1: Update workflow text to state that newly created tickets are in `RHAI`, status `Refinement`, and team `Rakesh's Team+`, while discovery and coverage still include `RHOAIENG`.**
- [ ] **Step 2: Run `python3 -m pytest`, `python3 tests/check_test_coverage.py --all-conforma`, `python3 tests/check_script_coverage.py --strict`, `python3 tests/check_path_references.py`, and `python3 tests/check_workflow_determinism.py`.**
- [ ] **Step 3: Run a live read-only/dry-run workflow to confirm proposed payloads and query scope; do not create Jira tickets without the existing explicit confirmation.**
- [ ] **Step 4: Record the live field identifier, validation commands, results, and any Jira permission limitations in the TODO handover document; treat that TODO as the canonical execution handover, with the plan remaining the design reference.**

**Definition of Done:** The workflow and the single TODO handover document state the final project, query scope, status, team behavior, failure policy, tests, and unresolved user actions without contradictory instructions.

### Phase 3.2 — Run complete validation and archive the TODO

- [ ] **Step 1: Run `python3 -m pytest`, `python3 tests/check_test_coverage.py --all-conforma`, `python3 tests/check_script_coverage.py --strict`, `python3 tests/check_path_references.py`, and `python3 tests/check_workflow_determinism.py`.**
- [ ] **Step 2: Run a live read-only/dry-run workflow to confirm proposed payloads and query scope; do not create Jira tickets without the existing explicit confirmation.**
- [ ] **Step 3: Keep the TODO document in `skills/conforma-analyze/todo/` until the user confirms completion; after confirmation, move it to `skills/conforma-analyze/done/`, update both indexes, and commit the documentation/validation changes with a message referencing `RHAIENG-7627`.**

**Definition of Done:** Full validation passes with line, branch, and callable coverage above 99% for every modified script; dry-run evidence confirms `RHAI` creation and `RHOAIENG` query/coverage scope; the TODO remains active until user confirmation and is then archived with its complete handover record.

## Handover Notes

- The plan intentionally does not change historical tickets in `RHOAIENG`.
- Existing-ticket relationship links remain allowed under the current workflow; the change must not update existing ticket fields, labels, status, team, or descriptions.
- The Jira web page for `RHAI-6499` was inaccessible to the planning tool; implementation must inspect Jira metadata or an authenticated issue response before choosing the team custom-field identifier.
- Implementation is in progress. The current implementation slice modifies `scripts/conforma_jira_ticket_ops.py`, `scripts/jira_ops.py`, their owner tests, and the Conforma Analyze workflow documentation; the TODO file is the canonical execution handover.
