# Conforma Jira label batching

Status: **PLAN READY — AWAITING IMPLEMENTATION**

Plan: [2026-09-30-conforma-jira-label-batching-plan.md](../../../.agents/todo/2026-09-30-conforma-jira-label-batching-plan.md)

Review status: **REVIEWED 2026-09-30 — IMPLEMENTATION NOT STARTED**

## Phase checklist

- [ ] Phase 0.1 — baseline and dirty-worktree ownership
- [x] Phase 1.1 — strict coverage policy and owner tests
- [ ] Phase 1.2 — continuous-integration strictness
- [ ] Phase 2.1 — missing-label discovery contract
- [ ] Phase 2.2 — sequential batch planning and application
- [ ] Phase 2.3 — retry and failure-state contract
- [ ] Phase 3.1 — workflow rendering and contract tests
- [ ] Phase 4.1 — full validation and handover

## Goal

Reduce the runtime of independent Conforma Jira labeling by discovering and
applying labels in ordered batches:

1. Find relevant tickets missing `conforma` and apply that label.
2. Find relevant violation tickets missing `conforma-violation` and apply that
   label.

The workflow remains deterministic, additive, confirmation-gated, and
set-then-verified.

## Acceptance criteria

- Candidate searches exclude tickets that already have the active label while
  retaining tickets with no labels.
- Phase two starts only after phase-one writes complete in apply mode.
- Existing unrelated labels are preserved.
- Legacy exception tickets do not receive `conforma-violation`.
- Partial search, enrichment, and write failures remain explicit and
  auditable.
- Every added or modified script has its canonical owner test and exceeds 99%
  line, branch, and callable coverage.

## Confirmed decisions

- Keep the durable plan in `.agents/todo/` until implementation starts.
- Review only for now; Jira batching implementation is not started.
- Retry each retryable Jira search, enrichment, update, and verification
  operation up to three total attempts, then fail.
- Use one confirmation for all label operations.
- Preserve the confirmed-evidence gate when violation context exists.
- After an exhausted phase-one failure, persist a failed result and mark phase
  two `not_run` with `not_run_reason=phase_one_failed`.

## Stable result contract

`jira_labelling.json` contains top-level `status`, `discovered`, `planned`,
`applied`, `failed`, `not_run`, `batches`, `apply`, and `release` fields. The
`batches` array is ordered `[conforma, conforma-violation]`; phase two is
violation-only and cannot propose a duplicate `conforma` action. Each batch
contains `status`, counts, `actions`, and `errors`. Search and enrichment
failures are persisted and never represented as successful empty results.

## Implementation specification

The implementation is divided into these phases:

1. Baseline ownership: classify existing worktree changes before overlapping
   edits; preserve all unrelated changes and runtime state.
2. Coverage and enforcement: keep canonical owner tests, enforce exact
   ratios strictly greater than 99% for lines, measured branches, and every
   callable, and update the local hook plus both continuous-integration
   workflows to use `--min 99 --strict`.
3. Discovery and batches: add these exact keyword-capable interfaces:
   `discover_conforma_candidates(violations, analyzed_release, projects=None,
   include_details=False, *, missing_label=None, references=None)` and
   `discover_conforma_tickets(projects=None, labels=None, violations=None,
   release="", independent=False, *, missing_label=None, references=None,
   include_details=False)`. Add `_missing_label_clause(label)` with backslash
   and double-quote escaping, producing an empty-or-not-in Jira clause.
   Reuse explicit empty or populated reference lists without another lookup.
4. Retry and failure handling: retry each search page, enrichment operation,
   label update, and verification read up to three total attempts for
   transient network, timeout, and server failures. Authentication,
   permission, invalid-Jira-query, validation, and mapping errors fail
   immediately. Exhausted phase-one failures prevent phase two and persist
   `failed` plus `not_run_reason=phase_one_failed`.
5. Workflow contract: render the two ordered batches and one confirmation
   from script output through the canonical workflow wrapper. Update
   `tests/unit/test_conforma_analyze_workflow_contract.py`.
6. Validation and handover: run the full suite, strict coverage, canonical
   owner checks, workflow checks, all hook safeguards, and record the result
   here before implementation is considered complete.

Exact batch behavior:

- Batch one discovers tickets missing `conforma`, enriches only active
  candidates when violation context exists, and plans only `conforma`.
- Batch two discovers tickets missing `conforma-violation` and plans only
  `conforma-violation`; it must never reuse a combined plan that proposes
  `conforma` again.
- Read-only mode uses a virtual post-batch-one label state for planning but
  performs no Jira writes.
- Apply mode performs all batch-one writes before batch-two discovery, with
  one confirmation covering both batches.
- Confirmed violation evidence remains required when violation context exists;
  legacy exception tickets never receive `conforma-violation`.

Each batch has `status`, `discovered`, `planned`, `applied`, `failed`,
`actions`, and `errors`. Top-level output has `status`, `discovered`,
`planned`, `applied`, `failed`, `not_run`, `batches`, `apply`, and `release`.
Statuses are `pending_confirmation`, `completed`, `failed`, or `not_run` as
appropriate. Search and enrichment errors include operation, attempt count,
and sanitized error text. Context status mirrors the top-level status.

Required tests include empty-label and active-label JQL, quote/backslash
escaping, direct-reference filtering, explicit empty references, batch order,
virtual read-only state, one confirmation, duplicate-label prevention, legacy
exceptions, zero candidates, first/second/third retry success, exhausted and
terminal failures, search/enrichment/update/verification failures, persisted
failure output, phase-two `not_run`, workflow rendering, and all callable and
branch paths.

Worker protocol: one fresh worker per independent script/test area; inspect
existing changes first; edit only the assigned scope; report files changed,
tests run, failures, risks, and any test consolidation evidence. The parent
agent owns integration and final validation.

Phase Definitions of Done:

- Coverage phase: strict gate, hook, continuous-integration commands, owner
  tests, and all modified-script ratios above 99% pass.
- Discovery phase: exact signatures, escaping, filtering, reference reuse,
  pagination, and deterministic failures pass.
- Batch phase: ordered two-phase behavior, virtual planning, one confirmation,
  additive writes, retry limits, and failed/not-run persistence pass.
- Workflow phase: prose, JSON schema, script output, and contract tests agree.
- Validation phase: full suite and every hook-equivalent check pass, and this
  TODO contains the final handover.

## Handover

Implementation handover: not started. This review changed only the plan/TODO
documentation; no Jira batching production code was modified.

Independent fresh-context review completed. Its findings were incorporated
into the plan: exact discovery signatures, escaped missing-label JQL,
read-only virtual label state, retry/failure semantics, persistence and
`not_run` status, continuous-integration strictness, workflow contract test
ownership, phase checklist, architecture diagram, and per-phase Definitions
of Done.

Test consolidation: none.

The document remains in `todo/` until the user confirms implementation is
complete.
