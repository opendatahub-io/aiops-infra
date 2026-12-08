# Conforma Workflow Permission-Retry Implementation Plan

> **For agentic workers:** Execute this plan phase by phase. Complete every checklist item and test cycle before moving to the next phase. Save the handover section after each phase. Do not run dependent workflow commands in parallel.

**Goal:** Make every command documented by a `skills/conforma*` skill recover deterministically from a runtime permission failure by preserving the failure, requesting one approved elevated retry of the exact command, and terminating safely when that retry fails.

**Architecture:** Extend the existing `scripts/conforma_run.sh.tpl` wrapper; do not create a second dispatch wrapper. Add one direct bootstrap script as the sole pre-wrapper exception, and a Python launcher used only by the existing wrapper to catch uncaught runtime `OSError` failures. Both emit one stable marker schema; child scripts emit that same marker only when they transform or swallow a permission error. Skill instructions use the marker to request one elevated execution through the platform's approved elevated-execution mode. The repository does not and cannot modify session sandbox writable roots or invoke unrestricted `sudo`.

**Tech Stack:** Bash wrapper, Python audit/contract helpers, Markdown skill workflows, pytest, repository workflow-determinism checks.

**Spec:** Decisions confirmed interactively on 2026-09-29: extend the existing wrapper; cover all command surfaces under `skills/conforma*`; include setup commands; use structured markers before text fallback; preserve output and exit codes; retry long-task launch/wait independently; inventory child external commands; keep the plan in `.agents/in_progress/` while implementation is active; and perform an independent fresh-context review before implementation.

## Context and Problem

Conforma workflow commands write run contexts, caches, helper binaries, cloned repositories, and reports under `~/.conforma/`. In a restricted agent session, a command can fail with `Permission denied`, `Read-only file system`, `EACCES`, or `EROFS`. The current workflow reports the raw failure and stops, even though the agent tool layer may be able to rerun the exact command with approved elevated execution.

The existing wrapper is already the shared command boundary, but the current plan incorrectly proposed a new runner that could not invoke the agent's elevation API. This plan corrects that boundary: repository code emits deterministic retry metadata; the skill workflow directs the agent to perform the one elevated retry through the current platform's approval mechanism.

The first implementation covers all command surfaces documented by `skills/conforma*`, including shared top-level scripts invoked by those skills. It audits child external commands, but only changes child scripts that swallow or destroy structured permission failures. A top-level elevated process already covers its child process tree. A detached long-running target that fails after launch is terminal: its `wait` result must expose the structured failure, but it must not relaunch work that may have partially completed.

## Proposed Flow

The diagram is proposed in this plan and describes the intended behavior after implementation.

```mermaid
flowchart TD
    A[Conforma skill command] -->|first use| Z[Direct bootstrap exception]
    Z --> B[Existing conforma_run.sh wrapper]
    A -->|installed| B
    B --> C[Python command launcher]
    C --> D[Dispatch target script]
    D -->|success| E[Return original output and exit 0]
    D -->|ordinary failure| F[Preserve output and exit original failure]
    D -->|runtime permission failure| G[Emit structured marker]
    G --> H[Agent requests approved elevated execution]
    H --> I{Exact command retried once}
    I -->|success| J[Continue workflow in dependency order]
    I -->|failure| K[Stop and report both attempts]
    L[Long-task launch] --> M[Detached task]
    M --> N[Independent wait command]
    N -->|target permission failure| O[Terminal structured failure; no relaunch]
```

## Global Constraints

- Every documented Conforma command uses `~/.conforma/bin/conforma_run.sh`, except the one canonical direct bootstrap command that installs it.
- The existing wrapper remains the only repository-root dispatch boundary.
- The exact original command, arguments, environment contract, stdout, stderr, and exit code are preserved.
- Only bootstrap, launcher-owned, and explicit structured child runtime-permission failures are retryable.
- The retry is performed by the agent through the platform's approved elevated-execution mode after the platform obtains user approval; repository code does not name or invoke a platform-specific tool API.
- Each command receives at most one elevated retry; there is no retry loop and no shell-level `sudo`.
- Long-task launch and wait are separate commands. A successful launch is never relaunched because a later wait reports a detached-target permission failure; that condition is terminal and reports the target log plus structured category.
- Authentication, missing-script, dependency, remote-service, validation, and ordinary script failures remain terminal unless they independently produce the approved runtime-permission category.
- Credentials and runtime state remain under `~/.conforma/`; do not redirect them into the repository or an implicit temporary directory.
- Do not modify unrelated user worktree changes.
- The plan is not part of the feature implementation commit unless explicitly requested; its path must be included in the implementation commit message if the plan itself is committed separately.

