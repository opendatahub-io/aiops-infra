# Conforma Analyze Unattended Execution Implementation Plan

> **For agentic workers:** Execute this plan on the owning branch. The user approved it and authorized in-session implementation on 2026-11-25. Keep each implementation change and this plan's checklist and handover together in green commits. Do not run live Jira writes or publish a guide during validation.

**Goal:** Let Codex complete `conforma-analyze` and guide regeneration without waiting for user answers when a run explicitly selects `unattended_all_writes`, while keeping `interactive` as the default and enforcing all write authorization in scripts.

**Architecture:** Persist an explicit execution mode in the active run's `context.yaml`. Shared context operations resolve authorization from that mode or a recorded interactive confirmation and the exact current preview. Existing analysis scripts own deterministic unattended decisions for prerequisite, release, health, Jira, and guide-publication stages. The agent remains a sequential command runner that presents script-generated output verbatim.

**Tech Stack:** Python 3.11, the existing YAML run context, `argparse`, pytest, `coverage.py --branch`, repository callable coverage analysis, and `~/.conforma/bin/conforma_run.sh`.

**Specification:** [2026-11-22 Conforma Analyze Unattended Execution Design](../../docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md). The user approved the specification on 2026-11-25.

## Brief

- **Intent:** Enable an explicitly selected unattended run mode for `conforma-analyze`, with script-enforced authorization for its existing Jira and GitHub writes and deterministic stop conditions for unresolved inputs or failures.
- **Owning branch:** `feat/conforma-analyze-unattended`, based on `skill/conforma` at `d65a1c6`; integration target: `skill/conforma` after re-verification.
- **Worktree:** `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/feat/conforma-analyze-unattended` (removed after integration).
- **Default-branch brief:** Created on local `main` at `c2d0398` before implementation and removed after the complete plan was archived on `skill/conforma`.
- **Specification:** `docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md`.
- **Continue on the owning branch:** Implementation was completed in the named worktree and integrated into `skill/conforma` on 2026-11-25.

## Global Constraints

- `interactive` remains the default. Only an explicit run-level selection of `unattended_all_writes` authorizes unattended Jira and GitHub writes.
- Do not select unattended mode from an environment variable, inferred request text, a previous run, or an active-run symlink alone. Persist the mode in the context created for this run.
- Do not record unattended policy authorization as if the user confirmed an individual action. Record the authorization source separately from the decision state.
- Every external write requires the current run's valid authorization and a complete, current preview or generated artifact. Missing, stale, altered, malformed, or incomplete state blocks the write.
- Existing preview fingerprints, per-ticket reconciliation, bounded retry behavior, read-back verification, and duplicate prevention remain in force.
- Preserve the existing interactive confirmation gates. Interactive direct script calls must also require persisted user confirmation before writing.
- Required authentication, dependencies, repository access, and `~/.conforma/` access must be available before the workflow starts. Never ask for secrets in chat or copy them into `context.yaml` or reports.
- Slack remains optional. Unattended runs record that Slack coverage was disabled when credentials are unavailable; they never silently omit the source.
- Ambiguous release selection, required prerequisite failure, unsafe tooling health, failed required stages, and invalid report validation produce terminal deterministic outcomes. The agent never guesses or switches to manual analysis.
- Keep dependent workflow steps sequential. Use the existing long-task runner and its emitted wait commands. Do not add manual polling or parallel shell execution.
- Use `~/.conforma/bin/conforma_run.sh` for every workflow command after the documented one-time bootstrap. If the wrapper is unavailable afterward, stop with deterministic setup remediation; do not execute a direct `python3` workflow fallback.
- Keep analysis, coverage, source data, and report semantics unchanged. Do not add new Jira or GitHub actions.
- No live Jira mutations, GitHub guide publication, or cleanup calls are allowed during implementation verification. Mock external clients in tests.
- Every added or modified script has its conventionally derived owner test. Every modified script must exceed 99% line, branch, and callable coverage without excluding executable code.
- Preserve all existing user changes in the original `skill/conforma` worktree. Before implementation, inspect its staged, unstaged, and untracked changes and resolve overlap on the owning worktree without discarding or committing those changes.
- The current `.githooks/pre-commit` runs the complete default test suite and repository safeguards before every commit. It does not support the requested focused-per-commit and full-at-merge cadence. Do not bypass the hook.
- Do not push, publish, or integrate without showing the completed changes and verification results and receiving explicit user authorization.

## Review Focus

1. A new run without a mode uses `interactive`; an explicit unattended selection is persisted in that run only.
2. A resolved release may proceed unattended only after the existing structured validation passes. Ambiguous, missing, and empty release selections stop without choosing a candidate.
3. Missing required credentials stop before any analysis or external write. Missing optional Slack credentials disable Slack coverage with a recorded warning.
4. `healthy` and `no_runs` tooling outcomes follow their documented behavior; `in_progress` waits through the bounded monitor; `unhealthy`, `error`, timeout, or monitor failure stop without a proceed prompt.
5. Jira label and ticket writes require either persisted interactive confirmation or unattended policy authorization tied to the exact preview fingerprint.
6. Guide publication requires the same active run's authorization and the current validated guide. A direct script or function call cannot bypass this check.
7. Required failures and partial write outcomes cannot produce a successful complete status or trigger later writes. Re-running reconciles existing results without duplicating tickets, labels, comments, guide publication, or cleanup.
8. The unattended skill path has no `AskQuestion`, Claude Code permission-dialog, or Bash-description dependency, and the workflow-step count agrees with the actual workflow.

---

## Plan Ownership and Baseline

