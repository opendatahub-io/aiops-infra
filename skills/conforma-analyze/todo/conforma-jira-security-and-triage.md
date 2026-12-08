# Conforma Jira security, triage, and project-scoped ownership

Status: **IMPLEMENTED — FULL REPOSITORY VALIDATION BLOCKED BY UNRELATED TEST**

Plan: [`.agents/in_progress/2026-10-06-conforma-jira-governance-plan.md`](../../../.agents/in_progress/2026-10-06-conforma-jira-governance-plan.md)

## Approved requirements

- Every Conforma-created Jira uses the `Red Hat Employee` security level.
- Jira creation fails closed when that security level cannot be set or verified.
- Conforma-created Jira tickets are unassigned until Engineering triage.
- Conforma exception Jira tickets are not assigned automatically.
- `DevOps` is added only to newly created tickets in `RHOAIENG`, `RHAII`, and
  `RHAIENG`; discovering an existing ticket does not mutate it.
- `PSX` and `OCPEXCEPT` must not receive the `DevOps` component.
- The one-off repair is limited to the five ticket keys from the current run;
  it does not discover or mutate historical tickets.
- Existing Jira candidates that do not satisfy our deterministic title, labels,
  and description contract are related evidence, not owned tickets. The skill
  creates its own ticket and adds a `Relates` link to the found Jira.
- Existing current-run tickets receive a preview before security, assignee, or
  component changes are applied.

## Completion rule

Implementation, focused validation, Ruff, and the live repair confirmation are
complete. The repository-wide strict validation is not yet complete because an
unrelated date-sensitive exception-report test fails on the current date; keep
this record active until that repository validation issue is resolved, then
move it to `done/` and index it there.