## Review Focus

- The marker must be a single JSON object on stderr, prefixed with the exact literal `CONFORMA_RUNTIME_FAILURE=`; arbitrary report text containing “permission” is never retryable.
- Child scripts must not turn a permission failure into a generic empty result or successful partial result.
- The setup preamble must be covered because the wrapper may not yet exist when `~/.conforma/bin` is first created.
- Exact command preservation must include quoted user input, direct bootstrap arguments, long-task arguments, and emitted `next_command` values. The marker must include only a SHA-256 identity of the canonical dispatch argv, never raw command text or secrets. Canonical dispatch argv is UTF-8 NUL-delimited values beginning with the strict-resolved absolute target script path followed by unchanged target arguments. The wrapper launcher computes that identity once and exports it internally as `CONFORMA_PARENT_COMMAND_SHA256`; all child markers reuse that exact value rather than hashing child subprocess argv.
- Elevated retry must not become persistent state or authorize parallel workflow stages.
- Direct commands in reference and README files must not silently bypass the wrapper after migration.

## Phase 1 — Discovery and Contract Design

### Phase 1.1 — Generate the command inventory

**Files:**

- Create: `scripts/audit_conforma_commands.py`
- Create: `tests/unit/test_audit_conforma_commands.py`
- Review: all `skills/conforma*` Markdown and Python/Bash files; shared `scripts/conforma*.py` and scripts directly invoked by those skills.

**Interfaces:**

- Consumes: repository root and command-bearing files discovered from the filesystem.
- Produces: deterministic JSON inventory containing file, line, command text, command class, wrapper status, and an explicit exclusion reason when applicable.

- [ ] Define the inventory input set precisely: tracked regular files under `skills/conforma*/` with `.md`, `.py`, `.sh`, and no generated, symlinked, `todo/`, or `done/` files unless an active workflow links to their command block. Starting from each discovered top-level entry point, traverse statically resolvable repository-local Python imports and sourced shell files recursively; inspect every reached external-command or command-construction site.
- [ ] Define and test the syntax classes: fenced shell blocks, inline executable commands, wrapper invocations, bootstrap invocations, Python `subprocess` calls, shell `exec`/`source` calls, generated `next_command` producers, and dynamic command construction.
- [ ] Record a dynamically constructed or indirect command as `dynamic_dispatch`, with source location and construction mechanism. It is neither silently eligible nor silently excluded; Phase 1 must assign a specific wrapper migration or an explicit non-automatable exclusion before Phase 2 can complete. An unresolved dynamic dispatch blocks Phase 1 completion.
- [ ] Write tests for discovery of wrapper commands, direct Python/Bash commands, setup preambles, long-task commands, and child-process call sites.
- [ ] Write tests for deterministic ordering and explicit exclusion categories.
- [ ] Implement `--help`, JSON output, and optional output-path support without hardcoded product or release values.
- [ ] Run `pytest tests/unit/test_audit_conforma_commands.py -q`.
- [ ] Run the script against the repository and save the generated inventory as a phase handover artifact, not as manually maintained source data.

### Phase 1.2 — Define the retry marker contract

**Files:**

- Modify: `scripts/conforma_run.sh.tpl`
- Create: `scripts/conforma_command_launcher.py`
- Modify: `tests/unit/test_conforma_run_wrapper.py`
- Create: `tests/unit/test_conforma_command_launcher.py`
- Modify: `tests/unit/test_conforma_context_ops.py` if wrapper installation coverage is needed.

**Interfaces:**

- Consumes: wrapper dispatch result, stdout, stderr, and exit status.
- Produces: a stable stderr marker for uncaught `EACCES`/`EROFS` failures while preserving original target output and the target's exit status where available.

