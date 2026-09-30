# Show Jira ticket identifiers with summaries in every user-facing result

Status: **NOT STARTED**

## Goal

Ensure every Jira ticket shown to the user includes both its ticket identifier
and its current summary/title. A bare identifier such as `RHOAIENG-12345` is
not sufficient context for Jira coverage, labeling, or creation decisions.

## Scope

- Update the deterministic Jira result models and renderers so every
  user-facing ticket reference contains the identifier and summary/title.
- Apply the requirement consistently to Jira coverage results, including
  confirmed matches, prior-issue context, duplicate-suppression matches,
  skipped candidates, and unresolved or ambiguous candidates.
- Apply it consistently to Jira labeling results, including proposed labels,
  already-labeled tickets, applied changes, verification results, and
  failures.
- Apply it consistently to Jira creation results, including proposed ticket
  content, created tickets, existing-ticket matches, skipped creations, and
  creation failures when a Jira ticket is known.
- Keep the summary/title associated with the ticket in structured run context,
  generated resolution guides, tables, confirmation prompts, and status or
  error messages rather than adding it only to one presentation layer.
- Preserve deterministic ordering and existing ticket links. The identifier
  must remain machine-readable and the summary/title must be visibly adjacent
  to it.
- If Jira does not provide a summary for a known ticket, report an explicit
  summary-unavailable state with the ticket identifier and retrieval failure;
  never silently render only the identifier or invent a title.

## Current gap

Some Jira coverage, labeling, and creation output presents only ticket keys.
Users therefore cannot tell which ticket a match, label proposal, duplicate
suppression decision, or creation result refers to without opening each Jira
link individually.

## Candidate implementation areas

- `scripts/conforma_jira_ticket_ops.py`: retain and expose Jira summaries in
  normalized discovery, labeling, and creation results.
- Jira coverage and resolution-guide renderers: render a consistent
  `KEY — Summary` form wherever a known ticket is presented.
- Workflow context and confirmation output: carry the summary/title through
  proposed, applied, skipped, and failed Jira actions.
- `tests/unit/`: add regression coverage for every Jira result shape and for
  missing-summary failures.

## Verification

- Add unit tests proving that coverage output shows both identifier and
  summary for confirmed matches, prior issues, duplicate matches, and
  ambiguous candidates.
- Add unit tests proving that labeling output shows both identifier and
  summary before confirmation, after application, during verification, and on
  failure.
- Add unit tests proving that creation output shows both identifier and
  summary for proposed, created, skipped, duplicate, and failed results where
  a Jira ticket is known.
- Test that a missing or failed summary lookup produces an explicit
  summary-unavailable diagnostic and never falls back silently to a bare key.
- Generate a representative read-only resolution guide and inspect every
  user-facing Jira occurrence, including tables, confirmation text, and
  workflow status summaries.
- Run the focused Jira tests and the repository validation required for the
  changed scripts.

## Definition of done

- No user-facing Jira coverage, labeling, or creation output presents a known
  ticket identifier without its summary/title or an explicit
  summary-unavailable diagnostic.
- The identifier and summary/title are available in the structured context as
  well as rendered output, so later workflow steps cannot lose the title.
- All proposed Jira writes show the identifier and summary/title before the
  confirmation request.
- Existing links, deterministic ordering, confirmation boundaries, and strict
  Jira failure behavior remain intact.
- Focused tests and repository validation pass.
