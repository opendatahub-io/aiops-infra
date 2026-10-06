# Conforma Jira violation identity and reopening

Status: **PLAN READY — AWAITING IMPLEMENTATION**

Plan: [`.agents/plans/2026-09-30-conforma-jira-violation-identity-plan.md`](../../../.agents/plans/2026-09-30-conforma-jira-violation-identity-plan.md)

Jira: [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190)

## Approved decisions

- Mapped Konflux components sharing one Jira component may share one ticket.
- Every unmapped Konflux component gets its own ticket.
- Canonical labels omit the release and use the mapped Jira component, or the
  version-stripped Konflux component when unmapped.
- Existing C14 Jira discovery passes remain; exact canonical-label discovery is
  added before them.
- Created tickets populate Jira `Target Version`, not `Affected Version`.
- Jira versions are resolved dynamically and equivalent release spellings are
  recognized; creation writes only the numeric-starting Jira notation.
- A closed ticket is reopened only when canonical label and Target Version
  match exactly.
- `DevOps` is appended to Jira components for every created or adopted
  Conforma violation ticket. Existing components and labels are never removed,
  replaced, or modified.
- The automatic `DevOps` component is limited to `RHOAIENG`, `RHAII`, and
  `RHAIENG`; projects such as `PSX` and `OCPEXCEPT` do not receive it.
- Current-release repair is dynamically scoped from supported release data and
  live Jira Target Version values; historical releases are excluded.
- Text-only matches remain related evidence and do not independently reopen a
  ticket.

## Scope

- Canonical label and group identity.
- Dynamic Jira Target Version resolution.
- Exact-label plus existing C14 discovery.
- Exact-version closed-ticket reopening.
- Append-only, project-scoped `DevOps` and canonical-label repair.
- Confirmation previews, guide rendering, workflow documentation, and tests.

## Validation record

No implementation has started. A live read-only Jira discovery attempt was
interrupted after no output was produced for 90 seconds; its result must not be
treated as a completed inventory. Retry only through the deterministic Jira
workflow after connectivity/authentication is fixed.

## Completion rule

Keep this document in `todo/` until implementation, strict validation, and the
user's explicit completion confirmation are complete. Then move it to the
adjacent `done/` directory and index the completed record.
