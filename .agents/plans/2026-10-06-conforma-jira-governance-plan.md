# Conforma Jira Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Execute this plan task-by-task with tests after each task and a fresh final review before merging. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make all Conforma Jira creation and repair flows security-safe, unassigned by default, and component-correct across eligible Jira projects.

**Architecture:** Shared Conforma Jira creation in `scripts/conforma_jira_ops.py` supplies the mandatory `Red Hat Employee` security level and `assignee: null`. Project-aware component normalization adds `DevOps` only for newly created tickets in `RHOAIENG`, `RHAII`, and `RHAIENG`, while preserving mapped components. The one-off repair targets `RHOAIENG-97588` through `RHOAIENG-97592`, with an explicit preview before any write. Existing Jira candidates that do not satisfy the Conforma-owned identity contract remain related tickets; the workflow creates its own ticket and adds a `Relates` link.

**Tech Stack:** Python, Jira Python client wrappers, existing Conforma context/release helpers, JSON/YAML run artifacts, pytest, coverage.py branch measurement, repository callable-coverage checks, Ruff, and `~/.conforma/bin/conforma_run.sh`.

**Spec:** User-approved requirements from the 2026-10-01–2026-10-06 Conforma Jira session and the attached implementation-review guide at `/home/wznoinsk/.codex/attachments/c3f28ab9-816f-490c-a979-f6e66a029723/Pasted text.txt`.

## Context and problem statement

Conforma Jira creation currently permits Jira/project defaults to assign tickets,
does not enforce the required security level, and does not consistently add the
cross-project ownership component. Existing tickets from current releases need a
bounded repair path. The repair must not sweep historical releases or write
before a deterministic, ticket-specific preview is confirmed.

The attached guide was reviewed against `AGENTS.md`, `ARCHITECTURE.md`,
`CONTRIBUTING.md`, the existing Conforma Jira scripts, and the established
release-data and Target Version helpers. Its applicable requirements are
incorporated below; unrelated AI-skill guidance is excluded.

```mermaid
flowchart TD
    caller[Conforma Jira caller] --> shared[Shared Conforma Jira primitive]
    shared --> security[Security: Red Hat Employee]
    shared --> unassigned[Assignee: null]
    shared --> project{Project eligible for DevOps?}
    project -->|RHOAIENG/RHAII/RHAIENG| devops[Add DevOps]
    project -->|PSX/OCPEXCEPT/other| mapped[Keep mapped components only]
    current[Dynamic current-release source] --> repair[Repair planner]
    live[Live Jira fields and Target Versions] --> repair
    repair --> preview[Per-ticket preview]
    preview --> confirm{Explicit confirmation}
    confirm -->|yes| verify[Apply and verify every field]
    confirm -->|no| stop[No Jira writes]
```

*The diagram is proposed in this document.*

## Global constraints

- Every Conforma-created Jira uses security level `Red Hat Employee`.
- If the security level cannot be set or verified, fail closed; never create a weaker ticket.
- Every Conforma-created Jira is unassigned by default; no component-owner assignment is automatic.
- Conforma exception Jira tickets are also unassigned; explicit assignee overrides are rejected.
- Add `DevOps` only for projects `RHOAIENG`, `RHAII`, and `RHAIENG`.
- Never add `DevOps` to projects where it does not exist, including `PSX` and `OCPEXCEPT`.
- Preserve mapped and pre-existing Jira components; normalize duplicates deterministically.
- The one-off repair targets only the five known tickets from this run; it does not discover or mutate historical Jira tickets.
- Add `DevOps` only to newly created Conforma tickets in eligible projects; do not add it merely because an existing ticket was discovered.
- A discovered ticket is reusable only when it satisfies the deterministic Conforma-owned title, labels, and description contract; otherwise create a new ticket and link the discovered ticket with `Relates`.
- Every Jira write is previewed, explicitly confirmed, set, and verified.
- Missing authentication, release data, Jira Target Version matches, security fields, or write verification are hard failures.
- Every modified script has its canonical owner test and exceeds 99% line, branch, and callable coverage.

