# Conforma Analyze Confirmation Gates Implementation Plan

> **Status (2026-11-25):** Consolidated into `.agents/in_progress/2026-11-25-conforma-analyze-unattended-execution.md`. The shared Jira confirmation and unattended authorization model has one implementation plan. Retain this plan as a historical design record; do not execute its checklist independently. Its skill TODO record remains active until the consolidated implementation is integrated and verified.

> **For agentic workers:** Use the repository's task-by-task implementation and review workflow. Keep each checkbox current, run the specified tests after each step, and preserve unrelated worktree changes.

**Goal:** Make the Conforma analysis workflow fail closed whenever Jira label or Jira-ticket confirmation is missing, so a report cannot be generated or submitted while a required user decision is silently omitted.

**Architecture:** Add a shared active-run confirmation-gate validator in `scripts/conforma_context_ops.py`. Jira label planning and Jira ticket creation will persist explicit `pending`, `confirmed`, `declined`, and failure outcomes; guide generation, preview presentation, and guide submission will reject unresolved pending states. The workflow documentation and contract tests will require every deterministic display and confirmation question to be relayed before the next command.

**Tech Stack:** Python 3.11, PyYAML, argparse, pytest, `coverage.py --branch`, repository callable-coverage checks, Markdown workflow contracts, and the canonical `~/.conforma/bin/conforma_run.sh` wrapper.

**Spec:** Approved in chat on 2026-09-30 from the attached workflow-review guide and the four decisions recorded in the handover below.

## Global Constraints

All semantic identifiers use one canonical serializer:

```python
canonical_json(value) = json.dumps(
    value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
)
json_id(value) = hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
```

Before serialization, scalar values are UTF-8 text and missing identity values
are the literal `"unavailable"`; object arrays are sorted by the complete
canonical JSON string unless a table below names a narrower key. `json_id`
never includes its own output field. File identifiers such as `guide_sha256`,
`todo_sha256`, and `coverage_sha256` hash raw file bytes with SHA-256 and do
not use `canonical_json`. Every plan, preview, and generation hash below must
refer to this shared definition rather than redefining serialization locally.

- An unresolved confirmation is a hard stop, never an implicit decline.
- Guide generation and guide submission both reject unresolved Jira confirmation state.
- Jira ticket creation remains preview-first and requires the exact persisted preview before any write.
- Explicit decline is a deterministic terminal outcome and performs no Jira write.
- Jira label planning and Jira ticket creation remain separate operations.
- Existing standard Jira sync scope remains creation-only: no existing-ticket label updates, extensions, or related-ticket links.
- Every modified Python script has its conventionally derived owner test.
- Every modified script exceeds 99% line, branch, and callable coverage with no executable coverage exclusions.
- Deterministic script output remains the sole source for user-facing confirmation text and choices.
- A command that cannot produce its required structured output is a failed stage, not a decline.
- A failed or partially failed required stage blocks downstream guide generation and submission until a new deterministic recovery path completes.
- Existing unrelated worktree changes are preserved.
- No live Jira write is used for implementation validation.
- User-facing documentation spells out Jira ticket, Merge Request, and Pull Request where applicable.
- Each implementation step is a red-green focused test cycle followed by a
  focused commit after the green result; failing tests are never committed.
  Use explicit path- and hunk-level staging because unrelated pre-existing
  changes are never staged.
- This satisfies the attached guide's commit-after-every-step requirement:
  intentionally failing tests are a checkpoint within the step and remain
  uncommitted until the implementation makes that step green. If a step cannot
  be isolated by hunk, stop and resolve the overlap before staging.
- After each phase's final green checkpoint, run the complete default test suite
  before its checkpoint commit, then record the command and result in the
  handover. The exact phase-boundary command is
  `python3 -m pytest`; a focused suite passing is not sufficient evidence for
  a phase boundary.

Phase-boundary checkpoints are operationalized as follows:

| Boundary | Required full-suite command and record |
|---|---|
| Phase 0.1 | `python3 -m pytest`; record hook path, baseline comparison, and result before the baseline checkpoint commit. |
| Phase 0.2 | `python3 -m pytest`; record final fresh-review result before plan-review completion. |
| Phase 1.1 | `python3 -m pytest`; record shared-gate result before the gate-contract checkpoint commit. |
| Phase 1.2 | `python3 -m pytest`; record Jira-state result before the Jira checkpoint commit. |
| Phase 2.1 | `python3 -m pytest`; record downstream-guard and transaction result before the guard checkpoint commit. |
| Phase 2.2 | `python3 -m pytest`; record workflow and C12-document result before the workflow checkpoint commit. |
| Phase 3.1 | `python3 -m pytest`; record the final result in the complete handover. |

## Review Focus

1. A missing, empty, malformed, or delayed Jira dry-run result must stop before guide generation rather than become an apparent successful report.
2. An explicit decline must be distinguishable from an unanswered confirmation and must allow the workflow to continue without claiming Jira tickets were created.
3. A pending label plan must block downstream stages even though label application is independent of ticket creation.
4. A stale or mismatched Jira preview must block the write operation before any Jira create call.
5. A guide submission attempt must re-check the active context instead of trusting that an earlier stage displayed its prompt.

## Context and Problem Statement

The existing workflow persists a Jira ticket dry-run preview in `context.yaml`,
but downstream scripts do not enforce that the preview was answered. In the
observed run, the Jira preview persisted `proposed: 2` and
`created: 0`, while resolution-guide generation and submission completed. The
conversation showed only the context confirmation and final report because the
Jira display and question were not relayed.

The guard must therefore be script-enforced. Documentation alone cannot protect
the workflow from an agent or tool runner that loses command output, returns an
empty relay, or continues after an asynchronous command result.

The diagram below is proposed in this document.

```mermaid
flowchart TD
    A[Active context] --> B[Coverage complete]
    B --> C[Label planning]
    C --> D{Label decision recorded?}
    D -->|pending or missing| X[Fail closed with deterministic remediation]
    D -->|confirmed or declined| E[Jira dry-run]
    E --> F{Proposals exist?}
    F -->|no| G[Record no-work terminal state]
    F -->|yes| H[Persist preview and user question]
    H --> I{User decision recorded?}
    I -->|pending or missing| X
    I -->|declined| J[Record declined terminal state]
    I -->|confirmed| K[Validate exact preview fingerprint]
    K --> L[Create Jira tickets and persist outcome]
    G --> M[Generate guide]
    J --> M
    L --> M
    M --> N{All confirmation gates terminal?}
    N -->|no| X
    N -->|yes| O[Present validated preview]
    O --> P[Re-check gates before submission]
    P --> Q[Submit guide]
```

## File Map

