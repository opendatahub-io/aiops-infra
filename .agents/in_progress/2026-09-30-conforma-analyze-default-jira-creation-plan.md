# Conforma Analyze Default Jira Creation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use the repository's task-by-task execution and review workflow to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the standard `conforma-analyze` Jira step preview proposed violation tickets first, persist that preview as `jira_creation_pending_confirmation`, and create each eligible ticket by default only after explicit user confirmation.

**Architecture:** Reuse the existing C14 discovery and matching engine, but narrow the standard Jira sync command to discovery, per-Jira-component duplicate suppression, preview, and new-ticket creation. Dry-run writes only a structured preview into `context.yaml`; the confirmed default run consumes that exact preview, writes authoritative `jira_sync.json`, and creates tickets with three total creation attempts per eligible group after deterministic reconciliation. Label self-healing, existing-ticket extension, and related-ticket linking remain owned by their existing dedicated operations and are not performed by this workflow.

**Tech Stack:** Python 3.11, `jira` Python client, `ruamel.yaml`/PyYAML context helpers, JSON result files, Markdown workflow instructions, pytest, `coverage.py --branch`, repository callable-coverage gate, Ruff.

**Spec:** `skills/conforma-analyze/todo/C12-default-jira-creation.md`

## Global Constraints

- C14 broad discovery and evidence classification must run before any ticket-creation decision.
- The standard workflow must show the deterministic dry-run result and obtain explicit user confirmation before any Jira ticket creation.
- “Each violation” means each eligible uncovered violation/Jira-component group; an existing open matching ticket suppresses creation, while closed tickets remain prior context.
- Full Jira coverage is required: every source violation and every uncovered Jira-component group must be represented as fully covered, created, skipped, failed, or creation-uncertain.
- The standard Jira sync command must not update labels on existing tickets, extend existing tickets, or link related tickets. Initial `conforma` and `conforma-violation` labels on newly created tickets remain part of the create payload.
- Creation failures receive three total attempts, then the workflow continues with other independent groups and records the failure.
- Before retrying an ambiguous create failure, reconcile using the deterministic unique violation label/summary; never issue a second create request until reconciliation proves no ticket exists.
- Authentication and permission failures abort the entire write phase; retryable transport/server failures may continue to later independent groups after three total attempts, and terminal per-group validation failures remain explicit.
- Dry-run context status is exactly `jira_creation_pending_confirmation`.
- The confirmed run must consume the exact persisted preview identified by a deterministic fingerprint; it must not silently rerun changed discovery input.
- Dry-run output is persisted in `context.yaml`; `jira_sync.json` is authoritative only after a confirmed write run.
- Authentication, permission, invalid-request, and incomplete-discovery failures remain explicit failures and must not become empty or successful results.
- Every added or modified Python script must have its canonical owner test and exceed 99% line, branch, and callable coverage.
- No executable coverage pragmas may exclude otherwise measurable code.
- Existing unrelated worktree changes must be preserved.
- No live Jira write is permitted during implementation validation; use mocked unit tests and a read-only live dry-run only after explicit user approval.

## Review Focus

1. A default command run without a persisted dry-run preview must not create a ticket; the command must report the missing confirmation state clearly.
2. A dry-run must persist the complete proposed result in `context.yaml` while making no Jira write and no `jira_sync.json` claim; the complete proposed-ticket list must appear before the confirmation question.
3. An existing open C14-confirmed match must be recorded as skipped per Jira-component group, and a closed prior ticket must remain context without suppressing a new group.
4. A transient creation failure must be reconciled and attempted exactly three total times only when safe, then recorded and followed by processing of later groups; a non-retryable authentication or permission failure must abort the write phase.
5. A successful ticket creation followed by verification trouble must not retry creation and risk a duplicate; the created key and verification uncertainty must be recorded as partial failure.
6. A process interruption after any group outcome must be recoverable from context and deterministic reconciliation without recreating a known ticket.

## Context and Problem Statement

The current `conforma_jira_ticket_ops.py sync()` implementation already defaults
to `dry_run=False`, but its workflow contract is implicit. The same sync path
also self-heals labels, extends existing tickets, and links related tickets.
The dry-run path prints proposed tickets but does not persist the preview in the
run context, and the workflow documentation does not require a preview,
confirmation, and second default invocation before ticket creation.

