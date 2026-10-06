# Jira label and ticket preview details

Status: **DONE**

## Goal

Make Jira write confirmations explicit about exactly which tickets and labels
will be affected before the user approves any changes.

## Delivered

- Label previews list every affected Jira ticket and its exact labels.
- Confirmation wording identifies the listed ticket-specific label changes.
- Ticket-creation previews list each proposed ticket's labels before approval.
- Created ticket titles deterministically begin with `[conforma]`.
- Target Version values are resolved from live Jira versions, including
  product-aware fuzzy matching such as `rhoai-3.6-ea.2` to
  `3.6 EA2 RHOAI RELEASE`.
- Regenerating a dry-run preview clears stale creation progress before a
  confirmed write.

## Validation

- `python3 -m pytest -q tests/unit/test_conforma_jira_ticket_ops.py`
  — 188 passed.
- Ruff checks passed for the modified script and owner test.
- Five Jira tickets were created for `rhoai-3.6-ea.2`:
  `RHOAIENG-97588` through `RHOAIENG-97592`.
