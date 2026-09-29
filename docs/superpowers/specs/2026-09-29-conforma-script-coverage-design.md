# Conforma Script Coverage Design

**Date:** 2026-09-29

## Goal

Bring every Python script under `skills/conforma*/scripts/`, including each
`_setup_env.py`, to at least 99% line and branch coverage, with every
testable function and method executed by unit tests.

The threshold is per script. Aggregate coverage must not hide an individual
script with insufficient coverage.

## Scope

The target set is discovered dynamically from the repository filesystem:

```text
skills/conforma*/scripts/**/*.py
```

The implementation must not contain a manually maintained list of target
scripts or a manually maintained script-to-test mapping. For each discovered
script, the test convention is derived from its path:

```text
skills/<skill-name>/scripts/<script>.py
    -> tests/unit/test_<skill-name-with-dashes-as-underscores>_<script>.py
```

The checker reports missing test files rather than silently excluding them.
Nested Python files, if introduced later, are discovered by the same rule and
must map deterministically to a test path.

## Coverage Contract

For every discovered target script:

- line coverage is at least 99%;
- branch coverage is at least 99%;
- every testable function and method is executed at least once;
- a script with no corresponding test file fails the gate;
- a script absent from the coverage report fails the gate;
- scripts with no measurable branches are still required to satisfy the line
  and callable checks;
- generated, vendored, or explicitly excluded code is not silently ignored;
  exclusions require a narrow, documented rule in the checker and a test for
  that rule.

Coverage.py remains the source for line and branch measurements. Callable
coverage is supplied by a dynamic AST inventory of function and method
definitions combined with runtime coverage data or an equivalent execution
record. The checker must identify definitions by file and qualified name,
including nested functions and class methods, and fail when a test run does
not execute a required callable.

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

The checker itself receives unit tests for discovery, path derivation,
coverage parsing, callable matching, threshold boundaries, missing targets,
and malformed reports. It does not require a static target list.

## Phasing

Coverage work is split into focused commits by skill or closely related
runtime boundary. Each phase has its own focused test run and coverage gate;
the final phase runs the complete unit suite and the dynamic all-script gate.
The existing two checkpoint commits remain unchanged and are not mixed with
coverage changes.

## Non-Goals

- No production behavior changes solely to make coverage easier.
- No network-backed integration tests as a substitute for unit coverage.
- No aggregate-only coverage threshold.
- No hand-maintained inventory of scripts or tests.
- No unrelated cleanup of existing path-reference failures.