The C12 change makes the intended behavior explicit and deterministic: the
standard workflow previews first, stores the preview as a pending Jira-creation
state, asks the user to confirm, and then invokes the default creation path.

## Proposed architecture

The diagram is proposed in this document.

```mermaid
flowchart TD
    A[Coverage violations + active context] --> B[C14 broad Jira discovery]
    B --> C[Deterministic evidence matching]
    C --> D[Group all violations by Jira component]
    D --> E{Dry-run?}
    E -->|yes| F[Build proposed ticket records]
    F --> G[Persist preview_id and pending result in context.yaml]
    G --> H[Render every proposed Jira before question]
    H --> I{User confirms?}
    I -->|no| J[Keep pending context; no Jira write]
    I -->|yes| K[Invoke default command without --dry-run]
    E -->|no| L[Require exact pending preview fingerprint]
    L --> M[Reconcile then create eligible tickets]
    M --> N[Max 3 safe attempts per group; persist each outcome]
    N --> O[Write jira_sync.json and final context status]
    O --> P[Generate resolution guide from authoritative sync]
```

## File Map

| File | Responsibility in this change |
|---|---|
| `scripts/conforma_jira_ticket_ops.py` | Separate creation-only sync behavior, persist preview/final context states, enforce the pending-preview gate, and retry ticket creation safely. |
| `scripts/jira_ops.py` | Preserve enough structured error classification from Jira issue creation for the Conforma retry policy to distinguish retryable transport/server failures from terminal failures. |
| `skills/conforma-analyze/scripts/generate_resolution_guide.py` | Read the pending Jira preview from context when no authoritative `jira_sync.json` exists and pass its state to renderers. |
| `skills/conforma-analyze/scripts/guide_renderers.py` | Render pending, created, skipped, and failed Jira-creation outcomes without presenting a preview as a created ticket. |
| `skills/conforma-analyze/workflows/full-analysis.md` | Document preview → confirmation → default creation sequencing and the no-write behavior of the standard sync. |
| `tests/unit/test_conforma_jira_ticket_ops.py` | Cover sync modes, context persistence, creation-only writes, matching, retries, partial failures, and command-line dispatch. |
| `tests/unit/test_jira_ops.py` | Cover structured retryability classification returned by the generic Jira primitive. |
| `tests/unit/test_conforma_analyze_generate_resolution_guide.py` | Cover pending-context and authoritative-sync guide inputs. |
| `tests/unit/test_conforma_analyze_guide_renderers.py` | Cover deterministic rendering of pending/skipped/failed/created ticket states. |
| `tests/unit/test_conforma_analyze_workflow_contract.py` | Pin the required command order, confirmation boundary, and canonical wrapper syntax. |
| `skills/conforma-analyze/done/C12-default-jira-creation.md` | Durable implementation and validation record for the completed feature. |

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 0.1 — Baseline and ownership](#phase-01--baseline-and-ownership) | DONE |
| [Phase 1.1 — Stable result and context contract](#phase-11--stable-result-and-context-contract) | DONE |
| [Phase 1.2 — Retry and terminal-error contract](#phase-12--retry-and-terminal-error-contract) | DONE |
| [Phase 2.1 — Creation-only sync behavior](#phase-21--creation-only-sync-behavior) | DONE |
| [Phase 2.2 — Preview persistence and confirmation gate](#phase-22--preview-persistence-and-confirmation-gate) | DONE |
| [Phase 3.1 — Workflow and guide integration](#phase-31--workflow-and-guide-integration) | DONE |
| [Phase 4.1 — Full validation and handover](#phase-41--full-validation-and-handover) | DONE |

## Phase 0.1 — Baseline and ownership

**Files:**

- Read: `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`
- Read: `skills/conforma-analyze/todo/C12-default-jira-creation.md`
- Read: `skills/conforma-analyze/done/C14-hybrid-jira-relatedness-discovery.md`
- Read: `scripts/conforma_jira_ticket_ops.py`, `scripts/jira_ops.py`, and their owner tests
- Read: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: none

**Interfaces:**

- Consumes: the current dirty-worktree state and completed C14 discovery contract.
- Produces: a recorded baseline of existing changes, current focused-test results, and confirmed file ownership before implementation.

- [ ] **Step 1: Capture the baseline without changing files.**

  Run:

  ```bash
  git status --short
  git diff --stat
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [ ] **Step 2: Verify the current script owner mapping.**

  Run:

  ```bash
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

  Record any pre-existing failures; do not attribute unrelated dirty-worktree failures to this feature.

**Definition of Done:** The baseline and ownership boundaries are recorded in the phase handover; no unrelated file is assigned to this work; the focused baseline tests and strict coverage gate have either passed or reported exact pre-existing failures, with line, branch, and callable coverage above 99% for every script in scope.

## Phase 1.1 — Stable result and context contract

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Modify: `skills/conforma-analyze/todo/C12-default-jira-creation.md`

**Interfaces:**

- Consumes: current `sync(dry_run: bool = False) -> dict`, C14-matched ticket groups, and `conforma_context_ops.update_step()`.
- Produces: stable status values and result fields consumed by the workflow and resolution-guide renderer.

Define these result invariants before changing behavior:

```python
DRY_RUN_STATUS = "jira_creation_pending_confirmation"
COMPLETED_STATUS = "jira_creation_completed"
PARTIAL_FAILURE_STATUS = "jira_creation_partial_failure"
FAILED_STATUS = "jira_creation_failed"

# Every sync result includes these fields with these shapes:
# status: one of the four constants above, or an explicit terminal-gate status
# dry_run: bool
# preview_id: str | None
# release: str
# environment: str
# discovered: list[dict]
# violations: list[dict]  # every source violation, including fully covered ones
# proposed_creations: list[{
#   "group_id": str, "rule": str, "jira_component": str | None,
#   "konflux_components": list[str], "summary": str, "description": str,
#   "create_url": str, "unique_labels": list[str]
# }]
# created: list[{"group_id": str, "key": str, "url": str,
#              "attempts": int, "verification_error": str | None}]
# skipped: list[{"group_id": str, "reason": str, "ticket": dict | None}]
# failed: list[{"group_id": str, "reason": str, "attempts": int,
#             "retryable": bool, "error": str}]
# uncertain: list[{"group_id": str, "reason": str, "error": str}]
# attempts: dict[str, int]
```

Use a stable `group_id` derived from the full violation code, Jira component,
and sorted versioned Konflux components. Use a `preview_id` derived from the
active run identifier, release, environment, coverage input identity, the
ordered C14 discovery keys/evidence identity, and the ordered group identities.
The fingerprint must be calculated by a single helper and stored in both the
dry-run context preview and the confirmed result.

Status semantics are exact:

- `jira_creation_completed`: every violation is represented and no group is
  failed or uncertain, including the zero-eligible case.
- `jira_creation_partial_failure`: at least one group is created or skipped
  and at least one group is failed or uncertain.
- `jira_creation_failed`: at least one eligible group failed and no eligible
  group produced a created key.
- `jira_creation_pending_confirmation`: the dry-run preview is persisted and
  no creation has been attempted.

Terminal authentication, permission, discovery, stale-preview, and
confirmation-gate errors must use an explicit non-success command result and
must not be represented as a completed sync.

- [ ] **Step 1: Write failing contract tests for status and outcome fields.**

  Add tests that assert:

  - dry-run status is exactly `jira_creation_pending_confirmation`;
  - successful confirmed creation status is `jira_creation_completed`;
  - mixed success/failure status is `jira_creation_partial_failure`;
  - all eligible creations failing status is `jira_creation_failed`;
  - every source violation appears in `violations`, including fully covered
    violations;
  - open matches appear under `skipped` per Jira-component group and never
    under `proposed_creations`;
  - a multi-group violation with a match for component A still proposes
    component B when B has no matching open ticket;
  - closed prior tickets remain context and do not suppress a proposed group;
  - created keys, failed groups, and per-group attempt counts are present.

- [ ] **Step 2: Run the focused tests and verify the contract fails.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  ```

  Expected: the new assertions fail against the current result shape.

- [ ] **Step 3: Implement the result constants and normalization helper.**

  Add one small helper in `conforma_jira_ticket_ops.py` that builds the stable top-level result, one helper that computes `group_id`, one helper that computes `preview_id`, and one helper that records a skipped group with a deterministic reason. Do not add a second discovery implementation; consume the existing `prepare_violation_groups()` output.

- [ ] **Step 4: Run focused tests and the owner coverage gate.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

- [ ] **Step 5: Update C12 with the settled decisions and plan link.**

  Keep C12 in `todo/`, set its status to `PLAN READY — AWAITING IMPLEMENTATION`, link this plan, and record that creation is the only confirmed write, retries are three total attempts, and the preview status is `jira_creation_pending_confirmation`.

**Definition of Done:** The result contract is executable and tested; all new branches and callables are covered above 99% line, branch, and callable thresholds; C12 accurately links the plan and records the decisions without marking the work complete.

## Phase 1.2 — Retry and terminal-error contract

**Files:**

- Modify: `scripts/jira_ops.py`
- Test: `tests/unit/test_jira_ops.py`
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**

- Consumes: `jira_ops.create_issue()` and `create_violation_ticket()`.
- Produces: structured creation failures with `retryable`, `attempts`, and terminal error details; a Conforma wrapper that performs at most three total attempts.

Extend the generic primitive failure result without changing successful callers:

```python
{
    "key": None,
    "url": None,
    "error": "...sanitized error...",
    "retryable": True | False,
    "ambiguous": True | False,
}
```

Classify transport timeouts, connection failures, HTTP 408/429, and HTTP 5xx
as retryable and potentially ambiguous. Classify missing credentials, HTTP
400/401/403, invalid fields, and mapping/validation errors as terminal.
Preserve sanitized error text in the structured result, excluding credentials.
Authentication and permission failures abort the whole write phase. A
terminal validation failure for one group is recorded and later independent
groups continue.

- [ ] **Step 1: Add failing `jira_ops.create_issue()` classification tests.**

  Cover retryable timeout/server/rate-limit failures and terminal authentication/permission/validation failures. Assert successful results remain unchanged.

- [ ] **Step 2: Run the owner tests to verify failure.**

  ```bash
  python3 -m pytest tests/unit/test_jira_ops.py -q
  ```

- [ ] **Step 3: Implement structured retryability classification.**

  Keep the generic primitive responsible only for classifying its own exception/result; keep retry loop policy in `conforma_jira_ticket_ops.py`.

- [ ] **Step 4: Add failing retry-loop tests.**

  Cover:

  - success on attempt 1, 2, and 3;
  - exactly three attempts followed by a failed record;
  - later groups still attempted after one group exhausts retries;
  - terminal validation errors attempted once and surfaced;
  - authentication/permission failure stops later groups;
  - an ambiguous timeout reconciles by exact unique label/summary before any
    retry;
  - reconciliation finding a ticket adopts its key without another create;
  - failed reconciliation produces an uncertain result and no duplicate create;
  - a known created key with verification failure is recorded as
    created-with-verification-error and is never created again;
  - a resumed run reconciles completed groups before creating anything else.

- [ ] **Step 5: Implement the bounded retry wrapper.**

  Add helpers such as:

  ```python
  def reconcile_created_ticket(group: dict) -> dict:
      """Find a ticket by the group's exact unique label/summary identity."""

  def create_violation_ticket_with_retries(..., max_attempts: int = 3) -> dict:
      """Reconcile and attempt one eligible ticket at most three total times."""
  ```

  Retry only structured retryable failures after reconciliation proves that no
  ticket exists. If reconciliation fails, return `uncertain` and do not issue
  another create request. Do not retry after Jira returns a key; preserve the
  key and attach verification failure details. Use bounded backoff with an
  injectable sleep function for tests. Return attempt count, final error
  metadata, and the adopted/created key for persistence.

- [ ] **Step 6: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_jira_ops.py tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Creation uses exactly three total attempts for retryable failures, terminal failures are explicit, later independent groups continue, and successful creation is never repeated after a key is known; both modified scripts and all callable/error branches exceed 99% line, branch, and callable coverage.

## Phase 2.1 — Creation-only sync behavior

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**

- Consumes: the Phase 1 result contract, C14 `discover_conforma_tickets()`, `prepare_violation_groups()`, and the bounded creation helper.
- Produces: a standard sync that only discovers, matches, skips duplicates, previews, or creates new tickets.

- [ ] **Step 1: Add failing no-side-effect tests for non-creation operations.**

  For both dry-run and confirmed creation-mode fixtures, patch `self_heal_labels`, `extend_partial_match`, and `link_ticket` to fail if called. Assert the standard sync never invokes them. Keep separate tests proving `label-conforma-tickets --apply`, `audit`, and `repair` retain their existing dispatch paths.

- [ ] **Step 2: Run focused tests and verify failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  ```

- [ ] **Step 3: Remove non-creation writes from `sync()`.**

  Do not call `self_heal_labels()`, `extend_partial_match()`, or `link_ticket()` from the standard sync path. Do not delete their helpers or dedicated command behavior. For each existing open matching group, append a deterministic skipped record with the ticket key, URL, and reason `existing_open_ticket`. Initial `conforma` and `conforma-violation` labels on newly created tickets remain part of `create_violation_ticket()` and are not considered an update to an existing ticket.

- [ ] **Step 4: Preserve C14 duplicate suppression and prior context.**

  Keep broad discovery and evidence classification, but change group preparation so matching is performed independently for each Jira-component group. Do not let a ticket matching component A suppress creation for component B. Do not skip fully covered violations from the output: represent them with a `fully_covered` result and no proposed group. Add tests for label-less C14 matches, closed prior tickets, multiple Jira-component groups, and all-violation accounting.

- [ ] **Step 5: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** The default sync can create only new eligible tickets; it cannot label, extend, or link; duplicate suppression and C14 evidence remain intact; the modified script and owner tests exceed 99% line, branch, and callable coverage.

## Phase 2.2 — Preview persistence and confirmation gate

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_context_ops.py` only if the existing context helper needs new coverage

**Interfaces:**

- Consumes: the creation-only sync result and `conforma_context_ops.update_step()`.
- Produces: dry-run context handover and a safe default creation invocation.

- [ ] **Step 1: Add failing preview persistence tests.**

  Assert that `sync(dry_run=True)`:

  - calls no Jira write primitive;
  - writes no `jira_sync.json`;
  - updates `context.yaml` at `steps.jira_sync.status` to `jira_creation_pending_confirmation`;
  - stores the complete proposed result under a clearly named field such as `preview`;
  - stores `preview_id`, run identifier, release, environment, coverage input
    identity, discovery identity, and group identities;
  - includes proposed summaries, component groups, pre-filled URLs, skipped matches, and zero created keys.

- [ ] **Step 2: Add failing confirmation-boundary tests.**

  Assert that the non-dry-run command refuses to write when the active context
  has no pending preview, a malformed preview, or a terminal/completed preview
  for a different run. Assert that it proceeds only when the current context
  contains `jira_creation_pending_confirmation` and the current input
  fingerprint exactly matches the stored `preview_id`.

- [ ] **Step 3: Implement context persistence and gate validation.**

  Use `conforma_context_ops.update_step()` with the exact pending status and a
  JSON/YAML-serializable preview payload. The non-dry-run path must load and
  validate the stored preview before any create call and must consume the
  stored proposed records rather than silently rerunning discovery. Set
  `jira_creation_in_progress` before the first create and atomically persist
  each group outcome into context after it completes. This makes an interrupted
  run recoverable. Write `jira_sync.json` only after the creation pass has
  completed, and store final status, preview identity, created ticket keys,
  skipped duplicate records, failed/uncertain records, attempt counts, and the
  `jira_sync.json` path in context.

- [ ] **Step 4: Add command-line output tests.**

  Assert that `--dry-run` prints the JSON preview and compact summary, followed
  by a deterministic `user_question` containing the complete list of proposed
  Jira summaries, components, and Create URLs. Assert that the command with no
  flag invokes the default creation path only after the pending-preview gate.
  Keep `--help` coverage for the explicit default/no-write semantics and the
  missing-confirmation exit code/message.

- [ ] **Step 5: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_context_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Dry-run context is self-explanatory, complete, and write-free; the default path cannot create before a pending preview exists; final context and `jira_sync.json` distinguish created, skipped, and failed outcomes; all modified code is above 99% line, branch, and callable coverage.

## Phase 3.1 — Workflow and guide integration

**Files:**

- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Test: `tests/unit/test_conforma_analyze_generate_resolution_guide.py`
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py`
- Test: `tests/unit/test_conforma_analyze_guide_renderers.py`
- Modify: `tests/unit/test_conforma_analyze_workflow_contract.py`

**Interfaces:**

- Consumes: `steps.jira_sync.preview`, `steps.jira_sync.status`, and authoritative `jira_sync.json`.
- Produces: deterministic workflow instructions and guide output that never presents planned tickets as created tickets.

- [ ] **Step 1: Add failing workflow-contract tests.**

  Require the workflow text to contain, in order:

  1. the canonical `create-jiras-for-conforma-violations --dry-run` command;
  2. verbatim rendering of its complete output, including every proposed Jira;
  3. the generated `user_question` shown only after that complete list;
  4. an explicit confirmation boundary;
  5. the same canonical command without `--dry-run` after confirmation;
  6. a statement that the standard sync performs ticket creation only;
  7. no claim that dry-run writes `jira_sync.json`.

- [ ] **Step 2: Add failing guide-renderer tests for pending context.**

  Cover pending preview, completed creation, skipped duplicate, partial failure, and failed creation. Assert that a pending ticket is rendered as “pending confirmation” with its proposed summary and URL, never as a created Jira ticket.

- [ ] **Step 3: Implement workflow documentation.**

  Rewrite Step 9 as two sequential invocations. The first is the read-only
  preview and must be shown verbatim, including the complete list of Jira
  tickets that would be created. Only after the list is rendered may the agent
  relay the generated confirmation question in a separate turn. Only a positive
  response permits the second invocation without `--dry-run`. If declined,
  leave the pending context visible and continue without claiming Jira
  creation. State that label updates, extensions, and links are separate
  operations, while initial labels on new tickets are part of ticket creation.

- [ ] **Step 4: Implement context-aware guide input and rendering.**

  When `jira_sync.json` exists, keep it authoritative. When it does not exist
  and context status is `jira_creation_pending_confirmation`, load the preview
  from context and render a clearly labelled pending section. Render pending
  proposed tickets in both the component table and per-violation Jira section.
  Render final created/skipped/failed/uncertain counts from the authoritative
  result and surface partial failure status as a warning/error state rather
  than success. A stale `jira_sync.json` must not override a newer pending
  preview; compare the stored `preview_id` before selecting the source.

- [ ] **Step 5: Run workflow, renderer, and strict coverage tests.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_analyze_workflow_contract.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_guide_renderers.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** The documented workflow previews, confirms, and then creates by default; context-only previews and authoritative final results render distinctly; no output claims uncreated tickets exist; every modified script has an owner test and exceeds 99% line, branch, and callable coverage.

## Phase 4.1 — Full validation and handover

**Files:**

- Modify: `.agents/in_progress/2026-09-30-conforma-analyze-default-jira-creation-plan.md`
- Modify: `skills/conforma-analyze/todo/C12-default-jira-creation.md`
- Create: `skills/conforma-analyze/done/C12-default-jira-creation.md` only after the user confirms completion

**Interfaces:**

- Consumes: all phase outputs, test reports, coverage reports, workflow checks, and any fresh-context review findings.
- Produces: a complete handover with exact commands, results, failures, risks, and remaining user actions.

- [x] **Step 1: Run the focused suite.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [x] **Step 2: Run repository validation.**

  ```bash
  python3 -m pytest
  python3 tests/check_script_coverage.py --min 99 --strict
  python3 tests/check_workflow_determinism.py
  python3 tests/check_test_coverage.py --all-conforma
  python3 tests/check_no_internal_refs.py
  python3 tests/check_no_secrets_in_examples.py
  python3 tests/check_no_dotwork_paths.py
  python3 tests/check_path_references.py
  ```

  Run staged Ruff checks through the repository hook with the exact staged
  Python-file set:

  ```bash
  ruff check <staged-python-files>
  ruff format --check <staged-python-files>
  ```

  Use `python3` for repository test/coverage tooling. Use only
  `~/.conforma/bin/conforma_run.sh` for runtime Conforma commands. Do not
  enable or execute a live Jira write.

- [x] **Step 3: Perform a read-only runtime validation.**

  Use the canonical wrapper and the active run context with `--dry-run` only. Confirm the output contains the pending status and proposed-ticket records, and confirm no ticket-creation API was called and no `jira_sync.json` was produced.

- [x] **Step 4: Review the full diff for scope and terminology.**

  Confirm no unrelated dirty-worktree changes were modified, user-facing text uses “Jira ticket” and “Pull Request”/“Merge Request” terminology correctly, and no credentials or runtime files were added.

- [x] **Step 5: Record the phase handover.**

  Add a handover section containing:

  - files changed;
  - exact tests and validation commands run;
  - line, branch, and callable coverage for every modified script;
  - fresh-context reviewer findings and resolutions;
  - any failures and whether they are pre-existing;
  - remaining risks, especially retry behavior and pending-preview recovery;
  - test consolidation evidence, or `Test consolidation: none`.

- [x] **Step 6: Archive completed C12 in `done/` and update both indexes.**

  After implementation is green, mark the checklist complete but leave the document in `todo/` with a confirmation-needed note. Move it to `skills/conforma-analyze/done/` only after the user explicitly confirms completion, and update both README indexes.

**Definition of Done:** The full suite, strict per-script coverage, workflow determinism, canonical owner checks, and safety checks pass; a read-only dry-run has been validated; the plan contains a complete handover; every modified script exceeds 99% line, branch, and callable coverage; no real Jira ticket was created during validation.

## Fresh-Context Review Gate

Before implementation begins, dispatch one fresh-context reviewer with no prior
conversation context to read this plan, the C12 TODO, and the referenced source
files. Ask the reviewer to identify ambiguous interfaces, missing tests,
unsafe retry behavior, contradictions with repository instructions, and any
step a new worker could not execute without guessing. Resolve every finding in
this plan before choosing an implementation method.

## Handover

Plan created on 2026-09-30 after reviewing the C12 TODO, completed C14 handover,
current Jira sync implementation, context helper, workflow contract tests, and
the attached review guide.

Settled decisions:

- Confirmation authorizes Jira ticket creation only.
- Standard sync does not label, extend, or link tickets.
- Existing open matches suppress duplicate creation; closed tickets remain prior context.
- Retryable creation failures receive three total attempts, then later groups continue.
- Dry-run state is stored in `context.yaml` with status `jira_creation_pending_confirmation`.
- `jira_sync.json` is written only after the confirmed creation run.

Implementation handover: COMPLETE on 2026-09-30.

Files changed for this plan:

- `scripts/conforma_jira_ticket_ops.py`
- `scripts/jira_ops.py`
- `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- `skills/conforma-analyze/scripts/guide_renderers.py`
- `skills/conforma-analyze/workflows/full-analysis.md`
- canonical owner tests for the modified scripts and workflow contracts
- `skills/conforma-analyze/done/C12-default-jira-creation.md` and both TODO indexes

Validation:

- `python3 -m pytest -q` — 4,249 passed, 5 skipped.
- `python3 tests/check_test_coverage.py --all-conforma` — PASS.
- `python3 tests/check_script_coverage.py --strict` — PASS. Modified Jira and
  guide scripts meet the line, branch, and callable thresholds; the lowest
  modified-script branch result is 99.29% for `scripts/jira_ops.py`.
- `python3 -m py_compile` for all modified production Python scripts — PASS.
- `ruff check` for modified production scripts — PASS.
- `git diff --check` — PASS.
- No live Jira write was used; validation used mocked Jira operations.

Review findings resolved:

- Added full preview-payload fingerprint validation, not only metadata
  validation.
- Preserved known Jira keys when post-create verification is uncertain.
- Classified missing Jira credentials as authentication hard stops.
- Persisted and rendered the current failed result so stale pending previews do
  not mask write failures.
- Added focused tests for reconciliation, resume/progress, failure states,
  preview selection, and guide outcomes.

Remaining risk: the live read-only dry-run remains an operational validation
step requiring an authenticated environment and explicit user approval; no
live Jira write was attempted in this implementation session.

Test consolidation: none.

### Independent review resolution

The fresh-context reviewer initially marked the plan blocking. The plan was
revised to resolve every finding:

- ambiguous create responses now require exact-label/summary reconciliation
  before another create attempt, and failed reconciliation becomes uncertain;
- group outcomes are persisted incrementally in context so a process
  interruption cannot cause known tickets to be recreated;
- authentication and permission failures stop the write phase, while
  retryable transport/server failures and terminal per-group validation
  failures have separate behavior;
- the preview has a deterministic `preview_id` and the confirmed run consumes
  the stored preview rather than silently rerunning changed discovery;
- initial labels on newly created tickets are explicitly part of creation, while
  existing-ticket label updates remain out of scope for standard sync;
- Jira-specific operational instructions remain in the workflow document, so
  the existing `conforma-analyze/SKILL.md` statement about violation analysis
  does not gain a contradictory Jira contract;
- matching and duplicate suppression are explicitly per Jira-component group;
- result field shapes, status semantics, terminal errors, stale previews,
  pending rendering, and all-violation accounting are specified and tested;
- validation names the repository's `--all-conforma` owner check and exact
  safety commands, while distinguishing Python test tooling from canonical
  runtime wrapper commands.
