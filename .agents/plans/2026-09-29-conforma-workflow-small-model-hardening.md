# Conforma Workflow Small-Model Hardening Implementation Plan

> **For agentic workers:** Execute this plan task-by-task. Each task ends with its own test cycle and commit. Do not run dependent workflow commands in parallel.

**Goal:** Make the Conforma analysis workflow unambiguous for smaller language models by documenting and regression-testing strict sequential execution and canonical wrapper invocation.

**Architecture:** Keep deterministic behavior in the existing Conforma scripts. Strengthen the `conforma-analyze` workflow contract at its entry-point documentation, then pin that contract with tests that fail if dependency ordering or wrapper usage becomes ambiguous. Align the existing Enterprise Contract default and failure semantics with the same contract. Do not add a second workflow orchestrator.

**Tech Stack:** Markdown skill/workflow instructions, Bash wrapper, pytest.

**Spec:** Approved bounded design in the user conversation on 2026-09-29; the complete decisions and amendment scope are recorded below so a fresh implementer does not depend on chat history.

## Decisions and Amendment Scope

- The plan remains in `.agents/plans/` because the user explicitly selected a repository-local, tool-agnostic plan. Skill-specific outstanding work remains indexed under `skills/conforma-analyze/todo/`; completed work is archived under `skills/conforma-analyze/done/` only after the repository completion rule is satisfied.
- The user requested that all existing worktree changes be committed together. The implementation commit therefore also contains the Enterprise Contract coverage work described by [conforma-analyze-enterprise-contract-coverage.md](conforma-analyze-enterprise-contract-coverage.md), the context-confirmation work recorded in [context-confirmation-completeness-gate.md](../../skills/conforma-analyze/todo/context-confirmation-completeness-gate.md), and their tests/TODO records. Those files are intentionally not accidental additions.
- Enterprise Contract validation is enabled by default in the public `check_violations_coverage()` API. A caller that intentionally needs metadata-only coverage must pass `run_ec_validation=False`; the command-line workflow always uses the authoritative Enterprise Contract path.
- Required stage failures are terminal. Slack unavailability, tooling `no_runs`, and the explicitly documented Jira-labelling planning failure are the only non-terminal exceptions.
- Jira labelling planning and Jira ticket synchronization are separate sequential stages because they have separate commands and handovers.

## Context and Problem

The prior report run launched parsing and analysis concurrently. The resulting failure surfaced a misleading “script not found” path under `~/.conforma/bin/conforma-analyze/...`, even though the canonical wrapper command resolves the repository and analysis script correctly when run alone. A smaller model can repeat this mistake unless the workflow makes command boundaries, dependencies, failure categories, and recovery behavior explicit. The source workflow contains steps 0 through 12, including independent Jira labelling and Jira synchronization; the plan models those actual command boundaries.

## Proposed Flow

The diagram below is proposed in this plan. It shows the only parallelism that remains allowed: none between workflow stages; internal script-level parallelism remains the responsibility of the deterministic script.

