# Conforma Jira Checklist Placement and Component Synchronization Implementation Plan

> **For agentic workers:** Implement this plan task-by-task in the repository's active workflow. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Conforma Jira tickets show their component checklist immediately after the ticket header, label the checklist state as `violation resolved`, and keep the Jira component field synchronized with the component named in the description.

**Architecture:** Keep the existing deterministic Jira creation and existing-ticket reconciliation workflow. The shared checklist builder will own the new column label and the migration of the legacy `Done` header. The Jira ticket workflow will carry resolved Jira component names through existing-ticket previews, update only missing Jira components, and read back both the description and component field before reporting success.

**Tech Stack:** Python, Jira REST/client wrappers already present in `scripts/`, Atlassian Document Format, `pytest`, and repository coverage checks.

**Spec:** User requirements in this task and the existing Conforma Jira workflow in `scripts/conforma_jira_ticket_ops.py` and `skills/conforma-analyze/scripts/jira_checklist_ops.py`.

## Context and Problem

New ticket descriptions currently append the managed component checklist after the diagnostic body. The requested ticket layout is a header followed immediately by the checklist, with the header fields in this order:

```text
Conforma violation: hermetic_task.hermetic

Release: rhoai-3.6
Environment: prod
Konflux components: odh-mlmd-grpc-server-v3-6
Jira component: AI Pipelines
```

The checklist should follow that header before violation details, source links, prior-ticket references, and the creation footer. Its second column should be labelled `violation resolved`.

The current existing-ticket reconciliation path updates only the ADF description. It can therefore leave a ticket such as `RHAI-6495` with `Jira component: Model Runtimes` in its description while Jira's actual component field remains empty. Newly created tickets already have a component payload path, but the final create call and existing-ticket repair must be guarded by tests and read-back verification.

The following Mermaid diagram is proposed in this document:

```mermaid
flowchart TD
    G[Resolved violation group] --> H[Build ticket header]
    H --> C[Build component checklist]
    C --> D[Append violation details and footer]
    G --> P[Persist Jira component names in preview]
    P --> N[Create ticket or update existing ticket]
    N --> V[Read back description and Jira components]
    V --> O[Report verified result or explicit failure]
    L[Legacy Done header] --> M[Normalize to violation resolved during reconciliation]
    M --> V
```

## Phase Checklist

