# Conforma Analyze unattended execution

Status: **IN PROGRESS — IMPLEMENTATION AUTHORIZED**

Plan: [`2026-11-25-conforma-analyze-unattended-execution.md`](../../../.agents/in_progress/2026-11-25-conforma-analyze-unattended-execution.md)

Specification: [`2026-11-22-conforma-analyze-unattended-design.md`](../../../docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md)

## Goal

Allow Codex and other agents to complete Conforma analysis and guide regeneration without user answers when the run explicitly selects unattended mode. The run policy authorizes the existing Jira and GitHub writes after script validation; interactive runs remain the default.

## Scope

- Persist an explicit execution mode in each active run.
- Make release, prerequisite, tooling-health, Jira, and guide-publication decisions deterministic in unattended mode.
- Enforce authorization in the scripts so direct calls cannot bypass the current run's policy or interactive confirmation.
- Produce an auditable final status and artifact list.
- Reconcile the shared Jira confirmation state with [the existing confirmation-gates item](conforma-analyze-confirmation-gates.md).

## Completion rule

Keep this record in `todo/` while the plan is under review or implementation is incomplete. Move it to `done/` only after implementation is integrated and verified and the user confirms completion. Keep the project plan in its required lifecycle directory and update this index.
