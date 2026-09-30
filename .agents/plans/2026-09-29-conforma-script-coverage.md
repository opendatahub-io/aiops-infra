# Conforma Script Coverage Implementation Plan

> **For agentic workers:** Execute this plan phase by phase. Keep the handover section current after every phase. Do not begin implementation until the user approves this reviewed plan. Commit the plan together with the implementation, not in a plan-only commit.

**Goal:** Bring every Python script in the Conforma execution graph to at least 99% line and branch coverage, with every testable function and method executed, including every `_setup_env.py`.

**Architecture:** Extend the existing coverage and test-file hooks instead of creating a second coverage system. Discover skill-local scripts from the filesystem and root scripts through the transitive Conforma import/command graph. Use pytest's normal `test_*.py` discovery, Coverage.py JSON for lines and branches, and a small AST analyzer for callable execution. Raise coverage skill by skill in independently testable phases, preserving behavior through tests and only using small behavior-preserving refactors when needed for isolation.

**Tech Stack:** Python 3.11, pytest, pytest-cov/Coverage.py, Python `ast`, `pathlib`, `pytest` mocks, existing repository hooks and tests.

**Spec:** [Conforma Script Coverage Design](../../docs/superpowers/specs/2026-09-29-conforma-script-coverage-design.md)

## Review Status

