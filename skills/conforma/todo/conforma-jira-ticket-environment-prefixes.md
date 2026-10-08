# Distinguish production and stage Conforma Jira tickets

## Goal

When the Conforma workflow creates a Jira ticket, make the report-run
environment visible in the ticket summary:

- Production report runs: prefix the summary with `[prod]`.
- Stage or release-candidate report runs: prefix the summary with `[stage/rc]`.
- Stage or release-candidate tickets always use Critical priority, never
  Blocker priority.

The existing summary content and ticket creation behavior should remain
unchanged apart from this prefix.

## Implementation requirements

- Identify the production versus stage or release-candidate environment from
  the authoritative Conforma report-run context already available to the
  workflow.
- Apply the prefix before passing the summary to the Jira creation primitive.
- Set stage or release-candidate Jira tickets to Critical priority explicitly;
  do not inherit or pass through Blocker priority for those tickets.
- Keep environment classification deterministic and explicit; do not infer the
  environment from arbitrary ticket text or placeholder data.
- Preserve the existing behavior for report runs that are not eligible for
  Jira ticket creation.
- If an unsupported or ambiguous environment reaches ticket creation, fail with
  a structured remediation message rather than creating an unclassified ticket.

## Tests and acceptance criteria

- A production report run creates a ticket whose summary starts with
  `[prod] `.
- A stage or release-candidate report run creates a ticket whose summary starts
  with `[stage/rc] `.
- A stage or release-candidate ticket is created with Critical priority and is
  never created with Blocker priority.
- The original summary remains intact after the prefix.
- Unsupported or ambiguous environment input follows the documented error
  path and does not call Jira ticket creation.
- Existing ticket reconciliation and duplicate-detection behavior continues to
  use the resulting prefixed summary consistently.
- Add or update the conventionally derived unit tests for every modified
  script, including success, fallback, and error-handler branches, and satisfy
  the repository coverage gate.

## Scope notes

This item covers Conforma-created Jira tickets only. It does not rename
existing tickets or change tickets created outside the Conforma workflow.