- [ ] Implement the fixed marker format: `CONFORMA_RUNTIME_FAILURE=<compact JSON>` on one stderr line, with exactly `version`, `category`, `retryable`, `origin`, `errno`, and `command_sha256` fields. Serialize with `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=True)`, followed by one newline. `category` is `runtime_permission`; `retryable` is boolean; `origin` is `bootstrap`, `launcher`, `child`, or `long_task`; `errno` is `EACCES` or `EROFS`; and `command_sha256` is a SHA-256 digest of the NUL-delimited canonical dispatch argv, never raw arguments.
- [ ] Make `conforma_run.sh.tpl` strict-resolve the requested target path under its resolved repository root before dispatching through `conforma_command_launcher.py`. The launcher computes `command_sha256` from the resolved path plus unchanged argv, exports it only as `CONFORMA_PARENT_COMMAND_SHA256` to the target process tree, runs the target, and catches only uncaught `PermissionError` and `OSError` whose errno is `EACCES` or `EROFS`.
- [ ] Preserve target stdout/stderr verbatim, print the original Python traceback for an uncaught launcher-caught error, append the marker, and return exit status 1. Preserve exact `SystemExit` target statuses without adding a marker.
- [ ] Add tests for launcher `EACCES` and `EROFS`, strict path resolution, stable compact JSON serialization, and quoted arguments whose plaintext must not appear in the marker.
- [ ] Add tests proving authentication, missing-script, dependency, and generic failures do not receive the marker.
- [ ] Add tests proving output and exit status are preserved.
- [ ] Implement the minimal wrapper/launcher change; do not add `sudo`, backgrounding, path mutation, or a second dispatch wrapper.
- [ ] Run focused wrapper and context tests.

### Phase 1.3 — Define child-process propagation boundaries

**Files:**

- Modify only child scripts identified by the generated inventory as swallowing or rewriting runtime permission failures.
- Add or modify each corresponding `tests/unit/test_*.py` file.

**Interfaces:**

- Consumes: external command failures from discovered tools.
- Produces: the exact same marker only when a child script catches a runtime-permission error before it can reach the launcher; ordinary tool failures retain their current behavior.

- [ ] Review every discovered child-process call and classify it as propagated, transformed, swallowed, or unrelated.
- [ ] For every transformed or swallowed permission path, record the caught exception type, source of errno evidence, and whether the failure is before or after side effects.
- [ ] Add a regression test for every transformed or swallowed permission path, including missing/malformed parent identity as terminal non-retryable failures.
- [ ] Update only affected scripts to emit the fixed marker with `command_sha256` copied from `CONFORMA_PARENT_COMMAND_SHA256` when the caught exception is an `OSError` with `EACCES` or `EROFS`, or a subprocess result whose stderr contains an already-emitted fixed marker. A missing, empty, malformed, or non-64-lowercase-hex parent identity is a terminal `CONFORMA_RUNTIME_MARKER_CONTEXT_INVALID` error with no retry marker. Never hash child argv or infer retryability from ordinary remote-service text.
- [ ] Verify that successful commands and non-permission failures are unchanged.
- [ ] Run the complete test set for all modified scripts.

**Phase 1 handover:** Record the inventory path or generated JSON, marker schema, modified child scripts, tests run, failures, and unresolved launcher-level limitations in this plan under a `Phase 1 Handover` section.

## Phase 2 — Command-Surface Migration

### Phase 2.1 — Canonicalize setup commands

**Files:**

- Create: `scripts/bootstrap_conforma_runtime.py`
- Modify command-bearing files discovered in Phase 1, including `SKILL.md`, workflow Markdown, README, and reference files.
- Modify: `scripts/conforma_context_ops.py` if setup installation requires a shared command entry point.
- Create or modify: `tests/unit/test_bootstrap_conforma_runtime.py`
- Modify relevant wrapper/setup tests.

**Interfaces:**

- Consumes: generated inventory and existing wrapper installation behavior.
- Produces: one direct bootstrap exception that installs the wrapper and emits the fixed marker when creation/copy/chmod fails with `EACCES` or `EROFS`.