This plan is under review before further implementation. The repository currently
has partial coverage work, but the dynamic discovery, ownership, callable-analysis,
continuous-integration, and final per-script coverage gates are not yet proven
against the exact contracts below. Checked items describe completed evidence only;
unchecked items remain implementation work.

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Repair baseline](#phase-11--repair-the-blocking-path-references) | Complete, pending final gate review |
| [Phase 1.2 — Ownership discovery](#phase-12--generalize-test-file-ownership-discovery) | Partial; collection and duplicate enforcement remain |
| [Phase 1.3 — Dependency discovery](#phase-13--implement-dynamic-conforma-target-and-dependency-discovery) | Partial; exact failure rules remain |
| [Phase 1.4 — Callable and coverage gate](#phase-14--add-ast-callable-analysis-and-99-gate) | Partial; callable contract remains |
| [Phase 1.5 — Phase 1 validation](#phase-15--validate-phase-1-and-hand-over) | Pending |
| [Phase 2 — Runtime and setup scripts](#phase-2--shared-runtime-and-setup-scripts) | Setup coverage complete; root runtime coverage pending |
| [Phase 3 — `conforma-analyze`](#phase-3--conforma-analyze) | Pending |
| [Phase 4 — `conforma-exception`](#phase-4--conforma-exception) | Pending |
| [Phase 5 — Remaining skills](#phase-5--remaining-conforma-skills) | Pending |
| [Phase 6 — Enforcement and final review](#phase-6--documentation-duplicate-cleanup-and-final-enforcement) | Pending |

Every implementation phase has two gates: its focused tests must pass, and every
script in that phase's dynamic scope must meet at least 99% line coverage, at least
99% branch coverage where branches exist, and executed meaningful callable bodies.
The final phase must pass the same gate for the complete discovered graph.

## Context and Problem

The repository has 46 Python files in Conforma skill script directories and additional root scripts used by those skills. Existing tests produce an aggregate baseline near 59%, while multiple individual scripts are far below the requested threshold. The current coverage helper uses a hand-maintained target list, excludes `_setup_env.py` from test-file enforcement, checks only line and branch coverage, and has no callable coverage check. The full unit suite also has three broken documentation path references exposed by one pre-existing test.

The work must cover the real Conforma execution graph without creating a static inventory that needs maintenance. It must preserve existing behavior, use deterministic unit tests with external systems mocked, and leave a fresh model enough evidence to resume after interruption.

The diagram below is proposed in this plan.

```mermaid
flowchart TD
    A[Discover Conforma skill scripts] --> B[Resolve root script dependencies]
    B --> C[Derive pytest ownership paths]
    C --> D[Run full unit suite with Coverage.py branch data]
    D --> E[Parse JSON lines and branches]
    D --> F[Analyze AST callables against executed lines]
    E --> G{Every script >= 99%?}
    F --> G
    G -->|no| H[Add or refactor deterministic unit tests]
    H --> D
    G -->|yes| I[Check duplicate tests and documentation]
    I --> J[Independent review and final validation]
```

## Decisions

- The threshold is 99% per discovered script, not aggregate-only.
- Include `skills/conforma*/scripts/**/*.py`, including every `_setup_env.py`.
- Include every root Python script directly used by a Conforma skill, found through transitive Python imports and repository-local command references. Do not maintain a root-script list.
- Use pytest's established `test_*.py` / `*_test.py` discovery behavior. Keep the repository's existing ownership convention: `scripts/foo.py` maps to `tests/unit/test_foo.py`; `skills/name/scripts/foo.py` maps to `tests/unit/test_name_foo.py`.
- Require every target to have its derived ownership file, but allow one test file to cover multiple targets.
- Use Coverage.py JSON for line and branch results. A branch is passed only when the exact covered/total ratio is at least 99%; do not round early.
- Use `covered_lines / num_statements` for line coverage. Use `covered_branches / num_branches` when `num_branches > 0`; report `not_applicable` when `num_branches == 0`; fail when branch fields are missing or malformed. Compare integer ratios, not rounded display values.
- Discover functions and methods with the Python abstract syntax tree. Emit callable records containing file, qualified name, kind, definition line, body lines, status, and exclusion reason. Support synchronous/async functions, methods, properties, generators, nested functions, and nested classes. Define callable coverage as `covered_checkable_callables / checkable_callables`, using exact integer comparison (`covered * 100 >= checkable * 99`); excluded stubs are not in the denominator and must carry an exclusion reason. A callable is covered when a meaningful line in its own body appears in Coverage.py executed lines; nested-definition lines do not count for the parent. Unsupported dynamic definitions fail, and missing or malformed callable data fails rather than becoming zero coverage.
- Add behavior-preserving refactors only where they isolate logic for deterministic tests. Add regression tests before or with each refactor.
- Consolidate tests only when equivalent behavior is demonstrable. Preserve distinct inputs, error paths, and assertions; record every consolidation in the handover.
- Fix the existing path-reference failure before relying on full-suite results.
- Update `CONTRIBUTING.md` with the 99% per-file requirement. Update relevant `README.md`, `SKILL.md`, or `AGENTS.md` files only when their purpose requires the new rule. Do not add Playwright tests because this is a Python script and unit-test gate.
- Keep the plan in `.agents/plans/` and commit it with implementation changes. Do not create a plan-only commit or put the plan path in a commit message.
- The workflow-hardening plan is a separate feature plan. Its Python changes use this plan's dynamic gate; this plan does not duplicate its workflow-specific design or marker tests.

## Exact Discovery and Ownership Contracts

Implement these rules literally; do not replace them with a hand-maintained
manifest:

1. Discover regular, non-symlink Python files below every
   `skills/conforma*/scripts/` directory. Include `_setup_env.py`; exclude
   only `__init__.py`.
2. Scan only live `SKILL.md`, `README.md`, `workflows/**/*.md`, and
   `references/**/*.md` below `skills/conforma*/`. Exclude `todo/`, `done/`,
   `.agents/plans/`, and historical documents.
3. Resolve literal repository-local `python3`, `python`, `python -m`, and
   script-path commands in those documents. Parse discovered Python files and
   resolve literal local imports, relative imports, module names, and literal
   script paths passed to subprocess or exec calls. Repeat to a fixed point.
4. Reject unresolved local literals, dynamic local dispatch, repository-
   escaping symlinks, and parse failures with source path, line, and expression.
   Never silently omit a target.
5. Normalize targets to repository-relative POSIX paths and sort them.

Ownership derivation is deterministic:

- `scripts/foo.py` -> `tests/unit/test_foo.py`;
- `skills/conforma-name/scripts/foo.py` ->
  `tests/unit/test_conforma_name_foo.py`;
- `_setup_env.py` becomes `setup_env` in the owner name;
- nested path separators become `_` after the skill name;
- `_extended.py` and similar files are supplementary, not ownership
  substitutes;
- duplicate owner paths fail discovery;
- the owner file must exist and be present in `pytest --collect-only` output.

The workflow-hardening plan's marker remediation phase must complete before
this plan validates the final `conforma-analyze` scope. The workflow plan owns
marker behavior; this plan owns the resulting coverage evidence.

Phase gates use dynamic path scopes, not target lists. The checker accepts a
`--scope-prefix` argument and selects discovered targets whose normalized path
starts with that prefix; the final gate omits the argument and checks all
targets. Root dependencies use their discovered `scripts/` paths as the
scope. A scope that selects no targets fails.

For `_setup_env.py`, tests must load each file by absolute path under a unique
module name, for example `conforma_setup_env_<skill>`, using
`importlib.util.spec_from_file_location`. Tests must remove the unique module
from `sys.modules`, restore `sys.path` and environment changes, and redirect
bootstrap writes to `tmp_path`. They must not rely on importing the shared
module name `_setup_env`.

## Global Constraints

- Do not add a static target list or static script-to-test mapping.
- Do not silently skip a discovered script, missing test file, missing report entry, malformed report, or unresolved dependency.
- Do not lower the threshold or use aggregate coverage to mask an individual failure.
- Do not use network services, credentials, external repositories, or integration tests to obtain coverage.
- Do not change externally observable behavior solely to improve coverage.
- Run the focused tests after each implementation step and the full unit suite after each phase.
- Preserve unrelated user changes and the three existing checkpoint commits.
- Never use a coverage pragma unless the checker has a narrow documented reason and a test proving the exclusion.

## Review Focus

- Dynamic discovery must include a newly added skill script without a code change to the checker; test by creating a temporary repository tree.
- A root helper reached through a Markdown command or transitive import must be included; test both discovery paths.
- `_setup_env.py` must no longer be silently exempted; test ownership and runtime branches for each copy.
- One uncovered branch must fail when it makes the ratio fall below 99%; test exact boundary arithmetic without rounded percentages.
- A callable containing only a docstring or decorator must not be falsely counted as executed; test AST normalization and narrow exclusions.
- Duplicate tests must not be removed unless inputs and assertions are equivalent; test the consolidation review output or record.

## Phase 1 — Repair Baseline and Build Dynamic Gate

### Phase 1.1 — Repair the blocking path references

**Files:**

- Modify: `skills/conforma-remedy/todo/README.md`
- Modify: `skills/conforma/TODO.md`
- Modify: `skills/conforma/todo/README.md`
- Test: `tests/unit/test_path_references.py`

**Steps:**

- [x] Inspect each reported link and resolve it to the current repository location; do not add an allowlist entry for a live broken link.
- [x] Update only the broken relative links, preserving the document meaning.
- [x] Run `pytest tests/unit/test_path_references.py -q` and expect it to pass.
- [x] Run `git diff --check`.

**Definition of Done:** The path-reference test passes and no unrelated documentation is changed. No Python source is modified in this step; therefore the 99% script gate is explicitly not applicable until Phase 1.2–1.4.

### Phase 1.1 Handover

- Status: complete
- Files changed: `skills/conforma-remedy/todo/README.md`, `skills/conforma/TODO.md`, `skills/conforma/todo/README.md`
- Focused tests: `pytest tests/unit/test_path_references.py -q` — 30 passed
- Full unit suite: not run in this step
- Dynamic coverage gate: not yet implemented
- Resolution: replaced two future-directory links with literal paths and corrected the resolution-report link to the existing `conforma-analyze/done` record
- Exact next command: `pytest tests/unit/test_check_script_coverage.py tests/unit/test_check_test_coverage.py tests/unit/test_path_references.py -q`
- Notes for a fresh worker: the path-reference baseline is green; continue Phase 1.2 and Phase 1.4.

### Phase 1.2 — Generalize test-file ownership discovery

**Files:**

- Modify: `tests/check_test_coverage.py`
- Modify: `tests/.test-ignore-list` only if an existing non-Conforma exception is affected
- Test: `tests/unit/test_check_test_coverage.py` (create if absent)

**Steps:**

- [x] Preserve pytest-compatible `test_*.py` / `*_test.py` discovery; retain the repository's derived ownership naming for diagnostics.
- [x] Remove `_setup_env.py` from the unconditional skip set. A Conforma `_setup_env.py` is checkable; only `__init__.py` and non-target infrastructure files may remain excluded by a narrow documented rule.
- [x] Implement the exact ownership derivation from the contract above, including root scripts, skill names, nested paths, `_setup_env.py`, collision detection, and POSIX normalization.
- [x] Add dynamic filesystem discovery for `skills/conforma*/scripts/**/*.py`; accept root script paths only from the graph resolver, never from a static list.
- [ ] Make missing derived ownership files fail with deterministic, sorted output and run `pytest --collect-only` to verify the owner is collected.
- [ ] Add tests for skill-local scripts, `_setup_env.py`, root scripts, nested scripts, path normalization, duplicate ownership paths, collection absence, and non-target files.
- [ ] Run `pytest tests/unit/test_check_test_coverage.py -q` after the collection and duplicate checks are implemented.

**Definition of Done:** Focused ownership tests pass, every dynamically selected target has a collected derived owner, and all scripts in the ownership-check scope meet the 99% line/branch/callable gate.

### Phase 1.3 — Implement dynamic Conforma target and dependency discovery

**Files:**

- Modify: `tests/check_script_coverage.py`
- Modify: `tests/check_test_coverage.py` if shared discovery is extracted there
- Test: `tests/unit/test_check_script_coverage.py`
- Test: `tests/unit/test_check_test_coverage.py`

**Steps:**

- [ ] Scan only live `SKILL.md`, `README.md`, `workflows/**/*.md`, and `references/**/*.md`; exclude `todo/`, `done/`, `.agents/plans/`, and historical documents.
- [ ] Resolve literal `python3`, `python`, `python -m`, and script-path commands in Markdown. Resolve literal local imports, relative imports, module names, and subprocess/exec script paths in Python.
- [ ] Traverse the graph to a fixed point. Reject unresolved local literals, dynamic local dispatch, repository-escaping symlinks, and parse failures with source path, line, and expression.
- [ ] Normalize every target to a repository-relative POSIX path and sort it before reporting.
- [ ] Add tests using temporary directory trees for every discovery rule, including imports, transitive imports, Markdown commands, historical-document exclusion, dynamic dispatch failure, symlinks, parse failure, and stable ordering.
- [ ] Run the focused discovery tests after the exact failure behavior is implemented.

**Definition of Done:** Discovery tests prove the complete fixed-point graph and deterministic failure behavior, and every discovered target in the phase scope meets the 99% line/branch/callable gate.

### Phase 1.4 — Add AST callable analysis and 99% gate

**Files:**

- Modify: `tests/check_script_coverage.py`
- Modify: `pyproject.toml` only if the existing Coverage.py configuration cannot report discovered files
- Test: `tests/unit/test_check_script_coverage.py`

**Steps:**

- [ ] Parse each target with `ast` and collect records for module, class, method, property, generator, nested-function, nested-class, and async-function definitions with the exact schema in the contract.
- [ ] Identify meaningful executable body lines after removing decorators and a leading docstring. Do not count nested-definition lines toward a parent callable.
- [ ] Mark only `pass`, `...`, and abstract/protocol stubs as exclusions, record the reason, and fail unsupported dynamic definitions.
- [ ] Read Coverage.py JSON `summary`, `executed_lines`, and exact target paths. Calculate line and branch ratios from integer counts; use `not_applicable` only for `num_branches == 0` and fail missing/malformed fields.
- [ ] Canonicalize report paths exactly to repository-relative POSIX paths; do not suffix-match files.
- [ ] Fail for missing test ownership/collection, missing coverage entries, malformed JSON, missing callable data, and unresolved discovery errors.
- [ ] Preserve a machine-readable result structure and a concise deterministic display report.
- [ ] Test 99.0% pass, 98.99% fail, zero-branch `not_applicable`, missing branch fields, malformed reports, exact path matching, callable boundaries, nested methods, docstrings, decorators, abstract methods, unsupported definitions, and stable output.
- [ ] Run `pytest tests/unit/test_check_script_coverage.py -q` after the contract is implemented.

**Definition of Done:** The gate rejects every malformed or incomplete input deterministically and enforces the 99% line/branch/callable requirement for every target in scope without a static Conforma list.

### Phase 1.5 — Validate Phase 1 and hand over

**Steps:**

- [x] Run the repaired path-reference test and all Phase 1 focused tests.
- [x] Run the full unit suite; record pass, skip, and failure counts.
- [ ] Run the dynamic discovery and ownership gate at `--min 99.0`; record every failing target and its missing ownership file.
- [x] Add a `Phase 1 Handover` section below with files changed, commit identifier, tests, coverage output, unresolved issues, and exact next command.
- [ ] Commit Phase 1 together with the implementation, without a plan-only commit and without embedding the plan path in the commit message.

**Definition of Done:** The dynamic gate, ownership collection check, and focused tests pass; every Phase 1 target meets 99% line/branch/callable coverage; baseline failures are explicit; and a fresh worker can start Phase 2 from the handover.

### Phase 1 Handover

- Status: partial; the implementation gate exists, but exact discovery, collection ownership, callable validation, and the final Phase 1 gate remain unresolved
- Commits: none yet; commit the plan and implementation together as instructed
- Files changed: revised design and plan, three path-reference documents, `tests/check_script_coverage.py`, `tests/check_test_coverage.py`, and their unit tests
- Discovered target count: 79
- Focused tests: `pytest tests/unit/test_check_script_coverage.py tests/unit/test_check_test_coverage.py tests/unit/test_path_references.py -q` — 41 passed
- Full unit suite: `pytest tests/unit -q` — 2926 passed, 5 skipped
- Dynamic discovery: `python3 tests/check_script_coverage.py --discover-only` — 79 targets, no discovery errors
- Ownership gate: `python3 tests/check_test_coverage.py --all-conforma` — expected failure; 19 target files still need canonical owner tests
- Coverage gate: not run because ownership is intentionally incomplete; Phase 2 adds the missing owner tests
- Callable exclusions: only structurally empty/stub bodies are excluded by the current analyzer
- Duplicate tests reviewed/consolidated: none yet
- Refactors and behavior evidence: no production refactor in Phase 1
- Exact next command: begin Phase 2.1 by adding unique-loader tests for each discovered `_setup_env.py`
- Notes for a fresh worker: the hook reports missing owner files deterministically; do not add an ignore-list exception for Conforma targets

## Phase 2 — Shared Runtime and Setup Scripts

### Phase 2.1 — Cover `_setup_env.py` copies

**Files:**

- Modify: each discovered `skills/conforma*/scripts/_setup_env.py` only when behavior-preserving isolation is required
- Create or modify: each derived `tests/unit/test_<skill>_setup_env.py`

**Steps:**

- [x] Use temporary repository roots and patched environment variables to test repository-root discovery, fallback paths, and invalid locations.
- [x] Load each setup file by absolute path under a unique module name with `importlib.util.spec_from_file_location`; remove it from `sys.modules` after each case and restore `sys.path` and environment mutations.
- [x] Test dependency-already-importable, `uv` available, pip fallback, cached-install, and dependency-install failure paths without installing packages.
- [x] Test `sys.path` insertion, idempotence, import-time behavior, and failure handling.
- [x] Redirect all bootstrap writes to `tmp_path`; prove that the real runtime directory is not modified.
- [x] Refactor duplicated setup logic only if a test first pins the current behavior; keep each copy independently attributable. No production refactor was needed.
- [x] Run every setup test and the dynamic gate for the touched files; direct scoped report is 99% lines and 100% branches for all eight setup files.

**Definition of Done:** Every discovered `_setup_env.py` has isolated tests,
focused tests pass, and every setup target meets 99% line, branch, and callable
coverage without modifying the real runtime directory.

### Phase 2.2 — Cover reachable root runtime scripts

**Files:**

- Modify or refactor only dynamically discovered root scripts used by Conforma
- Create or modify their derived `tests/unit/test_<script>.py` files

**Steps:**

- [ ] Work from the Phase 1 generated target output; do not create a manual list.
- [ ] Add deterministic tests for normal, empty, malformed, subprocess, permission, environment, CLI, and serialization paths.
- [ ] Mock subprocess and external clients at the boundary.
- [ ] Run focused tests and the per-target 99% gate after each script group.

**Definition of Done:** Every dynamically selected root runtime script has its
derived owner test, focused tests pass, and each target meets 99% line, branch,
and callable coverage.

### Phase 2.3 — Validate and hand over

- [ ] Run all Phase 2 tests, the full unit suite, and the dynamic gate.
- [ ] Review duplicate setup/runtime tests and consolidate only demonstrably equivalent cases.
- [ ] Record commits, tests, coverage table, refactors, duplicate decisions, failures, and next command in `Phase 2 Handover`.

**Definition of Done:** Every Phase 2 target passes 99% line, branch, and callable coverage, focused tests and the full unit suite pass, and the handover records exact evidence.

### Phase 2 Handover

- Status: partial; setup targets pass their scoped report, but root-runtime coverage and the exact ownership/callable gate are not complete
- Commits: `2b7c463` (setup coverage) and the Phase 3 checkpoint commit containing the remaining owner tests
- Files changed: eight canonical setup-owner tests, shared unique-loader test support, the Coverage.py JSON command correction, and canonical owner tests for root helpers plus the remaining non-setup modules
- Discovered setup target count: 8
- Focused tests: `pytest tests/unit/test_conforma_*_setup_env.py -q` — 8 passed
- Scoped coverage: all eight setup files report 99% lines and 100% branches; callable checks pass through `check_targets`
- Full unit suite: `pytest tests/unit -q` — 2934 passed, 5 skipped
- Ownership gate: `python3 tests/check_test_coverage.py --all-conforma` — pass after adding canonical owner tests
- Duplicate tests reviewed/consolidated: existing alternate-named tests remain because they contain distinct coverage; canonical owner files add only targeted behavior not already demonstrated, and no equivalent tests were removed
- Refactors and behavior evidence: no production setup refactor; shared/root helper tests pin repository-root, date parsing, and defensive YAML behavior
- Exact next command: continue Phase 3.1 from `python3 tests/check_script_coverage.py --scope-prefix skills/conforma-analyze/scripts/ --min 99`, using its missing-line and missing-branch output
- Notes for a fresh worker: Coverage.py 7.14.1 rejects `coverage json --branch`; branch data is collected by `coverage run --branch` and the JSON command must omit that flag

## Phase 3 — `conforma-analyze`

Begin this phase's final validation only after Phase 4 of the workflow-
hardening plan has completed its marker-contract repair. Historical renderer
and presenter coverage is not final until the end-to-end marker test passes.

### Phase 3.1 — Close coverage gaps

**Files:** dynamically discovered scripts and their derived unit tests under `skills/conforma-analyze/scripts/` and `tests/unit/`.

**Steps:**

- [ ] Start from the gate's missing-line, missing-branch, and missing-callable report.
- [ ] Extend existing tests before creating new files.
- [ ] Cover parser formats, empty and malformed reports, history boundaries, coverage fallbacks, renderer branches, CLI failures, filesystem failures, and external command failures.
- [ ] Use behavior-preserving extraction for mixed I/O/business logic only after adding regression tests.
- [ ] Run focused tests and the dynamic gate after each script group.

**Definition of Done:** Each completed script group passes focused tests and the
dynamic 99% line/branch/callable gate before the next group begins.

### Phase 3.2 — Validate and hand over

- [ ] Run all `conforma-analyze` tests, the full unit suite, and the dynamic gate.
- [ ] Record exact per-script results, refactors, duplicate-test decisions, and next command in `Phase 3 Handover`.

**Definition of Done:** Every discovered `conforma-analyze` script passes 99% line, branch, and callable coverage, focused tests and the full unit suite pass, and the handover records all remaining failures or explicitly accepted limitations.

## Phase 4 — `conforma-exception`

### Phase 4.1 — Close coverage gaps

**Files:** dynamically discovered scripts and their derived unit tests under `skills/conforma-exception/scripts/` and `tests/unit/`.

**Steps:**

- [ ] Cover validation, policy editing, scanner outcomes, Jira/GitLab client success and failure, report generation, CLI dispatch, and permission/authentication failures using mocks.
- [ ] Test all exception lifecycle branches without creating external tickets or Merge Requests.
- [ ] Refactor oversized functions into behavior-preserving units where this is required to reach 99% branch coverage.
- [ ] Run focused tests and the dynamic gate after each script group.

**Definition of Done:** Each completed exception-script group passes focused
tests and the dynamic 99% line/branch/callable gate before the next group begins.

### Phase 4.2 — Validate and hand over

- [ ] Run all `conforma-exception` tests, the full unit suite, and the dynamic gate.
- [ ] Record exact results and duplicate-test decisions in `Phase 4 Handover`.

**Definition of Done:** Every discovered `conforma-exception` script passes 99% line, branch, and callable coverage, focused tests and the full unit suite pass, and the handover records exact evidence.

## Phase 5 — Remaining Conforma Skills

### Phase 5.1 — Cover the remaining dynamically discovered Conforma skills

**Files:** dynamically discovered scripts and their derived unit tests for every
Conforma skill not already covered by Phases 2–4. The phase must obtain its
scope from the discovery gate; the names of current skills are examples only,
not an allowlist or maintained target list.

**Steps:**

- [ ] Process one skill at a time using the gate's current failure report.
- [ ] Cover success, empty, malformed, CLI, filesystem, subprocess, and external-service failure paths with deterministic mocks.
- [ ] Preserve no-network unit-test behavior.
- [ ] Run focused tests and the dynamic gate after each skill.

**Definition of Done:** Each dynamically selected skill passes focused tests
and the 99% line/branch/callable gate before the next skill scope begins.

### Phase 5.2 — Validate and hand over

- [ ] Run all remaining-skill tests, the full unit suite, and the dynamic gate.
- [ ] Record results and remaining failures in `Phase 5 Handover`.

**Definition of Done:** Every discovered script in the remaining skill scope passes 99% line, branch, and callable coverage, focused tests and the full unit suite pass, and no target is silently omitted.

## Phase 6 — Documentation, Duplicate Cleanup, and Final Enforcement

### Phase 6.1 — Consolidate demonstrably duplicate tests

**Files:** only test files identified by comparison of inputs, mocks, exercised branches, and assertions.

**Steps:**

- [ ] Generate a candidate duplicate report from test names, normalized source, and coverage context; treat it as a review aid, not an automatic deletion authority.
- [ ] For each candidate, prove equivalent behavior and assertions before consolidation.
- [ ] Remove only the redundant test and retain the test that has clearer ownership or broader diagnostic value.
- [ ] Run the affected tests and confirm no target loses callable, line, or branch coverage.

**Definition of Done:** Every proposed deletion has documented equivalent inputs,
branches, and assertions; affected tests, the full unit suite, and the dynamic
99% line/branch/callable gate pass; and no distinct error-path coverage is lost.

### Phase 6.2 — Update documentation and CI enforcement

**Files:**

- Modify: `CONTRIBUTING.md`
- Modify only where relevant: Conforma `README.md`, `SKILL.md`, or `AGENTS.md` files
- Modify: `.githooks/pre-commit`
- Modify: `.github/workflows/scripts-test.yaml`
- Modify: `.github/workflows/skills-test.yaml`
- Test: documentation/contract tests where existing repository checks cover these files

**Steps:**

- [ ] Document that every Conforma target file must have at least 99% line and branch coverage and executed callable bodies.
- [ ] Document the standard pytest test-file convention and the dynamic ownership diagnostic.
- [ ] Document that `_setup_env.py` files are covered and tested.
- [ ] Make the classical `.githooks/pre-commit` hook invoke the dynamic gate without a static target list and describe the exact per-file 99% line/branch/callable contract.
- [ ] Make `scripts-test.yaml` and `skills-test.yaml` run the same dynamic gate after their unit tests, with the exact command and structured failure output documented in `CONTRIBUTING.md`.
- [ ] Run workflow-determinism, path-reference, test-file, lint, and coverage checks.

**Definition of Done:** Documentation, the classical hook, and both workflows
enforce the dynamic gate, all relevant tests pass, and every discovered target
still meets 99% line, branch, and callable coverage.

### Phase 6.3 — Final validation and independent review

**Steps:**

- [ ] Run the complete unit suite and record the final result.
- [ ] Run the dynamic 99% per-script line, branch, and callable gate.
- [ ] Confirm no target is missing from discovery, ownership, coverage output, or handover records.
- [ ] Run `git diff --check` and inspect the complete diff for unrelated changes.
- [ ] Ask a fresh-context reviewer to inspect the final changes and all handover sections. Address every Critical or Important finding.
- [ ] Add `Phase 6 Handover` with final commits, tests, coverage report, documentation updates, duplicate consolidations, reviewer findings, and any explicitly accepted limitations.

**Definition of Done:** The full suite, final dynamic 99% line/branch/callable
gate, repository checks, and independent review pass; no target is missing from
discovery, ownership, coverage, or handover evidence.

## Handover Template

Each phase must append a section in this format:

```markdown
## Phase N Handover

- Status: complete | blocked
- Commits:
- Files changed:
- Focused tests:
- Full unit suite:
- Dynamic coverage gate:
- Per-script failures remaining:
- Discovered target count and ownership paths:
- Callable exclusions and reasons:
- Duplicate tests reviewed/consolidated:
- Refactors and behavior evidence:
- Exact commands and tool versions:
- Reviewer feedback:
- Exact next command:
- Notes for a fresh worker:
```

## Plan Self-Review

- The plan contains no static Conforma target list; all target sets are filesystem or execution-graph discoveries.
- Every implementation phase has a focused test gate and a dynamic 99% line/branch/callable coverage gate.
- The plan covers lines, branches, callable execution, ownership files, `_setup_env.py`, root dependencies, duplicate tests, documentation, handovers, and independent review.
- Every implementation phase has an explicit focused-test and dynamic-gate
  Definition of Done. Validation-only and duplicate-review steps must also run
  the full suite before their phase can be marked complete.
- The existing path-reference failure is addressed before full-suite evidence is used.
- No Playwright work is included because no browser-facing behavior is in scope.
- Callable coverage has one explicit denominator and exact integer threshold;
  missing or malformed callable data is a gate failure.
- The workflow-hardening marker phase precedes this plan's final
  `conforma-analyze` coverage validation, with behavior and coverage ownership
  separated.

## Independent Fresh-Context Review Amendment

The first fresh-context review found the earlier draft not ready for a small
model because discovery, ownership, `_setup_env.py` loading, zero-branch
semantics, callable records, scoped gates, and CI commands were underspecified.
This revision addresses those findings by adding exact discovery and ownership
algorithms, unique setup-module loading, `not_applicable` zero-branch status,
an explicit callable schema, `--scope-prefix` phase gates, exact workflow file
changes, and required handover fields. The reviewer also identified the
contradiction between repairing the path-reference failure and calling that
repair out of scope; this plan now explicitly treats the repair as Phase 1.1
scope.

## Current Implementation Handover

- Status: in progress; implementation has begun after plan approval.
- Implemented: ledger-owned presentation rules, optional latest-build marker
  validation, renderer fallback-table output, deterministic discovery failures,
  callable-ratio validation, pytest owner collection checks, continuous-
  integration gate commands, and coverage documentation.
- Focused evidence: `3800 passed, 5 skipped`; owner collection and discovery
  checks pass. The twelve `skills/conforma-analyze/scripts/` targets plus
  `scripts/conforma_constants.py`, `scripts/conforma_context_ops.py`,
  `scripts/conforma_counting.py`, `scripts/conforma_jira_ticket_ops.py`,
  `scripts/conforma_jira_ops.py`, `scripts/init_conforma_run.py`,
  `scripts/resolve_release_context.py`, and `scripts/conforma_mr_ops.py`
  plus `scripts/_repo_root.py`, `scripts/conforma_yaml_ops.py`, and
  `scripts/gitlab_ops.py`
  plus `skills/conforma-docs/scripts/search_docs.py`,
  `skills/conforma-feedback/scripts/submit_feedback.py`,
  `skills/conforma-release-readiness/scripts/check_readiness.py`,
  `skills/conforma-remedy/scripts/match_violation.py`, and
  `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`, plus
  `skills/conforma-exception/scripts/exception_mr_text.py`,
  `skills/conforma-exception/scripts/fill_prodsec_form.py`,
  `skills/conforma-exception/scripts/generate_report.py`, and
  `skills/conforma-exception/scripts/search_open_mrs.py`, plus
  `scripts/conforma_ec_validate.py`,
  `scripts/conforma_release_component_ops.py`,
  `scripts/conforma_runtime_failure.py`, and
  `scripts/verify_conforma_prerequisites.py`, plus
  `scripts/bootstrap_conforma_runtime.py`,
  `scripts/component_alias_ops.py`,
  `scripts/jira_ops.py`, and
  `scripts/release_dates.py`, plus
  `scripts/component_catalog_ops.py`,
  `scripts/conforma_jira_adjudication_ops.py`,
  `scripts/conforma_jira_mapping_ops.py`, and
  `scripts/conforma_policy_ops.py`, plus
  `scripts/git_ops.py`, `scripts/github_ops.py`,
  `scripts/conforma_slack_ops.py`, and `scripts/slack_ops.py`
  plus `scripts/konflux_environment.py`,
  `scripts/konflux_tenant_env_discovery.py`,
  `scripts/run_long_task.py`, and `scripts/yaml_ops.py`
  plus `skills/conforma-exception/scripts/add_jira_watchers.py`
  pass at 99% or higher for line, branch, and callable coverage.
- Current global dynamic gate: not complete. The gate still reports numerous
  root shared scripts and other Conforma skill scripts below 99%, including
  the full exception, report-fetch, feedback, release-readiness, and remedy
  slices. No completion claim is made.
- Exact next command: continue from
  `python3 tests/check_script_coverage.py --min 99` and process failing scopes
  without adding a static target list.
