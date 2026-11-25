# Outstanding work — conforma-analyze Jira coverage

Jira: [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190)
Plan: [`.agents/plans/conforma-analyze-jira-coverage-plan.md`](../../../.agents/plans/conforma-analyze-jira-coverage-plan.md)
Completed work is archived in [done/README.md](../done/README.md). This index
contains only active and outstanding work.

## Status at a glance

| Doc | Item | Status | Depends on |
|---|---|---|---|
| [R1-cross-model-review.md](R1-cross-model-review.md) | Cross-model review checkpoint (Jira write correctness, TargetVersion, error surfacing) | PENDING (recorded in plan handover as PENDING) | C9, C10 |
| [R2-cross-model-review.md](R2-cross-model-review.md) | Cross-model review checkpoint (end-to-end integration, workflow determinism, live dry-run) | PENDING | C11 |
| [jira-column-manual-search.md](jira-column-manual-search.md) | Include manual Jira search guidance in TODO tables | NOT STARTED | Existing TODO Jira-column renderer |
| [exception-expiry-components-extra-args.md](exception-expiry-components-extra-args.md) | Show exception components and same-line extra arguments in expiry TODOs | NOT STARTED | Existing exception expiry extraction and TODO renderer |
| [move-generic-expiring-exceptions-to-warnings.md](move-generic-expiring-exceptions-to-warnings.md) | Move generic expiring exceptions from TODO/DONE into a warning section | NOT STARTED | Existing expiry renderer, section ledger, and presentation validator |
| [shared-policy-exception-matcher-variations.md](shared-policy-exception-matcher-variations.md) | Cover real current and historical policy exception formats in the shared matcher | NOT STARTED | Shared Conforma policy exception matcher plan |
| [ec-based-violation-exception-coverage.md](ec-based-violation-exception-coverage.md) | Use Enterprise Contract validation for published-policy violation exception coverage | NOT STARTED | Existing `conforma_ec_validate.py` and published policy context |
| [open-merge-request-enterprise-contract-coverage.md](open-merge-request-enterprise-contract-coverage.md) | Validate open Merge Request policy exceptions with isolated Enterprise Contract runs | NOT STARTED | [ec-based-violation-exception-coverage.md](ec-based-violation-exception-coverage.md), GitLab Merge Request discovery |
| [local-policy-enterprise-contract-coverage.md](local-policy-enterprise-contract-coverage.md) | Run Enterprise Contract coverage with local copies of context-confirmed policy files | NOT STARTED | Existing published-policy Enterprise Contract coverage |
| [context-confirmation-completeness-gate.md](context-confirmation-completeness-gate.md) | Require complete environment-specific context confirmation and date-aware release gating | PLAN READY — AWAITING IMPLEMENTATION | User-approved design |
| [jira-connection-diagnostics-and-retry.md](jira-connection-diagnostics-and-retry.md) | Add Jira endpoint diagnostics, bounded retries, and sanitized failure details | NOT STARTED | Existing Jira client and Conforma Jira discovery |
| [jira-ticket-title-presentation.md](jira-ticket-title-presentation.md) | Show Jira ticket identifiers with summaries in coverage, labeling, and creation results | NOT STARTED | Existing Jira result models and renderers |
| [conforma-jira-label-batching.md](conforma-jira-label-batching.md) | Discover and apply Conforma Jira labels in sequential missing-label batches | PLAN READY — AWAITING IMPLEMENTATION | Approved bounded design; strict coverage policy |
| [conforma-analyze-confirmation-gates.md](conforma-analyze-confirmation-gates.md) | Fail closed when Jira confirmation or command output is missing | CONSOLIDATED — SEE UNATTENDED EXECUTION PLAN | Shared authorization and Jira confirmation state are implemented in one plan |
| [conforma-analyze-unattended-execution.md](conforma-analyze-unattended-execution.md) | Enable explicit unattended analysis with authorized Jira and GitHub writes | IN PROGRESS — IMPLEMENTATION AUTHORIZED | User-approved unattended design and in-session implementation |
| [split-cross-reference-long-tasks-by-system.md](split-cross-reference-long-tasks-by-system.md) | Split cross-reference coverage into separate Enterprise Contract, GitLab, and Jira routes | NOT STARTED | Existing `violations_coverage.py` per-route work and long-task runner |
| [konflux-auth-token-fallback.md](konflux-auth-token-fallback.md) | Reuse `KONFLUX_TOKEN` when Konflux authentication expires during preflight or Enterprise Contract operations | NOT STARTED | Existing Konflux preflight, `oc` operations, Tekton requests, and Enterprise Contract coverage |
| [conforma-jira-violation-identity.md](conforma-jira-violation-identity.md) | Align Conforma Jira grouping, labels, Target Version, reopening, and append-only DevOps ownership | IN PROGRESS — LABEL AND REOPEN CONTRACT ADDED | C13/C14 Jira discovery and ticket workflows |
| [conforma-jira-reopen-project-scope.md](conforma-jira-reopen-project-scope.md) | Ensure all in-scope Conforma-created and successfully reopened tickets carry `conforma`; PSX and OCPEXCEPT never reopen; only closed RHAI tickets transition to Refinement | IMPLEMENTED — AWAITING USER CONFIRMATION | Existing exception and ordinary creator label contracts, caller project migration, and tests |
| [conforma-report-footer-format.md](conforma-report-footer-format.md) | Use the deterministic conforma-analyze footer in generated reports | IMPLEMENTED — AWAITING USER CONFIRMATION | Resolution-guide renderer and metadata tests |
| [conforma-jira-security-and-triage.md](conforma-jira-security-and-triage.md) | Enforce Red Hat Employee security, unassigned triage, and project-scoped DevOps ownership | PLAN READY — AWAITING IMPLEMENTATION | Shared Conforma Jira creation and current-release repair |
| [jira-ticket-provenance-links.md](jira-ticket-provenance-links.md) | Add commit-pinned source CSV and resolution-guide links to Conforma Jira descriptions | NOT STARTED | Fetch metadata, Jira creation, and resolution-guide submission |
| [conforma-violation-jiras-context-confirmation.md](conforma-violation-jiras-context-confirmation.md) | Add a release-specific Jira JQL link for Conforma-violation tickets to context confirmation | NOT STARTED | Existing context confirmation renderer and release Target Version resolution |
| [conforma-jira-creation-project-status-team.md](conforma-jira-creation-project-status-team.md) | Create new Conforma Jira tickets in `RHAI`, status `Refinement`, team `Rakesh's Team+`, while retaining `RHOAIENG` for discovery and coverage | NOT STARTED | Existing confirmed Jira creation workflow; live RHAI team-field metadata |
| [conforma-violation-jira-component-checklist.md](conforma-violation-jira-component-checklist.md) | Add a `Done` and `Notes` component checklist to ordinary `conforma-analyze` violation Jira descriptions, excluding `conforma-exception` tickets | IN PROGRESS — PILOT PERSISTED; IMPLEMENTATION VALIDATION | Ordinary Conforma Jira description creation and future reconciliation paths |

## Execution order

```
R1 (checkpoint) → C12 → R2
```

Notes:

- The plan scheduled R1 after C7 (already done in `fe2aeaa`); its verdict was
  not recorded, so it remains the first pending checkpoint. Continue only if
  its verdict is PASS or NON-BLOCKING.
- C12 remains blocked on the completed C14 discovery contract; R2 remains the
  subsequent end-to-end review checkpoint.

## Follow-ups (not plan steps — tracked here so they are not lost)

- **Push branch** `skill/conforma` — the coverage work (`fe2aeaa` and earlier) is local only; nothing has been pushed.
- **Jira work-update comment** — no work-update comment has been posted to [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190) yet; run `/link-work-to-jira` after each commit.
- **Plan handover** — `.agents/plans/conforma-analyze-jira-coverage-plan.md` §17 records C14 as DONE; R1 and R2 remain pending review checkpoints.