- [ ] Implement `scripts/bootstrap_conforma_runtime.py` as the sole direct pre-wrapper entry point. It uses only the standard library until after a guarded `main()` begins, resolves the repository root from `Path(__file__).resolve().parent.parent`, installs/refreshes `~/.conforma/bin/conforma_run.sh` through `conforma_context_ops.install_wrapper()`, and never accepts a caller-provided destination root.
- [ ] Define the exact bootstrap command in each workflow as `python3 scripts/bootstrap_conforma_runtime.py`, executed with the aiops-infra repository root as the tool-call working directory. It is the only documented exception to the wrapper rule, contains no `git rev-parse` shell dependency, and is retried exactly as emitted.
- [ ] Catch only `EACCES` and `EROFS` from all guarded bootstrap stages after Python starts: repository-root resolution, delayed imports, work-directory creation, template read/copy, wrapper write, and chmod. For bootstrap, canonical argv is the strict-resolved absolute `Path(__file__)` followed by unchanged `sys.argv[1:]`, UTF-8 NUL-delimited and SHA-256 hashed. Print the original error, append the fixed `origin=bootstrap` marker with that digest, and return 1. Interpreter-startup failures before Python can execute emit no marker and are terminal under the existing Script Failure Policy.
- [ ] Replace repeated shell setup preambles with that canonical bootstrap command where the inventory identifies equivalent behavior.
- [ ] Preserve the existing active-context and repository-root resolution behavior after bootstrap.
- [ ] Add tests proving bootstrap idempotency, self-location root resolution, no caller-controlled output path, delayed-import/root/template/write/chmod permission failures, and marker/no-marker behavior.
- [ ] Run all setup, context, wrapper, and workflow-path tests.

### Phase 2.2 — Migrate documented Conforma command surfaces

**Files:**

- Modify every command-bearing `skills/conforma*` file identified by the inventory.
- Modify: `tests/unit/test_check_workflow_determinism.py` and any focused contract tests.

**Interfaces:**

- Consumes: canonical wrapper/setup command and marker contract.
- Produces: no undocumented direct dispatch path for commands governed by the Conforma skills, with explicit exclusions for commands that must remain direct.

- [ ] Route every eligible top-level command through the existing wrapper.
- [ ] Preserve all current arguments, context.yaml fallback behavior, and exact `next_command` handovers.
- [ ] Keep direct external commands only where the inventory records a justified exclusion, such as user remediation commands or commands intentionally executed inside a script.
- [ ] Add/update tests that fail when a new eligible command bypasses the wrapper.
- [ ] Run workflow-determinism, wrapper-path, whitespace, and focused Conforma contract tests.

### Phase 2.3 — Encode the agent retry contract

**Files:**

- Modify: relevant `skills/conforma*` `SKILL.md` and workflow instructions.
- Modify: `scripts/run_long_task.py`
- Modify: `tests/unit/test_run_long_task.py` or the repository's existing focused long-task test file.
- Modify: workflow contract tests for every affected skill.

**Interfaces:**

- Consumes: retry marker and exact command inventory.
- Produces: model-facing instructions to request one approved elevated retry of the exact failed command.

- [ ] State the platform-neutral protocol exactly: capture the original tool-call command string and working directory before execution; on the fixed marker from that same result, ask the current platform whether it exposes user-approved elevated execution; if available, request that mode for the captured command string and captured working directory without shell reconstruction, allow the platform to obtain user approval, and issue the retry once only after approval.
- [ ] State the hard stop: if the platform has no approved elevated-execution mode, the prompt is declined, the elevated retry fails, or the marker is absent, apply the existing Script Failure Policy; do not manually reconstruct, `sudo`, or transform the command.
- [ ] State that the original command string—not marker contents—is the retry authority. The agent associates a marker only with the immediately preceding failed tool invocation; `command_sha256` is audit identity for the canonical dispatch argv and must never be used to rebuild arguments. For bootstrap, the marker is associated with that same direct bootstrap invocation even though no installed wrapper exists.
- [ ] State that output and exit status from both attempts must be reported when the retry fails.
- [ ] State that no retry occurs for unrelated failures.
- [ ] Treat long-task launch and wait as independent commands and preserve emitted `next_command` verbatim.
- [ ] Define long-task behavior precisely: a permission marker returned directly by `launch` or `wait` may retry that exact wrapper command once; a detached target's logged marker is surfaced by `wait` as `origin=long_task`, `retryable=false`, plus the target log path, and is terminal. The agent must not relaunch that target automatically.
- [ ] Update `run_long_task.py` to scan only the single persisted `<run_dir>/<step>.log` selected by that step's state file. A marker candidate is one complete log line beginning with the exact prefix. If candidate count is zero, the result remains an ordinary task failure. If candidate count is exactly one and it validates against the fixed schema, persist terminal `runtime_permission` with `origin=long_task` and `retryable=false`. For any other candidate count or validity combination—including one malformed candidate, multiple valid candidates, or mixed valid/malformed candidates—persist terminal `invalid_runtime_failure_marker`, also `retryable=false`, with the log path and candidate/valid-marker counts but without copying raw marker text into the result.
- [ ] Include the derived terminal failure in `wait` JSON without treating arbitrary log text as retryable. Preserve the launched target's canonical dispatch identity from `CONFORMA_PARENT_COMMAND_SHA256` in the long-task state rather than deriving it from wait arguments.
- [ ] Add tests for direct launch/wait permission failures, one detached-target marker, zero/single-malformed/multiple-valid/mixed-marker handling, quoted target arguments, preserved parent identity, and the no-relaunch terminal response.
- [ ] Preserve sequential execution and all existing Script Failure Policy rules.
- [ ] Reconcile every relevant `SKILL.md`, README, TODO, AGENTS.md, CLAUDE.md, and other command-contract document; update only files whose instructions are affected, and link this plan plus implementation/review references where repository conventions require it.
- [ ] Add contract tests for every rule above.
- [ ] Run all modified skill contract tests.