```mermaid
flowchart LR
    A[Step 0 Initialize run] --> B[Step 1 Prerequisites]
    B --> C[Step 2 Resolve context]
    C --> D[Step 3 Tooling health]
    D --> E[Step 4 Fetch reports]
    E --> F[Step 5 Parse reports]
    F --> G[Step 6 Analyze reports]
    G --> H[Step 7 Coverage]
    H --> I[Step 8 Jira labelling]
    I --> J[Step 9 Jira synchronization]
    J --> K[Step 10 Resolution guide]
    K --> L[Step 11 Presentation]
    L --> M[Step 12 Submission question]
    A -. failure .-> X[Stop and report exact command/error]
    B -. failure .-> X
    C -. failure .-> X
    D -. failure .-> X
    E -. failure .-> X
    F -. failure .-> X
    G -. failure .-> X
    H -. failure .-> X
    I -. failure .-> X
    J -. failure .-> X
    K -. failure .-> X
    L -. failure .-> X
```

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Encode the execution contract](#phase-11--encode-the-execution-contract) | Complete |
| [Phase 1.2 — Add workflow-contract regression tests](#phase-12--add-workflow-contract-regression-tests) | Complete |
| [Phase 1.3 — Validate Phase 1](#phase-13--validate-phase-1) | Complete with pre-existing suite findings |
| [Phase 1.4 — Reconcile existing worktree scope](#phase-14--reconcile-existing-worktree-scope) | Complete |
| [Phase 2.1 — Review the completed change](#phase-21--review-the-completed-change) | Complete with amendments |

## Global Constraints

- Every workflow command must use `~/.conforma/bin/conforma_run.sh`.
- Dependent steps must run in separate tool calls, in documented order.
- The model must never use `Promise.all`, parallel shell execution, ad-hoc backgrounding, or a manually reconstructed command for dependent steps.
- Long-running steps must continue to use `scripts/run_long_task.py` and its emitted `next_command` exactly.
- A missing-script or wrapper-path error must stop the workflow; the model must report the exact command and error and must not bypass the wrapper.
- Existing user modifications must remain untouched.
- No external submission, push, or Merge Request action is authorized.

## Review Focus

- A smaller model may batch parse and analyze because both commands appear adjacent; test that the workflow explicitly requires a separate call and dependency completion.
- A smaller model may invoke a skill script by constructing a path below `~/.conforma/bin`; test that the canonical wrapper command is required and the direct wrapper path is covered.
- A smaller model may edit the emitted long-task wait command; test that the instructions require copying it verbatim.
- A failure may be treated as recoverable and followed by manual exploration; test that the contract requires stopping and reporting the exact failure.
- Internal script-level parallelism may be mistaken for workflow-level parallelism; test that the prohibition is scoped to workflow stages.

## Phase 1: Workflow Contract and Regression Tests

### Phase 1.1 — Encode the execution contract

**Files:**

- Modify: `skills/conforma-analyze/SKILL.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`

**Interfaces:**

- Consumes: the existing seven-step full-analysis workflow and wrapper command convention.
- Produces: explicit model-facing execution rules that define stage dependencies, one-command-per-tool-call boundaries, failure handling, and canonical path recovery.

- [x] Add a prominent execution gate to `skills/conforma-analyze/SKILL.md` stating that workflow stages are stateful and must never be launched in parallel.
- [x] Add a dependency table to `skills/conforma-analyze/workflows/full-analysis.md` covering initialization through submission.
- [x] State that each dependent command must be issued in its own tool call and that the next command starts only after the prior command exits successfully.
- [x] State that `Promise.all`, parallel shell commands, ad-hoc `nohup`, manual polling, and manually reconstructed wrapper paths are prohibited for workflow stages.
- [x] Clarify that the existing documented internal parallelism in `violations_coverage.py` is allowed because it is script-owned and does not authorize parallel workflow commands.
- [x] Add an exact recovery rule for “script not found” or malformed wrapper paths: stop, report the exact command/error, and retry only the canonical command after verifying the active repository root through the wrapper.
- [x] Keep all existing report-fetch guardrails, long-task rules, and Script Failure Policy requirements intact.

**Definition of Done:** The two documents contain one consistent, copyable execution contract with no contradictory instruction suggesting that dependent workflow stages may run concurrently.

### Phase 1.2 — Add workflow-contract regression tests

**Files:**

- Modify: `tests/unit/test_conforma_run_wrapper.py`
- Create: `tests/unit/test_conforma_analyze_workflow_contract.py`

**Interfaces:**

- Consumes: the wrapper template and the two workflow instruction files.
- Produces: regression tests proving canonical skill-script dispatch and the small-model execution contract.

- [x] Extend the wrapper test to assert that the canonical analysis script path dispatches successfully through the repository wrapper and does not resolve below `~/.conforma/bin`.
- [x] Add a test that loads the workflow documents and verifies the required sequential-execution rule, separate-tool-call rule, and dependency ordering are present.
- [x] Add a test that verifies the long-task instruction still requires the emitted `next_command` to be copied verbatim.
- [x] Add a test that verifies the failure contract requires stopping and reporting exact command/error details instead of manual fallback.
- [x] Keep assertions focused on stable contract phrases and ordering anchors, not line numbers or incidental prose formatting.

**Definition of Done:** The new and modified tests cover every new contract branch, pass against the intended documents, and fail if a future edit removes or reverses the required safety rules.

### Phase 1.3 — Validate Phase 1

**Files:**

- No source changes; validation only.

**Interfaces:**

- Consumes: Phase 1.1 documentation and Phase 1.2 tests.
- Produces: test and coverage evidence for the changed behavior.

- [x] Run the focused wrapper and workflow-contract tests.
- [x] Run the repository’s applicable coverage command for the modified test targets.
- [x] Confirm the changed testable behavior reaches at least 99% line and branch coverage; function coverage is not emitted by the repository's coverage.py tooling, so all test functions were executed and this limitation is recorded.
- [x] Run the relevant full Conforma unit-test subset.
- [x] Inspect the diff and confirm the additional existing worktree changes were explicitly requested and documented.
- [x] Commit the completed Phase 1 changes with a focused message.

**Definition of Done:** Focused tests, applicable coverage checks, and the relevant Conforma unit suite pass; the final diff contains the planned hardening plus the explicitly requested existing worktree changes; Phase 1 is committed.

### Phase 1.4 — Reconcile existing worktree scope

**Files:**

- Modify: `skills/conforma-analyze/scripts/violations_coverage.py`
- Modify: `tests/unit/test_conforma_analyze_violations_coverage_extended.py`
- Modify: `skills/conforma-analyze/todo/open-merge-request-enterprise-contract-coverage.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `.agents/plans/2026-09-29-conforma-workflow-small-model-hardening.md`

**Definition of Done:** Enterprise Contract default behavior is explicit and tested, policy examples contain no hardcoded environment-specific host or cluster values, required failure handling is terminal except for documented optional cases, and the plan accurately records the combined user-requested commit scope.

- [x] Make Enterprise Contract validation the explicit default for the public coverage function; preserve metadata-only behavior through an explicit `run_ec_validation=False` argument.
- [x] Add a regression test for the default-enabled behavior and update the opt-out test to pass the explicit flag.
- [x] Replace the hardcoded policy path in the open Merge Request TODO with `$POLICY_REFERENCE`.
- [x] Classify terminal, optional, warning, confirmation-gated, and explicitly non-blocking failures in the workflow.
- [x] Update the plan diagram and table to represent steps 0 through 12 and separate Jira labelling from Jira synchronization.

## Phase 2: Independent Review

### Phase 2.1 — Review the completed change

**Files:**

- Review: the Phase 1 commit.

**Interfaces:**

- Consumes: the committed documentation, tests, and validation results.
- Produces: an independent review identifying Critical or Important issues before handoff.

- [x] Dispatch an independent fresh-context code review using the repository review skill against commit `a6d7403`.
- [x] Fix every Critical or Important finding: hardcoded policy reference, Enterprise Contract default ambiguity, failure-category ambiguity, stale plan scope/step model, and incomplete handover evidence.
- [x] Re-run the focused tests after the review fixes.
- [x] Report that the reviewer found no Critical findings; the review's Important findings were addressed in the amended commit.

**Definition of Done:** The independent review found no Critical issue, all Important findings were addressed, focused coverage tests passed (`142 passed`), and the review fixes are committed.

## Handover

After each phase, update this plan’s checklist and add a concise handover note containing the commit, tests run, coverage result, and any remaining user decision. Do not move any Conforma TODO document to `done/` unless the user explicitly confirms completion.

## Handover — Phase 1

- **Implementation:** Added the sequential execution contract, canonical wrapper path recovery, and script-owned parallelism clarification to `SKILL.md` and `workflows/full-analysis.md`.
- **Regression tests:** Added workflow contract tests and active-context wrapper dispatch coverage.
- **Focused tests:** `18 passed`.
- **Relevant Conforma tests:** `699 passed`.
- **Full unit suite:** `2871 passed, 5 skipped, 1 failed`; the failure is the pre-existing `test_path_references.py` check for three unrelated broken links in `skills/conforma-remedy/todo/README.md`, `skills/conforma/TODO.md`, and `skills/conforma/todo/README.md`.
- **Coverage:** New and modified workflow tests report `100%` line and branch coverage.
- **Lint:** New tests pass Ruff. Broader Ruff still reports pre-existing findings in other modified files.
- **Commit:** The all-worktree commit is being amended now; the amended commit message includes `.agents/plans/2026-09-29-conforma-workflow-small-model-hardening.md`.
- **Review:** Fresh-context reviewer found no Critical issues and identified Important findings; all listed amendments were applied and retested.
- **Post-review focused tests:** `142 passed` for Enterprise Contract coverage tests; workflow/wrapper tests remain `18 passed`.
- **Full-suite status after amendments:** `2872 passed, 5 skipped, 1 failed`; the single failure is the pre-existing broken path-reference check for three unrelated links in `skills/conforma-remedy/todo/README.md`, `skills/conforma/TODO.md`, and `skills/conforma/todo/README.md`.
- **Repository checks after amendments:** focused workflow, wrapper, and coverage tests `160 passed`; internal-reference, workflow-determinism, and whitespace checks passed.
- **Next:** Independent review is complete; the amended commit and clean worktree remain to be verified.