## Phase checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Shared Conforma Jira defaults](#phase-11--shared-conforma-jira-defaults) | COMPLETE |
| [Phase 1.2 — Project-aware component normalization](#phase-12--project-aware-component-normalization) | COMPLETE |
| [Phase 2.1 — Creation and reconciliation enforcement](#phase-21--creation-and-reconciliation-enforcement) | COMPLETE |
| [Phase 2.2 — One-off known-ticket repair planner](#phase-22--one-off-known-ticket-repair-planner) | COMPLETE |
| [Phase 3.1 — Existing-ticket repair preview and write](#phase-31--existing-ticket-repair-preview-and-write) | COMPLETE |
| [Phase 3.2 — Documentation and workflow contracts](#phase-32--documentation-and-workflow-contracts) | COMPLETE |
| [Phase 4.1 — Full validation and handover](#phase-41--full-validation-and-handover) | BLOCKED: unrelated date-sensitive test |

## Review focus

1. Security failure before creation must leave no Jira ticket; test the fail-closed path in Phase 2.1.
2. A project outside the eligible set must never receive `DevOps`; test `PSX` and `OCPEXCEPT` in Phase 1.2.
3. A mapped component plus `DevOps` must be deduplicated and preserve existing unrelated components; test in Phase 1.2.
4. The one-off repair must affect exactly the five user-supplied ticket keys and no discovered historical ticket; test in Phase 2.2.
5. A repair must not write until its complete per-ticket preview is confirmed, and every write must verify security, assignee, and components; test in Phase 3.1.

## File map

- Modify: `scripts/conforma_jira_ops.py` — shared Conforma Jira creation defaults, project-aware component normalization, and fail-closed field helpers.
- Modify: `scripts/jira_ops.py` — expose Jira security fields in read results if required by verification.
- Modify: `scripts/conforma_jira_ticket_ops.py` — violation-ticket payloads, owned-ticket matching, related-ticket linking, one-off repair preview, and apply command.
- Modify: `skills/conforma-exception/scripts/create_jira_ticket.py` — use shared creation and reconciliation defaults; reject automatic assignee input.
- Modify: `tests/unit/test_conforma_jira_ops.py` — shared defaults and project-scope tests.
- Modify: `tests/unit/test_jira_ops.py` — security read-field tests.
- Modify: `tests/unit/test_conforma_jira_ticket_ops.py` — creation, repair, preview, release filtering, component, and fail-closed tests.
- Modify: `tests/unit/test_conforma_exception_create_jira_ticket.py` — exception creation remains unassigned and security-protected.
- Modify: `skills/conforma-analyze/todo/README.md` — index active security/triage work.
- Modify: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md` — record project-scoped DevOps and current-release repair decisions.
- Create: `skills/conforma-analyze/todo/conforma-jira-security-and-triage.md` — active implementation record.

## Phase 1.1 — Shared Conforma Jira defaults

**Definition of Done:** One tested shared creation primitive always includes
`security: {name: "Red Hat Employee"}` and `assignee: null`, and Jira read
helpers expose security for verification.

- [ ] Add tests for default security, null assignee, caller extra fields, and security readback.
- [ ] Implement shared defaults in `scripts/conforma_jira_ops.py` and security readback in `scripts/jira_ops.py`.
- [ ] Run the focused shared primitive and Jira tests.

## Phase 1.2 — Project-aware component normalization

**Definition of Done:** Component normalization adds `DevOps` only to
`RHOAIENG`, `RHAII`, and `RHAIENG`, preserves mapped/existing values, and is
covered for mapped, unmapped, duplicate, and non-eligible projects.

- [ ] Add tests for all eligible projects, `PSX`, `OCPEXCEPT`, duplicate `DevOps`, and existing unrelated components.
- [ ] Implement one shared normalization function with deterministic order and no hard-coded component additions outside the project rule.
- [ ] Run component-focused tests and Ruff.

## Phase 2.1 — Creation and reconciliation enforcement

**Definition of Done:** Violation and exception creation use the shared primitive;
all created tickets are unassigned and security-protected; explicit exception
assignee input is rejected; failed security writes prevent ticket creation.

- [ ] Add failing tests to both owner test files for payloads, explicit-assignee rejection, and fail-closed verification.
- [ ] Update both creation callers and component reconciliation to use shared defaults.
- [ ] Run both Conforma creation test files and the relevant Jira primitive tests.

## Phase 2.2 — One-off known-ticket repair planner

**Definition of Done:** The planner accepts exactly the five known ticket keys
from this run, reads each ticket, and produces structured security, assignee,
and component changes without discovering or mutating other releases.

- [ ] Add tests for exact key scoping, duplicate keys, read failures, and no-write behavior.
- [ ] Implement read-only repair planning from the explicit five-ticket key list.
- [ ] Run repair-planner tests with no live Jira writes.

## Phase 3.1 — Existing-ticket repair preview and write

**Definition of Done:** The five current-run tickets can be previewed with
current/target components, security, and assignee, then updated and verified
only after explicit confirmation; partial failures remain visible.

- [ ] Add tests for preview-only behavior, no-write-on-rejection, successful set-and-verify, read failure, update failure, and verification failure.
- [ ] Implement the targeted repair command and persisted result shape.
- [ ] Run the deterministic dry-run for `RHOAIENG-97588` through `RHOAIENG-97592` and present its complete output.
- [ ] After explicit confirmation, apply the repair and verify all five tickets.

## Phase 3.2 — Documentation and workflow contracts

**Definition of Done:** Conforma workflows document the defaults, project scope,
current-release boundary, and confirmation output, and contract tests prevent
regressions.

- [ ] Update the active TODO records and workflow contract assertions.
- [ ] Document that `PSX` and `OCPEXCEPT` do not receive `DevOps`.
- [ ] Ensure script help exposes the repair command and all parameters.

## Phase 4.1 — Full validation and handover

**Definition of Done:** Focused and full tests pass; every modified script meets
the repository’s >99% line, branch, and callable coverage gate; the plan and
TODO records contain complete handover details.

- [ ] Run focused tests, Ruff, `git diff --check`, and the strict script coverage gate.
- [ ] Run the repository default test suite.
- [ ] Record exact live repair results and remaining risks in the plan handover.
- [ ] Move completed TODO records to `done/` and update both README indexes only after validation and user confirmation.

## Handover

Implementation and live repair are complete. Focused validation passed with
462 tests; Ruff and `git diff --check` passed. The repository-wide strict
coverage command reached the full suite but failed one unrelated test:
`tests/unit/test_conforma_exception_list_exceptions.py::TestRenderReport::test_groups_expired_soon_and_future_entries`,
which expects a fixed `2026-10-01` expiry boundary while the current date is
`2026-10-06`. No Conforma Jira implementation test failed.

Live repair applied and verified `RHOAIENG-97588` through `RHOAIENG-97592`:
all five are unassigned, have `Red Hat Employee` security, and have the
project-scoped `DevOps` component while preserving mapped components.