| File | Responsibility |
|---|---|
| `scripts/conforma_context_ops.py` | Provide shared confirmation-state constants, validation, and fail-closed gate helpers for active runs. |
| `scripts/conforma_jira_ticket_ops.py` | Add explicit decline paths, persist terminal outcomes, validate the pending preview before creation, and guarantee deterministic command output. |
| `skills/conforma-analyze/scripts/generate_resolution_guide.py` | Reject missing, pending, or failed Jira workflow gates before writing a guide; preserve explicit declined and no-work outcomes. |
| `skills/conforma-analyze/scripts/guide_renderers.py` | Render explicit declined, no-work, and failed Jira outcomes without treating them as created tickets. |
| `skills/conforma-analyze/scripts/present_conforma_output.py` | Reject presentation when the generated report is not backed by terminal confirmation state and matching artifacts. |
| `skills/conforma-analyze/scripts/submit_resolution_guide.py` | Re-check all confirmation gates immediately before publishing. |
| `skills/conforma-analyze/workflows/full-analysis.md` | Document the exact display/question/decision sequence, explicit decline commands, and terminal failure behavior. |
| `skills/conforma-analyze/SKILL.md` | Strengthen the hard workflow rule that missing script output or missing confirmation stops the workflow. |
| `skills/conforma-analyze/done/C12-default-jira-creation.md` | Reconcile the durable C12 record with the corrected authoritative-artifact timing and separate-turn workflow. |
| `tests/unit/test_conforma_context_ops.py` | Test shared gate validation and status classification. |
| `tests/unit/test_conforma_jira_ticket_ops.py` | Test explicit decline, pending states, output contracts, stale previews, and no-write behavior. |
| `tests/unit/test_conforma_analyze_generate_resolution_guide.py` | Test guide generation rejection and terminal-state rendering inputs. |
| `tests/unit/test_conforma_analyze_guide_renderers.py` | Test declined, no-work, failed, and artifact-bound Jira rendering. |
| `tests/unit/test_conforma_analyze_present_conforma_output.py` | Test presentation rejection when gates are pending or missing. |
| `tests/unit/test_conforma_analyze_submit_resolution_guide.py` | Test submission rejection and successful terminal-state submission. |
| `tests/unit/test_conforma_analyze_workflow_contract.py` | Pin command ordering, explicit decision handling, and fail-closed prose. |
| `tests/unit/test_conforma_analyze_confirmation_gate_matrix.py` | Mocked end-to-end matrix proving only terminal contexts reach guide generation and submission. |
| `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md` | Track this outstanding work item and link the implementation plan. |
| `skills/conforma-analyze/todo/README.md` | Index the active confirmation-gates work item. |
| `skills/conforma-analyze/done/README.md` | Index the completed record after explicit user confirmation; verify the existing index rather than creating a duplicate. |

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 0.1 — Baseline, ownership, and existing-state review](#phase-01--baseline-ownership-and-existing-state-review) | PLANNED |
| [Phase 0.2 — Fresh-context plan review](#phase-02--fresh-context-plan-review) | COMPLETE — PASS |
| [Phase 1.1 — Shared confirmation-gate contract](#phase-11--shared-confirmation-gate-contract) | PLANNED |
| [Phase 1.2 — Explicit decline and Jira command-state enforcement](#phase-12--explicit-decline-and-jira-command-state-enforcement) | PLANNED |
| [Phase 2.1 — Downstream generation, presentation, and submission guards](#phase-21--downstream-generation-presentation-and-submission-guards) | PLANNED |
| [Phase 2.2 — Workflow output and sequencing contract](#phase-22--workflow-output-and-sequencing-contract) | PLANNED |
| [Phase 3.1 — Full validation and handover](#phase-31--full-validation-and-handover) | PLANNED |

## Phase 0.1 — Baseline, ownership, and existing-state review

**Files:**

- Read: `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`
- Read: `skills/conforma-analyze/done/C12-default-jira-creation.md`
- Read: `scripts/conforma_context_ops.py`
- Read: `scripts/conforma_jira_ticket_ops.py`
- Read: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Read: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Read: `skills/conforma-analyze/scripts/submit_resolution_guide.py`
- Read: current owner tests and workflow contract tests
- Modify: none

**Interfaces:**

- Consumes: current dirty-worktree state and the completed C12 implementation.
- Produces: a baseline record and confirmed ownership boundaries for the guard change.

- [ ] **Step 1: Capture the baseline without changing files.**

  Run:

  ```bash
  git status --short
  git diff --stat
  git config --get core.hooksPath
  python3 -m pytest tests/unit/test_conforma_context_ops.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_submit_resolution_guide.py tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

  Require the hook path to be `.githooks` before continuing. If it is not,
  activate the repository-provided hook with
  `git config core.hooksPath .githooks`, then verify it again before any test
  checkpoint or commit.

  Record `git rev-parse HEAD` as `baseline_commit`. For every overlapping
  modified file, record the SHA-256 of `git diff --binary -- <file>` and its
  exact patch; for every pre-existing untracked file, record its SHA-256 and
  byte size. Append those values to this plan's handover before the first
  implementation edit. The filename inventory below is not sufficient by
  itself to establish ownership.

- [ ] **Step 2: Run the strict baseline coverage gate.**

  ```bash
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

  Record exact pre-existing failures separately from this feature.

- [ ] **Step 3: Record overlap with existing dirty work.**

  Capture the exact pre-existing diff for every target file before editing it.
  The current worktree already overlaps these planned targets:
  `skills/conforma-analyze/scripts/generate_resolution_guide.py`,
  `skills/conforma-analyze/scripts/guide_renderers.py`,
  `tests/unit/test_conforma_analyze_generate_resolution_guide.py`, and
  `skills/conforma-analyze/todo/README.md`. Preserve those changes and stop
  for user direction if an implementation edit cannot be cleanly isolated.
  The untracked `skills/conforma-analyze/todo/conforma-analyze-confirmation-
  gates.md` and this plan are intentional files created by this planning turn;
  all other modified or untracked files are outside this plan and must remain
  untouched.

**Definition of Done:** The baseline focused tests and strict coverage check have passed or reported exact pre-existing failures; every target-file overlap is recorded; no unrelated file is assigned to this work; the modified-script ownership map is recorded in the plan handover.

## Phase 0.2 — Fresh-context plan review

**Files:**

- Read: this plan, the attached workflow-review guide, `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, C12, and all referenced source/test files
- Modify: this plan only, to resolve review findings

**Interfaces:**

- Consumes: the written plan and repository source of truth without prior conversation context.
- Produces: a blocking/non-blocking review and a revised plan with no unresolved blocking findings.

- [x] **Step 1: Dispatch a fresh-context reviewer.**

  Ask the reviewer to identify ambiguous state transitions, missing failure
  branches, unsafe continuation paths, contradictory existing instructions,
  artifact-binding gaps, missing owner tests, and dirty-worktree overlap.

- [x] **Step 2: Resolve every blocking finding before implementation.**

  Record each finding and the plan correction in the handover. Do not begin
  Phase 1 while a blocking finding remains unresolved.

  The review rounds identified and this plan resolves these blocking findings:
  one exact state matrix; exact `--apply`, `--decline`, and default-write
  commands; label-planning discovery failure as a required-stage failure;
  explicit no-work and decline payloads; canonical preview and label-plan
  fingerprint binding; recovery after in-progress or partial failure;
  guide/TODO artifact binding; deterministic multi-error guard output; renderer
  ownership; the same-response workflow contradiction; dirty-worktree
  baseline recording; and pre-implementation review ordering.

**Definition of Done:** A fresh-context review has completed with PASS, every blocking finding is resolved in this plan, and the plan's state matrix, command table, recovery rules, artifact rules, and test ownership are precise enough for an implementer with no conversation context.

## Phase 1.1 — Shared confirmation-gate contract

**Files:**

- Modify: `scripts/conforma_context_ops.py`
- Test: `tests/unit/test_conforma_context_ops.py`
- Verify/update: `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md`
- Modify: `skills/conforma-analyze/todo/README.md`

**Interfaces:**

- Consumes: active `context.yaml` mappings and existing `steps.jira_labelling` / `steps.jira_sync` records.
- Produces: reusable gate validation consumed by guide generation, presentation, and submission.

Define the exact state matrix before implementing the validator:

| Step | State | Meaning | Gate result | Next allowed command |
|---|---|---|---|---|
| `jira_labelling` | `pending_confirmation` | Label plan exists and has not been answered. | BLOCK | `label-conforma-tickets --apply` or `label-conforma-tickets --decline` after the user decision |
| `jira_labelling` | `completed` | Labels were applied and verified, or there was no label work. | PASS | Jira dry-run or downstream stage |
| `jira_labelling` | `declined` | User explicitly rejected the displayed label plan. | PASS | Jira dry-run or downstream stage |
| `jira_labelling` | `failed` | Discovery, application, or verification failed. | BLOCK | New label-planning run after remediation |
| `jira_sync` | `jira_creation_pending_confirmation` | Exact ticket preview exists and has not been answered. | BLOCK | Default creation command or `--decline` after the user decision |
| `jira_sync` | `jira_creation_in_progress` | A confirmed creation run was interrupted or is still active. | BLOCK | Deterministic recovery/reconciliation, never guide generation |
| `jira_sync` | `jira_creation_no_work` | Dry-run found no proposed ticket and emitted no question. | PASS | Guide generation |
| `jira_sync` | `jira_creation_completed` | Confirmed creation finished with all groups represented. | PASS | Guide generation |
| `jira_sync` | `jira_creation_declined` | User explicitly rejected the displayed ticket preview. | PASS | Guide generation |
| `jira_sync` | `jira_creation_failed` | At least one group failed or is uncertain, and no group was created or skipped. All-uncertain outcomes use this state. | BLOCK | Rerun dry-run and obtain a new confirmation |
| `jira_sync` | `jira_creation_partial_failure` | At least one group was created or skipped and at least one group failed or is uncertain. | BLOCK | Reconcile/recover, then rerun dry-run and obtain a new confirmation |

The complete transition contract is:

| Input event | Persisted status | Decision | Question | Exit | Gate | Recovery |
|---|---|---|---|---:|---|---|
| Label discovery succeeds with actions | `pending_confirmation` | `null` | Required | 0 | BLOCK | Relay display/question, then `--apply` or `--decline` |
| Label discovery succeeds with zero actions | `completed` | `not_required` | None | 0 | PASS | Continue to Jira dry-run |
| Label discovery fails | `failed` | `null` | None | 1 | BLOCK | New label-planning command after remediation |
| Label discovery authentication fails | `failed` with `authentication_failure` | `null` | None | 1 | BLOCK | Fix configured credentials, then rerun label planning |
| Label discovery permission fails | `failed` with `permission_failure` | `null` | None | 1 | BLOCK | Fix configured permissions, then rerun label planning |
| Label apply succeeds | `completed` | `confirmed` | None | 0 | PASS | Continue to Jira dry-run |
| Label apply or verification fails | `failed` | `confirmed` | None | 1 | BLOCK | New label-planning command; old plan invalidated |
| Label apply authentication or permission fails | `failed` with `authentication_failure` or `permission_failure` | `confirmed` | None | 1 | BLOCK | Fix configured access, then rerun label planning |
| User declines label plan | `declined` | `declined` | None | 0 | PASS | Continue to Jira dry-run |
| Jira dry-run has proposals | `jira_creation_pending_confirmation` | `null` | Required | 0 | BLOCK | Relay full preview/question, then default write or `--decline` |
| Jira dry-run has no proposals | `jira_creation_no_work` | `not_required` | None | 0 | PASS | Continue to guide generation |
| User declines Jira preview | `jira_creation_declined` | `declined` | None | 0 | PASS | Continue to guide generation |
| Confirmed Jira write succeeds | `jira_creation_completed` | `confirmed` | None | 0 | PASS | Continue to guide generation |
| Jira write has no created/skipped group and any failed/uncertain group | `jira_creation_failed` | `confirmed` | None | 1 | BLOCK | Rerun dry-run; obtain a new decision |
| Jira write has created/skipped and failed/uncertain groups | `jira_creation_partial_failure` | `confirmed` | None | 1 | BLOCK | Reconcile, rerun dry-run; obtain a new decision |
| Jira write is interrupted before a final outcome | `jira_creation_in_progress` | `confirmed` | None | 1 | BLOCK | Invalidate and rerun dry-run; never resume |
| Label command emits empty stdout | `failed` with `empty_output` | `null` | None | 1 | BLOCK | Re-run label planning; never infer a decision |
| Jira command emits empty stdout | `jira_creation_failed` with `empty_output` | `null` or `confirmed` only in persisted write failure | None | 1 | BLOCK | Rerun dry-run; never infer a decision |
| Label command emits multiple or malformed JSON | `failed` with `malformed_output` | `null` or prior decision is invalidated | None | 1 | BLOCK | Re-run label planning after remediation |
| Jira command emits multiple or malformed JSON | `jira_creation_failed` with `malformed_output` | `null` or `confirmed` only in persisted write failure | None | 1 | BLOCK | Rerun dry-run after remediation |
| Preview or label artifact digest does not match | Existing state marked stale/invalidated | Prior decision is not reusable | None | 1 | BLOCK | Re-run discovery/planning and obtain a new decision |
| Jira authentication failure | `jira_creation_failed` or `jira_creation_partial_failure` according to whether any group was previously created/skipped, with `authentication_failure` | `confirmed` | None | 1 | BLOCK | Fix configured credentials, then rerun dry-run |
| Jira permission failure | `jira_creation_failed` or `jira_creation_partial_failure` according to whether any group was previously created/skipped, with `permission_failure` | `confirmed` | None | 1 | BLOCK | Fix configured permissions, then rerun dry-run |
| Any other Jira write error | `jira_creation_failed` or `jira_creation_partial_failure` according to group outcomes | `confirmed` | None | 1 | BLOCK | Reconcile, rerun dry-run, and obtain a new decision |
| Recovery dry-run finds no proposals | `jira_creation_no_work` with fresh identities | `not_required` | None | 0 | PASS | Continue to guide generation |
| Recovery dry-run finds proposals | `jira_creation_pending_confirmation` with fresh identities | `null` | Required | 0 | BLOCK | Relay the new preview/question; prior decision is invalid |

There is no separate `no_work` status: all no-work outcomes use the exact
`jira_creation_no_work` value above for Jira ticket creation. Label planning
uses `completed` with `decision: "not_required"` when it has zero actions; it
never uses a `no_work` status. A pending, failed, or interrupted record
cannot transition directly to guide generation. A declined record is only
valid when its persisted `decision_at` and plan or preview identity bind to the
displayed plan; otherwise it is malformed or stale and remains blocked.

Write-phase output loss has a deterministic side-effect rule: before the first
Jira create request, an empty or malformed result is `jira_creation_failed`
with `empty_output` or `malformed_output` and no write is claimed; after the
first create request, the command must persist a final group outcome in a
`finally` path. If that final persistence is itself interrupted or impossible,
the status is `jira_creation_in_progress` regardless of known partial effects,
and recovery must rerun the dry-run. If persistence succeeds, classify
`jira_creation_failed` versus `jira_creation_partial_failure` solely from the
persisted created/skipped/failed/uncertain arrays. The same rule applies to
authentication and permission failures: they are failed or partial according
to persisted group outcomes, and in-progress when outcome persistence is
unknown. No malformed or empty stdout is ever evidence that a write did not
occur.

The canonical status values are the state names in the matrix; `confirmed` is
only a persisted decision value, never a status. The passing statuses are
`jira_labelling: completed`, `jira_labelling: declined`,
`jira_sync: jira_creation_completed`, `jira_sync: jira_creation_declined`,
and `jira_sync: jira_creation_no_work`. Every
passing outcome records `decision`, `decision_at`, and the relevant preview or
plan fingerprint. A failed or interrupted outcome records `error`, `failed_at`,
and the persisted artifact paths needed for recovery.

The persisted payload fields are exact:

- Every label record contains the universal envelope fields `status`,
  `error_code`, `display`, `errors`, and `run_dir`, plus `decision`,
  `decision_at`, `plan_id`,
  `run_id`, `release`, `coverage_sha256`, `discovered`, `planned`, `actions`,
  and `jira_labelling_json`.
- Every Jira record contains the universal envelope fields `status`,
  `error_code`, `display`, `errors`, and `run_dir`, plus `decision`,
  `decision_at` when a
  decision exists, `preview_id` when a preview exists, `run_id`, `release`,
  `environment`, `proposed`, `created`, `skipped`, `failed`, `uncertain`, and
  `jira_sync_json` only after a successful confirmed write.
- `jira_creation_no_work` uses `decision: "not_required"`, `proposed: 0`, and
  no `user_question`.
- `jira_creation_declined` uses `decision: "declined"`, retains the exact
  preview and its `preview_id`, and writes no `jira_sync.json`.
- `jira_creation_failed` and `jira_creation_partial_failure` use exit code 1,
  retain all group outcomes and errors, and never pass the downstream gate.

Label payload semantics are exact: a pending plan uses `decision: null` and
`decision_at: null`; an explicit decline uses `decision: "declined"`; a
successful apply uses `decision: "confirmed"`; and a plan with zero actions
uses `status: "completed"`, `decision: "not_required"`, and
`decision_at` equal to the planning timestamp. `coverage_sha256` is the
SHA-256 digest of `coverage.json`, or the literal string `"unavailable"` when
that file is absent; the latter is part of the plan fingerprint and cannot be
silently upgraded during apply or decline. Any failed update or verification
sets `status: "failed"`, `decision: "confirmed"`, `decision_at`, and an
`errors` list whose objects use the universal shape; ticket key, action, and
the redacted error are nested in `detail` as
`{"ticket_key": "...", "action": "...", "error": "..."}`. It exits 1.

Label discovery failure has its own deterministic payload and never creates a
pending plan: `status: "failed"`, `decision: null`, `decision_at: null`,
`plan_id: null`, `error_code: "jira_discovery_failed"` for ordinary discovery
errors, or `authentication_failure`/`permission_failure` for those exact
access failures, and an ordered `errors`
list containing exactly `{"step": "jira_labelling", "reason": "failed_step",
"detail": {"error_code": "jira_discovery_failed", "phase": "...",
"message": "[REDACTED or safe message]"}}`, `invalidated_plan: true`,
and exit code 1. The same failure payload is persisted in the context result
and `jira_labelling.json`; neither `--apply` nor `--decline` may consume it.
Application or verification failure also sets `invalidated_plan: true` and
requires a fresh planning command. A failed plan is never reinterpreted as a
decline.

For `plan_id`, first normalize the label payload with scalar keys in the order
`run_id`, `release`, `coverage_sha256`, `discovered`, `planned`; sort
`discovered` by `(key, status, canonical_json(current_labels))`, sort each
ticket's labels and planned additions lexicographically, and sort `planned` by
`(key, canonical_json(added_labels))`. Hash only that normalized payload with
the canonical JSON serializer above. Persist the normalized payload alongside
the digest so apply and decline can compare data rather than compare only a
digest. Planning and its persisted JSON are written atomically as one result;
an interrupted write leaves no consumable pending plan.

The canonical Jira preview identity is exact. Construct this object, and no
other fields, before hashing:

```json
{
  "run_id": "...",
  "release": "...",
  "environment": "...",
  "source_report": {
    "source_sha": "...",
    "source_path": "...",
    "source_created_at": "..."
  },
  "coverage_sha256": "...",
  "discovery": [{"key": "...", "status": "...", "match_sources": [], "c14_evidence": []}],
  "violations": [{"rule": "...", "coverage": "...", "uncovered_components": []}],
  "groups": [{"group_id": "...", "rule": "...", "jira_component": "...", "konflux_components": []}],
  "skipped_groups": [{"group_id": "...", "reason": "..."}]
}
```

Normalize every string as UTF-8 text; use the literal `"unavailable"` for a
missing source identity field; sort `match_sources`, `c14_evidence`,
`uncovered_components`, and `konflux_components` lexicographically; sort each
object array by its complete canonical JSON string; and serialize with
`json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`.
Compute `preview_id` as SHA-256 of that serialized `preview_identity`. The
`source_report` values come from the active context's fetch step, not from a
new network lookup. For a no-work result, `groups` and `skipped_groups` are
empty and the same schema is still hashed.

Construct `preview_fingerprint` from exactly
`{"proposed_creations": [...], "skipped": [...]}` after normalizing and
sorting both arrays by `group_id`; it excludes `preview_id`, timestamps, and
presentation fields. Construct `preview_payload_sha256` from the complete
persisted preview with `preview_payload_sha256` itself excluded; it includes
`preview_id`, `preview_fingerprint`, and `generated_at`. Store all three values
in the context preview and final result, and recompute each independently when
the preview is consumed.

The authoritative artifact rule is exact: `jira_sync.json` is written only
after a fully successful confirmed write (`jira_creation_completed`). Declined,
no-work, failed, partial-failure, and interrupted results remain only in
`context.yaml` and do not claim an authoritative sync file. Any pre-existing
`jira_sync.json` in those states must have a matching recorded digest and
preview identity or the gate returns `artifact_mismatch`; it is never silently
read or deleted.

Normal preview, explicit decline, no-work, and fully successful confirmed
commands exit 0. Missing, empty, malformed, stale, pending-write,
authentication, permission, failed, or partial-failure states exit 1. A gate
failure uses one of `missing_step`, `empty_output`, `malformed_output`,
`malformed_step`, `pending_confirmation`, `failed_step`,
`authentication_failure`, `permission_failure`, `stale_preview`,
`stale_label_plan`, `artifact_missing`, `artifact_mismatch`,
`missing_display`, `missing_question`, or `multiple_gate_failures`.
`unexpected_error` is not a gate error; it belongs only to the separate
`workflow_failed` contract.

The exact command interface is:

| User decision | Label planning command | Jira ticket command |
|---|---|---|
| Preview | `label-conforma-tickets` | `create-jiras-for-conforma-violations --dry-run` |
| Confirm | `label-conforma-tickets --apply` | `create-jiras-for-conforma-violations` |
| Decline | `label-conforma-tickets --decline` | `create-jiras-for-conforma-violations --decline` |

`--apply` and `--decline` are mutually exclusive. Jira ticket creation's
default no-flag invocation is the confirmed write path; it is never a preview.
The default path and the decline path both consume the exact pending preview;
neither silently reruns discovery.

Recovery is intentionally invalidating rather than resuming an interrupted
write. If `jira_creation_in_progress`, `jira_creation_failed`, or
`jira_creation_partial_failure` is present, run the following exact sequence:

```bash
~/.conforma/bin/conforma_run.sh scripts/conforma_jira_ticket_ops.py create-jiras-for-conforma-violations --dry-run
```

Then inspect the structured result: if `proposed` is zero, relay its display
and continue directly to guide generation with no question; otherwise relay
the new preview and question. After a positive answer, run the default command
without `--dry-run`; after a negative answer, run `--decline`. The new dry-run
reuses deterministic existing-ticket matching so already-created groups become
skipped instead of duplicated. The default write command must reject
`jira_creation_in_progress` rather than resuming it.

Define one shared contract rather than duplicating status checks in three scripts:

```python
CONFIRMATION_PENDING_STATUSES = {
    "pending_confirmation",
    "jira_creation_pending_confirmation",
}

TERMINAL_LABEL_STATUSES = {"completed", "declined"}
TERMINAL_JIRA_STATUSES = {
    "jira_creation_completed",
    "jira_creation_declined",
    "jira_creation_no_work",
}

def validate_confirmation_gates(context: dict) -> dict:
    """Return {"ok": bool, "errors": list[dict], "steps": dict}.

    Pending, missing, malformed, or failed required steps are errors. The
    result is JSON/YAML-serializable and suitable for deterministic display.
    """

def require_confirmation_gates(run_dir: Path) -> dict:
    """Raise WorkflowGateError with the same structured error payload."""
```

`WorkflowGateError` is the only gate exception type. Its `errors` entries and
all command-failure `errors` entries have exactly `step`, `reason`, and
`detail` keys; `detail` is always present and is `null` when unused. The
validator, command result, discovery failure, and unexpected-failure result
use this same error-object shape. `require_confirmation_gates()` never raises
a generic `ValueError` for a gate failure.

The validator returns errors in fixed step order (`jira_labelling`, then
`jira_sync`, then `resolution_guide`) and fixed reason order (`missing_step`,
`empty_output`, `malformed_output`, `malformed_step`,
`pending_confirmation`, `failed_step`, `authentication_failure`,
`permission_failure`, `stale_preview`, `stale_label_plan`, `artifact_missing`,
`artifact_mismatch`, `missing_display`, `missing_question`). For more than one error, `error_code` is
`multiple_gate_failures`; otherwise it is the single error's reason. The
`display` uses this exact template mapping, with `{step}` substituted and no
uncontrolled exception text:

| Reason | Display |
|---|---|
| `missing_step` | `Required workflow step {step} is missing; rerun the deterministic workflow stage.` |
| `empty_output` | `Required workflow step {step} returned empty output; rerun it and relay the result.` |
| `malformed_output` | `Required workflow step {step} returned malformed output; rerun it and relay the result.` |
| `malformed_step` | `Required workflow step {step} is malformed; repair the active run and rerun the stage.` |
| `pending_confirmation` | `Workflow confirmation for {step} is pending; answer the displayed question before continuing.` |
| `failed_step` | `Required workflow step {step} failed; resolve the recorded failure before continuing.` |
| `authentication_failure` | `Workflow step {step} failed authentication; fix configured credentials and retry.` |
| `permission_failure` | `Workflow step {step} failed authorization; fix configured permissions and retry.` |
| `stale_preview` | `The Jira preview for {step} is stale; rerun the dry-run and obtain a new decision.` |
| `stale_label_plan` | `The Jira label plan for {step} is stale; rerun label planning and obtain a new decision.` |
| `artifact_missing` | `A required artifact for {step} is missing; regenerate it from the active run.` |
| `artifact_mismatch` | `A required artifact for {step} does not match the active run; regenerate it.` |
| `missing_display` | `Required workflow step {step} produced no display; rerun it and relay the complete result.` |
| `missing_question` | `Required workflow step {step} produced proposals without a confirmation question; rerun it and relay the complete result.` |

For `multiple_gate_failures`, `display` is the newline-joined exact mapped
display lines in the sorted order above. The same ordering is used by every
guarded command.

Every command result, including discovery failures, gate failures, and
unexpected failures, uses one universal envelope with these five required
fields in this order: `status`, `error_code`, `display`, `errors`, and
`run_dir`. Domain result fields are added after those five fields only on
successful or persisted stage results. The implementation must serialize with
insertion order preserved and `ensure_ascii=True`. Error objects always
contain exactly `step`, `reason`, and `detail`, with `detail: null` when there
is no detail. Error objects are sorted by step order, reason order, and then
the shared canonical JSON of `detail`. A discovery failure therefore has
`status: "failed"`, `error_code: "jira_discovery_failed"`, the same five
required fields, and its domain failure fields; a guarded consumer reports
that persisted failure as `status: "workflow_gate_failed"` with
`error_code: "failed_step"` and the same error object in `errors`.
Successful command results also contain the same five fields, using
`error_code: null` and `errors: []`; a no-work Jira result therefore starts
with `status: "jira_creation_no_work"`, its deterministic `display`, the empty
error list, and the active `run_dir`, followed by its domain result fields.
Redaction replaces values for keys matching the case-insensitive regular
expression `(?:token|secret|password|api[_-]?key|authorization|credential)`
with `[REDACTED]`, plus strings matching
`(?i)\bBearer\s+\S+`, `(?i)\bBasic\s+\S+`, or
`(?i)(?:token|password|secret|api[_-]?key)\s*[=:]\s*\S+`, before sorting and
hashing. Error
messages from discovery and interruption use this same envelope; they never
emit a traceback-only or empty result. The standard-output contract is one
JSON object followed by a newline, with no question text on failure and exit
code 1.

The validator must distinguish:

- missing step: workflow stage was skipped or its output was lost;
- pending step: dry-run or label plan exists but user decision is absent;
- declined step: user explicitly chose not to apply/create;
- completed step: user decision was affirmative and the operation completed;
- failed step: the workflow must stop and expose the exact persisted failure.

Jira creation statuses must additionally admit explicit terminal failure states
such as `jira_creation_failed` and `jira_creation_partial_failure`. These are
terminal evidence states, but they are not successful gate outcomes. The
downstream gate must reject them, print the persisted failure, and stop; the
resolution guide must not be generated from an incomplete or failed workflow.
Recovery requires a new deterministic dry-run and a new explicit confirmation;
a prior confirmation is never reused after a failed or partial write. Only the
five passing statuses named above may pass the gate.

- [ ] **Step 1: Add failing gate-validation tests.**

  Cover missing steps, pending label planning, pending Jira creation, explicit
  declines, completed no-work, completed creation, failed Jira creation, and
  malformed step mappings. Assert that errors identify the step and required
  next action without exposing secrets.

- [ ] **Step 2: Run the focused context tests and confirm failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_context_ops.py -q
  ```

- [ ] **Step 3: Implement the shared validator and constants.**

  Keep the validator pure except for loading the active context in the wrapper;
  do not make network calls or mutate context while validating. Return stable
  error keys/messages so downstream scripts can print the same remediation.

- [ ] **Step 4: Verify and update the TODO record.**

  The TODO record must link this plan, state `PLAN READY — AWAITING IMPLEMENTATION`,
  list the approved decisions, and remain in `todo/` until the user confirms
  completed implementation.

- [ ] **Step 5: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_context_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** All required confirmation states have one shared deterministic contract, missing/pending/declined/completed/failed states are distinct, the TODO record is indexed, and the modified context script exceeds 99% line, branch, and callable coverage.

## Phase 1.2 — Explicit decline and Jira command-state enforcement

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**

- Consumes: the shared gate contract and the existing preview fingerprint.
- Produces: explicit `--decline` command paths and fail-closed default creation.

- [ ] **Step 1: Add failing command-state tests.**

  Cover:

  - `label-conforma-tickets --decline` records `declined` and performs no Jira write;
  - `create-jiras-for-conforma-violations --decline` consumes the exact pending preview and records `jira_creation_declined`;
  - `--apply` and `--decline` are mutually exclusive;
  - default creation without a pending preview exits non-zero before any create call;
  - default creation with a stale, malformed, or mismatched preview exits non-zero before any create call;
  - dry-run with proposed tickets emits non-empty structured JSON, a complete display, and a user question;
  - dry-run with zero proposals records `jira_creation_no_work`, includes `decision: "not_required"`, and emits no confirmation question;
  - zero-action label planning records `completed` with `decision: "not_required"`;
  - one label update failure records `failed`, an error object, and exit code 1;
  - changed current labels, discovered ticket keys, or coverage digest cause `stale_label_plan` for both apply and decline;
  - label discovery failure persists `jira_discovery_failed`, `invalidated_plan: true`, no plan identifier, and exit code 1;
  - all-uncertain ticket outcomes use `jira_creation_failed`, while created/skipped plus failed/uncertain uses `jira_creation_partial_failure`;
  - a missing or empty output cannot be treated as confirmation.

- [ ] **Step 2: Run the focused Jira tests and confirm failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  ```

- [ ] **Step 3: Implement explicit decline and parser guards.**

  Add mutually exclusive `--apply`/`--decline` and `--dry-run`/`--decline`
  options. The label decline path must validate the pending label plan,
  consume its exact `plan_id`, record `decision: "declined"` and the decision
  timestamp, and perform no Jira mutation. The Jira decline path must validate
  the pending preview, record `decision: "declined"`, `decision_at`, and the
  preview identity, and perform no Jira mutation. A zero-proposal dry-run
  records `jira_creation_no_work` with `decision: "not_required"`. The write
  path must invoke the shared gate and exact fingerprint validator before the
  first Jira create request.

- [ ] **Step 4: Make every Jira command result presentation-safe.**

  Ensure the JSON result always contains a deterministic `display` field. When
  proposals exist it must contain the complete proposed-ticket list before a
  non-empty `user_question` object with `question_text` and
  `question_options`. If either required field cannot be produced, return a
  non-zero error with `error_code: "missing_display"` or
  `error_code: "missing_question"` as applicable and do not persist a state
  that permits downstream stages. The same display/question requirements and
  error codes apply to label planning when label actions exist; zero-action
  label planning explicitly uses `decision: "not_required"` and no question.
  Every command invocation writes exactly one JSON object and one trailing
  newline to stdout. Success objects use the persisted result fields plus
  `display`; proposal results also use `user_question`. Failure objects use
  `status`, `error_code`, `display`, `errors`, and `run_dir` and never contain
  a question. Empty stdout, multiple JSON objects, non-JSON output, or a
  missing required question is a command failure and cannot be interpreted as
  confirmation.

- [ ] **Step 5: Bind label decisions to the displayed plan.**

  Persist the canonical plan at both `steps.jira_labelling.preview` in
  `context.yaml` and `jira_labelling.json`. Its payload contains `run_id`,
  release, `coverage_sha256`, each discovered ticket's key/status/current
  labels, and each planned ticket's exact added labels. Compute `plan_id` with
  the shared `json_id(normalized_payload)` contract. Both `--apply` and
  `--decline` must perform a
  read-only rediscovery-and-compare against that exact payload before any
  mutation; a changed discovery result, label set, or coverage input fails
  closed with `stale_label_plan` and requires a fresh planning command. The
  apply path must never apply a plan different from the one displayed.

- [ ] **Step 6: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Jira label and creation decisions cannot remain silently unanswered; default creation cannot write without an exact pending preview; decline is explicit and write-free; all command-state and output-contract branches exceed 99% coverage.

## Phase 2.1 — Downstream generation, presentation, and submission guards

**Files:**

- Modify: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Modify: `skills/conforma-analyze/scripts/submit_resolution_guide.py`
- Modify: `skills/conforma-analyze/done/C12-default-jira-creation.md`
- Test: `tests/unit/test_conforma_analyze_generate_resolution_guide.py`
- Test: `tests/unit/test_conforma_analyze_guide_renderers.py`
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Test: `tests/unit/test_conforma_analyze_submit_resolution_guide.py`

**Interfaces:**

- Consumes: `require_confirmation_gates(run_dir)` and terminal Jira result state.
- Produces: fail-closed downstream commands that cannot hide an unanswered prompt.

- [ ] **Step 1: Add failing generation-guard tests.**

  Assert that active-context guide generation returns non-zero and writes no
  guide or TODO preview when Jira label planning or Jira creation is missing,
  pending, malformed, failed, or partially failed. Assert that explicit
  decline and terminal no-work results allow generation. Update existing test
  fixtures that represent a complete active run to include terminal
  `jira_labelling` and `jira_sync` step records. Preserve direct function
  behavior for callers without an active workflow context. Explicitly cover
  stale source-report identity, stale label/Jira preview identity, and a
  mismatched generation fingerprint at generation time; each must fail before
  writing either guide artifact.

- [ ] **Step 2: Add failing presentation-guard tests.**

  Assert that `todo-done` refuses to emit `BEGIN_VERBATIM_TODO_AND_DONE` or a
  submission question when the active run has pending/missing/failed gates or
  a missing generated preview. Update the existing presentation fixture with
  terminal gate records. Assert that terminal declined/no-work/created states
  emit the existing validated markers unchanged.

- [ ] **Step 2a: Add failing renderer-state tests.**

  In `tests/unit/test_conforma_analyze_guide_renderers.py`, cover pending
  preview, explicit decline, no-work, failed creation, and partial failure.
  Assert that the renderer never labels a proposed ticket as created and that
  failed outcomes remain visibly failed rather than becoming an empty Jira
  cell.

- [ ] **Step 3: Add failing submission-guard tests.**

  Assert that submission refuses to call the remote write when any confirmation
  is pending, missing, failed, or partially failed, and that it returns a
  deterministic error naming the unresolved step. Update existing submission
  fixtures with terminal gate records. Assert that explicit decline and
  terminal no-work/creation outcomes can submit only after the guide was
  generated from the same active context.

  Add explicit tests for missing guide/TODO files, path traversal, tampered
  guide content, tampered TODO content, stale source-report identity, stale
  Jira/label artifact digests, mismatched `generation_fingerprint`, and a
  stale `jira_sync.json` that must be rejected rather than consumed. Add
  transaction tests for a missing prior guide, missing prior TODO, mixed
  old/new targets after a simulated crash, context-update failure rollback,
  idempotent recovery when context already matches the new manifest, and
  context claiming a manifest while one target has a wrong new digest, which
  must fail with `artifact_mismatch`, and unknown digest combinations that
  must remain untouched. Cover pre-create versus post-create empty/malformed
  output and authentication/permission failures with unknown persistence so
  the required `failed`, `partial_failure`, and `in_progress` distinctions
  are executable tests.

- [ ] **Step 4: Implement fail-closed guards.**

  Call the shared validator before guide output-path creation, before
  presentation-marker emission, and immediately before GitHub submission. Do
  not update `resolution_guide` or `submit` context status on a rejected gate.
  Preserve the existing Jira-rendering distinction between proposed, created,
  skipped, failed, and uncertain outcomes. Bind the guide and TODO preview to
  the active run by recording a content digest, run identifier, and exact
  relative paths in `steps.resolution_guide`. Presentation must verify those
  paths and digest before emitting markers. Submission must reject a CLI
  `--guide-file` that is not the recorded active-run artifact. A generated
  guide records `run_id`, `guide_file`, `todo_file`, `guide_sha256`,
  `todo_sha256`, and `generation_fingerprint`; all paths must be relative to
  and contained by the active run directory. Compute file digests with
  SHA-256. Compute `generation_fingerprint` from canonical JSON containing the
  run identifier, coverage SHA-256, Jira plan/preview identifiers, terminal
  gate statuses, and source report identity. The canonical source-report
  identity is `run_id`, `release`, `environment`, `steps.fetch.source_sha`,
  `steps.fetch.source_path`, `steps.fetch.source_created_at`, and the
  `coverage.json` SHA-256 digest. The canonical Jira/label identity is the
  current `plan_id` or `preview_id`, plus the SHA-256 digest of the persisted
  `jira_labelling.json`, preview payload, and authoritative `jira_sync.json`
  when present. A stale Jira or label artifact is never deleted implicitly;
  its digest mismatch is `artifact_mismatch` and blocks generation and
  submission. Presentation and submission must
  recompute and compare all of these values; a same-run guide is stale if any
  gate or input identity changed after generation. Direct script use without
  an active context remains allowed only for the existing standalone APIs and
  cannot publish through the active-run submission command. Write the guide
  and TODO preview to contained temporary files, flush and atomically rename
  both only after both contents are complete. Use a transaction manifest
  containing transaction ID, run ID, target paths, prior file digests, new file
  digests, backup paths, and state (`prepared`, `files_committed`,
  `context_committed`, or `aborted`). Backups live under the run directory at
  `.transactions/{transaction_id}/backup/`; an absent prior target is recorded
  by the manifest sentinel `ABSENT`, not by a missing field. Temporary files
  and the manifest live under the same contained transaction directory. Persist
  and fsync the manifest before renaming either target; then rename both
  targets, fsync their directory, and update context with the manifest ID and
  both new digests. If the context update fails, restore each prior file from
  its backup or remove a target whose prior value was `ABSENT`, fsync the
  directory, and mark the manifest `aborted`. On startup, deterministic
  recovery handles an unfinished manifest: first recompute the raw-byte SHA-256
  of every existing target and compare it with the manifest's new and prior
  digests. If context already contains the manifest and new digests, mark
  `context_committed` only after both target files match the recorded new
  digests. If both targets match new digests and context is old, complete the
  idempotent context update; if both targets match prior digests or `ABSENT`,
  mark `aborted`; if one target is old and the other new, restore both from
  backups and abort; any other combination fails with `artifact_mismatch` and
  leaves all files untouched. Presentation
  and submission reject a partially written or pre-existing artifact pair
  whose manifest or recorded digest set is incomplete.

  The `generation_fingerprint` payload is exactly:

  ```json
  {
    "run_id": "...",
    "coverage_sha256": "...",
    "source_report": {
      "run_id": "...", "release": "...", "environment": "...",
      "source_sha": "...", "source_path": "...", "source_created_at": "...",
      "coverage_sha256": "..."
    },
    "jira_labelling": {
      "status": "...", "plan_id": "...",
      "artifact_sha256": "..."
    },
    "jira_sync": {
      "status": "...", "preview_id": "...",
      "preview_payload_sha256": "...", "artifact_sha256": "..."
    },
    "gate_statuses": {
      "jira_labelling": "...", "jira_sync": "..."
    }
  }
  ```

  Normalize missing identifiers and an absent authoritative artifact to
  `"unavailable"`, use the shared `json_id()` serializer, and exclude
  `generation_fingerprint` itself, guide/TODO paths and digests, timestamps,
  display text, user-question text, and transaction-manifest identifiers.
  Generation, presentation, and submission independently reconstruct this
  same payload from the active context and current bytes; they never trust a
  stored fingerprint alone.

- [ ] **Step 5: Define deterministic guard errors and artifact behavior.**

  Add one JSON-serializable error shape for guarded commands:

  ```json
  {
    "status": "workflow_gate_failed",
    "error_code": "pending_confirmation",
    "display": "Workflow confirmation for jira_sync is pending; answer the displayed question before continuing.",
    "errors": [{"step": "jira_sync", "reason": "pending_confirmation", "detail": null}],
    "run_dir": "..."
  }
  ```

  Implement `WorkflowGateError` in `conforma_context_ops.py` with
  `to_result()` returning this shape. Guarded commands print the complete JSON
  result to stdout, print no question, and exit 1. Expected gate exceptions
  leave existing artifacts and context statuses unchanged. Unexpected
  exceptions return the same five-field envelope with
  `status: "workflow_failed"`, `error_code: "unexpected_error"`, and
  `errors: [{"step": "workflow", "reason": "unexpected_error", "detail":
  {"exception": "...", "message": "..."}}]`; the detail is redacted by the
  shared rules and exit code is 1. They never become an empty result or
  traceback-only continuation. Command-specific discovery failures use the
  same envelope with their state status and specific `error_code`; the gate
  validator preserves `authentication_failure` or `permission_failure` as the
  reason and places any additional safe context in redacted `detail`.

  Add owner tests for every error code, exact stdout JSON, exit code 1, no
  context/artifact mutation on rejection, redaction of token-like values, and
  the separate `workflow_failed`/`unexpected_error` shape.

- [ ] **Step 6: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_submit_resolution_guide.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Missing or pending decisions stop generation, presentation, and submission; explicit terminal outcomes continue deterministically; no downstream script can publish a report that conceals an unanswered Jira decision; every modified script remains above 99% line, branch, and callable coverage.

## Phase 2.2 — Workflow output and sequencing contract

**Files:**

- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/conforma-analyze/SKILL.md`
- Modify: `skills/conforma-analyze/done/C12-default-jira-creation.md`
- Modify: `tests/unit/test_conforma_analyze_workflow_contract.py`

**Interfaces:**

- Consumes: command output contracts and downstream guard behavior from Phases 1–2.
- Produces: agent-agnostic instructions that cannot continue after missing output or missing confirmation.

- [ ] **Step 1: Add failing workflow-contract tests.**

  Require the documentation to state, in order:

  1. run label planning and relay its complete display;
  2. relay its exact question before asking the user;
  3. record either apply or explicit decline before continuing;
  4. run Jira dry-run and relay its complete proposed-ticket list;
  5. relay the exact Jira question only after the list;
  6. stop if output is empty, malformed, non-zero, or missing a required question;
  7. run the default write command only after positive confirmation;
  8. run generation, presentation, and submission only after terminal gates;
  9. never interpret a missing output as a decline or success.

  Also require the documentation not to say that generation or submission
  immediately follows preview presentation in the same response. The
  presentation command must relay its output and stop; the user decision is a
  separate turn, after which the confirmed submission command may run.

- [ ] **Step 2: Update the workflow and skill hard rules.**

  Add explicit `--decline` commands, separate-turn requirements, and the
  fail-closed rule. State that the generated report is not a valid completion
  artifact until the gate validator accepts the active context. Replace the
  existing exception that calls Jira label-planning failure non-blocking and
  update the ticket-creation failure wording. Label-planning failure, empty
  output, malformed output, or missing question is a required-stage failure
  and blocks Jira discovery, guide generation, presentation, and submission.
  A user-selected decline is the only path that continues without applying
  labels. Per-group retries may continue inside one confirmed Jira write, but
  a failed or partially failed command must block every downstream stage and
  require the recovery sequence defined in Phase 1.2.

  Document the canonical wrapper commands for both decline paths and the
  recovery dry-run. Add the exact failure-table assertions that the text no
  longer says label planning is non-blocking or permits downstream continuation
  after a failed Jira sync. Add a contract assertion that the obsolete phrase
  `MUST immediately proceed to step 12 (submission) in the same response` is
  absent and that a separate-turn confirmation requirement is present. Replace
  stale numeric step references with the actual workflow heading names so the
  contract remains valid when steps are reordered.

  Specify that a remote submission failure is a failed workflow stage, not a
  successful guide submission: preserve the guide artifact, persist the
  failure with a redacted deterministic error, return non-zero, and require a
  new submission attempt only after the active context and artifact digests
  still match. Add a contract test for this wording and behavior.

  Update the completed C12 record with a follow-up correction: its statement
  that `jira_sync.json` is written after creation begins is superseded by the
  fail-closed rule that only a fully successful confirmed write creates an
  authoritative sync artifact; interrupted, failed, partial, declined, and
  no-work outcomes remain context-only. Preserve the original C12 validation
  results and record this as a follow-up invariant, not as a rewrite of its
  historical delivery claims.

- [ ] **Step 3: Run workflow-contract tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_analyze_workflow_contract.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** The workflow documentation and tests encode the same deterministic state machine as the scripts, including empty-output handling, explicit decline, separate confirmation turns, and no downstream continuation while pending.

## Phase 3.1 — Full validation and handover

**Files:**

- Modify: this plan's handover section
- Modify: `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md`
- Modify: `skills/conforma-analyze/todo/README.md`
- Modify: `skills/conforma-analyze/done/README.md` only when the user confirms completion
- Test: `tests/unit/test_conforma_analyze_confirmation_gate_matrix.py`
- Create only after user confirms completion: `skills/conforma-analyze/done/conforma-analyze-confirmation-gates.md`

**Interfaces:**

- Consumes: all implementation phases, focused tests, repository gates, and fresh-context review findings.
- Produces: a durable implementation and validation record.

- [ ] **Step 1: Run focused tests.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_context_ops.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_submit_resolution_guide.py tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [ ] **Step 2: Run repository validation.**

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

- [ ] **Step 3: Run a mocked end-to-end guard matrix.**

  Exercise active contexts for pending label, declined label, pending Jira,
  declined Jira, no-work Jira, successful creation, partial failure, missing
  preview, stale preview, and empty command output. Confirm that only terminal
  contexts reach guide generation and submission; confirm no live Jira write is
  made. Implement these cases as named tests in
  `tests/unit/test_conforma_analyze_confirmation_gate_matrix.py`, with one
  fixture builder for each state family and assertions on command exit,
  stdout envelope, context immutability, and downstream-call count. Run them
  with:

  ```bash
  python3 -m pytest tests/unit/test_conforma_analyze_confirmation_gate_matrix.py -q
  ```

- [ ] **Step 4: Review the complete diff and preserve unrelated work.**

  ```bash
  git diff --check
  git status --short
  ```

  Confirm no runtime files, credentials, unrelated modifications, or live Jira
  writes were introduced. Record test consolidation decisions explicitly; use
  `Test consolidation: none` when no consolidation was performed.

  Every completed implementation step must use the staging matrix below and
  the verified repository hook. The matrix gives the maximum path scope for
  each step; when a phase contains multiple steps, make one commit per green
  step using only the current step's paths or hunks. Include the phase-boundary
  full-suite result in the final step commit's handover:

  | Phase/step scope | Maximum allowed paths |
  |---|---|
  | Shared gate contract steps | `scripts/conforma_context_ops.py`, `tests/unit/test_conforma_context_ops.py`, the confirmation-gates TODO record, and its index hunks only |
  | Jira state and decline-path steps | `scripts/conforma_jira_ticket_ops.py`, `tests/unit/test_conforma_jira_ticket_ops.py` |
  | Downstream guard steps | `skills/conforma-analyze/scripts/generate_resolution_guide.py`, `guide_renderers.py`, `present_conforma_output.py`, `submit_resolution_guide.py`, and their owner-test hunks |
  | Workflow contract steps | `skills/conforma-analyze/SKILL.md`, `workflows/full-analysis.md`, `tests/unit/test_conforma_analyze_workflow_contract.py`, and the C12 follow-up record |
  | Final validation/handover steps | `tests/unit/test_conforma_analyze_confirmation_gate_matrix.py`, this plan, the updated TODO record/index, and `skills/conforma-analyze/done/README.md` only after user confirmation |

  Use `git add -p` for overlapping modified files, inspect
  `git diff --cached`, and run the repository pre-commit hook before each
  checkpoint. Do not commit a failing-test-only step; each checkpoint is made
  after its red-green cycle passes. If the hook sees unrelated staged hunks,
  unstage them and stop for user direction rather than forcing a commit.

- [ ] **Step 5: Keep the TODO record active until user confirmation.**

  Mark implementation checklist items complete only after validation, but keep
  the record in `todo/` with a complete handover containing changed files,
  commands, results, coverage, review findings, risks, and remaining user
  actions. The implementation is technically complete when all repository
  validation passes, but the TODO lifecycle is complete only after the user
  explicitly confirms completion. At that point move the record to
  `skills/conforma-analyze/done/`, preserve the full handover, and update both
  `todo/README.md` and the existing `done/README.md`; do not create a second
  completed-work index.

**Definition of Done:** The focused suite, complete suite, strict per-script coverage, workflow determinism, owner checks, safety checks, guard matrix, and fresh-context review all pass or have exact documented pre-existing failures; every modified script exceeds 99% line, branch, and callable coverage; no live Jira write occurs during validation; the handover contains files, commands, results, findings, risks, and remaining user actions.

## Handover

Plan created on 2026-09-30 after reviewing the attached workflow-review guide,
`AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, the completed C12 Jira
creation record, current context handling, Jira command dispatch, guide
generation, presentation, submission, and their owner tests.

The attached guide reviewed for this plan is
`/home/wznoinsk/.codex/attachments/532c79a3-286c-4d23-be64-49d2051c532c/Pasted text.txt`,
SHA-256 `8a470d40dbbd6b9a093f87488c704971406aa65d9995e8a9ff56329afb81bdd4`.
It was read in full before the plan was revised; the plan follows its
red-green checkpoints, fresh-context review, durable handover, deterministic
output, coverage, and commit requirements.

Approved decisions:

- Q1: unresolved Jira label or ticket confirmation blocks guide generation and submission.
- Q2: Jira creation and label planning receive explicit deterministic decline paths.
- Q3: guide generation fails while a required confirmation remains pending or missing.
- Q4: a fresh-context reviewer reviews this plan before implementation proceeds.

Fresh-context reviews were dispatched on 2026-09-30 to independent reviewers
with no prior conversation context. Earlier reviews identified blocking gaps in
state semantics, command flags, label-plan fingerprinting, failure recovery,
artifact binding, deterministic error output, renderer file ownership,
workflow failure contradictions, dirty-worktree provenance, commit
checkpoints, and TODO lifecycle. This plan records the resulting corrections:
the exhaustive transition table, one canonical hashing contract, exact failure
envelopes and redaction, manifest-based artifact recovery, the C12 follow-up,
assigned matrix tests and phase-boundary suites, per-step staging, baseline
hashes, and explicit TODO/done lifecycle. The final fresh-context reviewer,
Wegener (`01a0f388-7411-73e3-b31a-184d3b52ac35`), returned `PASS` against
this exact revision on 2026-09-30. Phase 0.2 is therefore complete; all
implementation phases remain `PLANNED` until implementation begins.

The durable pre-existing worktree baseline captured before implementation is:

- Baseline commit: `85bbd9026e6b4d454a670add317c819243262e64`.
- The baseline patch digests recorded before implementation are below. The
  exact patch for each modified file is reproducible with
  `git diff --binary 85bbd9026e6b4d454a670add317c819243262e64 -- <file>`;
  the TODO index uses the equivalent command with the planning row removed
  before diffing; these digests detect any change before implementation
  staging.

  | File | SHA-256 of baseline patch |
  |---|---|
  | `.githooks/pre-commit` | `6481902706b23c9583bff3ce2fc6aaaef4f023b286a98282d5050eb43d797696` |
  | `AGENTS.md` | `b6308bd2efc5e4fb19ec86b3943663365ae257d0e7c5e97bc080664b2a7c0c51` |
  | `CONTRIBUTING.md` | `a5a178c905e376b3e82ebc53a93b1a3e0811e7bcb205eab4c4b93078610ca354` |
  | `scripts/conforma_constants.py` | `bcac0cc84670848a1edcd7104f82e0bb8931dbab31214df64ac1e8c2462dd421` |
  | `scripts/resolve_release_context.py` | `4ded81195b38e8e088f9ec4db8221a4d01e3ef35f1fb647f0069f197fe29a890` |
  | `skills/conforma-analyze/scripts/generate_resolution_guide.py` | `d7e5f38d1282bca88042147946dbdf803c53f2152d947a8b190bf0ce6e01bee0` |
  | `skills/conforma-analyze/scripts/guide_renderers.py` | `44b0331e4bfb87b572387f9045bbd87a610a0c3311b4806f61581593e2b0a953` |
  | `skills/conforma-analyze/todo/README.md` | `c56eeadb5a9feb7543129b5b09384a466d239c1a1034d6a154004f8021ddeb19` (planning row excluded; use `diff -u --label BASE --label WORKTREE <(git show 85bbd9026e6b4d454a670add317c819243262e64:skills/conforma-analyze/todo/README.md) <(sed '/conforma-analyze-confirmation-gates.md/d' skills/conforma-analyze/todo/README.md)`) |
  | `skills/conforma-report-fetch/scripts/fetch_csv_reports.py` | `0b896f3afa8dedb6199de166775e3828cad4d89d44ea24ed3f07d9ba931e9543` |
  | `tests/check_script_coverage.py` | `04a0971c77b33df748712f4be521fe962a3d6325dcad90a74465cea088faaf66` |
  | `tests/unit/test_check_script_coverage.py` | `4c7a27bbed21bb70ad5f02617a366a65edeb6d03e041f611ea42c2e2c9b1551b` |
  | `tests/unit/test_conforma_analyze_generate_resolution_guide.py` | `6054f031111bb3c39ad7be379895a638b04f261d67b30991ce85bc4c50debc2b` |
  | `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py` | `10effe366930831840047d17a1b61957a6ca3b1b94b00eb69854da652386cd64` |
  | `tests/unit/test_resolve_release_context.py` | `67e78f61d9f1cc1306802603cfdbe4379f07d7e436ebe0d45b7986077f997ed0` |

  The TODO index also had these four pre-existing rows before the planning-row
  addition; they are included in the index patch digest and are not part of
  this work: `jira-connection-diagnostics-and-retry.md`,
  `jira-ticket-title-presentation.md`,
  `conforma-jira-label-batching.md`, and
  `split-cross-reference-long-tasks-by-system.md`.

  Pre-existing untracked file hashes and byte sizes are:

  | File | SHA-256 | Bytes |
  |---|---|---:|
  | `.agents/plans/2026-09-30-conforma-jira-label-batching-plan.md` | `3d3bac6514772ab3fa0bcd7da1d3d98763297c70face7d3f0d046292aacbce49` | 24679 |
  | `.agents/plans/2026-09-30-conforma-report-source-url-resolution-plan.md` | `7c9af504b5294a0ba4c3cb37cd5902a8f2fecfef81318ab7762d09fb7932931b` | 24034 |
  | `.local/state/gh/device-id` | `afe268fa124d1cb1c357c1d5ca092bc44a4589d66650315711a4d972a211f764` | 36 |
  | `scripts/conforma_report_source_ops.py` | `432075135b7521697192c25acf04951ad980c5a54014e33568da13f59cc3afec` | 2287 |
  | `skills/conforma-analyze/todo/conforma-jira-label-batching.md` | `922f7a4d62ddc3879afe968d094948bf4fb05f0ee05dfe8ad94703413a6439ad` | 7687 |
  | `skills/conforma-analyze/todo/jira-connection-diagnostics-and-retry.md` | `33373ef3fc8d49d6e6275563021ad93451bfaa7ca381550f45f24cff246d82fe` | 2761 |
  | `skills/conforma-analyze/todo/jira-ticket-title-presentation.md` | `2e87eecd09ed7266a016823d2d09c7a6e871c8cfae13fdfc811b316b93c5d866` | 4019 |
  | `skills/conforma-analyze/todo/split-cross-reference-long-tasks-by-system.md` | `2b0d71e3b76480a40526144d261ee774225e68aff6026a3f240feca3e05edf87` | 5920 |
  | `tests/unit/test_conforma_report_source_ops.py` | `8c620100b7183f00cf59aa41039ceafff8242f493f3a90b789831b808b10b66d` | 5737 |

  No implementation edit is authorized until these records are compared with
  the live worktree and any mismatch is resolved.

- Modified: `.githooks/pre-commit`, `AGENTS.md`, `CONTRIBUTING.md`,
  `scripts/conforma_constants.py`, `scripts/resolve_release_context.py`,
  `skills/conforma-analyze/scripts/generate_resolution_guide.py`,
  `skills/conforma-analyze/scripts/guide_renderers.py`,
  `skills/conforma-analyze/todo/README.md`,
  `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`,
  `tests/check_script_coverage.py`,
  `tests/unit/test_check_script_coverage.py`,
  `tests/unit/test_conforma_analyze_generate_resolution_guide.py`,
  `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`, and
  `tests/unit/test_resolve_release_context.py`.
- Untracked: `.agents/plans/2026-09-30-conforma-jira-label-batching-plan.md`,
  `.agents/plans/2026-09-30-conforma-report-source-url-resolution-plan.md`,
  `.local/state/gh/device-id`,
  `scripts/conforma_report_source_ops.py`,
  `skills/conforma-analyze/todo/conforma-jira-label-batching.md`,
  `skills/conforma-analyze/todo/jira-connection-diagnostics-and-retry.md`,
  `skills/conforma-analyze/todo/jira-ticket-title-presentation.md`,
  `skills/conforma-analyze/todo/split-cross-reference-long-tasks-by-system.md`,
  and `tests/unit/test_conforma_report_source_ops.py`.
- Planning-turn additions, excluded from that baseline, are this plan and
  `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md`; the
  confirmation-gates index row is the only intentional addition to the
  pre-existing TODO index file.

All listed pre-existing hunks and files remain outside the implementation
staging matrix unless an explicit overlap is reviewed and staged by hunk.

Validation results are intentionally empty until implementation begins.

Test consolidation: none.
