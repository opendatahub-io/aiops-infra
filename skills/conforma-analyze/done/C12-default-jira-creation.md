# C12 — Enable Jira ticket creation by default

Status: **DONE**

Plan: [`.agents/in_progress/2026-09-30-conforma-analyze-default-jira-creation-plan.md`](../../../.agents/in_progress/2026-09-30-conforma-analyze-default-jira-creation-plan.md)

Depends on: C14 — robust broad discovery and matching of existing Jira tickets

## Delivered behavior

- The standard workflow runs a read-only Jira dry-run first and persists the
  complete preview in `context.yaml` with status
  `jira_creation_pending_confirmation`.
- The command output lists every proposed Jira ticket before emitting the
  confirmation question, including summary, Jira component, Konflux
  components, and pre-filled Create URL.
- A confirmed run consumes the exact persisted, payload-fingerprinted preview
  and writes `jira_sync.json` only after ticket creation begins.
- Creation is limited to new Jira tickets. Existing-ticket label updates,
  extensions, and related-ticket links remain separate operations.
- Every source violation and uncovered Jira-component group is represented,
  including fully covered, skipped, created, failed, and uncertain outcomes.
- Each independent group has at most three total creation attempts. Ambiguous
  responses are reconciled deterministically before retrying; authentication
  and permission failures stop the write phase.
- Context and resolution-guide rendering show pending, created, skipped,
  failed, and uncertain Jira outcomes.

## Validation

- `python3 -m pytest -q` — 4,223 passed, 5 skipped.
- `python3 tests/check_test_coverage.py --all-conforma` — passed.
- `python3 tests/check_script_coverage.py --strict` — passed; modified
  Conforma scripts satisfy the repository line, branch, and callable gates.
- `git diff --check` — passed.

## Review handover

The implementation was independently reviewed in fresh context. The review
gaps were addressed with payload fingerprint validation, known-ticket
preservation for uncertain verification, missing-credential authentication
hard stops, current failed-result guide rendering, and focused coverage tests.
