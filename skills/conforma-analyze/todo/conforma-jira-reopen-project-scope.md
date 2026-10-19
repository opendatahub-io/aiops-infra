# Conforma Jira reopen project scope

Status: **IMPLEMENTED — AWAITING USER CONFIRMATION**

Plan: [Conforma Jira Reopen Project Scope Implementation Plan](../../../.agents/plans/2026-10-13-conforma-jira-reopen-project-scope-plan.md)

Jira: [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190)

## Requirement

Closed PSX and OCPEXCEPT tickets must never be reopened by the Conforma
exception workflow. Only a closed RHAI ticket may transition to `Refinement`.
Open tickets in every supported project preserve their current status, and
PSX/OCPEXCEPT retain all of their existing workflow details. Every ticket
created by this workflow and every successfully reopened ticket must carry the
`conforma` label alongside its existing labels.

The implementation now uses an RHAI-only transition gate with a verified,
append-only label prerequisite, fail-closed project/status validation, and
final verification. Separate project regression tests make the prohibition
explicit. The ordinary Conforma violation creator also fails closed on
malformed creation, transition, ticket-key, and verification results.

For this item, “every ticket” means every ticket created by either in-scope
Conforma creator and every ticket successfully reopened by `conforma-exception`.
The ordinary Conforma violation creator already supplies and verifies
`conforma`; it is regression-tested and changed only if that contract is
demonstrated to be incomplete.

## Project/status contract

| Project | Closed status | Open status | Transition permitted |
|---|---|---|---|
| `RHAI` | transition to `Refinement` and verify | preserve current status | only when closed and project/label gates pass |
| `PSX` | no transition or status mutation | no transition or status mutation | never |
| `OCPEXCEPT` | no transition or status mutation | no transition or status mutation | never |

The label contract is independent of project status: creation payloads for all
three supported projects include `conforma`; reconciliation appends missing
`conforma` without removing unrelated labels; and a closed RHAI ticket must not
be transitioned if that label repair fails or cannot be verified.

```mermaid
flowchart TD
    T[Existing Jira ticket] --> P{Project and status valid?}
    P -->|No| F[Fail closed; no mutation]
    P -->|RHAI| L{conforma verified?}
    L -->|No| F
    L -->|Yes and closed| R[Transition to Refinement]
    L -->|Yes and open| O[Preserve status]
    P -->|PSX| X[Never transition]
    P -->|OCPEXCEPT| Y[Never transition]
    R --> V[Verify]
    O --> V
    X --> V
    Y --> V
```

*The diagram is proposed in the linked implementation plan.*

## Work checklist

- [x] Add separate PSX and OCPEXCEPT tests for `Closed`, `Done`, `Canceled`,
  and `Cancelled`, asserting `jira_ops.transition_issue` is never called and
  no `reopen` operation is emitted.
- [x] Add open-status cases for PSX and OCPEXCEPT plus missing, empty, and
  non-dictionary status cases for RHAI.
- [x] Preserve closed-RHAI success/failure and open-RHAI status tests.
- [x] Assert all supported creation projects include `conforma` in their
  initial label payload.
- [x] Regression-test the ordinary Conforma creator's create/update label
  contract and final verification.
- [x] Assert missing-label repair preserves unrelated labels and blocks a
  closed RHAI reopen when label enforcement fails.
- [x] Assert label repair performs a successful read-back before a RHAI
  transition; a write that cannot be verified must block reopening.
- [x] Assert creation is not reported as successful when final label
  verification fails or is ambiguous.
- [x] Define and test creation failure for a missing ticket key, missing or
  false final verification, and a verified successful creation; only the last
  returns `status == "created"`.
- [x] Assert a Jira project mismatch and malformed status return structured
  fail-closed results before any mutation.
- [x] Validate `fields.project.key` for all supported projects, including
  missing, non-dictionary, missing-key, and mismatch responses.
- [x] Cover all configured closed-status names for RHAI as well as PSX and
  OCPEXCEPT.
- [x] Assert implicit `create_exception.py` violation-report, remediation, and
  approval calls use `RHAI`; retain `RHOAIENG` only as historical/link context.
- [x] Add Jira-read failure and no-write assertions for status-preservation
  cases.
- [x] Change `skills/conforma-exception/scripts/create_jira_ticket.py` only if
  the tests demonstrate that the existing `project == "RHAI"` gate is
  insufficient.
- [x] Run the owner suite, affected Jira regression suite, Ruff, diff checks,
  and strict per-script coverage above 99% for lines, branches, and callables.
- [x] Record the handover and keep this item in `todo/` until the user confirms
  completion.

## Definition of Done

- No test path for PSX or OCPEXCEPT invokes `jira_ops.transition_issue`, even
  when the Jira status is `Closed`, `Done`, `Canceled`, or `Cancelled`.
- Closed RHAI still transitions only to `Refinement` and verifies it.
- Open RHAI, PSX, and OCPEXCEPT statuses remain unchanged.
- Existing labels, descriptions, links, components, watchers, and
  project-specific workflow details remain handled by the existing
  reconciliation logic; the status guarantee specifically means no
  `transition_issue`, no `reopen` operation, and no status mutation for PSX or
  OCPEXCEPT.
- The `conforma` label is mandatory on all supported creation payloads and on
  every successfully reopened ticket; label repair is append-only, read-back
  verified, and must complete before RHAI reopening. A failed or ambiguous
  final verification is not a successful creation or reopen.
- The ordinary Conforma creator is part of the acceptance scope; its existing
  `conforma` behavior must remain covered even if no implementation change is
  required.
- The Jira project returned by the API must match the requested supported
  project before reconciliation mutates anything. Missing or malformed status
  data fails closed with the workflow's structured result.
- Reconciliation validates project and status before label, link, description,
  component, watcher, or authorized-party writes. A valid open status such as
  `{"name": "In Progress"}` may preserve normal reconciliation behavior, but
  malformed status data returns `status == "failed"` without mutation.
- A successful reopen requires both a successful transition result and final
  verification of `conforma` and `Refinement`; a later read-back does not
  rescue a failed transition.
- Ownership-marker, canonical-identity, and Target Version eligibility for
  RHAI reopening remain governed by the broader identity TODO and are not
  implemented by this item.
- All modified scripts exceed 99% line, branch, and callable coverage.
- A fresh independent reviewer has checked the plan and its handover.

## Handover

Implementation handover: the approved plan was implemented. Review findings
were addressed by hardening both creators, moving exception final verification
after component/watcher mutations, making malformed labels, links, component
operations, and verification results fail closed, filtering Target Version
candidates to canonical RHOAI release notation, and verifying component state
even when the expected set is empty. Validation passed with 4585 tests and 5
skips, plus 569 affected Jira tests, Ruff, diff checks, and strict coverage
gates above 99% for the modified script scopes. The worktree also retains the
earlier deterministic footer and Target Version changes. A final independent
review found no product-code findings. Keep this document in `todo/` until the
user explicitly confirms completion; then move it to the adjacent `done/`
directory and update both indexes.
