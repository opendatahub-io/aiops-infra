# Conforma Workflow Small-Model Hardening Implementation Plan

> **For agentic workers:** Execute this plan task-by-task. Each task ends with its own test cycle and commit. Do not run dependent workflow commands in parallel.

**Goal:** Make the Conforma analysis workflow unambiguous for smaller language models by documenting and regression-testing strict sequential execution, canonical wrapper invocation, and deterministic verbatim presentation from the central run context.

**Architecture:** Keep deterministic behavior in the existing Conforma scripts and centralize persisted handover data in the active `context.yaml`. Strengthen the `conforma-analyze` workflow contract at its entry-point documentation, then pin it with tests that fail if dependency ordering, wrapper usage, or verbatim presentation becomes ambiguous. Extend and rename the existing presenter instead of adding a second workflow orchestrator.

**Tech Stack:** Markdown skill/workflow instructions, Bash wrapper, pytest.

**Spec:** Approved bounded design in the user conversation on 2026-09-29; the complete decisions and amendment scope are recorded below so a fresh implementer does not depend on chat history.

## Decisions and Amendment Scope

- This plan is in `.agents/in_progress/` under the repository's current plan lifecycle. Skill-specific outstanding work remains indexed under `skills/conforma-analyze/todo/`; completed work is archived under `skills/conforma-analyze/done/` only after the repository completion rule is satisfied.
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
| [Phase 3.1 — Finalize the context-only result contract](#phase-31--finalize-the-context-only-result-contract) | Implemented; final plan validation pending |
| [Phase 3.2 — Rename and extend the deterministic presenter](#phase-32--rename-and-extend-the-deterministic-presenter) | Implemented; marker integration gap remains |
| [Phase 3.3 — Update workflow instructions and presentation references](#phase-33--update-workflow-instructions-and-presentation-references) | Implemented; final plan validation pending |
| [Phase 3.4 — Deterministic reference check and phased validation](#phase-34--deterministic-reference-check-and-phased-validation) | Historical validation; Phase 4 required |
| [Phase 3.5 — Independent fresh-context implementation review](#phase-35--independent-fresh-context-plan-review) | Historical review complete; plan blocked by Phase 4 |
| [Phase 4.1 — Close marker-contract gaps](#phase-41--close-marker-contract-gaps) | Pending; required before this plan is complete |

## Review Status

Phases 1–3 record historical implementation work. This plan is not complete:
the renderer can still emit `latest-build-missing-violations` without the
presentation validator accepting it, and the marker inventory is duplicated
across the ledger, renderer, and presenter. Phase 4 is the remaining feature
work. The separate script-coverage plan owns the repository-wide 99% gate;
any Python source changed here must pass that plan's dynamic per-script line,
branch, and callable requirements before this plan can be closed.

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

**Definition of Done:** The new and modified tests cover every new contract branch, pass against the intended documents, and fail if a future edit removes or reverses the required safety rules. Any modified Python code also passes the dynamic 99% line, branch, and callable gate from the coverage plan.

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

**Definition of Done:** Focused tests, applicable coverage checks, and the relevant Conforma unit suite pass; any modified Python code meets the dynamic 99% line, branch, and callable gate; the final diff contains the planned hardening plus the explicitly requested existing worktree changes; Phase 1 is committed.

### Phase 1.4 — Reconcile existing worktree scope

**Files:**

- Modify: `skills/conforma-analyze/scripts/violations_coverage.py`
- Modify: `tests/unit/test_conforma_analyze_violations_coverage_extended.py`
- Modify: `skills/conforma-analyze/todo/open-merge-request-enterprise-contract-coverage.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `.agents/in_progress/2026-09-29-conforma-workflow-small-model-hardening.md`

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

**Definition of Done:** The independent review found no Critical issue, all Important findings were addressed, focused coverage tests passed (`142 passed`), any modified Python code meets the dynamic 99% line, branch, and callable gate, and the review fixes are committed.

## Phase 3: Centralized Context Confirmation Presentation

The diagram below is proposed for this amendment. It makes `context.yaml` the only persisted handover for release-context resolution and makes `present_conforma_output.py` the only owner of chat presentation markers and relay instructions.

```mermaid
flowchart LR
    A[resolve_release_context.py] --> B[steps.resolve.result in context.yaml]
    B --> C[present_conforma_output.py context-confirmation]
    C --> D[validated context block]
    C --> E[exact question and options]
    D --> F[assistant relays marked output verbatim]
    E --> F
    B -. invalid or incomplete .-> G[deterministic presenter error]
    G --> H[stop; do not reconstruct output]
```

### Phase 3 status contract

The resolver writes the complete result to `steps.resolve.result` before writing JSON stdout. The presenter reads that result and exits successfully for every structurally valid resolver status, including statuses that require the workflow to stop. It exits non-zero only when the active context or result is missing or malformed; malformed presentation produces no stdout markers.

| Status | Required result fields | Presenter output | User question | Workflow action |
|---|---|---|---|---|
| `resolved` | `status: string`, `confirmation_display: string`, `question_text: string`, `question_options: non-empty list[string]`, resolved release metadata | status marker, complete confirmation display, exact question and options | Yes/No confirmation | On Yes continue to tooling health; on No stop and let the user correct context |
| `ambiguous` | `status: string`, `confirmation_display: string`, `candidates: non-empty list[object]`, `question_text: string`, `question_options: non-empty list[string]` | status marker, complete candidate display, exact selection question and options | Select one candidate | Put the selected version directory into `user_query`, rerun context resolution, then present again |
| `list` | `status: string`, `confirmation_display: string`, `versions: list[object]`; non-empty versions also require `question_text: string` and `question_options: non-empty list[string]` | status marker, complete versions display, and exact selection question/options when versions exist | Select one version when available | Put the selected version directory into `user_query`, rerun context resolution, then present again; stop when no versions exist |
| `not_found` | `status: string`, `confirmation_display: string` | status marker and complete failure display | None | Stop and report the marked output; do not guess a release |
| `error` | `status: string`, `confirmation_display: string`, optional `validation_errors: list[string]` | status marker and complete failure display | None | Stop and report the marked output; follow the Script Failure Policy |

The literal presentation markers are fixed and owned only by `present_conforma_output.py`:

```text
BEGIN_CONTEXT_CONFIRMATION_STATUS
<status>
END_CONTEXT_CONFIRMATION_STATUS
BEGIN_VERBATIM_CONTEXT_CONFIRMATION
<confirmation_display unchanged>
END_VERBATIM_CONTEXT_CONFIRMATION
BEGIN_CONTEXT_CONFIRMATION_QUESTION
<question_text unchanged, when present>

- <question option unchanged>
END_CONTEXT_CONFIRMATION_QUESTION
```

The question block is omitted for `not_found` and `error`. The status marker is included so the workflow can route without parsing resolver JSON. The resolver itself emits no presentation markers or model-facing relay instructions.

### Phase 3.1 — Finalize the context-only result contract

**Files:**

- Modify: `scripts/resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context_extended.py`

**Interfaces:**

- Consumes: the existing resolver result dictionaries for `resolved`, `ambiguous`, `not_found`, `list`, and `error` statuses.
- Produces: `steps.resolve.result` in the active `context.yaml`, containing the complete resolver result required by the presenter.

- [x] Persist the complete resolver result under `steps.resolve.result` for every status when an active run exists, including errors and validation failures.
- [x] Define and implement the persistence ordering: resolve the result; atomically write `steps.resolve.result`; then write successful operational fields under `application`, `environment`, and `resolve`; then emit JSON stdout. A failed or ambiguous rerun replaces only `steps.resolve.result` and does not silently erase the prior operational context.
- [x] When `--output-dir` is supplied without an active run, create and activate the run directory for every resolver status before persisting the result. When no active run and no `--output-dir` exist, retain standalone stdout behavior and return a deterministic error if the context-only presenter is requested.
- [x] Preserve the existing resolved context fields under `resolve` for downstream workflow consumers; do not replace that operational context with the presentation result.
- [x] Keep `context.yaml` as the only persisted handover for resolver output. Do not create a JSON result file or another presentation artifact.
- [x] Keep command-line JSON output only as the existing machine-readable command interface; the workflow documentation must instruct the model to present the context through the presenter, not by relaying resolver stdout.
- [x] Change resolved `question_text` to contain only the final confirmation question. Keep `confirmation_display` as the sole complete context display so the presenter does not duplicate it.
- [x] Add deterministic `question_text` and `question_options` to `ambiguous` and non-empty `list` results so selection questions are resolver output rather than presenter-generated prose.
- [x] Add `validation_errors` to validation-failure results while retaining the attempted resolved metadata needed to diagnose the failure; keep the error `confirmation_display` as the authoritative remediation text.
- [x] Retain deterministic remediation details in error displays; remove only presentation-protocol markers or model-facing relay instructions from resolver output.
- [x] Persist the resolver result under `steps.resolve.result` using the existing `conforma_context_ops.put()` atomic context update API; do not modify `scripts/conforma_context_ops.py`, add a JSON result file, or embed the result in the operational `resolve` section.
- [x] Update tests that previously asserted display fields were excluded from `context.yaml`; they now assert complete `steps.resolve.result` persistence for success and failure paths.

**Definition of Done:** Every resolver status used by the workflow is persisted in `context.yaml`, the resolver does not emit presentation markers or relay instructions, downstream `resolve` data remains compatible, focused resolver tests cover the new context contract, and the modified resolver script passes the coverage plan's 99% line/branch/callable gate.

### Phase 3.2 — Rename and extend the deterministic presenter

**Files:**

- Rename: `skills/conforma-analyze/scripts/present_conforma_report.py` to `skills/conforma-analyze/scripts/present_conforma_output.py`
- Rename: `tests/unit/test_conforma_analyze_present_conforma_report.py` to `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Modify: renamed presenter and its renamed test

**Interfaces:**

- Consumes: active `context.yaml` and the existing generated TODO/DONE preview.
- Produces: marked, validated, verbatim chat output for `context-confirmation` and `todo-done` modes.

- [x] Add explicit subcommands `context-confirmation` and `todo-done`, with `--help` describing both modes and their context-source behavior.
- [x] Make `context-confirmation` read only `steps.resolve.result` from `context.yaml`.
- [x] Keep `--run-dir` supported for both subcommands; accept the subcommand as the required positional mode and resolve the active run when `--run-dir` is omitted.
- [x] Validate malformed YAML, a non-mapping context root, missing `steps.resolve.result`, scalar/list result values, unknown statuses, missing display, wrong question types, empty options, and status-specific required fields with stable errors.
- [x] Emit the exact `confirmation_display` unchanged between dedicated context-confirmation begin/end markers.
- [x] Emit the exact question text and each exact option between separate question markers when present.
- [x] Emit the exact status value between the status markers. Emit deterministic validation errors to stderr and exit non-zero without emitting partial presentation markers.
- [x] Make `todo-done` preserve the existing complete preview validation and submission-question behavior without changing report content.
- [x] Add command-line help coverage proving both explicit modes are discoverable.
- [x] Remove the old script name completely; do not add a compatibility wrapper.

**Definition of Done:** One generic presenter owns all presentation markers and relay-envelope instructions, both modes have unit coverage, invalid context cannot produce partial marked output, no implementation code or test imports the old script name, and the modified presenter passes the coverage plan's 99% line/branch/callable gate.

### Phase 3.3 — Update workflow instructions and presentation references

**Files:**

- Modify: `skills/conforma-analyze/SKILL.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/conforma-analyze/workflows/regenerate-guide.md`
- Modify: `skills/references/script-output-presentation.md`
- Modify any other documentation found by the deterministic reference check

**Interfaces:**

- Consumes: the presenter subcommands and context schema from Phases 3.1 and 3.2.
- Produces: one copyable workflow contract that tells a small model exactly which command to run and which marked output to relay.

- [x] Replace all old presenter references with the new script path and explicit subcommand.
- [x] Replace the current Step 2 instructions, not merely append to them: run the canonical resolver command, then run `~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py context-confirmation`, relay the marked output verbatim, and route by the emitted status marker.
- [x] Define the exact `resolved`, `ambiguous`, `list`, `not_found`, and `error` actions from the Phase 3 status contract, including the exact `conforma_context_ops.py put user_query` and resolver retry commands for selections.
- [x] State that the model must not relay resolver JSON, reconstruct Markdown, omit rows, parse context YAML manually, or compose its own question.
- [x] State that the presenter output is the sole user-visible source for context confirmation and must be copied verbatim from its markers before any question is asked.
- [x] Keep prerequisite presentation unchanged because prerequisite mode is explicitly out of scope.
- [x] Update generic output-presentation rules so marker ownership belongs to the presenter script and source scripts provide structured data only.

**Definition of Done:** All workflow and reference documents use the new presenter command, the context confirmation and report presentation contracts are explicit and non-conflicting, no stale old-script reference remains, and any modified Python script passes the coverage plan's 99% line/branch/callable gate.

### Phase 3.4 — Deterministic reference check and phased validation

**Files:**

- Create or modify: `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Create: `tests/unit/test_conforma_output_references.py`
- Modify: `.agents/in_progress/2026-09-29-conforma-workflow-small-model-hardening.md`

**Interfaces:**

- Consumes: repository text files, presenter source, workflow instructions, and context fixtures.
- Produces: before/after evidence that the rename is complete and a durable handover for every phase.

- [x] Before changing references, run the deterministic repository search and record its seven baseline matches in the phase handover.
- [x] Add a reference-integrity test that scans exactly `scripts`, `skills`, `tests`, `docs`, and `.claude`, excludes `.git`, generated caches, `.agents/todo`, `.agents/in_progress`, `.agents/done`, and itself, constructs the forbidden name without embedding it as one literal token, and fails when the removed filename or old command path appears.
- [x] Run the reference search before reference edits and rerun it after edits; the final scan is clean.
- [x] Add tests for successful context persistence, error persistence, stale operational-context preservation, complete context rows, deferred values, self-service exception files, the reference-only Conforma documentation row, exact status/display/question markers, every implemented status route, malformed context failure, downstream guide compatibility through the existing guide tests, and the old-command absence.
- [x] Run the focused resolver/context suite (`188 passed`), presenter/reference suite (`30 passed`), workflow/wrapper suite (`18 passed`), and combined focused suite (`236 passed`).
- [x] Run `git diff --check`, Ruff on changed Python files, and the full unit suite; record the known unrelated full-suite failure in the handover.
- [x] Update this plan’s phase checklist and handover with commands, test results, reviewer feedback, and remaining decisions.

**Definition of Done:** The old presenter reference has zero active matches, the new presenter contract is fully tested, before/after reference-check evidence is recorded, any modified Python script passes the coverage plan's 99% line/branch/callable gate, and the phase handover allows a fresh model to continue without chat history.

### Phase 3.5 — Independent fresh-context plan review

**Files:**

- Review: this plan and the current repository state; no source edits by the reviewer.
- Update: this plan with review findings and resolutions.

**Interfaces:**

- Consumes: the revised phased plan, existing scripts/tests, and repository conventions.
- Produces: a fresh-context review identifying ambiguity, missing tests, incompatible assumptions, or scope gaps.

- [x] Dispatch an independent reviewer with no prior conversation context and ask it to implement nothing.
- [x] Ask the reviewer specifically whether a small model can execute each phase from the plan alone, whether the context schema is unambiguous, and whether reference-check timing is testable.
- [x] Resolve every Critical or Important finding before implementation.
- [x] Record the reviewer’s findings and fixes in the plan handover.
- [x] Obtain user approval of this reviewed plan before starting Phase 3.1 implementation.
- [x] Initial plan review found two Critical and eight Important gaps; all were resolved before implementation.

**Definition of Done:** The reviewed plan had no unresolved Critical or Important findings, the user explicitly approved the reviewed plan, and implementation started only after that approval.

## Phase 4: Marker Contract and End-to-End Presentation Validation

This phase is added by the review of the implemented workflow. It addresses a
real remaining failure mode: the renderer and presenter can disagree about the
set of valid section markers.

### Phase 4.1 — Close marker-contract gaps

**Files:**

- Modify: `skills/conforma-analyze/scripts/violation_section_ledger.py`
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Modify: `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Modify or create: the derived renderer and ledger owner tests

**Interfaces:**

- Consumes: the existing section-ledger identifiers, renderer output, and
  `present_todo()` validation contract.
- Produces: one authoritative marker inventory and a validation path that
  accepts every section the renderer is allowed to emit while rejecting
  unknown or structurally invalid sections.

- [ ] Make `violation_section_ledger.py` the authoritative marker source. It
  must export the supported section identifiers plus structural rules stating
  each section's expected TODO/DONE kind and whether a Markdown table is
  required. The presenter must import those rules rather than maintain a
  second inventory.
- [ ] Keep `latest-build-missing-violations` as a supported section because
  the ledger and renderer already emit it; add it to the shared contract with
  its actual expected kind and table requirement.
- [ ] Add an end-to-end unit test that builds a representative guide containing
  policy-changed and latest-build-missing sections, renders it, and validates
  the generated TODO/DONE content through `present_todo()`.
- [ ] Add negative tests for an unknown marker, a missing required table, and a
  prose-only marker incorrectly containing a table.
- [ ] Run focused marker, renderer, and presenter tests after each change.
- [ ] Run the dynamic coverage gate for every modified script; each must meet
  99% line coverage, 99% branch coverage where applicable, and executed
  meaningful callable bodies.

**Definition of Done:** The renderer-to-presenter integration test passes, the
ledger is the sole authoritative marker contract, all marker validation
failures are deterministic, focused tests pass, and every modified Python
script passes the coverage plan's 99% line/branch/callable gate.

### Phase 4.2 — Validate and hand over

- [ ] Run the focused marker and workflow tests, the relevant full Conforma
  unit-test subset, and the dynamic coverage gate.
- [ ] Run Ruff and `git diff --check`.
- [ ] Dispatch an independent fresh-context reviewer with no implementation
  authority; resolve every Critical or Important finding.
- [ ] Add a Phase 4 Handover recording files, commands, exact test results,
  coverage results, reviewer findings, and the next action.

**Definition of Done:** Phase 4 has reproducible test and coverage evidence,
an independent review with no unresolved Critical or Important findings, and a
handover sufficient for a fresh worker to continue or close the plan.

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
- **Commit:** The all-worktree commit is being amended now; the amended commit message includes `.agents/in_progress/2026-09-29-conforma-workflow-small-model-hardening.md`.
- **Review:** Fresh-context reviewer found no Critical issues and identified Important findings; all listed amendments were applied and retested.
- **Post-review focused tests:** `142 passed` for Enterprise Contract coverage tests; workflow/wrapper tests remain `18 passed`.
- **Full-suite status after amendments:** `2872 passed, 5 skipped, 1 failed`; the single failure is the pre-existing broken path-reference check for three unrelated links in `skills/conforma-remedy/todo/README.md`, `skills/conforma/TODO.md`, and `skills/conforma/todo/README.md`.
- **Repository checks after amendments:** focused workflow, wrapper, and coverage tests `160 passed`; internal-reference, workflow-determinism, and whitespace checks passed.
- **Next:** Independent review is complete; the amended commit and clean worktree remain to be verified.

## Handover — Phase 3 Planning

- **Decisions recorded:** Reuse and rename the existing presenter; support only `context-confirmation` and `todo-done`; remove the old filename without a compatibility wrapper; use `context.yaml` as the only persisted resolver handover; keep prerequisite presentation out of scope; keep deterministic remediation text in resolver results; centralize markers and relay instructions in the presenter.
- **Fresh-context review:** Reviewer `Euler` completed an independent read-only review with no prior conversation context.
- **Review findings:** Two Critical issues were reported: undefined resolver-status behavior and unnamed/incomplete presentation markers. Eight Important issues were reported: contradictory old workflow instructions, incomplete persistence semantics, incomplete validation-error schema, unspecified malformed-context behavior, undefined question schema, missing downstream compatibility coverage, contradictory reference-scan scope, and missing executable validation commands.
- **Resolutions applied before implementation:** Added the five-status contract table; fixed marker names and byte-level output order; defined context-only persistence and stale operational-context behavior; defined validation-error and question schemas; required explicit Step 2 replacement; defined exact reference scan roots/exclusions; added before/after reference-test procedure; added exact focused test commands; defined `--run-dir`, exit status, and no-partial-output behavior.
- **Implementation status:** Phase 3 implementation is complete in the working tree. The follow-up implementation review found no Critical issues and six Important issues; all six were addressed before handoff.
- **Implementation reviews:** Reviewer `Dirac` found no Critical issues. Important findings covered result-first persistence, empty and terminal status question handling, stricter presenter schemas, contradictory release auto-continue wording, command sequencing, and stale handover. Reviewer `Wegener` then found one remaining Important contradiction in the auto-continue section and two Minor schema/help gaps. Reviewer `Raman` found four remaining Important issues involving optional Slack wording, empty-list routing, stale empty-list questions, and `--output-dir` help. Reviewer `Hubble` found two remaining Important contradictions involving the optional Slack requirement and a combined resolver/list-presenter command block. All were addressed: required checks are distinguished from optional Slack, persistence writes the result before operational fields, empty lists and terminal statuses emit no question, schema checks cover metadata and item shapes including unhashable statuses and stale empty-list questions, optional Slack follows its emitted question, empty lists stop, and every dependent command is in its own tool call.
- **Validation:** Final focused resolver, context, presenter, reference, workflow, wrapper, guide, and workflow-determinism tests pass (`517 passed`); Ruff and `git diff --check` pass. The full unit suite reports `2928 passed, 5 skipped, 1 failed` because of three pre-existing broken path references unrelated to this change.
- **Remaining:** The working tree cannot create `.git/index.lock` in this managed session, so no commit was created. The unrelated path-reference failure remains outside this change’s scope.

## Current Review State

The preceding handovers are historical records from the earlier implementation
session; they are not current completion evidence. At the review checkpoint:

- Current implementation baseline: commit `a890409`.
- Current worktree: both plan files have uncommitted review updates; no source
  or test files were changed by this review.
- Phase 4 implementation in progress: the ledger now exports the shared
  presentation rules, the presenter derives its inventory from that contract,
  the renderer emits valid fallback table separators, and an end-to-end
  latest-build marker test passes.
- Phase 4 marker work: implemented. Negative marker-contract tests, renderer
  fallback-table coverage, and renderer-to-presenter end-to-end validation now
  pass; the scoped `conforma-analyze` coverage gate is green.
- Remaining Phase 4 work: obtain the independent implementation review and
  keep the plan open until the repository-wide coverage plan is complete.
- Coverage dependency: after Phase 4, rerun the dynamic
  `conforma-analyze` 99% line/branch/callable gate from the separate coverage
  plan before declaring this plan complete.
