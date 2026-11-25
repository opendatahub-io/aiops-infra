# Conforma Analyze confirmation gates

Status: **CONSOLIDATED — IMPLEMENTATION TRACKED BY THE UNATTENDED EXECUTION PLAN**

Plan: [`2026-11-25-conforma-analyze-unattended-execution.md`](../../../.agents/in_progress/2026-11-25-conforma-analyze-unattended-execution.md)

The confirmation state work in the historical plan below is consolidated into
the unattended execution plan. Do not implement a separate authorization
helper. Keep this record active until the shared state model is integrated and
verified, then move it to `done/` with the implementation handover.

## Goal

Prevent Conforma report generation or submission when Jira label or Jira-ticket
confirmation was lost, omitted, or never answered.

## Approved decisions

- Unresolved confirmation blocks guide generation and guide submission.
- Jira creation and Jira label planning have explicit decline paths.
- Guide generation fails while a required confirmation is pending or missing.
- A fresh-context reviewer reviews the implementation plan before implementation.

## Scope

- Shared active-context confirmation-gate validation.
- Explicit Jira label and Jira ticket decline states.
- Fail-closed guide generation, preview presentation, and guide submission.
- Workflow and regression-test contracts for empty or missing command output.

## Completion rule

Keep this record in `todo/` until implementation, validation, and user
confirmation are complete. Move it to `done/` only after the user's explicit
confirmation.