**Phase 2 handover:** Record migrated files, justified exclusions, contract-test results, and any commands requiring follow-up in this plan under a `Phase 2 Handover` section.

## Phase 3 — Validation and Independent Review

### Phase 3.1 — Run phase validation

- [ ] Run focused unit tests for the wrapper, inventory, context installation, and all modified child scripts.
- [ ] Run the full Conforma unit-test subset.
- [ ] Run workflow-determinism, command-path, internal-reference, whitespace, and applicable coverage checks.
- [ ] Verify no command inventory entry marked eligible remains outside the wrapper contract.
- [ ] Run acceptance tests for pre-wrapper bootstrap `EACCES`/`EROFS`, launcher `EACCES`/`EROFS`, transformed child-process errors, unavailable/declined elevation contract paths, long-task direct command failures, and detached-target terminal failures.
- [ ] Record exact commands, pass/fail counts, pre-existing failures, and coverage results in the Phase 3 handover.

### Phase 3.2 — Fresh-context plan and implementation review

- [ ] Provide the rewritten plan and generated inventory to an independent reviewer with no prior conversation context.
- [ ] Ask the reviewer to identify ambiguous interfaces, unsafe elevation behavior, missing command surfaces, incorrect retry classification, and incomplete handover requirements.
- [ ] Fix every Critical or Important finding in the plan before implementation.
- [ ] Re-run plan-contract tests or inventory checks after amendments.
- [ ] Obtain explicit user approval of the revised plan before touching feature code.

**Phase 3 handover:** Record reviewer feedback, amendments, final approval status, and the exact implementation starting point.

## Definition of Done

- The existing wrapper is the only dispatch boundary for eligible Conforma commands.
- A wrapper-owned or explicitly propagated runtime permission failure emits a stable retry marker while preserving original output and exit status.
- The agent can request one exact elevated retry after user approval; the repository does not attempt elevation itself.
- Every command-bearing `skills/conforma*` surface is inventoried, migrated, tested, or explicitly excluded with a reason.
- Long-task launch/wait semantics, sequential workflow execution, context.yaml behavior, and existing failure policy remain intact.
- All new or modified code has unit coverage, relevant workflow-contract tests pass, and independent review finds no unresolved Critical or Important issue.
- The final handover states that session configuration must still provide writable access to `~/.conforma/` when elevated execution is unavailable.

## Handover Template

Use this template after each phase; do not mark a phase complete without filling it.

### Phase X Handover

- **Status:** `not started` / `in progress` / `complete`
- **Implementation state:** files changed and current behavior
- **Generated artifacts:** inventory or reports and exact paths
- **Retry protocol:** canonical bootstrap command, exact marker schema, elevated-execution outcome, and long-task outcome
- **Tests run:** exact commands and results
- **Coverage/lint:** exact results and known pre-existing findings
- **Review findings:** unresolved and resolved items
- **User decisions:** decisions that affect the next phase
- **Next command:** the first safe command for the next model/session
- **Known limitations:** especially launcher-level writable-root or elevation constraints

### Phase 1 Handover

