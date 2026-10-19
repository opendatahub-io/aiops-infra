# Conforma report footer format

Status: **IMPLEMENTED — AWAITING USER CONFIRMATION**

Plan: [2026-10-13 Conforma footer and Jira label/reopen plan](../../../.agents/plans/2026-10-13-conforma-footer-and-jira-label-reopen-plan.md)

## Requirement

Resolution-guide metadata output must contain this exact footer line:

`Created using 'conforma-analyze' AI skill (generate_resolution_guide.py) | <user>@<host>`

The user and host are resolved at render time. Model provenance remains a
separate metadata field. The same renderer contract applies to the full guide,
TODO preview, and analysis output.

## Checklist

- [x] Update `skills/conforma-analyze/scripts/guide_renderers.py`.
- [x] Update renderer and guide-generation tests with patched user and host.
- [x] Run focused tests, Ruff, and strict script coverage.

## Handover

The renderer now emits the exact footer line while retaining model provenance
as a separate field. Focused tests, Ruff, and strict script coverage passed.
Keep this document in `todo/` until the user explicitly confirms completion;
then move it to `done/` and update `done/README.md`.