| Phase | Status |
|---|---|
| [Phase 1.1 — Update checklist schema and legacy-header migration](#phase-11--update-checklist-schema-and-legacy-header-migration) | COMPLETE |
| [Phase 1.2 — Place the checklist immediately after the Jira ticket header](#phase-12--place-the-checklist-immediately-after-the-jira-ticket-header) | COMPLETE |
| [Phase 2.1 — Carry resolved Jira components through existing-ticket previews](#phase-21--carry-resolved-jira-components-through-existing-ticket-previews) | COMPLETE |
| [Phase 2.2 — Apply and verify Jira component-field repairs](#phase-22--apply-and-verify-jira-component-field-repairs) | COMPLETE |
| [Phase 3.1 — Guard the creation payload and reconciliation contract](#phase-31--guard-the-creation-payload-and-reconciliation-contract) | COMPLETE |
| [Phase 3.2 — Run full validation and record the handover](#phase-32--run-full-validation-and-record-the-handover) | IN PROGRESS |

## Global Constraints

- Use the existing deterministic Conforma Jira workflow; do not manually edit Jira tickets outside the workflow.
- Preserve the confirmation gate before any Jira write.
- Resolve Jira component names from the existing catalog/grouping data; do not hardcode product-specific component names.
- New Jira create payloads must set the actual Jira `components` field with component names, not only mention them in the description.
- Existing-ticket reconciliation must update only missing Jira components and must read back the persisted component field before success.
- Component updates must preserve unrelated existing Jira components: the target is the deterministic union of the current component names and the desired mapped component names.
- When both description and component changes are needed, send them in one `jira_ops.update_issue()` request. If a previous attempt may have partially succeeded, re-read both fields and apply only the still-missing change before marking the update complete.
- New-ticket verification must read back `description_adf` and validate the expected managed checklist placement and current column label in addition to existing field checks.
- New descriptions must use `violation resolved` as the visible checklist column label.
- Existing descriptions with the legacy `Done` label must be accepted and normalized during a managed reconciliation so existing tickets remain processable.
- Keep task-item text and internal state names such as `marked_done` unchanged; the requested visible rename applies to the checklist column header. Update visible presenter text where it says `Mark Done`.
- Every modified Python script must retain its conventionally derived owner test and exceed 99% line, branch, and callable coverage.
- Do not revert unrelated worktree changes.

## Review Focus

- A newly created ticket has both `Jira component: <name>` in its description and `components: [{"name": "<name>"}]` in the final Jira request.
- An existing ticket with an empty component field receives the resolved component and succeeds only after read-back verification.
- An existing ticket already carrying the component does not receive a redundant component update.
- An unmapped component group does not invent a Jira component or issue a component-field update.
- A legacy checklist with `Done` is migrated to `violation resolved` without losing task state, notes, inactive rows, or trailing description content.
- A malformed or failed Jira read/write is reported as failure and never treated as a successful synchronization.
- A component-only or description-only partial success is recoverable on the next confirmed run and is not hidden by resume bookkeeping.
- Workflow documentation and contract tests describe component-field synchronization rather than claiming checklist updates are description-only.

---

### Phase 1.1 — Update Checklist Schema and Legacy-Header Migration

**Files:**
- Modify: `skills/conforma-analyze/scripts/jira_checklist_ops.py`
- Test: `tests/unit/test_conforma_analyze_jira_checklist_ops.py`

**Interfaces:**
- Consumes: ADF descriptions created by the current workflow and legacy descriptions whose checklist header is `Component`, `Done`, `Notes`.
- Produces: New descriptions with `Component`, `violation resolved`, `Notes`; reconciliation output that preserves the existing `marked_done` result key while normalizing the visible header; a shared `validate_managed_checklist(description: object, expected_components: list[str], *, expected_header_lines: list[str] | None = None, placement: Literal["after_header", "any"] = "any", allow_historical_rows: bool = False) -> dict` contract for post-write validation. It returns `{"ok": True, "heading_index": int, "table_index": int, "header": [str, ...], "row_components": [str, ...]}` or `{"ok": False, "error": str}`.

- [x] **Step 1: Add failing schema and migration tests.** Assert that `create_description()` emits `("Component", "violation resolved", "Notes")`. Build a legacy checklist with a resolved task, notes, inactive component, and trailing paragraph; assert reconciliation changes only the managed header and preserves all row state and trailing content. Assert an unrelated three-column table remains rejected as malformed.
- [x] **Step 2: Run the focused checklist tests.** Run `python3 -m pytest tests/unit/test_conforma_analyze_jira_checklist_ops.py -q`. Expected: the new header assertion fails before implementation.
- [x] **Step 3: Implement the schema migration and validator.** Change the visible `COLUMN_HEADERS` to `("Component", "violation resolved", "Notes")` while retaining `Done` as the task-item text. Make `_header_labels()` recognize the current header and the exact legacy header. A legacy table is migratable only when it has exactly one managed `Conforma component checklist` heading and a valid three-column table; rewrite only the second header cell while preserving its cell type, attributes, marks, all rows, task states, Notes content, and trailing nodes. Add the full `validate_managed_checklist()` contract above. With `placement="after_header"`, require the heading/table to follow the expected header paragraphs immediately; with `placement="any"`, preserve and validate existing pilot placement while still requiring one unique managed section. With `allow_historical_rows=False`, require exact active rows; with `True`, permit inactive historical rows while requiring every active expected row. Keep task state and internal result keys stable so existing workflow callers remain compatible.
- [x] **Step 4: Run validator tests and owner coverage.** Test valid current descriptions, valid migrated legacy descriptions, missing headings, duplicate headings, wrong headers, missing rows, and unexpected components. Run the checklist test file and `python3 tests/check_script_coverage.py --min 99 --strict`. Expected: all tests pass and the modified checklist script exceeds 99% lines, branches, and callables.

**Definition of Done:** New and reconciled checklists visibly use `violation resolved`; legacy `Done` tables migrate deterministically without data loss; all migration branches are covered above 99%.

### Phase 1.2 — Place the Checklist Immediately After the Jira Ticket Header

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`build_ticket_description` and the ADF description assembly path)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes: The existing plain-text Conforma header, diagnostic details, and resolved Konflux components.
- Produces: ADF Jira descriptions whose top-level order is header paragraphs, managed checklist heading/table, then diagnostic details and footer. Add the explicit helper `jira_checklist_ops.append_description_text(document: dict, text: str) -> dict` to append body paragraphs after the managed table while preserving document attributes and existing nodes.

- [x] **Step 1: Add failing ordering tests.** Build a description with release, environment, Konflux components, Jira component, team, details, source URL, prior issue, and footer. Assert the checklist heading appears after the `Jira component` or final header line and before `Violation details:`. Assert the checklist table header is `violation resolved`.
- [x] **Step 2: Run the focused Jira tests.** Run `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -k 'description or creation' -q`. Expected: the new ordering assertion fails before implementation.
- [x] **Step 3: Implement header-first description assembly.** Split the description construction into `header_text` and `body_text` using a deterministic helper with the existing `build_ticket_description()` inputs. Build `header_text` first, pass it to `jira_checklist_ops.create_description(header_text, components)`, then call `append_description_text()` with `body_text`; this makes the checklist the first content after the final header paragraph and retains document attributes. Keep `build_ticket_description()` as the plain-text header/body join used by search and previews, with the same ordering. New creation verification uses `placement="after_header"`; existing pilot descriptions retain their historical placement and use `placement="any"` during reconciliation. Add exact node-order assertions for descriptions with and without optional Jira component, team, source, and prior-issue sections.
- [x] **Step 4: Run focused tests and owner coverage.** Run `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q` and the strict owner coverage check.

**Definition of Done:** The checklist is immediately after the ticket header in newly created ADF descriptions, the visible column label is correct, and all existing description sections remain present and ordered deterministically.

### Phase 2.1 — Carry Resolved Jira Components Through Existing-Ticket Previews

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`_build_preview`, checklist candidate records, `_prepare_checklist_update`)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes: Existing matched ticket records, grouped `jira_component` values, and normalized component names from `conforma_jira_ops.normalize_conforma_components()`.
- Produces: Each proposed existing-ticket update with `desired_jira_components`, `current_jira_components`, `target_jira_components`, and deterministic `components_to_add` values.

- [ ] **Step 1: Add failing preview tests.** Create an existing matched ticket with `components: []` and a group mapped to `Model Runtimes`; assert the preview contains `components_to_add: ["Model Runtimes"]`. Add cases for an already-correct component, multiple groups sharing one ticket, and an unmapped group producing no desired component.
- [ ] **Step 2: Run focused preview tests.** Run `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -k 'checklist or preview' -q`. Expected: the new component-plan assertions fail before implementation.
- [ ] **Step 3: Implement deterministic component propagation.** Store a set of resolved Jira component names on each checklist candidate. Fetch `components` with `description_adf`; accept only a list of Jira component-name strings or fail closed on a missing key, null, non-list value, malformed entry, or Jira error. Canonicalize every component list by trimming names, rejecting empty names, de-duplicating, and sorting case-sensitively by the exact Jira name. Normalize desired names using the same project helper used by creation, set `target_jira_components` to the canonical union, and include canonical `components_to_add` in the persisted update. Queue the update when `description_changed or components_to_add` is true, so a missing Jira component is repaired even when the checklist is already unchanged. Keep stale-ticket candidates with no active group component-only and do not invent a component for `Unmapped` groups.
- [ ] **Step 4: Run focused tests and owner coverage.** Run the complete Jira ticket test file and strict owner coverage.

**Definition of Done:** Existing-ticket previews explicitly and deterministically describe component-field repairs, including no-op and unmapped cases, with all new branches above 99% coverage.

### Phase 2.2 — Apply and Verify Jira Component-Field Repairs

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`_apply_one_checklist_update` and result rendering)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes: A persisted checklist update containing the original description digest, desired description, desired component union, and `components_to_add`.
- Produces: A result that reports description and component synchronization separately and fails closed when either read-back differs from the preview. Resume accepts a field only when its current value equals either the preview's original value or its desired value; any third value is a stale external change.

- [ ] **Step 1: Add failing application tests.** Assert that missing components and a changed description are sent in one `jira_ops.update_issue(key, description=..., components=target_jira_components)` call, followed by read-back verification of both fields. Assert that an already-present component does not issue a redundant component update. Assert component-write failure, component-read failure, malformed component data, and verification mismatch return explicit failures. Add a partial-success resume test: when a prior attempt reports failure, the next application re-reads both fields and sends only the still-missing operation.
- [ ] **Step 2: Run focused application tests.** Run `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -k 'apply_one_checklist_update or checklist_update' -q`. Expected: the component-call assertions fail before implementation.
- [ ] **Step 3: Implement stale-safe component repair.** Re-read the current description and component field before writing. For the description, accept the current digest when it equals `original_description_sha256` or `description_sha256`; use the desired description only when the original is current, and skip the description write when the desired version already persisted. Canonicalize current and target component lists before comparing them. Apply the same original-or-desired rule to component state, rejecting only an unrelated third state. Recompute missing operations from the current read-back and persisted target. Extend `jira_ops.update_issue()` with an additive `component_additions` operation that sends Jira's `update.components.add` commands instead of replacing the full field; combine those commands with the description field update when both are needed. If the Jira wrapper cannot represent an additive update, fail the plan validation rather than falling back to full-list replacement. Re-fetch both `description_adf` and `components`; verify the checklist with `placement="any"` and the canonical target union, preserving unrelated components. Return `components_added`, `components_ok`, and observed components, or raise a deterministic error for any mismatch. Change resume bookkeeping so only `status == "updated"` keys are considered complete; failed entries are retried through the stale-safe read path.
- [ ] **Step 4: Update presenter-facing action text.** Render `components_to_add` and the target component union in the existing-ticket confirmation listing, so component-only repairs are visible before confirmation. Change user-facing `Mark Done` text to `Mark violation resolved` while retaining internal JSON field names for compatibility.
- [ ] **Step 5: Run focused tests and owner coverage.** Run all affected Jira and checklist tests plus strict coverage.

**Definition of Done:** Existing tickets such as `RHAI-6495` can be repaired through the confirmation-gated workflow, Jira component and description state are both verified, and all success/error branches exceed 99% coverage.

### Phase 3.1 — Guard the Creation Payload and Reconciliation Contract

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`create_violation_ticket` and verification output, if needed)
- Modify: `scripts/conforma_jira_ops.py` to add the additive `component_additions` update operation without changing existing full-field update callers
- Modify: `skills/conforma-analyze/workflows/full-analysis.md` to describe component-field synchronization, the new checklist label, and the post-create description verification contract
- Modify: `skills/conforma-analyze/todo/conforma-violation-jira-component-checklist.md` to record the revised checklist and component-field contract
- Modify: `skills/conforma-analyze/todo/README.md` to index the revised checklist/component synchronization TODO and remove the old `Done`/description-only contract wording
- Modify: `tests/unit/test_conforma_analyze_workflow_contract.py` to replace description-only assertions with the new deterministic contract
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_jira_ops.py` only if the shared wrapper changes

**Interfaces:**
- Consumes: The exact normalized `jira_components` list stored in each creation proposal.
- Produces: A final Jira create call whose `components` argument and post-create verification agree with the description and proposal.

- [ ] **Step 1: Add a final-payload guarding test.** Capture the arguments passed to `conforma_jira_ops.create_conforma_issue()` from `create_violation_ticket()` and assert a mapped component is passed as `components=["Model Runtimes"]`, while an unmapped group passes `None`. Assert `build_create_fields()` and the final call use the same normalized component list.
- [ ] **Step 2: Add description verification tests.** Mock Jira read-back with the expected component and valid `description_adf` whose header, checklist position, exact creation rows, and `violation resolved` header match the created payload; assert success. Mock missing, malformed, reordered, legacy-labeled, historical-extra-row, or mismatched descriptions and assert the result preserves the created ticket identity but reports verification failure.
- [ ] **Step 3: Implement the final create contract.** Use the proposal's normalized component list consistently for the final create call. Request `description_adf` in post-create verification and call `validate_managed_checklist(description_adf, expected_components, expected_header_lines=header_lines, placement="after_header", allow_historical_rows=False)`. The validator contract is defined in Phase 1.1; it must require the checklist heading/table immediately after the expected header paragraphs, exact current headers, and exact creation rows. Reconciliation calls the same validator with `placement="any"` and `allow_historical_rows=True`, which permits the existing pilot's historical placement and inactive rows but still requires every active expected row. Compare observed component names against the canonical expected set. Do not duplicate component normalization in multiple layers.
- [ ] **Step 4: Update workflow documentation and contract tests.** Replace claims that existing updates are description-only with the combined description/component update contract, document that the visible column is `violation resolved` while task items remain labelled `Done`, preserve the ordinary-workflow versus `conforma-exception` scope, and add negative assertions that the old `Component`, `Done`, `Notes` column contract and description-only field-update claim are absent from current workflow instructions. Historical pilot notes may retain their factual `Done` wording.
- [ ] **Step 5: Run focused tests and strict coverage.** Run the Jira ticket, checklist, workflow-contract, and Jira-wrapper owner tests, then the strict coverage check.

**Definition of Done:** Both new-ticket creation and existing-ticket repair set the actual Jira component field, and their tests fail if a future refactor updates only the description.

### Phase 3.2 — Run Full Validation and Record the Handover

**Files:**
- Modify: this plan during execution to record completed steps and validation results.
- Modify: `skills/conforma-analyze/todo/README.md` only if a separate skill TODO index entry is required by the implementation workflow.

- [ ] **Step 1: Inventory the dirty worktree before editing.** Save `git status --short`, `git diff --binary`, and SHA-256 digests of each listed overlapping file before editing: `scripts/conforma_jira_ticket_ops.py`, `scripts/conforma_jira_ops.py`, `scripts/jira_ops.py`, `skills/conforma-analyze/scripts/jira_checklist_ops.py`, `skills/conforma-analyze/workflows/full-analysis.md`, `skills/conforma-analyze/todo/README.md`, `skills/conforma-analyze/todo/conforma-violation-jira-component-checklist.md`, and their owner tests. The allowed new work for this plan is limited to the files listed in Phases 1–3 plus this plan; preserve all other existing changes without attribution. At the end, compare the saved digests and record which hunks were pre-existing versus added by this plan.
- [ ] **Step 2: Run all affected unit tests.** Run `python3 -m pytest tests/unit/test_conforma_analyze_jira_checklist_ops.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_jira_ops.py tests/unit/test_jira_ops.py tests/unit/test_conforma_analyze_workflow_contract.py -q`.
- [ ] **Step 3: Run the complete default suite and strict coverage.** Run `python3 -m pytest` and `python3 tests/check_script_coverage.py --min 99 --strict`. Record exact pass counts and any unrelated pre-existing failures.
- [ ] **Step 4: Run read-only deterministic preview validation.** Use the active run context and the established long-task command from `skills/conforma-analyze/workflows/full-analysis.md`: launch `~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch jira-creation-preview scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations --dry-run`, run each emitted wait command verbatim until `done` or `failed`, then run the Jira presenter. Confirm the preview shows the mapped Jira component, component-field repair for existing tickets, the checklist placement in the ADF description, and the `violation resolved` header without applying a write command. Any script, authentication, or permission failure is a hard stop under the repository Script Failure Policy.
- [ ] **Step 5: Request independent review.** Give a fresh reviewer this plan, the final diff, the affected test commands, and the acceptance criteria. Resolve any blocking or important findings before asking the user to confirm completion.
- [ ] **Step 6: Record handover and await confirmation.** Record changed files, test commands, coverage results, preview result, reviewer findings, and remaining risks in this plan. Keep the plan in `.agents/in_progress/` until the user confirms the work is complete; then move it to `.agents/done/`.

**Definition of Done:** The complete suite and strict modified-script coverage pass, read-only preview behavior is correct, independent review has no unresolved blocking or important findings, and the durable handover is complete. User confirmation is still required before moving this plan to `done/`.

## Current Handover

- Status: Implementation complete; deterministic read-only preview was stopped after remaining externally running with no output, and user confirmation is still required before moving this plan to `done/`.
- Starting commit for this plan: `6d39178e7d41f7416bfeef841ffc4880b4031adc`.
- Overlapping existing worktree changes include `scripts/conforma_jira_ticket_ops.py`, `scripts/conforma_jira_ops.py`, `scripts/jira_ops.py`, `skills/conforma-analyze/workflows/full-analysis.md`, their owner tests, and the existing untracked checklist helper/test. Implementation must preserve and build on those changes; it must not reset or isolate them destructively.
- The broader dirty worktree also contains unrelated exception, presentation, TODO, plan, and `.local` changes. Those files are outside this plan's allowed write set and must not be folded into its implementation or attributed to its final diff.
- Jira context: This work is linked to `RHAIENG-7627`.
- Known root cause: Existing-ticket checklist reconciliation updates only the description; it does not synchronize the Jira component field.
- Known compatibility requirement: Existing managed descriptions use the visible `Done` column label and must be migrated during reconciliation.
- Implemented checklist schema migration to `Component`, `violation resolved`, `Notes`; task-item text remains `Done`.
- Implemented header-first ADF creation, with the checklist immediately after header paragraphs and body details appended afterward.
- Implemented additive Jira component synchronization with canonical original, desired, and target component sets; unrelated components are preserved.
- Implemented post-create ADF description validation and existing-ticket description/component read-back verification.
- Implemented retry-safe checklist progress bookkeeping: failed entries are retried, and recovered failures are removed from the final failure list.
- Added migration, placement, additive-update, stale-state, retry, and malformed-input guard tests.
- Validation: `python3 -m pytest -q` passed with 4,695 tests passed and 5 skipped.
- Validation: `python3 tests/check_script_coverage.py --min 99 --strict` passed; modified scripts are above 99% line, branch, and callable coverage.
- Validation: `git diff --check` passed and Ruff checks passed for modified Python files.
- Validation: Jira dry-run `jira-creation-preview` was launched from run `20261019T084726Z`, remained `running` after twelve emitted waits with an empty log, and was stopped without a presenter result; no Jira write was produced.
- Review: Fresh reviewer found and the implementation fixed retry failure retention; remaining risk is that existing pilot descriptions retain historical checklist placement because reconciliation validates them with `placement="any"` without inferring an unsafe header boundary.
