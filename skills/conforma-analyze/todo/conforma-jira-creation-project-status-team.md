# Create Conforma Jira tickets in RHAI with Refinement status and Rakesh's Team+

Status: **IN PROGRESS — PHASES 1 AND 2 IMPLEMENTATION**

Jira: [RHAIENG-7627 — Show released versions by default in ORG Pulse](https://redhat.atlassian.net/browse/RHAIENG-7627)

Plan: [`.agents/in_progress/2026-10-08-conforma-analyze-rhai-jira-creation-plan.md`](../../../.agents/in_progress/2026-10-08-conforma-analyze-rhai-jira-creation-plan.md)

## Confirmed Decisions

- Keep the authoritative plan in `.agents/in_progress/` while implementation is active.
- If creation succeeds but status or team verification fails, preserve the created Jira key as uncertain for reconciliation and never create a duplicate.
- Always set the Jira Team field to `Rakesh's Team+`; component catalog ownership remains descriptive context only.
- Preserve the discovered Konflux-component-to-Jira-component mapping in the Jira Components field; the fixed Team value must not replace it.

## Requirements

- Newly created Conforma violation tickets use project `RHAI`.
- Jira discovery and coverage continue to include `RHOAIENG`.
- Newly created tickets finish in status `Refinement`.
- Newly created tickets have team `Rakesh's Team+`, using the exact RHAI field representation confirmed from Jira metadata or `RHAI-6499`.
- The Jira Components field remains based on the discovered Konflux-component-to-Jira-component mapping, including multiple mapped components and the existing unmapped-component behavior.

## Checklist

- [x] Separate creation-project configuration from discovery/coverage configuration.
- [x] Update target-version resolution and prefilled create URLs for `RHAI`.
- [x] Add and verify the RHAI team field without changing the discovered Jira Components field.
- [x] Transition and verify new tickets as `Refinement`.
- [x] Preserve existing confirmation, retry, ambiguity, and no-duplicate behavior.
- [x] Add focused tests for the implementation slice.
- [ ] Validate the documented workflow and archive this record under `done/`.

## Implementation Phases

### Phase 1 — Configuration and preserved query scope

Files: `scripts/conforma_jira_ticket_ops.py`, `scripts/conforma_jira_ops.py`, `scripts/conforma_constants.py` only if required, and their conventionally derived tests.

- Creation payloads, target-version lookup, component normalization, and prefilled URLs use `RHAI`.
- Discovery and coverage retain `conforma_constants.CONFORMA_DISCOVERY_PROJECTS`, including `RHOAIENG`.
- Required tests cover both a new `RHAI` create and an existing `RHOAIENG` discovery/coverage match.

Definition of Done: focused tests pass and all modified scripts exceed 99% line, branch, and callable coverage.

### Phase 2 — Team and status post-create contract

Files: `scripts/conforma_jira_ticket_ops.py`, with `tests/unit/test_conforma_jira_ticket_ops.py`; inspect Jira metadata for `RHAI` and compare [RHAI-6499](https://redhat.atlassian.net/browse/RHAI-6499) before selecting the team custom-field identifier.

- Set the exact RHAI Team field to `Rakesh's Team+` on every newly created ticket, independent of catalog-derived ownership text.
- Keep the Jira Components field from the existing Konflux-component-to-Jira-component discovery and normalization path.
- Transition every newly created ticket to `Refinement` and read back the final status and team.
- If creation succeeds but transition or verification fails, preserve the created key as uncertain, stop duplicate creation, and expose deterministic reconciliation details.

Before implementation, record these live RHAI metadata values here: project ID, Task issue-type ID, Team custom-field ID, exact Team value shape, `Refinement` transition name or ID, and required Jira permissions.

Live metadata confirmed on 2026-10-08:

- Project ID: `14071` (`RHAI`).
- Task issue-type ID: `10014`.
- Team field: `customfield_10001` (`Team`).
- Team value: `{ "id": "f83ff8e4-68bf-4ad3-8450-c0b1abcad7fb" }`, displayed by Jira as `RHAI Rakesh's Team+`.
- Reference issue: `RHAI-6499` is a `Task` in `Refinement`.
- `Refinement` transition: name `Refinement`, ID `3`.
- Create/update permissions remain to be confirmed by mocked transition tests and the first authorized dry-run/create workflow.

The persisted result contract is:

- Successful result: `created.key`, `created.team_ok`, `created.status_ok`, `created.observed_team`, `created.observed_status`, and `related_links`.
- Uncertain result: created key, attempt count, observed Team/status values, `verification_error`, and an explicit reconciliation marker; it must not be eligible for duplicate creation.
- The dry-run preview and confirmation display must show project, issue type, Team field/value, target version, and intended status.

Definition of Done: success, missing/different team, unavailable transition, transition error, wrong final status, retry, ambiguity, and no-duplicate paths are tested and pass the strict coverage gate.

### Phase 3 — Documentation and validation

Files: `skills/conforma-analyze/workflows/full-analysis.md`, `skills/conforma-analyze/SKILL.md` only if it names old behavior, this TODO, and the TODO index.

- Document `RHAI` creation, `RHOAIENG` query/coverage retention, `Refinement`, `Rakesh's Team+`, and uncertain-result handling.
- Run `python3 -m pytest`, `python3 tests/check_test_coverage.py --all-conforma`, `python3 tests/check_script_coverage.py --strict`, `python3 tests/check_path_references.py`, and `python3 tests/check_workflow_determinism.py`.
- Run a confirmed-gated live dry run without creating Jira tickets.
- Keep this file in `todo/` until user confirmation; then move it to `done/` and update both indexes.

Definition of Done: validation evidence, exact field identifier, changed files, risks, and unresolved Jira permission issues are recorded below.

Existing-ticket relationship links remain allowed under the current workflow; existing ticket fields, labels, status, Team, and descriptions must not be changed.

## Phase Handover

The implementation phases, exact files, test expectations, Mermaid flow, review focus, and failure policy are maintained in the linked plan. During execution, record each phase's commands, results, changed files, coverage output, live Jira field identifier, and unresolved risks here so a new agent can resume without relying on chat history.

## Validation record

To be completed after implementation with the exact Jira field identifier, test commands, results, and any live Jira permission limitations. This record stays in `todo/` until the user confirms completion; only then may it move to `done/`.

## Current Progress Handover

- Code changed: `scripts/conforma_jira_ticket_ops.py`, `scripts/jira_ops.py`.
- Tests changed: `tests/unit/test_conforma_jira_ticket_ops.py`, `tests/unit/test_jira_ops.py`.
- Focused validation: `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py -q` — 327 passed.
- Remaining validation: full suite, strict script ownership/coverage, path references, workflow determinism, and documentation updates.
- Known unrelated runtime state: `.local/` remains untracked and was not included in the plan commit.
