# Conforma Script Coverage Design

**Date:** 2026-09-29

## Goal

Bring every Python script under `skills/conforma*/scripts/`, including each
`_setup_env.py`, to at least 99% line and branch coverage, with every
testable function and method executed by unit tests.

The threshold is per script. Aggregate coverage must not hide an individual
script with insufficient coverage.

## Scope

The target set is discovered dynamically from the repository filesystem and
the repository's Conforma execution graph. The exact algorithm is:

```text
skills/conforma*/scripts/**/*.py
scripts/*.py directly imported or invoked by those scripts and live Conforma
command documents
```

1. Discover regular, non-symlink Python files below every
   `skills/conforma*/scripts/` directory. This includes `_setup_env.py`,
   excludes `__init__.py`, and excludes no other Python file.
2. Scan only live `SKILL.md`, `workflows/**/*.md`, `references/**/*.md`, and
   skill `README.md` files below `skills/conforma*/`. Do not scan `todo/`,
   `done/`, `.agents/todo/`, `.agents/in_progress/`, `.agents/done/`, or historical documents. Resolve literal
   repository-local `python3`, `python`, `python -m`, and script-path command
   references.
3. Parse discovered Python files with the abstract syntax tree. Resolve
   literal local imports, relative imports, `python -m` module names, and
   literal script paths passed to subprocess/exec calls. Traverse imports and
   references transitively until the set stops changing.
4. Normalize targets to repository-relative POSIX paths. Reject symlinks that
   escape the repository, unresolved local literal references, and dynamic
   local dispatch that cannot be resolved. Report the source file, line, and
   expression in each error; never silently omit it.
5. Sort the final target set by normalized path. The discovery output is the
   only inventory; no checked-in target manifest is created.

The implementation must not contain a manually maintained list of target
scripts or a manually maintained script-to-test mapping. Pytest's established
`test_*.py` / `*_test.py` discovery conventions remain the test runner rule;
the repository additionally derives an ownership path for each target so
missing ownership is reported instead of hidden. For each discovered script,
the existing repository test-file convention is derived from its path:

```text
skills/<skill-name>/scripts/<script>.py
    -> tests/unit/test_<skill-name-with-dashes-as-underscores>_<script>.py
```

The checker reports missing test files rather than silently excluding them.
Nested Python files, if introduced later, are discovered by the same rule and
must map deterministically to a test path. A test file may cover multiple
targets, but every target must have its derived ownership file. Existing test
files are retained unless equivalent behavior is demonstrably duplicated;
consolidation must preserve distinct inputs and failure paths and be recorded
in the phase handover.

Ownership paths are exact and collision-checked:

- `scripts/foo.py` -> `tests/unit/test_foo.py`;
- `skills/conforma-name/scripts/foo.py` ->
  `tests/unit/test_conforma_name_foo.py`;
- `skills/conforma-name/scripts/_setup_env.py` ->
  `tests/unit/test_conforma_name_setup_env.py`;
- nested script paths replace each separator with `_` after the skill name;
- an existing suffix such as `_extended.py` is additional coverage, not an
  ownership substitute; the canonical owner file must exist;
- duplicate derived ownership paths are discovery errors;
- the owner file must exist and appear in `pytest --collect-only` output.

The implementation follows pytest's documented test-file discovery behavior
and Coverage.py's documented source and JSON-report behavior rather than
inventing a replacement test runner or coverage format.

## Coverage Contract

For every discovered target script:

- line coverage is at least 99%;
- branch coverage is at least 99% when `num_branches > 0`; when
  `num_branches == 0`, branch status is `not_applicable`; missing or malformed
  branch fields are failures;
- every testable function and method is executed at least once;
- a script with no corresponding test file fails the gate;
- a script absent from the coverage report fails the gate;
- scripts with no measurable branches are still required to satisfy the line
  and callable checks;
- generated, vendored, or explicitly excluded code is not silently ignored;
  exclusions require a narrow, documented rule in the checker and a test for
  that rule.

Coverage.py remains the source for line and branch measurements. Line coverage
is `covered_lines / num_statements`; branch coverage is
`covered_branches / num_branches` when branches exist. The gate compares exact
integer ratios and never compares a rounded display value. Callable coverage
is supplied by a dynamic AST inventory of function and method definitions
combined with executed-line data from the Coverage.py JSON report. Each
callable record contains `file`, `qualified_name`, `kind`, `definition_line`,
`body_lines`, `status`, and `exclusion_reason`. Supported callables include
synchronous and asynchronous functions, methods, properties, generators,
nested functions, and nested classes. A callable is executed when at least
one meaningful line in its own body is executed; nested-definition lines do
not count for the parent. Leading docstrings and decorator lines do not
count. A declaration whose body is only `pass`, `...`, or an
abstract/protocol stub is excluded with a recorded reason. Unsupported
dynamic definitions are failures, not exclusions.

## Test Strategy

Tests remain unit-level and deterministic. External services and command-line
tools are mocked at their process or client boundary. Each script's tests
cover its normal behavior and the observable failure modes that account for
its remaining branches, including:

- valid, empty, malformed, and boundary input;
- success and failure responses from external clients;
- subprocess success, nonzero exit, missing executable, and permission error;
- filesystem and environment setup behavior;
- command-line dispatch and invalid arguments where the script exposes a CLI;
- `_setup_env.py` repository-root resolution, dependency bootstrap decisions,
  import-path setup, and failure handling.

Existing tests are extended where they already cover the target script. New
test files are created only when the derived convention has no existing test
file.

## Enforcement Design

The existing coverage helper is generalized to discover targets at runtime.
It produces a deterministic report containing each target's line, branch, and
callable result, and exits nonzero for any target below 99% or missing its
derived test file. The report is suitable for local development and CI.

The checker itself receives unit tests for discovery, transitive dependency
resolution, path derivation, coverage parsing, callable matching, threshold
boundaries, missing targets, duplicate ownership, and malformed reports. It
does not require a static target list.

Behavior-preserving refactoring is allowed when it is necessary to isolate
logic for deterministic tests. Such refactoring must retain the existing
observable behavior, be protected by regression tests, and be recorded in the
handover.

## Phasing

Coverage work is split into focused commits by skill or closely related
runtime boundary. Each phase has its own focused test run and coverage gate;
the final phase runs the complete unit suite and the dynamic all-script gate.
The existing two checkpoint commits remain unchanged. The implementation plan
is committed together with the implementation, not in a plan-only commit.

The current broken path-reference test is repaired as a prerequisite so each
phase can finish with a passing full unit suite; this repair is explicitly in
scope, not unrelated cleanup. Relevant developer
documentation is updated, especially `CONTRIBUTING.md` with the per-file 99%
requirement; `AGENTS.md`, `README.md`, and `SKILL.md` files change only when
their purpose requires coverage-specific guidance.

## Non-Goals

- No production behavior changes solely to make coverage easier.
- No network-backed integration tests as a substitute for unit coverage.
- No aggregate-only coverage threshold.
- No hand-maintained inventory of scripts or tests.