- **Owning branch:** `feat/conforma-analyze-unattended`.
- **Owning worktree:** `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/feat/conforma-analyze-unattended`.
- **Source baseline:** `skill/conforma` at `d65a1c6bd9bda8dc68d6ca0b1c62b4f7070f1378`, after the required fetch. The feature worktree was created from this commit.
- **Source branch tracking state:** The fetched `origin/skill/conforma` is at `3e5fd13`; local `skill/conforma` is 56 commits ahead. Do not push these commits or use the remote tracking branch as the source baseline.
- **Integration target:** `skill/conforma`, because the fetched `origin/main` at `75ac1b3` does not contain the Conforma analysis skill or its workflow scripts. The target was verified before integration and fast-forwarded to the implementation commit.
- **Existing related work:** `.agents/plans/2026-09-30-conforma-analyze-confirmation-gates-plan.md` and `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md` describe fail-closed Jira confirmation state. This plan extends that state model with `unattended_policy_authorized`; implement the shared state model once, update the existing record to point here when implementation begins, and keep this as the sole active implementation plan for the combined authorization work.
- **User worktree:** `/home/wznoinsk/dev/opendatahub-io/aiops-infra` is on `skill/conforma` at the same source commit and contains unrelated staged, unstaged, and untracked changes. The implementation worktree does not contain those edits. Inspect them before implementing overlapping paths and retain them for later integration.
- **Specification state:** The approved design document is present but uncommitted in the owning worktree. Include it with the first green implementation unit; do not create a plan-only implementation commit.
- **Plan start:** The user approved the plan and requested in-session implementation on 2026-11-25. This same plan is in `.agents/in_progress/`, and the existing skill TODO links here without a filename change.
- **Implementation approval:** The user approved in-session implementation on 2026-11-25. The plan is in `.agents/in_progress/`, and implementation has started in this worktree.
- **Integration approval:** The user explicitly authorized integration into `skill/conforma` and completion on 2026-11-25. No push was authorized or performed.

## File Map

| File | Responsibility |
|---|---|
| `scripts/init_conforma_run.py` | Accept and persist the explicit execution mode when creating a run. |
| `scripts/conforma_context_ops.py` | Validate the execution mode, record action authorization, and resolve whether a write is authorized for the active run and exact preview. |
| `scripts/resolve_release_context.py` | Record resolved context as accepted by unattended policy only after current context validation; stop on ambiguous or missing release data. |
| `scripts/verify_conforma_prerequisites.py` | Disable optional Slack coverage without prompting in unattended mode and return terminal remediation for required failures. |
| `skills/conforma-tooling-health/scripts/check_tooling_health.py` | Emit deterministic unattended actions for healthy, no-runs, in-progress, and unsafe health states. |
| `scripts/conforma_jira_ticket_ops.py` | Guard Jira labeling and ticket mutations with persisted authorization and preview validation; suppress questions in unattended previews and stop after a failed label write. |
| `AGENTS.md` | Scope the interactive confirmation rule so explicit unattended Conforma runs follow script-enforced authorization. |
| `skills/conforma-analyze/scripts/submit_resolution_guide.py` | Default to preview-only behavior and require active-run authorization for guide publication and its existing cleanup and Jira comments. |
| `skills/conforma-analyze/scripts/generate_resolution_guide.py` | Reject failed required stages and produce deterministic final run outcome data. |
| `skills/conforma-analyze/scripts/present_conforma_output.py` | Present mode-aware deterministic output without emitting an interactive question for unattended runs. |
| `skills/conforma-analyze/SKILL.md` | Define the mode and correct the mismatch between the stated and actual workflow step counts. |
| `skills/conforma-analyze/workflows/full-analysis.md` | Specify the ordered, no-question unattended path and preserve interactive behavior. |
| `skills/conforma-analyze/workflows/regenerate-guide.md` | Apply the active run's authorization rules to guide regeneration and publication. |
| `skills/conforma-analyze/README.md` | Document one-time prerequisites and how to select the execution mode without exposing credentials. |
| `skills/references/script-output-presentation.md` | Define the deterministic final artifact and output contract for unattended execution. |
| `skills/conforma-analyze/todo/conforma-analyze-unattended-execution.md` | Track this skill-level outstanding work item. |
| `skills/conforma-analyze/todo/README.md` | Index the new active skill TODO. |
| `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md` | Record that its shared state-model work is consolidated into this plan and archive it after implementation. |
| `tests/unit/test_init_conforma_run.py` | Owner tests for run-mode parsing, defaulting, validation, and persistence. |
| `tests/unit/test_conforma_context_ops.py` | Owner tests for context mode and write-authorization decisions. |
| `tests/unit/test_resolve_release_context.py` and `tests/unit/test_resolve_release_context_extended.py` | Tests for resolved, ambiguous, missing, and invalid unattended release context. |
| `tests/unit/test_verify_conforma_prerequisites.py` | Tests for required prerequisite failure and optional Slack disablement. |
| `tests/unit/test_conforma_tooling_health_check_tooling_health.py` | Owner tests for deterministic unattended health actions and monitor outcomes. |
| `tests/unit/test_conforma_jira_ticket_ops.py` | Owner tests for Jira preview authorization, apply gating, stale previews, and no-write failures. |
| `tests/unit/test_conforma_analyze_submit_resolution_guide.py` | Owner tests for preview-only default, authorized submission, direct-call rejection, and no-write failures. |
| `tests/unit/test_conforma_analyze_generate_resolution_guide.py` | Owner tests for terminal stage failures and final run outcome rendering. |
| `tests/unit/test_conforma_analyze_present_conforma_output.py` | Owner tests for mode-aware output and no unattended question markers. |
| `tests/unit/test_conforma_analyze_workflow_contract.py` | Tests for platform-neutral instructions, command order, both modes, and no unattended interaction dependency. |

## Phase Checklist

