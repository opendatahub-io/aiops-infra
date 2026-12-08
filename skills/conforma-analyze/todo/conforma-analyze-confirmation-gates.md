# Conforma Analyze confirmation gates

Status: **PLAN READY — AWAITING IMPLEMENTATION**

Plan: [`.agents/plans/2026-09-30-conforma-analyze-confirmation-gates-plan.md`](../../../.agents/plans/2026-09-30-conforma-analyze-confirmation-gates-plan.md)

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
