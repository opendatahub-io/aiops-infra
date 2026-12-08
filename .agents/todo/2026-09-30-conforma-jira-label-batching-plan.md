# Conforma Jira Label Batching Implementation Plan

Status: PLAN READY — REVIEWED; IMPLEMENTATION NOT STARTED

This plan is tool-agnostic. Workers follow repository instructions, use the
phase-step checklist, and report handovers to the parent agent.

Goal: Reduce the runtime of independent Conforma Jira labeling by discovering and applying labels in sequential label-specific batches while enforcing strictly above 99% line, branch, and callable coverage for every added or modified script.

Architecture: Keep the existing deterministic Jira workflow and additive set-then-verify writes. Add a missing-label filter to candidate discovery, run a conforma batch followed by a conforma-violation batch, and only enrich candidates in the active batch with comments and history. Reuse the existing canonical test-owner and dynamic coverage infrastructure, adding strict threshold enforcement rather than introducing a second coverage system.

Tech Stack: Python 3.11, Jira Python client wrappers, pytest, coverage.py with branch measurement, Ruff, Bash Git hooks.

Spec: Approved bounded design in the conversation on 2026-09-30.

## Phase checklist

| Phase and step | Status |
|---|---|
| [Phase 0.1 — baseline and dirty-worktree ownership](#phase-01-baseline-and-dirty-worktree-ownership) | READY |
| [Phase 1.1 — strict coverage policy and owner tests](#phase-11-strict-coverage-policy-and-owner-tests) | APPLIED; VERIFY |
| [Phase 1.2 — hook and continuous-integration strictness](#phase-12-hook-and-continuous-integration-strictness) | PARTIALLY APPLIED |
| [Phase 2.1 — missing-label discovery contract](#phase-21-missing-label-discovery-contract) | READY |
| [Phase 2.2 — sequential batch planning and application](#phase-22-sequential-batch-planning-and-application) | READY |
| [Phase 2.3 — retry and failure-state contract](#phase-23-retry-and-failure-state-contract) | READY |
| [Phase 3.1 — workflow rendering and contract tests](#phase-31-workflow-rendering-and-contract-tests) | READY |
| [Phase 4.1 — full validation and handover](#phase-41-full-validation-and-handover) | READY |

## Proposed architecture

~~~mermaid
flowchart TD
  A[Load context and violations] --> B[Discover references once]
  B --> C[Phase 2.1: candidates missing conforma]
  C --> D[Enrich active candidates only]
  D --> E[Plan conforma actions]
  E --> F{Read-only?}
  F -->|yes| G[Phase 2.2: discover missing violation label]
  F -->|no| H[Retry phase-one writes up to 3 attempts]
  H --> I{Any required failure?}
  I -->|yes| J[Persist failed result; phase two not_run]
  I -->|no| K[Phase 2.2: candidates missing conforma-violation]
  G --> K
  K --> L[Enrich active candidates only]
  L --> M[Plan or apply violation-only actions]
  M --> N[Persist batches and context status]
~~~

The diagram is proposed in this document. The implementation must render
deterministic script output verbatim and keep one confirmation for all label
operations.

## Global Constraints

- Every added or modified script MUST have its conventionally derived owner test file, even when another existing test file already exercises the code.
- Every added or modified script MUST exceed 99% line, branch, and callable coverage; callable coverage includes main(), private helpers, nested functions, methods, and error handlers.
- Structurally unmeasurable code may be excluded by the coverage analyzer; coverage pragmas are prohibited for otherwise executable code.
- Coverage enforcement MUST use the existing Python coverage.py --branch and AST callable analysis; the existing Bash hook is orchestration and requires syntax/execution checks, not Bash coverage tooling.
- Jira labeling MUST remain additive, idempotent, set-then-verified, deterministic, and confirmation-gated.
- Jira authentication, search, enrichment, and write failures MUST remain explicit failures; no empty-result fallback is allowed.
- Existing unrelated worktree changes MUST be preserved.
- Test workers may edit only their assigned file/test area; the parent agent owns integration, conflict resolution, final verification, and the final summary.
- Test development MUST use parallel narrowly scoped workers where independent work exists, with no more than 10 workers in parallel.
- Redundant tests may be consolidated only after equivalent behavior is demonstrated; every consolidation MUST be recorded in the phase handover.
- The existing .githooks/pre-commit hook remains the classic hook and MUST run the full default test suite and all repository safeguards.

## Review Focus

- A ticket already carrying conforma MUST be excluded from the first batch, while an empty-label ticket MUST remain discoverable.
- A ticket labeled conforma but missing conforma-violation MUST be eligible for the second batch without receiving a duplicate conforma write.
- A legacy exception ticket MUST never receive conforma-violation.
- If the first batch partially fails, the result MUST preserve per-ticket failures and MUST NOT falsely report the second batch as completed.
- The read-only plan and confirmed apply run MUST use the same two-phase ordering, with phase two queried after phase-one writes.

---

### Task 1: Apply repository coverage and hook policy

Files:
- Modify AGENTS.md
- Modify CONTRIBUTING.md
- Modify tests/check_script_coverage.py
- Test tests/unit/test_check_script_coverage.py
- Modify .githooks/pre-commit

Interfaces:
- Consumes the existing check_targets(report, targets, minimum, repo_root) and coverage.py --branch execution.
- Produces strict coverage mode that fails when any measured ratio is exactly 99% or lower, plus an enabled hook invocation using that mode.

- [ ] Step 1: Write failing strict-threshold tests.

Add tests proving that check_targets(..., strict=True) rejects exactly 99% and accepts 100%, and that main() passes strict mode when invoked with --strict. Keep subprocess calls mocked.

- [ ] Step 2: Run the focused tests and verify failure.

Run:
  python3 -m pytest tests/unit/test_check_script_coverage.py -q

Expected: the new strict-mode tests fail because the gate has no strict option yet.

- [ ] Step 3: Implement strict coverage mode.

Extend the gate with a strict parameter on _passes_ratio, check_targets, and format_report. Strict mode must compare ratio > threshold; normal mode remains ratio >= threshold. Add --strict to main(). Keep zero-branch scripts explicitly not_applicable, and keep structurally empty or stub callables as the only AST exclusions.

Update .githooks/pre-commit to invoke:
  python3 tests/check_script_coverage.py --min 99 --strict

Add to AGENTS.md the policy for canonical owner files, strict above-99% line/branch/callable coverage, all callable categories, no executable coverage pragmas, test-consolidation handovers, parallel worker expectations, and the existing hook/tool choice.

- [ ] Step 4: Run the focused tests and strict gate.

Run:
  python3 -m pytest tests/unit/test_check_script_coverage.py -q
  python3 tests/check_script_coverage.py --min 99 --strict

Expected: focused tests PASS; the full gate either PASSes or reports exact existing script/test gaps that must be fixed before completion.

- [ ] Step 5: Record the phase handover.

Record worker reports, files changed, commands run, failures, remaining risks, and either Test consolidation: none or the exact equivalence proof for any consolidated tests.

### Task 2: Add missing-label candidate filtering

Files:
- Modify scripts/conforma_jira_ticket_ops.py
- Test tests/unit/test_conforma_jira_ticket_ops.py

Interfaces:
- Consumes existing discover_conforma_candidates() pass generation and discover_conforma_tickets() independent mode.
- Produces discover_conforma_candidates(..., missing_label: str | None = None, references: list[dict] | None = None) and the corresponding discover_conforma_tickets parameters.

- [ ] Step 1: Dispatch the narrowly scoped test worker.

Dispatch one fresh worker for only scripts/conforma_jira_ticket_ops.py and the relevant sections of tests/unit/test_conforma_jira_ticket_ops.py. It must inspect existing changes first, make no unrelated edits, and report files changed, tests run, failures, and remaining risks.

Acceptance criteria for that worker:
  - Candidate JQL contains an empty-or-not-in clause for the requested label.
  - Empty labels remain discoverable through labels is EMPTY.
  - An explicit reference list prevents a second discover_jira_references lookup.
  - Existing unfiltered callers remain compatible.

The worker must not change AGENTS.md, the coverage gate, workflow documentation, or unrelated tests.

- [ ] Step 2: Run focused Jira tests and verify failure.

Run:
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q

Expected: the new parameter/JQL tests fail before implementation.

- [ ] Step 3: Implement the filtered discovery contract.

Add one escaped helper that returns:
  (labels is EMPTY OR labels not in ("escaped_label"))

When missing_label is set, append that clause to every candidate pass, including the direct-reference pass. Leave existing unfiltered callers unchanged. Add an explicit references argument: None discovers Merge Request references as before; a supplied list is reused without another external lookup. Preserve pagination completeness checks and mapping annotations.

- [ ] Step 4: Run focused Jira tests.

Run:
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q

Expected: all existing and new discovery tests PASS.

- [ ] Step 5: Record the phase handover.

Review the worker result and record files changed, tests run, failures, risks, and any demonstrated test consolidation. The parent agent must resolve overlap before continuing.

### Task 3: Implement sequential label batches

Files:
- Modify scripts/conforma_jira_ticket_ops.py
- Test tests/unit/test_conforma_jira_ticket_ops.py

Interfaces:
- Consumes filtered discovery from Task 2 and existing plan_self_heal_labels() classification rules.
- Produces a batch-oriented label_conforma_tickets() result with ordered conforma and conforma-violation batch records and unchanged confirmation/apply CLI behavior.

- [ ] Step 1: Add failing orchestration tests.

Add tests proving:
  - Read-only planning calls discovery in missing_label order conforma, then conforma-violation.
  - Apply mode completes all conforma updates before phase-two discovery.
  - A conforma-labeled ticket missing conforma-violation receives only the violation label.
  - A legacy exception never receives conforma-violation.
  - A phase-one write failure is preserved and an unrun phase is not reported as successful.
  - jira_labelling.json contains ordered batch records and top-level totals remain available.

- [ ] Step 2: Run focused Jira tests and verify failure.

Run:
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q

Expected: the new batch-order and phase-specific tests fail against the single combined discovery plan.

- [ ] Step 3: Implement the two-phase planner and applier.

Refactor label_conforma_tickets() to load context, violations, and Merge Request references once; discover candidates missing conforma, enrich only that filtered set, and plan/apply only conforma; then discover candidates missing conforma-violation after phase-one writes, enrich only that filtered set, and plan/apply only conforma-violation.

Preserve per-ticket update, verification, error action, report-file, context-step, and confirmation semantics. Include ordered batch summaries with label, discovered count, planned count, and actions, while retaining top-level totals for existing consumers. Read-only mode must never write Jira labels. Apply mode must perform phase-one writes before phase-two discovery. Do not introduce bulk Jira APIs or concurrent writes.

- [ ] Step 4: Run focused tests and strict script coverage.

Run:
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict

Expected: focused tests PASS and the modified script exceeds 99% line, branch, and callable coverage. Exercise main(), command dispatch, private helpers, nested functions, and error handlers through tests rather than pragmas.

- [ ] Step 5: Record the phase handover.

Record worker reports, integration decisions, tests, failures, remaining risks, and any removed tests with equivalence evidence.

### Task 4: Update workflow presentation and deterministic tests

Files:
- Modify skills/conforma-analyze/workflows/full-analysis.md
- Test tests/unit/test_conforma_jira_ticket_ops.py
- Test tests/unit/test_check_script_coverage.py

Interfaces:
- Consumes the batch-oriented JSON result and existing workflow command contract.
- Produces documentation that tells the workflow to render batch output verbatim and preserve confirmation-before-apply.

- [ ] Step 1: Update workflow documentation.

Describe the read-only command as two sequential discovery/planning batches, require rendering each batch count/action from script output, and keep the exact confirmation question before apply. State that phase-two discovery occurs after phase-one writes in apply mode and partial failures are reported independently.

- [ ] Step 2: Add output-contract tests.

Assert jira_labelling.json contains ordered batch records, top-level totals remain available, zero-plan runs do not emit a confirmation question, and strict coverage report text is deterministic.

- [ ] Step 3: Run repository checks.

Run:
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_check_script_coverage.py -q
  python3 tests/check_workflow_determinism.py
  python3 tests/check_test_coverage.py --all-conforma
  python3 tests/check_script_coverage.py --min 99 --strict

Expected: all commands PASS. If a pre-existing script is below the new policy, fix its tests in its canonical owner file; do not lower the threshold or add a coverage pragma.

### Task 5: Final integration and hook verification

Files:
- Verify .githooks/pre-commit
- Verify .git/config through git config --get core.hooksPath
- Review all files changed by Tasks 1–4

- [ ] Step 1: Run the full default suite.

Run:
  python3 -m pytest

- [ ] Step 2: Run hook-equivalent checks.

Run:
  git config --get core.hooksPath
  test "$(git config --get core.hooksPath)" = ".githooks"
  test -x .githooks/pre-commit
  git diff --check
  python3 tests/check_script_coverage.py --min 99 --strict

If core.hooksPath is not .githooks, enable it with git config core.hooksPath .githooks. Do not commit .git/config.

- [ ] Step 3: Review the complete diff.

Confirm no user changes were overwritten, no unrelated files were added, every modified script has its canonical test owner, all scripts exceed the strict threshold, and no credentials or runtime files are staged.

- [ ] Step 4: Final handover.

Report exact files changed, full and focused test commands, coverage percentages for modified scripts, hook status, worker reports, failures resolved, remaining risks, and test consolidations. Do not claim a worker result unless dispatch returned a result.

## Normative review addendum

This addendum resolves the independent fresh-context review. Where the earlier
task text is less specific, this addendum is authoritative.

### Phase 0.1 — baseline and dirty-worktree ownership

- Record git status and the complete diff before touching overlapping files.
- Preserve existing user changes in AGENTS.md, CONTRIBUTING.md, the hook,
  coverage gate, tests, TODO index, and runtime state.
- Keep this plan in `.agents/todo/` and keep the feature TODO in
  skills/conforma-analyze/todo/. Do not move either file to a harness-specific
  home directory.
- This review request does not authorize Jira batching implementation or a
  commit. During later implementation, fold the plan and TODO changes into the
  feature commit.

Definition of Done: the baseline ownership list is recorded in the TODO
handover, no unrelated change is overwritten, and the plan/TODO status says
implementation has not started.

### Phase 1.1 — strict coverage policy and owner tests

The strict gate must compare exact rational ratios with > 99%, not rounded
display percentages and not a coarse 99.01% threshold. The canonical owner
file for tests/check_script_coverage.py is tests/unit/test_check_script_coverage.py.
The canonical owner file for scripts/conforma_jira_ticket_ops.py is
tests/unit/test_conforma_jira_ticket_ops.py. Every new script gets its own
derived owner file even if another test imports it.

Definition of Done: modified scripts have line, measured branch, and callable
coverage strictly above 99%; every executable branch is tested; only
structurally unmeasurable code can be excluded; and the focused owner tests,
Ruff, and strict gate pass.

### Phase 1.2 — hook and continuous-integration strictness

Modify the existing .githooks/pre-commit, .github/workflows/scripts-test.yaml,
and .github/workflows/skills-test.yaml so each invokes:

    python3 tests/check_script_coverage.py --min 99 --strict

The hook remains Bash orchestration and is validated with bash -n and an
equivalent execution check; no Bash coverage tool is required. The hook must
continue to run the full default suite, staged Ruff, canonical owner checks,
repository safety checks, workflow determinism, and strict coverage. The
continuous-integration workflow files are documentation/configuration and do
not require a derived Python owner test.

Definition of Done: local and continuous-integration enforcement use the same
strict command, the hook is executable, and core.hooksPath is .githooks.

### Phase 2.1 — missing-label discovery contract

Use these exact signatures, with the new arguments keyword-only:

    def discover_conforma_candidates(
        violations: list[dict], analyzed_release: str,
        projects: list[str] | None = None,
        include_details: bool = False, *,
        missing_label: str | None = None,
        references: list[dict] | None = None,
    ) -> dict

    def discover_conforma_tickets(
        projects: list[str] | None = None,
        labels: list[str] | None = None,
        violations: list[dict] | None = None,
        release: str = "", independent: bool = False, *,
        missing_label: str | None = None,
        references: list[dict] | None = None,
        include_details: bool = False,
    ) -> list[dict]

The helper _missing_label_clause(label: str) must escape backslashes before
double quotes and produce:

    (labels is EMPTY OR labels not in ("escaped_label"))

Apply it to every candidate pass, including direct references. Test quotes,
backslashes, empty labels, references=[], references=[...], pagination, and
existing callers without new arguments. Fetch comments/history only when
include_details is true for candidates in the active batch.

Definition of Done: both searches exclude tickets already carrying the active
label, retain unlabeled tickets, and preserve deterministic pagination and
failure behavior.

### Phase 2.2 — sequential batch planning and application

The script loads context, violations, and Merge Request references once. It
then creates exactly two ordered batch records:

1. conforma: discover missing conforma and plan only conforma additions;
2. conforma-violation: discover missing conforma-violation and plan only
   conforma-violation additions.

Phase two MUST filter its plan to the violation label. In read-only mode it
uses a virtual post-phase-one label state for planning, so a ticket missing
both labels produces at most one conforma action and one violation action, not
duplicate conforma proposals. In apply mode phase-one writes finish before
phase-two discovery begins. One confirmation covers both batches.

When coverage violations are available, conforma labeling uses the existing
confirmed-evidence gate. Without violation context, use only deterministic
discovery evidence already supported by the script. Legacy exception tickets
never receive conforma-violation. Unrelated labels are preserved.

Definition of Done: read-only mode performs no writes; apply mode has the
required ordering; phase two is violation-only; no duplicate conforma action
exists; and the stable result schema is emitted.

### Phase 2.3 — retry and failure-state contract

Retry each operation independently, with at most three total attempts:

- paginated search pages;
- comments and history enrichment;
- label update calls;
- verification reads.

Retry network, timeout, and server-failure conditions. Do not retry
authentication, permission, invalid-JQL, validation, or mapping failures.
After exhaustion, record the operation, ticket key when applicable, attempts,
and sanitized error text.

All phase-one candidates may finish their individual attempts so every failure
is reported. If any required phase-one search, enrichment, update, or
verification operation fails, phase one is failed, overall status is failed,
and phase two is not_run with not_run_reason=phase_one_failed. A phase-two
failure produces failed overall status after its own actions are recorded.
Search/enrichment failures must still persist jira_labelling.json and context
status; never turn them into successful empty results.

Definition of Done: first, second, third, exhausted, terminal, search,
enrichment, update, verification, and persistence failure paths have tests;
the report and context status are always auditable; and no false success is
possible.

### Stable jira_labelling.json contract

Use these keys and statuses:

    {
      "status": "pending_confirmation | completed | failed",
      "discovered": 0, "planned": 0, "applied": 0, "failed": 0,
      "not_run": 0,
      "batches": [
        {
          "label": "conforma",
          "status": "planned | completed | failed | not_run",
          "discovered": 0, "planned": 0, "applied": 0, "failed": 0,
          "actions": [], "errors": []
        }
      ],
      "apply": false, "release": ""
    }

The second batch adds not_run_reason when it does not execute. Read-only plans
with actions are pending_confirmation; zero-action read-only plans are
completed. Context step status follows the top-level status.

### Phase 3.1 — workflow rendering and contract tests

Modify skills/conforma-analyze/workflows/full-analysis.md and its canonical
owner tests in tests/unit/test_conforma_analyze_workflow_contract.py. The
workflow must render display, batch records, actions, errors, and the exact
single confirmation from script output. It must document that phase two is
not_run after a failed phase one, while preserving the existing optional-label
workflow exception: the failure is reported and Jira ticket work may continue
only as already specified by the workflow.

Definition of Done: workflow prose, script schema, and contract tests agree;
workflow determinism passes; no behavior exists only in prose.

### Phase 4.1 — full validation and handover

Run the full suite, canonical owner check, strict coverage gate, workflow
determinism, Ruff, Bash syntax, hook-equivalent safeguards, git diff check, and
runtime-file check. The targeted strict command must use a supported scope:

    python3 tests/check_script_coverage.py --min 99 --strict

or, for all root scripts only:

    python3 tests/check_script_coverage.py --scope-prefix scripts/ --min 99 --strict

Do not use --scope-prefix with a file path; it accepts directory prefixes.

Definition of Done: full validation passes, every modified script has its
canonical owner test and exceeds 99% in all measured dimensions, and the TODO
handover contains files, commands, coverage, worker reports, failures, risks,
and test-consolidation evidence. The TODO remains in todo/ until the user
confirms completion.

## Review handover

User decisions confirmed 2026-09-30:

- Keep the plan under `.agents/todo/` until implementation starts.
- Review only for now; implementation is not authorized by this review.
- Retry each retryable Jira operation up to three attempts, then fail.
- Use one confirmation for all Jira label operations.
- Preserve the confirmed-evidence gate when violation context exists.

Fresh independent review findings resolved by this addendum:

- tool-specific execution references removed;
- phase structure, checklist, diagram, and per-phase Definition of Done added;
- exact signatures, JSON schema, virtual read-only state, and failure matrix added;
- continuous-integration strict commands and workflow contract owner added;
- unsupported file-level coverage scope command removed;
- retry, persistence, not_run, escaping, direct-reference, and error-path tests specified;
- dirty-worktree ownership and durable handover requirements added.

Test consolidation: none.