- **Status:** complete
- **Implementation state:** Added `scripts/audit_conforma_commands.py`, stable runtime-marker helpers, the wrapper-owned launcher, and the direct bootstrap entry point.
- **Generated artifacts:** `/tmp/conforma-command-inventory.json` (generated by `python scripts/audit_conforma_commands.py --output /tmp/conforma-command-inventory.json --fail-on-dynamic`): 153 wrapped commands, 11 bootstrap exceptions, 41 audited child-process calls, and no unresolved dynamic dispatch.
- **Retry protocol:** Marker is `CONFORMA_RUNTIME_FAILURE=` plus compact JSON with the approved six fields. Bootstrap and launcher emit it for `EACCES`/`EROFS`; child propagation reuses validated parent identity.
- **Tests run:** focused marker, launcher, bootstrap, wrapper, inventory, child-propagation, and long-task tests passed.
- **Coverage/lint:** `git diff --check` and `py_compile` passed.
- **Review findings:** implementation review pending Phase 3.
- **User decisions:** approved the reviewed plan and requested implementation.
- **Next command:** run final implementation review and resolve any Critical or Important findings.
- **Known limitations:** user approval and platform support remain required for elevated execution; the repository cannot grant writable roots itself.

### Phase 2 Handover

- **Status:** complete
- **Implementation state:** Replaced manual wrapper-copy preambles with `python3 scripts/bootstrap_conforma_runtime.py`; migrated documented direct Conforma commands to the installed wrapper; added the platform-neutral one-time retry contract; long-task wait now reports terminal non-retryable detached-target markers without relaunching.
- **Generated artifacts:** `/tmp/conforma-command-inventory.json` is the reproducible command-surface artifact.
- **Retry protocol:** the exact original command string and working directory are the only retry authority; marker hashes are audit identity only. Long-task `runtime_failure.origin=long_task` is terminal and `retryable=false`.
- **Tests run:** `pytest -q` focused workflow, wrapper, launcher, bootstrap, marker, inventory, child, and long-task tests passed; `python scripts/fix_workflow_paths.py --validate-wrapper` passed.
- **Coverage/lint:** `git diff --check` passed.
- **Review findings:** final implementation review pending Phase 3.
- **User decisions:** no repository `sudo` or persistent elevation; only platform-mediated approved retry.
- **Next command:** run the full Conforma test subset and final independent review.
- **Known limitations:** a session must still expose `~/.conforma` writable access when the platform has no approved elevated-execution option.

### Phase 3 Handover

- **Status:** complete
- **Implementation state:** The wrapper strict-resolves repository-contained targets and dispatches through the launcher. Detached long-task targets have the same containment requirement. The command inventory now includes active `skills/conforma*/` files, shared `scripts/conforma*.py`, `scripts/run_long_task.py`, and statically reachable shared imports.
- **Generated artifacts:** `/tmp/conforma-command-inventory.json`: 153 wrapped, 12 bootstrap exceptions, and 55 explicitly audited child-process sites; no `requires_resolution` entries.
- **Retry protocol:** Bootstrap and wrapper-launcher `EROFS` smoke tests both returned exit status 1 plus the fixed retry marker. Elevated retry remains a single platform- and user-approved action outside repository code.
- **Tests run:** focused suite: 147 passed; bootstrap-to-wrapper smoke test passed; `python scripts/audit_conforma_commands.py --output /tmp/conforma-command-inventory.json --fail-on-dynamic`, `python scripts/fix_workflow_paths.py --validate-wrapper`, `python -m py_compile ...`, and `git diff --check` passed.
- **Coverage/lint:** broad Conforma subset previously ran 2,031 passed; its only failure was the unrelated pre-existing `tests/unit/test_path_references.py` finding three broken links in untouched TODO files.
- **Review findings:** independent review found four Important findings: long-task target containment, incomplete inventory scope/classification, non-exact bootstrap recognition, and stale report-fetch elevation wording. All were fixed and the focused suite was rerun successfully. Minor additional acceptance-test suggestions remain potential follow-up only.
- **User decisions:** platform-mediated elevation only; no automatic writable-root reconfiguration or repository `sudo`.
- **Next command:** `pytest -q tests/unit/test_conforma*.py tests/unit/test_run_long_task.py tests/unit/test_init_conforma_run.py tests/unit/test_fix_workflow_paths_wrapper.py tests/unit/test_path_references.py tests/unit/test_check_workflow_determinism.py`
- **Known limitations:** `~/.conforma` remains outside a restricted sandbox by design. If approved elevated execution is unavailable, the workflow stops under the Script Failure Policy. The baseline path-reference failures are unrelated to this work.
