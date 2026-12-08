# Conforma Jira Creation Hardening

## Context and problem statement

The `rhoai-3.6` Conforma analysis created three Jira tickets successfully, but one grouped ticket was rejected because its generated Jira summary exceeded Jira's 255-character limit. The same run also reported failures while creating related-ticket links because the Jira instance does not support the hardcoded link type `Relates`.

All remediation must be deterministic and script-owned. The dry run, persisted preview, confirmed write, result status, and report rendering must derive from the same validated data; the agent must not shorten summaries, choose link types, or reinterpret failures manually.

This plan changes the existing Jira creation flow only. It preserves the complete component and violation detail in the Jira description and keeps successful ticket creation distinct from secondary link warnings.

## Progress checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Confirm current behavior and interfaces](#phase-11--confirm-current-behavior-and-interfaces) | DONE |
| [Phase 1.2 — Define deterministic summary policy](#phase-12--define-deterministic-summary-policy) | DONE |
| [Phase 1.3 — Define deterministic link policy](#phase-13--define-deterministic-link-policy) | DONE |
| [Phase 2.1 — Implement summary compaction and validation](#phase-21--implement-summary-compaction-and-validation) | DONE |
| [Phase 2.2 — Implement link-type discovery and warning semantics](#phase-22--implement-link-type-discovery-and-warning-semantics) | DONE |
| [Phase 2.3 — Update dry-run and persisted preview contracts](#phase-23--update-dry-run-and-persisted-preview-contracts) | DONE |
| [Phase 3.1 — Add unit and integration-level script tests](#phase-31--add-unit-and-integration-level-script-tests) | DONE |
| [Phase 3.2 — Re-run the failed Jira group safely](#phase-32--re-run-the-failed-jira-group-safely) | TODO — requires explicit rerun authorization |
| [Phase 3.3 — Run phase validation and handover review](#phase-33--run-phase-validation-and-handover-review) | DONE |

## Proposed flow

The diagram is proposed in this document; the implementation must make the script outputs and persisted context the authoritative path.

```mermaid
flowchart TD
    A[Coverage results] --> B[Build Jira creation groups]
    B --> C[Build compact deterministic summary]
    C --> D{Summary <= 255 characters?}
    D -- No --> E[Compact components/details deterministically]
    E --> D
    D -- Yes --> F[Persist exact preview]
    F --> G[User confirms preview]
    G --> H[Resolve supported Jira link type]
    H --> I[Create Jira ticket]
    I --> J{Related links succeed?}
    J -- Yes --> K[created]
    J -- No --> L[created_with_link_warnings]
    K --> M[Persist structured result]
    L --> M
    M --> N[Render report from persisted result]
```

## Scope and non-goals

In scope:

- Jira summary length enforcement and deterministic compaction.
- Jira issue-link type discovery or deterministic configuration using Jira metadata.
- Separate result statuses for ticket creation and related-link warnings.
- Dry-run, preview fingerprint, confirmed write, renderer, and test updates required by those changes.
- Safe retry of the failed `sbom_spdx.allowed_package_sources` group.

Out of scope:

- Changing Conforma violation grouping rules unless required to make the summary policy correct.
- Changing Jira project, issue type, priority, component ownership, labels, or descriptions unrelated to these failures.
- Manually creating the missing Jira ticket outside the deterministic script.
- Submitting the resolution guide to GitHub.

## Phase 1 — Confirm the design

### Phase 1.1 — Confirm current behavior and interfaces

Inspect the current, possibly modified worktree before implementation. Reconcile the existing edits in `scripts/conforma_jira_ticket_ops.py`, `scripts/jira_ops.py`, `tests/unit/test_conforma_jira_ticket_ops.py`, and related renderer/workflow tests. Confirm the current preview schema, `context.yaml` persistence, retry behavior, and report consumption paths.

Record any discrepancy between this plan and the current implementation in the handover section before coding.

Definition of Done:

- Current summary construction, Jira creation, link creation, preview validation, and rendering entry points are named in the handover.
- Existing user changes are preserved and no unrelated files are modified.
- The expected test owner files are identified.
- No implementation starts until the deterministic policies in steps 1.2 and 1.3 are settled.

### Phase 1.2 — Define deterministic summary policy

Implement one pure summary policy with these rules:

1. Build the preferred human-readable summary from the violation rule, semantic detail, and components.
2. If it is at most 255 characters, use it unchanged.
3. If it exceeds 255 characters, retain the rule and semantic identity, include the first deterministic component, and append a deterministic count such as `(+9 components)`.
4. If that is still too long, shorten only the component display using deterministic left-to-right truncation with an explicit ellipsis/count marker.
5. If no valid summary can fit, fail the dry run with a structured error; never silently truncate the rule identity.
6. Preserve every original component, URL, and violation detail in the description and labels.

The same helper must be used by proposal generation, managed-ticket matching, prefilled URLs, creation, and report rendering. The preview must persist the final summary and its compaction metadata.

Definition of Done:

- The policy is expressed in script code, not prose-only behavior.
- The output is stable for the same inputs and never exceeds 255 characters.
- The original detail remains available in the description.
- Boundary and impossible-input behavior is specified for tests.

### Phase 1.3 — Define deterministic link policy

Use Jira metadata to discover available issue-link types through the existing Jira client primitives, preferring a supported inward/outward relationship that represents a related ticket. Do not hardcode an unsupported display name.

Persist the selected link type in the run result. If no suitable link type is available, create the Jira ticket and emit a structured non-blocking link warning. A Jira create failure remains a ticket-creation failure. A link warning must not erase the created issue key.

Definition of Done:

- Link type selection is script-owned and testable with mocked Jira metadata.
- Link creation failure is distinguishable from ticket creation failure.
- The result contract identifies created tickets, link warnings, terminal failures, and uncertain outcomes separately.

## Phase 2 — Implement the deterministic behavior

### Phase 2.1 — Implement summary compaction and validation

Modify the existing Jira ticket operations script in the smallest focused boundary. Add pure helpers for summary construction, compaction, length validation, and compaction metadata. Update all consumers that currently call `build_ticket_summary` so matching remains consistent with newly compacted summaries.

Add structured dry-run errors for invalid or unrepresentable summaries. Do not allow a preview containing an overlong summary to reach the confirmation question or write path.

Definition of Done:

- The failed grouped `sbom_spdx.allowed_package_sources` summary produces a valid deterministic summary.
- Preview and confirmed creation use byte-for-byte-equivalent summary fields.
- The complete description still contains all 10 components and package details from the failed group.
- Modified script coverage exceeds 99% for lines, branches, and callables.

### Phase 2.2 — Implement link-type discovery and warning semantics

Extend `scripts/jira_ops.py` only if the generic Jira primitive is the correct boundary; otherwise keep Conforma-specific selection in `scripts/conforma_jira_ticket_ops.py`. Add a read-only metadata lookup and a deterministic selector. Update the creation result assembly so related-link failures become structured warnings attached to the created ticket.

Ensure retries apply to ticket creation independently from optional link operations. Never retry a known unsupported link type as if ticket creation had failed.

Definition of Done:

- Supported link metadata is discovered without shelling out to an external Jira command.
- A created ticket remains successful when only link creation fails.
- Authentication, permission, malformed-response, and create failures remain explicit terminal or uncertain results according to their existing contract.
- Modified scripts exceed 99% line, branch, and callable coverage.

### Phase 2.3 — Update dry-run and persisted preview contracts

Update preview serialization, fingerprints, presenters, and resolution-guide consumers so the exact compact summary, link policy, and warning semantics are visible in deterministic output. Preserve compatibility only where the current persisted preview contract requires it; do not add an untested compatibility shim.

Definition of Done:

- A dry run displays the exact summary that the confirmed write will submit.
- The persisted preview includes compaction and link-selection metadata.
- A stale or altered preview is rejected before any Jira write.
- The generated report distinguishes created tickets, link warnings, and uncreated proposals.

## Phase 3 — Validate and retry

### Phase 3.1 — Add unit and integration-level script tests

Extend the conventionally derived owner tests:

- `tests/unit/test_conforma_jira_ticket_ops.py`
- `tests/unit/test_jira_ops.py` if the generic Jira primitive changes
- Any existing presenter or guide-renderer owner tests affected by the result contract

Cover at minimum:

- summary lengths 254, 255, and 256 characters;
- multiple long components and long semantic details;
- deterministic repeated compaction;
- preservation of full descriptions and labels;
- preview rejection for overlong summaries;
- discovery of each supported link type and no-supported-type fallback;
- link failure after successful creation;
- create failure before link processing;
- retry and persisted progress behavior;
- report rendering for created tickets with warnings.

Run focused tests after each implementation step and the complete default suite at phase completion. Use the repository’s dynamic coverage checker; do not add coverage pragmas for executable branches.

Definition of Done:

- Every modified script has its derived owner test file.
- Lines, branches, and callables each exceed 99% for every modified script.
- All distinct success, fallback, and error paths are covered.

### Phase 3.2 — Re-run the failed Jira group safely

Run a fresh deterministic dry run against the active Conforma context. Confirm that:

- the failed group receives a valid compact summary;
- all original component and package details remain in the description;
- the selected link type is supported or the warning path is explicit;
- the preview fingerprint is persisted.

Only after the preview is rendered should the confirmed write be run. Verify the resulting Jira key and structured link warnings through the script output and persisted `jira_sync.json`. Do not manually construct a Jira request.

Definition of Done:

- The previously failed group is either created or has a deterministic, actionable terminal error.
- No duplicate ticket is created for the three already-created groups.
- The final result distinguishes ticket creation from related-link status.

### Phase 3.3 — Run phase validation and handover review

Run focused tests, the full test suite, dynamic script coverage, linting applicable to changed files, and repository safety checks. Review the diff for accidental changes to existing user work. Update this plan’s handover with commands, results, created ticket keys, and remaining risks.

Definition of Done:

- All required tests and coverage gates pass.
- The handover is complete enough for a fresh agent to continue without chat history.
- No report submission or external publication occurs without a separate explicit confirmation.

## Handover

### Current state

- Plan created; implementation has not started.
- The worktree already contains user changes in the Jira operations script, related Conforma analysis scripts, and tests. Preserve and review those changes before editing.
- The `rhoai-3.6` run created `RHOAIENG-99348`, `RHOAIENG-99349`, and `RHOAIENG-99350`; one grouped creation failed because the summary exceeded Jira’s 255-character limit.

### Implementation updates

- Phase 1.1: completed; current interfaces and existing worktree changes were reviewed before editing.
- Phase 1.2: completed; summaries retain the preferred form when valid and compact deterministically to 255 characters otherwise.
- Phase 1.3: completed; link types are discovered from Jira metadata with deterministic preference and explicit warning fallback.
- Phase 2.1: completed; `build_ticket_summary`, create fields, prefilled URLs, reconciliation, and confirmed writes use the same semantic details and bounded summary. Compaction metadata and structured summary errors are persisted/emitted.
- Phase 2.2: completed; related-link failures are recorded as warnings, supported link types are discovered, and successful creation with link warnings has a distinct status.
- Phase 2.3: completed; structured result output records summary compaction, selected link type, link warnings, and guide rendering exposes those warnings.
- Phase 3.1: completed; focused tests cover summary boundaries, compaction, description preservation, link discovery, warning fallback, preview validation, structured CLI errors, and shared Jira metadata access.
- Phase 3.2: not run; the failed Jira group has not been recreated externally.
- Phase 3.3: completed; focused tests, full suite, and strict coverage gate pass.

### Validation record

- Tests: `python3 -m pytest -q tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py` — 321 passed across the two owner suites during focused validation; final full run included these tests.
- Full suite: `python3 -m pytest` — 4397 passed, 5 skipped.
- Coverage: `python3 tests/check_script_coverage.py --min 99 --strict` — all scripts passed; modified `conforma_jira_ticket_ops.py` reached 100% line, branch, and callable coverage in its focused run.
- External writes: no new Jira ticket was created during implementation; the prior run’s three created tickets remain unchanged.
- Independent review: initial review findings were fixed; final review found no critical issues and confirmed the planned behavior. The reviewer noted only pre-merge worktree hygiene as a minor concern.

### Open decisions for implementation

- Confirm the Jira metadata relationship to prefer when multiple supported link types are available; the implementation should select by deterministic priority and fail clearly if none qualify.
- Confirm whether the compact summary should use `(+N components)` or an equivalent stable marker, provided the final rule identity and length guarantee remain unchanged.

### Implementation files changed

- `scripts/conforma_jira_ticket_ops.py`
- `scripts/jira_ops.py`
- `tests/unit/test_conforma_jira_ticket_ops.py`
- `tests/unit/test_jira_ops.py`