| Phase | Status |
|---|---|
| [Phase 0.1 — Verify source, worktree, and existing confirmation plan](#phase-01-verify-source-worktree-and-existing-confirmation-plan) | [x] |
| [Phase 1.1 — Add execution-mode context contract tests](#phase-11-add-execution-mode-context-contract-tests) | [x] |
| [Phase 1.2 — Persist the explicit mode and provide shared authorization](#phase-12-persist-the-explicit-mode-and-provide-shared-authorization) | [x] |
| [Phase 2.1 — Make prerequisites and release resolution deterministic](#phase-21-make-prerequisites-and-release-resolution-deterministic) | [x] |
| [Phase 2.2 — Define unattended tooling-health transitions](#phase-22-define-unattended-tooling-health-transitions) | [x] |
| [Phase 3.1 — Enforce Jira authorization and explicit apply behavior](#phase-31-enforce-jira-authorization-and-explicit-apply-behavior) | [x] |
| [Phase 3.2 — Enforce guide publication authorization](#phase-32-enforce-guide-publication-authorization) | [x] |
| [Phase 4.1 — Persist final outcomes and update agent instructions](#phase-41-persist-final-outcomes-and-update-agent-instructions) | [x] |
| [Phase 4.2 — Run final validation and prepare handover](#phase-42-run-final-validation-and-prepare-handover) | [x] |
| [Phase 4.3 — Preserve unattended action for no-op Jira previews](#phase-43-preserve-unattended-action-for-no-op-jira-previews) | [ ] |

## Phase 0.1 — Verify Source, Worktree, and Existing Confirmation Plan

**Files:**

- Read: `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md` in the owning worktree.
- Read: `.agents/plans/2026-09-30-conforma-analyze-confirmation-gates-plan.md` and `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md`.
- Read: all staged, unstaged, and untracked changes in `/home/wznoinsk/dev/opendatahub-io/aiops-infra` that touch files in the file map.
- Modify: none.

**Interfaces:**

- Consumes: approved specification, fetched source baseline, current feature worktree, and existing confirmation-gates plan.
- Produces: written branch and overlap handover in this plan before implementation starts.

- [x] **Step 1: Verify the owning branch and source baseline.** The owning worktree is `feat/conforma-analyze-unattended` at `d65a1c6bd9bda8dc68d6ca0b1c62b4f7070f1378`. The Conforma targets exist on `skill/conforma` and are absent from local `main` at `c2d039884fb1d4d724959e47e004e69da2bdd58d`; fetched `origin/main` is `75ac1b310655e56de6e44c492fb0c8bd650ac497`.
- [x] **Step 2: Review overlapping user changes.** Inspected staged and unstaged changes in all overlapping file-map paths in `/home/wznoinsk/dev/opendatahub-io/aiops-infra`. The exact affected files and behavior are recorded in the preflight handover; no user changes were copied, staged, or altered.
- [x] **Step 3: Consolidate the Jira gate scope.** The existing plan's terminal states, preview identities, and fingerprints remain the shared contract. The unattended authorization source is stored separately from `decision`; only an explicit interactive response may set `decision: confirmed`. The old plan and TODO now point to this single implementation plan.
- [x] **Step 4: Confirm test ownership.** Verified that every Python script in the file map has its conventionally named owner test file.

**Baseline verification:** `python3 -m pytest` passed on the unchanged feature worktree: 4,699 passed, 4 skipped in 49.49 seconds. The repository hook path is `.githooks`; every commit runs the full default suite and safeguards.

**Preflight handover (2026-11-25):**

- The owning worktree is `feat/conforma-analyze-unattended` at `d65a1c6bd9bda8dc68d6ca0b1c62b4f7070f1378`. The Conforma skill exists on `skill/conforma` and is absent from local `main` at `c2d039884fb1d4d724959e47e004e69da2bdd58d`; fetched `origin/main` is `75ac1b310655e56de6e44c492fb0c8bd650ac497`.
- All listed script and owner-test paths exist. The repository hook path is `.githooks`.
- The original checkout contains preserved edits in `scripts/conforma_jira_ticket_ops.py`, `scripts/resolve_release_context.py`, `skills/conforma-analyze/SKILL.md`, `skills/conforma-analyze/workflows/full-analysis.md`, `skills/conforma-analyze/todo/README.md`, and their owner tests. The Jira edits split description header/body, verify the created description, and add Jira components during checklist reconciliation. The release edits consume the `supported[].products.rhoai.milestones` data shape, use `ga_code_freeze`, and remove a release-data exception wrapper. Workflow and TODO changes document that Jira component behavior. These edits remain only in the original checkout and have not been copied, staged, or altered.
- The existing confirmation plan's terminal Jira states remain authoritative: label `completed`/`declined`; Jira creation `jira_creation_no_work`/`jira_creation_completed`/`jira_creation_declined`, with failed, partial, pending, and in-progress states blocking downstream work. Preserve the canonical `plan_id`/`preview_id` and fingerprint contracts. Add the authorization source separately from the decision: unattended policy authorization must never be stored as a user `confirmed` decision. The old confirmation-gates plan is consolidated into this plan; its TODO and index point here, and its TODO will be archived only after integration and verification.
- No tests or live Jira/GitHub writes were run during preflight. Use the plan's phase checklist and handover as the progress ledger: the executing-plans helper scripts are installed, but their required `subagent-driven-development` support scripts are absent, and `.superpowers` is not ignored. Do not create an unrequested project scratch directory.

**Definition of done:** The plan names the verified target branch and the exact current source baseline; overlapping user edits and the existing confirmation-gates work are mapped without being changed; every target script has an owner test.

## Phase 1.1 — Add Execution-Mode Context Contract Tests

**Files:**

- Modify: `tests/unit/test_init_conforma_run.py`
- Modify: `tests/unit/test_conforma_context_ops.py`

**Interfaces:**

- `execution_mode` is a run-level context field with the only values `interactive` and `unattended_all_writes`.
- Missing mode resolves to `interactive` for existing run contexts. Invalid explicit values fail before any external write.
- Add `resolve_write_authorization(run_dir: str | Path, action: str, preview_fingerprint: str) -> dict[str, object]` in `scripts/conforma_context_ops.py`. Its result contains `authorized` (boolean), `source` (`interactive_confirmation`, `unattended_policy`, or `none`), and a deterministic `reason` string. Interactive authorization requires a persisted positive decision for the same action and matching preview fingerprint. Unattended authorization requires the same active run to store `unattended_all_writes` and the supplied preview fingerprint to match the persisted preview.

- [x] **Step 1: Add failing initializer tests.** Added default and explicit mode persistence, invalid-mode rejection, and protection against `--set execution_mode` override. Temporary directories isolate run context and wrapper setup.
- [x] **Step 2: Run the owner tests.** `python3 -m pytest tests/unit/test_init_conforma_run.py -q` produced 4 expected failures and 22 passes. Failures showed missing persisted default, rejected `--execution-mode`, and accepted `--set execution_mode`.
- [x] **Step 3: Add failing authorization tests.** Added cases for missing interactive confirmation, exact interactive confirmation, matching unattended policy, stale preview, invalid mode, missing action state, missing fingerprint, and a non-active run.
- [x] **Step 4: Run the context owner tests.** `python3 -m pytest tests/unit/test_conforma_context_ops.py tests/unit/test_conforma_context_ops_extended.py -q` produced 10 expected failures and 81 passes. The new authorization cases failed because `resolve_write_authorization` is not implemented.
- [x] **Step 5: Record the test contract.** Failure evidence is recorded here before production implementation.

**Definition of done:** The test suite pins mode defaulting, explicit mode persistence, preview binding, and the distinct interactive and unattended authorization sources before implementation.

## Phase 1.2 — Persist the Explicit Mode and Provide Shared Authorization

**Files:**

- Modify: `scripts/init_conforma_run.py`
- Modify: `scripts/conforma_context_ops.py`
- Test: `tests/unit/test_init_conforma_run.py`
- Test: `tests/unit/test_conforma_context_ops.py`

**Interfaces:**

- Add an `--execution-mode` initializer option with allowed values `interactive` and `unattended-all-writes`; omission stores `interactive`. Reject attempts to set reserved `execution_mode` through generic `--set` pairs.
- Store the normalized `unattended_all_writes` value in the active run's `context.yaml`.
- Implement the `resolve_write_authorization(...)` interface defined in Phase 1.1. It returns a deterministic decision and records the authorization source, reason, and exact preview fingerprint under that action's existing `steps.<action>.write_authorization` state before an external write.

- [x] **Step 1: Implement mode validation and persistence.** The initializer accepts `interactive` and `unattended-all-writes`, persists normalized values, defaults to `interactive`, rejects invalid values, and reserves the mode from generic `--set` pairs.
- [x] **Step 2: Implement shared write authorization.** `resolve_write_authorization()` requires the requested run to be active, validates action state and the current preview fingerprint, distinguishes user confirmation from unattended policy, and persists the authorization record before returning success.
- [x] **Step 3: Run focused owner tests.** `python3 -m pytest tests/unit/test_init_conforma_run.py tests/unit/test_conforma_context_ops.py tests/unit/test_conforma_context_ops_extended.py -q` passed: 126 tests.
- [x] **Step 4: Run strict coverage for changed scripts.** `python3 tests/check_script_coverage.py --min 99 --strict` passed all discovered scripts. `scripts/conforma_context_ops.py` and `scripts/init_conforma_run.py` both reported 100% line, branch, and callable coverage.
- [x] **Step 5: Record the green change unit.** Committed as `483badc Implement run-scoped Conforma write authorization`; the repository pre-commit hook passed its full default suite and safeguards.

**Definition of done:** The active run explicitly records its mode, old contexts remain interactive, and every caller receives a deterministic authorization decision bound to its own current preview.

## Phase 2.1 — Make Prerequisites and Release Resolution Deterministic

**Files:**

- Modify: `scripts/verify_conforma_prerequisites.py`
- Modify: `scripts/resolve_release_context.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Test: `tests/unit/test_verify_conforma_prerequisites.py`
- Test: `tests/unit/test_resolve_release_context.py`
- Test: `tests/unit/test_resolve_release_context_extended.py`
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py`

**Interfaces:**

- Prerequisite output includes a deterministic `unattended_action`: `continue`, `continue_without_slack`, or `stop`, with the existing `display` and remediation fields preserved.
- Release-context output in unattended mode accepts only a validated `resolved` state. A resolved state records `accepted_by_policy: unattended_all_writes`; ambiguous, list, not-found, error, and invalid states return terminal status with no question.
- The presenter emits the resolved context and its accepted status but omits `BEGIN_CONTEXT_CONFIRMATION_QUESTION` in unattended mode. Interactive output remains unchanged.

- [x] **Step 1: Test required prerequisite failure.** Added required-check failures for Python dependencies, GitLab, Konflux, GitHub, Quay, and Jira; each requires `stop`, preserved remediation, and a failed persisted stage.
- [x] **Step 2: Test optional Slack behavior.** Added unattended Slack-disabled and all-pass cases that require a deterministic action and no `user_question`, while existing interactive question tests remain.
- [x] **Step 3: Test release resolution states.** Added tests for validated resolved context, ambiguous candidates, not-found/error states, an empty version list, invalid mode, a malformed resolved context, and main-command propagation from the active run.
- [x] **Step 4: Test presenter output.** Added tests for unattended acceptance, stop action, missing acceptance rejection, invalid policy fields, and absence of question markers. Existing interactive question-marker tests remain.
- [x] **Step 5: Run focused tests.** Before implementation, the command from this phase produced 18 expected failures and 322 passes. After implementation, it passed 344 tests; Ruff passed for all seven modified Python files.
- [x] **Step 6: Implement the deterministic transitions.** Prerequisite, release, and presenter scripts read the active run mode, persist unattended actions, and suppress questions only in unattended mode. They do not choose a release candidate or expose credentials.
- [x] **Step 7a: Re-run focused tests.** The command from Step 5 passed: 350 tests. Ruff passed for all seven modified Python files. `present_conforma_output.py` owner coverage is 100% line and branch.
- [x] **Step 7b: Run strict coverage.** `python3 tests/check_script_coverage.py --min 99 --strict` passed for all discovered scripts. The prerequisite, release-context, and presenter scripts each exceeded 99% line, branch, and callable coverage.

**Definition of done:** Missing required prerequisites and unresolved releases stop with exact remediation; optional Slack is visibly disabled without prompting; a validated release is accepted only for the explicitly unattended run.

## Phase 2.2 — Define Unattended Tooling-Health Transitions

**Files:**

- Modify: `skills/conforma-tooling-health/scripts/check_tooling_health.py`
- Test: `tests/unit/test_conforma_tooling_health_check_tooling_health.py`
- Inspect: `scripts/run_github_workflow.py`

**Interfaces:**

- Tooling-health output includes a deterministic `unattended_action`: `continue`, `wait`, or `stop`.
- `healthy` maps to `continue`; `no_runs` maps to warning plus `continue`; `in_progress` maps to `wait`; `unhealthy`, `error`, monitor failure, and timeout map to `stop`.
- The existing monitor command and bounded wait remain the only way to wait. The agent receives the next exact command from the deterministic runner.

- [x] **Step 1: Add one failing test per health state.** Added the five health-state action and reason cases. The first run failed with 10 failures because action mapping and persistence were absent.
- [x] **Step 2: Add monitor outcome tests.** Added valid and malformed monitor target cases. Existing `tests/unit/test_run_github_workflow.py` covers success, failed conclusions, polling errors, and timeout; existing `tests/unit/test_run_long_task.py` covers successful completion, continued progress, and failed target state. Phase 4.1 will pin the agent workflow rule to rerun health only after a successful monitor result.
- [x] **Step 3: Run the owner tests.** `python3 -m pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -q` passed: 88 tests.
- [x] **Step 4: Implement the unattended action mapping.** Preserved interactive output. Unattended output now adds stable reasons, warns on `no_runs`, validates monitor targets, emits bounded monitor launch commands, and records step status as completed, in progress, or failed.
- [x] **Step 5: Run tests and strict coverage.** The owner tests passed. `python3 tests/check_script_coverage.py --min 99 --strict` passed; `check_tooling_health.py` reported 100% line, branch, and callable coverage. Ruff passed for the modified script and owner test.

**Definition of done:** Unattended runs wait only through the bounded monitor for in-progress work and stop on unsafe health outcomes without asking whether to continue.

## Phase 3.1 — Enforce Jira Authorization and Explicit Apply Behavior

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py` if the authorization outcome requires a new deterministic display field.
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Update: `skills/conforma-analyze/todo/conforma-analyze-confirmation-gates.md`

**Interfaces:**

- Jira label application continues to require `--apply`; the write path first calls `resolve_write_authorization` using the current label preview fingerprint.
- Jira ticket synchronization gains an explicit `--apply` option. Without it, the command always produces or refreshes a read-only preview.
- An apply command requires either a persisted positive interactive decision or `unattended_all_writes` authorization for the same active run and preview fingerprint.
- Record the source as `interactive_confirmation` or `unattended_policy`; never treat unattended policy authorization as a user response.
- Keep the pending confirmation-gates TODO linked to this plan and mark it consolidated when implementation starts. Archive it only after the shared gate work is integrated and verified.

- [x] **Step 1: Add failing no-write tests.** The initial four new cases failed because `sync()` lacked `apply`, the command had no `--apply`, and label writes did not consult authorization. Added zero-write checks for unauthorized ticket sync, the private ticket apply path, missing label authorization, and stale label preview. Shared context owner tests cover invalid mode, inactive run, stale decision, and missing authorization state.
- [x] **Step 2: Add positive authorization tests.** Added exact preview-fingerprint handoff tests for interactive ticket creation and label application. Existing owner cases exercise successful ticket creation and checklist updates; shared context tests prove the distinct interactive-confirmation and unattended-policy sources.
- [x] **Step 3: Add preview lifecycle tests.** Ticket synchronization validates both the persisted preview payload and context fingerprint; label application recomputes the discovery-and-plan fingerprint before authorization. Modified presenter fixtures to persist the matching fingerprint. Stale or altered previews stop before Jira writes.
- [x] **Step 4: Run the Jira owner tests.** The initial authorization tests failed before implementation as expected. The final `python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q` passed: 304 tests. `python3 -m pytest tests/unit/test_conforma_analyze_present_conforma_output.py -q` passed: 99 tests.
- [x] **Step 5: Implement explicit apply and gate checks.** Ticket sync now previews by default and requires `--apply`; both `sync()` and the lower-level preview-apply function enforce authorization before writes. Label apply requires the same run's persisted preview fingerprint and authorization. Each write path records the authorization source and fingerprint.
- [x] **Step 6: Update the existing confirmation-gates record.** The existing record was already marked consolidated into this plan when implementation began; it remains in `todo/` until integration and verification are complete.
- [x] **Step 7: Re-run focused tests and coverage.** Both owner suites and Ruff passed. The strict coverage command passed; `scripts/conforma_jira_ticket_ops.py` reported 99.76% line, 99.06% branch, and 100% callable coverage. The repository hook will rerun the full default suite and safeguards before commit.

**Definition of done:** Jira changes cannot be triggered by a direct call without valid same-run authorization; unattended policy uses the exact current preview; interactive confirmation remains distinct and supported.

## Phase 3.2 — Enforce Guide Publication Authorization

**Files:**

- Modify: `skills/conforma-analyze/scripts/submit_resolution_guide.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Test: `tests/unit/test_conforma_analyze_submit_resolution_guide.py`
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py`

**Interfaces:**

- The Python function and command-line interface default to a non-writing preview.
- Add an explicit `--submit` action. The write path verifies current-run authorization through `resolve_write_authorization`, the validated guide path, release, environment, and current metadata before calling GitHub.
- Interactive submission requires the persisted positive decision for the exact guide preview. `unattended_all_writes` authorizes the same current guide without a prompt.
- The persisted result records the destination branch and file, returned content identifier and publication metadata, follow-up Jira comment outcomes, and cleanup outcomes.

- [x] **Step 1: Add direct-call no-write tests.** Tests cover default preview behavior and verify that unauthorized calls make no GitHub or Jira mutations.
- [x] **Step 2: Add authorization tests.** Tests cover missing context, pending or declined interactive state, stale fingerprints, mismatched run mode, and authorization tied to the active run.
- [x] **Step 3: Add successful-mode tests.** Mocked tests cover interactive and unattended publication and persisted publication, cleanup, and comment outcomes.
- [x] **Step 4: Run the owner tests.** `python3 -m pytest tests/unit/test_conforma_analyze_submit_resolution_guide.py -q` passed as part of the 835-test focused run.
- [x] **Step 5: Implement preview default and guarded submit.** The command now previews by default and requires `--submit`, current-run authorization, a matching generated guide and metadata; cleanup and Jira comments run only after verified publication.
- [x] **Step 6: Run focused tests and coverage.** The guide submission, presenter, Jira, generator, and workflow owner suites passed; strict coverage passed with the submit script at 100% line, branch, and callable coverage.

**Definition of done:** Direct function and command-line calls cannot publish, delete, or comment without valid authorization for the active run; unattended publication occurs only with explicit run mode and a current validated guide.

## Phase 4.1 — Persist Final Outcomes and Update Agent Instructions

**Files:**

- Modify: `AGENTS.md`
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Modify: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Modify: `skills/conforma-analyze/scripts/present_conforma_output.py`
- Modify: `skills/conforma-analyze/SKILL.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/conforma-analyze/workflows/regenerate-guide.md`
- Modify: `skills/conforma-analyze/README.md`
- Modify: `skills/references/script-output-presentation.md`
- Update: `skills/conforma-analyze/todo/conforma-analyze-unattended-execution.md` (this approved record already exists)
- Modify: `skills/conforma-analyze/todo/README.md`
- Test: `tests/unit/test_conforma_analyze_generate_resolution_guide.py`
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py`
- Test: `tests/unit/test_conforma_analyze_workflow_contract.py`

**Interfaces:**

- Persist `steps.workflow_result` with `status` (`completed`, `partial`, or `failed`), `execution_mode`, completed and failed stages, warnings, authorized writes, verified write results, and generated artifact paths.
- `completed` means all required analysis and authorized write actions verified. `partial` means a local report exists but an authorized publication or optional write did not complete. `failed` means a required stage failed or produced invalid output. No failed required stage can appear as `completed`.
- The unattended skill workflow consumes structured `unattended_action` and authorization results. It contains no question tool calls, Claude Code dialog assumptions, or requirement to emit a user-visible prompt before proceeding.
- The interactive workflow continues to present generated displays and collect positive or negative decisions through the active platform's supported user-input mechanism.
- Keep every report block generated by scripts and presented verbatim. The final result points to local artifacts and records whether GitHub publication succeeded.

- [x] **Step 1: Add final-outcome tests.** Tests cover completed, partial, and failed outcomes, Slack warnings, failed writes, missing stages, invalid release state, artifact validation, and command persistence.
- [x] **Step 2: Add workflow contract tests.** Tests pin command order, explicit mode selection, preview-before-apply, bounded waits, no unattended questions or host-specific interaction contract, and interactive confirmation behavior.
- [x] **Step 3: Run presenter, generator, and workflow tests.** All focused owner suites passed: 835 tests. An initial run exposed duplicate analysis-stage accounting; the final result now treats the generated analysis artifact as its completion evidence.
- [x] **Step 4: Implement final result persistence and presentation.** The presenter persists mode, stage states, warnings, authorized and verified writes, and generated artifact paths. It rejects failed required stages as completed.
- [x] **Step 5: Update the skill instructions.** The skill documents interactive default and explicit unattended mode, current-run write authorization, deterministic stops, sequential wrapper commands, and the final result. Unattended failures do not request user input or elevated execution; the one-time pre-wrapper bootstrap is documented.
- [x] **Step 6: Verify the skill TODO record.** The approved record and its index entry already existed on this branch and point to this plan. They remain active until the implementation is integrated and verified.
- [x] **Step 7: Run focused tests and coverage.** Focused suites passed: 835 tests. Strict per-script coverage, Ruff check and formatting, test ownership, internal-reference, example-secret, dotwork-path, path-reference, and workflow-determinism checks passed.

**Definition of done:** Both full analysis and guide regeneration have a complete, tool-neutral unattended route; the scripts persist an auditable final status; interactive behavior remains available; the skill TODO index links to one active item.

## Phase 4.2 — Run Final Validation and Prepare Handover

**Files:**

- Review: all implementation files and tests listed above.
- Update: this plan's checklist and handover.
- Update: the confirmation-gates and unattended skill TODO records as required by their lifecycle.

- [x] **Step 1: Run the complete default suite.** `python3 -m pytest` passed: 4,826 passed and 4 skipped in 47.70 seconds.
- [x] **Step 2: Run strict per-script coverage.** `python3 tests/check_script_coverage.py --min 99 --strict` passed for all discovered scripts; all added and modified scripts exceeded 99% line, branch, and callable coverage. No executable code was excluded.
- [x] **Step 3: Run lint and repository safeguards.** Ran the following commands with every changed Python script and its owner test:

  ```bash
  ruff check scripts/init_conforma_run.py scripts/conforma_context_ops.py scripts/resolve_release_context.py scripts/verify_conforma_prerequisites.py skills/conforma-tooling-health/scripts/check_tooling_health.py scripts/conforma_jira_ticket_ops.py skills/conforma-analyze/scripts/submit_resolution_guide.py skills/conforma-analyze/scripts/generate_resolution_guide.py skills/conforma-analyze/scripts/present_conforma_output.py tests/unit/test_init_conforma_run.py tests/unit/test_conforma_context_ops.py tests/unit/test_resolve_release_context.py tests/unit/test_resolve_release_context_extended.py tests/unit/test_verify_conforma_prerequisites.py tests/unit/test_conforma_tooling_health_check_tooling_health.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_submit_resolution_guide.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_workflow_contract.py
  ruff format --check scripts/init_conforma_run.py scripts/conforma_context_ops.py scripts/resolve_release_context.py scripts/verify_conforma_prerequisites.py skills/conforma-tooling-health/scripts/check_tooling_health.py scripts/conforma_jira_ticket_ops.py skills/conforma-analyze/scripts/submit_resolution_guide.py skills/conforma-analyze/scripts/generate_resolution_guide.py skills/conforma-analyze/scripts/present_conforma_output.py tests/unit/test_init_conforma_run.py tests/unit/test_conforma_context_ops.py tests/unit/test_resolve_release_context.py tests/unit/test_resolve_release_context_extended.py tests/unit/test_verify_conforma_prerequisites.py tests/unit/test_conforma_tooling_health_check_tooling_health.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_submit_resolution_guide.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_workflow_contract.py
  python3 tests/check_test_coverage.py scripts/init_conforma_run.py scripts/conforma_context_ops.py scripts/resolve_release_context.py scripts/verify_conforma_prerequisites.py skills/conforma-tooling-health/scripts/check_tooling_health.py scripts/conforma_jira_ticket_ops.py skills/conforma-analyze/scripts/submit_resolution_guide.py skills/conforma-analyze/scripts/generate_resolution_guide.py skills/conforma-analyze/scripts/present_conforma_output.py tests/unit/test_init_conforma_run.py tests/unit/test_conforma_context_ops.py tests/unit/test_resolve_release_context.py tests/unit/test_resolve_release_context_extended.py tests/unit/test_verify_conforma_prerequisites.py tests/unit/test_conforma_tooling_health_check_tooling_health.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_submit_resolution_guide.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_present_conforma_output.py tests/unit/test_conforma_analyze_workflow_contract.py
  python3 tests/check_no_internal_refs.py
  python3 tests/check_no_secrets_in_examples.py
  python3 tests/check_no_dotwork_paths.py
  python3 tests/check_path_references.py
  python3 tests/check_workflow_determinism.py
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

  Ruff, ownership, repository safety, path, workflow determinism, and strict coverage commands all passed.
- [x] **Step 4: Review side-effect tests.** Jira and GitHub write tests use mocks and verify no write occurs without valid authorization. No live Jira or GitHub mutations were used for validation.
- [x] **Step 5: Review the final diff.** `git diff --cached --check` passed. The staged change list contained only this plan's authorized files; no user changes from `/home/wznoinsk/dev/opendatahub-io/aiops-infra` were staged.
- [x] **Step 6: Record handover evidence.** This plan records the feature branch, integration target, focused and full test results, strict coverage, Ruff, repository safeguards, mocked side-effect validation, and remaining integration requirements.
- [x] **Step 7: Present results for integration review.** The user explicitly authorized integration into `skill/conforma` after receiving the implementation and verification summary. No push was performed.
- [x] **Step 8: Finish the plan lifecycle after verified integration.** Fast-forwarded `skill/conforma` to `d3bcc56`, verified the full suite, strict coverage, Ruff, ownership, and repository safeguards, moved this plan and both completed skill TODO records into their `done/` directories, updated the indexes, and committed the lifecycle changes. Removed the feature and default-brief worktrees after preserving the feature worktree's unrelated `AGENTS.md` preference line in the original checkout. The linked Vikunja item remains in progress because its `mark_done` operation returned `schema_invalid`: `The task description does not match the installed YAML schema. Repair the task metadata using the installed schema before continuing.` Do not retry until the task metadata is repaired.

**Definition of done:** All required checks pass, write behavior is covered with mocks, the final plan and TODO records reflect actual results, and the implementation is integrated and verified on `skill/conforma`.

## Phase 4.3 — Preserve Unattended Action for No-op Jira Previews

**Status:** COMPLETE — the no-op Jira preview and presenter are verified in a completed fresh unattended run.

**Owning branch:** `fix/conforma-unattended-jira-noop-preview`.
**Integration target:** `skill/conforma`.
**Worktree:** `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/fix-conforma-unattended-jira-noop-preview`.
**Specification:** Existing approved unattended design at `docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md`; no new behavior or write type is introduced.

### Reproduction evidence

- A real `rhoai-3.6` unattended run persisted a Jira preview with `execution_mode: unattended_all_writes`, zero proposed creations, zero checklist updates, no `user_question`, and no `unattended_action`.
- `present_conforma_output.py jira-creation` failed with `Unattended Jira preview must include continue action without a question`.
- The cause is that `_build_preview()` adds `unattended_action: continue` only inside the branch for non-empty proposals, while `validate_jira_creation_preview()` requires that action for every unattended preview.

### Requirements and design

- Every unattended Jira preview, including a no-op preview, carries `unattended_action: continue` and contains no user question.
- The presenter accepts a valid no-op preview and emits `no_action_required`.
- A no-op preview authorizes no Jira mutation. Non-empty previews continue to use the existing active-run and exact-preview authorization checks.

### Steps and focused verification

- [x] Add a regression test for an unattended Jira preview with no proposed changes; assert `continue`, no question, and no proposals.
- [x] Run the regression test and observe the expected failure before changing implementation: `Unattended Jira preview must include continue action without a question`.
- [x] Move unattended action assignment out of the non-empty-proposal branch and run the complete `tests/unit/test_conforma_jira_ticket_ops.py` owner suite: 318 passed.
- [x] Run `python3 tests/check_script_coverage.py --min 99 --strict`; strict coverage passed for all scripts, including `scripts/conforma_jira_ticket_ops.py` at line 100%, branch 99.87%, callable 100%. The changed-script owner check, Ruff check, Ruff format check, and diff check passed.
- [x] Run `uv run pytest -q` and the repository safeguards before integration: 4,827 passed, 4 skipped; all five repository safety checks passed.
- [x] Re-run the deterministic report from a fresh unattended context. The Jira presenter reported `no_action_required` without a question. Phase 4.4 records the follow-up fixes and successful workflow result.

**Definition of done:** The regression test catches the missing action marker, the Jira presenter accepts a no-op unattended preview without asking a question, all Jira owner coverage and repository checks pass, and the fresh report completes without an authorization prompt.

## Phase 4.4 — Persist Analysis Output and No-op Jira Completion

**Status:** COMPLETE — reproduced, fixed, integrated, and verified by a fresh unattended RHOAI 3.6 report.

**Owning branch:** `fix/conforma-unattended-stage-completion`.
**Integration target:** `skill/conforma`.
**Worktree:** `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/fix-conforma-unattended-stage-completion`.
**Specification:** Existing approved unattended design at `docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md`; no new write type is introduced.

### Reproduction evidence

- Run `20261130T150345Z` stored `execution_mode: unattended_all_writes`, resolved the RHOAI 3.6 release date, completed fetch, parse, coverage, and guide generation, and published the guide under unattended policy.
- The final workflow result was `failed`, with `failed_stages: [analyze]`, `failed_writes: [jira_sync]`, and `generated_artifacts.analysis_file: null`.
- The analysis command used `--format markdown` without `--output`, so `analyze_csv_report.py` printed to stdout. The guide generator only attaches `conforma-analysis.md` when that file already exists in the active run.
- The Jira creation presenter emitted `no_action_required` for a preview with no proposed changes, but left `steps.jira_sync.status` as `jira_creation_pending_confirmation`. The workflow result consequently treated the no-op as a failed write. No ticket proposals or Jira mutations were present in this run.

### Requirements and design

- With an active run context and no explicit `--output`, the analysis script writes its report to the active run's `conforma-analysis.md`. Explicit `--output` and context-free stdout behavior remain unchanged.
- After a validated preview contains no Jira creations or checklist updates, the presenter persists the Jira sync stage as completed with no action required. This no-op authorizes no write and requires no write-authorization record.
- A fresh unattended workflow result is `completed` when required stages and publication succeed, including when Jira has no work.

### Steps and focused verification

- [x] Add a context-based analysis regression test and observe it fail because no analysis artifact is written.
- [x] Add a no-op Jira presenter regression test and observe it fail because the stage remains pending.
- [x] Implement the active-run analysis output default and persist the no-op Jira terminal state.
- [x] Run focused tests for `test_conforma_analyze_analyze_csv_report.py`, `test_conforma_analyze_present_conforma_output.py`, and `test_conforma_analyze_generate_resolution_guide.py`: 466 passed.
- [x] Run `python3 tests/check_script_coverage.py --min 99 --strict`; all discovered scripts passed the line, branch, and callable gates.
- [x] Run the complete default suite and repository hook on the owning branch before integration: 4,828 passed, 4 skipped. Ruff, test ownership, repository safeguards, and strict coverage passed.
- [x] Start a new unattended run and verify a completed final workflow result, valid analysis artifact, Jira no-action state, and fresh guide publication.
- [x] Add the unattended command-line initialization example and GitLab CI constraints to the main Conforma README, with a link to the full analysis workflow.

### Integrated run evidence

- Fresh run `20261130T153612Z` persisted `execution_mode: unattended_all_writes`; release resolution read RHOAI 3.6 metadata through the `releases` schema and returned release date `2026-12-02`, code freeze `2026-10-30`, and end of support `2027-09-02`.
- Fetch, parse, published-policy coverage, analysis, and guide generation completed. The report contained two source rows and two deduplicated violations; the analysis artifact was saved to `conforma-analysis.md` in the run directory.
- Jira label discovery found 273 Conforma-related tickets and proposed zero changes. Jira violation discovery proposed no new tickets or checklist updates, so no Jira write was needed.
- The final workflow result was `completed`, with no failed stages or writes. It recorded the analysis file, guide file, and TODO/DONE artifact.
- Guide publication succeeded to `https://github.com/red-hat-data-services/conforma-reporter/blob/rhoai-3.6/prod/conforma-resolution-guide.md` with commit `8fb11f8f8dc98ad63a44ee4e73a24f47d5a89936`. Authorization came from the unattended policy bound to preview fingerprint `844429c6917f0dbc1210e591b7e9c378162b1fe65f25804317dd258c766922bb`.

**Definition of done:** The analysis file is persisted where the guide generator expects it, no-op Jira work is a successful terminal state, and a fresh unattended run completes and publishes its validated guide.

## Repository Gate Cadence

The current `.githooks/pre-commit` runs the complete default test suite (`python3 -m pytest`), staged-file Ruff checks, test ownership checks, repository safety checks, Conforma workflow checks, and the dynamic per-script coverage gate before every commit. The repository does not support the requested cadence of focused tests for each commit and a full suite only at merge. Do not bypass the hook. Focused tests in each phase provide faster feedback; every commit will also run the full hook. Before integration, run the full suite and strict coverage gate and record both results.

The hook's explicit safeguard commands are the test-ownership command with the changed Python paths, `python3 tests/check_no_internal_refs.py`, `python3 tests/check_no_secrets_in_examples.py`, `python3 tests/check_no_dotwork_paths.py`, `python3 tests/check_path_references.py`, `python3 tests/check_workflow_determinism.py`, and `python3 tests/check_script_coverage.py --min 99 --strict`. The final verification must record each command, plus the complete `python3 -m pytest` result and explicit Ruff file list.

## Handover

- **Plan review and execution approach:** Approved by the user; in-session implementation was explicitly requested on 2026-11-25.
- **Specification:** Approved by the user on 2026-11-25. See `docs/superpowers/specs/2026-11-22-conforma-analyze-unattended-design.md`.
- **Research:** Read-only review confirmed Claude-specific `AskQuestion` and Bash-description dependencies, required user decisions in the full-analysis and regeneration workflows, and write-capable Jira and GitHub scripts whose authorization currently depends on agent instructions.
- **Baseline:** The feature worktree started from `skill/conforma` at `d65a1c6bd9bda8dc68d6ca0b1c62b4f7070f1378`. The fetched `origin/main` at `75ac1b310655e56de6e44c492fb0c8bd650ac497` lacks the Conforma analysis targets, so `skill/conforma` remains the integration target.
- **Original checkout:** Its pre-existing staged, unstaged, and untracked changes in Jira, release-context, skill, workflow, and owner-test files were preserved. The unrelated `--submit` preference from the feature worktree was copied into its `AGENTS.md` without staging or committing it. The original checkout's files and index remain based on the old tree; use `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/skill-conforma-integration` for the coherent integrated tree.
- **Focused tests:** The Jira, guide generation, presenter, guide submission, and workflow contract owner suites passed together: 835 tests.
- **Full default suite:** `python3 -m pytest` passed on the feature branch with 4,826 passed and 4 skipped in 47.70 seconds and on the integrated `skill/conforma` branch with 4,826 passed and 4 skipped in 53.22 seconds.
- **Coverage and safeguards:** `python3 tests/check_script_coverage.py --min 99 --strict` passed for all discovered scripts on the feature and integrated branches. Ruff check and format, changed-script test ownership, internal-reference, example-secret, dotwork-path, path-reference, and workflow-determinism checks all passed.
- **Unattended mode:** The initializer selected `unattended-all-writes` explicitly and persisted `unattended_all_writes` in the run's `context.yaml`. The scripts used this persisted mode for downstream decisions; the Markdown workflow directs the agent to set the mode only when the user explicitly requests unattended execution.
- **Command-line entry point:** `skills/conforma/README.md` now shows the bootstrap and run-initialization commands, explains that they only initialize the run, and links to the ordered workflow. GitLab CI must orchestrate the documented stages and provide required credentials and connectivity; no single-command runner or full-workflow CI pipeline exists in this repository.
- **External side effects:** The completed fresh run made no Jira changes because both Jira previews were empty. Guide publication was performed and verified at the target GitHub URL with the commit recorded above.
- **Vikunja completion:** The `mark_done` request was blocked with `schema_invalid`. The runtime's exact display was: `The task description does not match the installed YAML schema. Repair the task metadata using the installed schema before continuing.` The item remains in progress until the task metadata is repaired.
- **Current implementation status:** The latest stage-completion fix is integrated on `skill/conforma` at `8270335` and verified by the completed run above. Pre-existing staged and untracked workspace changes were preserved. The feature worktree remains at `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/fix-conforma-unattended-stage-completion` and contains an unrelated untracked runtime snapshot.
