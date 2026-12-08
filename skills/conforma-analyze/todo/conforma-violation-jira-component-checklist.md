# Add a component checklist to Conforma violation Jira descriptions

Status: **IMPLEMENTATION COMPLETE — FULL VALIDATION PENDING**

Jira: [RHAI-5062 — conforma AI Skill](https://redhat.atlassian.net/browse/RHAI-5062)

## Problem and context

One Conforma violation Jira ticket can represent the same violation across
multiple Konflux components. The current description lists those components as
plain text, which makes per-component progress hard to track. The ticket needs
a manageable checklist table with exactly `Component`, `violation resolved`, and
`Notes` columns while retaining its existing violation details and owner-entered
notes. The second column's native task items remain labeled `Done`.

This work applies only to violation tickets managed by the ordinary
`conforma-analyze` workflow. Tickets created by `conforma-exception` are a
separate workflow and are explicitly out of scope. The current ordinary
creation path creates tickets; where the ordinary workflow later reopens or
reconciles an in-scope ticket, it must use the same checklist behavior. Do not
assume the exception workflow's reopen behavior applies here.

The one-ticket pilot is RHAI-6498, a Conforma violation ticket with ten Konflux
components. Its existing description was retained, with an ADF checklist
appended after explicit approval. Jira REST v3 read-back confirmed the original
description nodes and the appended table/task-list nodes persisted. The ticket
was Closed at the time of the write and remains Closed; no fields other than
description were changed. The authenticated Jira interface was not visually
inspected, so interactive rendering is not yet confirmed.

Atlassian's ADF reference lists task lists as unsupported in Jira, while tables
are documented with compatibility caveats. The pilot confirms this Jira
instance accepts and returns an ADF `taskList` nested in a table cell, but does
not confirm interactive rendering. Proceed with this representation for the
approved experiment and keep the UI-rendering limitation explicit.

## Proposed flow

```mermaid
sequenceDiagram
    participant Run as conforma-analyze run
    participant Group as Violation group
    participant Jira as Jira issue
    participant Sync as Checklist reconciliation
    Run->>Group: Group affected Konflux components by violation
    Group->>Jira: Create ordinary violation ticket with description
    Note over Jira: Preserve violation details; include Component / violation resolved / Notes
    Run->>Jira: On later ordinary run, fetch the matching ticket description
    Jira->>Sync: Existing checklist and owner notes
    Sync->>Sync: Add, retain, mark inactive, or reactivate component rows
    Sync->>Jira: Update checklist and add missing Jira Components
    Jira-->>Sync: Read back and verify description and Components
```

## Checklist state contract

- There is one row per distinct Konflux component in the authoritative
  violation group, with deterministic ordering. Jira's structured `Components`
  field is separate and must not be used as the source of these row names.
- New active rows start unchecked with blank notes. When a component first
  appears on a later run, append `added by AI skill on YYYY-MM-DD` to Notes.
- For a component no longer in the authoritative violation group, retain its
  row and history, strike through the component name, mark Done, and record
  `No longer in violation` in Notes. Do this once per transition to inactive,
  not on every subsequent run.
- If that component reappears, remove the strike-through, reset Done to
  unchecked, and append `Reappeared in violation on YYYY-MM-DDTHH:mm:ssZ`.
  Keep all prior notes and transition history. Repeated runs while it remains
  active must not add duplicate history entries.
- Preserve task state and Notes for unchanged active components. Never discard
  owner-entered notes when updating the component set.
- Keep Jira's structured Components field synchronized additively with the
  mapped Jira component names. Preserve unrelated existing components and add
  only missing names.
- Accept the historical `Done` column on read and migrate it deterministically
  to `violation resolved` before writing. New and verified descriptions use the
  current header.
- If a violation group has no active components, retain the historical rows
  and mark each formerly active row inactive; do not create a new empty ticket.
- If an existing description or managed checklist is malformed or ambiguous,
  fail closed with a structured diagnostic instead of replacing content.
- Use the run's UTC timestamp for history entries. Keep checklist updates
  idempotent and verify the fetched Jira description after every write.

## Progress checklist

- [x] Confirm scope: ordinary `conforma-analyze` violation tickets only;
  exclude `conforma-exception` tickets.
- [x] Confirm tracker: RHAI-5062.
- [x] Select RHAI-6498 and prepare the one-ticket ADF trial.
- [x] Get approval, update RHAI-6498, and verify the persisted ADF description.
- [x] Select ADF table cells with native `taskList` items for the pilot
  representation; interactive rendering remains unverified.
- [x] Implement ADF description creation and checklist reconciliation in the
  ordinary workflow; add only after explicit confirmation.
- [x] Reconcile disappeared and reappearing components, preserve notes and
  task state, and verify description and Jira-component updates.
- [x] Migrate the historical `Done` header and place the checklist immediately
  after the ticket header in newly created descriptions.
- [ ] Complete strict per-script coverage and full regression validation.

## Phases

### Phase 1 — One-ticket ADF pilot

**Status: COMPLETE — Jira description updated and read back successfully.**

Trial an ADF table with columns `Component`, `violation resolved`, and `Notes`; put an
unchecked ADF task item labeled `Done` in each Done cell. The complete existing
RHAI-6498 description was preserved and the checklist appended for its ten
current Konflux components. Jira REST v3 read-back confirms the original
description content plus all ten table rows, unchecked task items, and blank
Notes cells. The rendered Jira interface still needs a human visual check.

The prepared component set is `odh-core-bff-v3-6`, `odh-dashboard-v3-6`,
`odh-mod-arch-agent-ops-v3-6`, `odh-mod-arch-automl-v3-6`,
`odh-mod-arch-autorag-v3-6`, `odh-mod-arch-eval-hub-v3-6`,
`odh-mod-arch-gen-ai-v3-6`, `odh-mod-arch-maas-v3-6`,
`odh-mod-arch-mlflow-v3-6`, and `odh-mod-arch-model-registry-v3-6`.

**Definition of done:** Explicit approval was received, the description was
updated and read back, and the record states that the API persisted the table
and task items. Jira UI rendering/editability is not verified. The pilot
representation is selected for implementation, with the compatibility caveat
retained. Do not switch representation without approval if UI behavior proves
unsuitable.

### Phase 2 — Define deterministic description and reconciliation behavior

**Status: IMPLEMENTED; strict coverage validation pending.**

- Identify a stable managed-section boundary that can be replaced without
  rewriting unrelated description content.
- Define safe handling for legacy descriptions with no checklist, malformed
  ADF, duplicate rows, unknown rows, and an empty active component set.
- Implement the state contract above, including append-only notes and
  timestamped reappearance; preserve user progress across unchanged rows.
- Keep component grouping aligned with the authoritative violation identity
  used by `conforma-analyze`.

**Definition of done:** The representation and parsing rules are documented;
reconciliation is deterministic and idempotent; malformed input fails closed;
and examples cover initial, added, unchanged, removed, and reappeared
components.

### Phase 3 — Integrate checklist creation and later synchronization

**Status: IMPLEMENTED; strict coverage validation pending.**

- Use one deterministic description builder for ordinary Conforma violation
  ticket creation and subsequent ordinary ticket reopening/reconciliation
  wherever that path exists.
- Exclude all `conforma-exception` ticket creation and reopen paths.
- Keep existing violation details, provenance, release/environment context,
  remediation guidance, and all text outside the managed checklist intact.
- Verify the Jira write by fetching the issue and validating the component set,
  Done states, and Notes; return structured errors on failed verification.

The implementation appends a uniquely headed managed section containing a
native ADF task list in each `violation resolved` cell. The sync preview compares all current
components against existing rows, keeps unchanged Done/Notes values, adds
date-stamped rows, crosses out and completes inactive rows, and reopens them
with a UTC datetime note when they reappear. Open ordinary tickets whose
checklist is no longer represented in the current report are also reconciled
to an empty active set. Exception-labeled tickets are excluded. A combined
dry-run confirmation covers ticket creation, checklist changes, and missing Jira
component additions. Before a write, the current description and Jira component
set must match the preview snapshot or its desired state; after a write, Jira is
read back and both fields are validated.

**Definition of done:** Ordinary create and subsequent sync paths use the same
ADF builder and verified checklist behavior; exception-workflow code is
unchanged; and failure to persist or verify does not report success.

### Phase 4 — Tests and validation

- Cover zero, one, and multiple components; deterministic ordering and
  de-duplication; new and legacy descriptions; malformed data; and Jira write
  and read-back failures.
- Cover retention of Done and Notes, first-time additions, inactive rows,
  reappearance with UTC datetime, repeat-run idempotency, and empty active
  component sets.
- For each modified script, add/update its conventionally derived owner test
  file and exceed 99% line, branch, and callable coverage under the repository's
  strict per-script coverage check.
- Run focused tests, Ruff, `git diff --check`, and the required coverage gate.

**Definition of done:** All behavior and error paths above are covered, every
modified script passes the strict coverage gate, and the persisted Jira
description matches the authoritative component set without losing history or
unrelated description content. The RHAI-6498 pilot is persisted; its Jira
interface still needs a visual rendering/editability check.
