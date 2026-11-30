# Conforma Analyze unattended execution

Status: **DONE — IMPLEMENTED AND INTEGRATED**

Plan: [`2026-11-25-conforma-analyze-unattended-execution.md`](../../../.agents/in_progress/2026-11-25-conforma-analyze-unattended-execution.md)

Specification: [`2026-11-22-conforma-analyze-unattended-design.md`](../../../docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md)

## Goal

Allow Codex and other agents to complete Conforma analysis and guide regeneration without user answers when the run explicitly selects unattended mode. The run policy authorizes the existing Jira and GitHub writes after script validation; interactive runs remain the default.

## Scope

- Persist an explicit execution mode in each active run.
- Make release, prerequisite, tooling-health, Jira, and guide-publication decisions deterministic in unattended mode.
- Enforce authorization in the scripts so direct calls cannot bypass the current run's policy or interactive confirmation.
- Produce an auditable final status and artifact list.
- Reconcile the shared Jira confirmation state with the archived [confirmation-gates record](conforma-analyze-confirmation-gates.md).

## Completion rule

## Completion record

Integrated on `skill/conforma` at `d3bcc56` and verified with 4,826 tests passed, 4 skipped, strict per-script coverage, Ruff, test ownership, and repository safeguards. Jira and GitHub writes were covered with mocks; no live external writes were made during implementation validation.
