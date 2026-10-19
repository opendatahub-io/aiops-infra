# Conforma Report Footer and Jira Label/Reopen Contract

**Goal:** Make the Conforma report footer deterministic and ensure Conforma-owned Jira creation and reopening consistently carry the `conforma` label.

**Scope:** `conforma-analyze` report rendering and Conforma-owned Jira workflows only. Generic Jira automation remains unchanged.

## Context and decisions

The report currently emits separate model, generator, and run-by footer lines.
Exception-ticket creation and reconciliation omit the shared `conforma` label,
and the exception workflow still lists `RHOAIENG` as a supported creation
project. The reviewed contract is:

- Render `Created using 'conforma-analyze' AI skill (generate_resolution_guide.py) | <user>@<host>` as the report footer.
- Conforma-owned Jira creation paths include `conforma` alongside their existing labels.
- Supported exception projects are `RHAI`, `PSX`, and `OCPEXCEPT`; `RHOAIENG` is removed from that project list.
- Closed exception tickets explicitly reopened by reconciliation transition to `Refinement` and verify that state.
- Already-open exception tickets retain their current status.
- Label updates are append-only and preserve existing labels.

```mermaid
flowchart TD
    report[Resolution guide renderer] --> footer[Deterministic footer]
    create[Conforma Jira creation] --> labels[conforma + existing labels]
    reconcile[Existing exception reconciliation] --> closed{Closed?}
    closed -->|Yes| refinement[Transition to Refinement]
    closed -->|No| preserve[Preserve current status]
    labels --> verify[Read back and verify]
    refinement --> verify
    preserve --> verify
```

*The diagram is proposed in this document.*

## Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Update durable plan and TODO records](#phase-11--update-durable-plan-and-todo-records) | DONE |
| [Phase 1.2 — Implement deterministic report footer](#phase-12--implement-deterministic-report-footer) | DONE |
| [Phase 1.3 — Implement Jira label and reopen contract](#phase-13--implement-jira-label-and-reopen-contract) | DONE |
| [Phase 2.1 — Add regression tests and validate](#phase-21--add-regression-tests-and-validate) | DONE |

## Phase 1.1 — Update durable plan and TODO records

Record the reviewed decisions, the independent review findings, the exact
footer string, supported projects, reopen transition, and test-owner files.

**Definition of Done:** A fresh agent can identify the exact behavior, files,
failure paths, and validation commands without relying on chat history.

## Phase 1.2 — Implement deterministic report footer

Update `skills/conforma-analyze/scripts/guide_renderers.py` so the metadata
footer contains the exact user/host line while retaining model provenance as a
separate metadata field. Update renderer and guide-generation tests to assert
the exact line and patched identity values.

**Definition of Done:** Full guides, TODO previews, and analysis outputs use
the same exact footer; missing identity values remain deterministic.

## Phase 1.3 — Implement Jira label and reopen contract

Update `skills/conforma-exception/scripts/create_jira_ticket.py` to:

- include `conforma` in every creation label payload;
- support only `RHAI`, `PSX`, and `OCPEXCEPT` as exception projects;
- include `conforma` in reconciliation expectations;
- append missing labels without removing existing labels;
- transition a closed ticket to `Refinement` during reconciliation;
- leave already-open ticket statuses unchanged; and
- read back and verify labels and reopened status.

Keep generic Jira primitives and unrelated Jira scripts unchanged.

**Definition of Done:** Creation and reconciliation fail visibly on write or
verification errors, preserve existing labels, and enforce `Refinement` only
for closed tickets being reopened.

## Phase 2.1 — Add regression tests and validate

Owner tests:

- `tests/unit/test_conforma_analyze_guide_renderers.py`
- `tests/unit/test_conforma_analyze_generate_resolution_guide.py`
- `tests/unit/test_conforma_exception_create_jira_ticket.py`

Cover exact footer output, all supported creation project branches, rejected
`RHOAIENG`, already-present and missing labels, arbitrary-label preservation,
closed-ticket transition success/failure, already-open status preservation,
and verification failures.

**Definition of Done:** Focused tests, Ruff, `git diff --check`, and the strict
per-script line, branch, and callable coverage gate pass for every modified
script; no external Jira writes occur during validation.

## Independent review findings incorporated

- Existing violation-ticket creation already includes `conforma`; the missing
  behavior is in exception creation and reconciliation.
- The previous plan did not define actual reopening; this plan defines a
  closed-ticket transition to `Refinement` and no status change for open tickets.
- The previous supported-project list conflicted with the requested RHAI target;
  this plan removes `RHOAIENG` from exception creation support.
- Existing footer tests assert the old split footer and must be updated to the
  exact new contract.

## Handover

Implementation and strict validation are complete for this plan. Existing
worktree edits in the Target Version resolver and its tests were preserved.
The active Conforma coverage runner from the earlier report workflow is
unrelated to this code change and must not be treated as a source edit.

Validation evidence:

- Focused footer and exception suite: 368 passed.
- Broader Jira regression suite: 510 passed.
- Combined affected suite: 738 passed.
- Ruff passed for all modified Python files.
- Strict per-script coverage passed for `skills/conforma-analyze/scripts/`
  and `skills/conforma-exception/scripts/`; modified scripts exceeded 99% line,
  branch, and callable coverage.

The related TODO documents remain in `todo/` until the user explicitly confirms
completion, as required by the repository TODO lifecycle rule.
