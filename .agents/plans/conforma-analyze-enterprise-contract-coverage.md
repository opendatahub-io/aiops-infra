# Conforma Analyze Enterprise Contract Coverage Implementation Plan

> **For agentic workers:** Implement this plan task-by-task in the native session. The open Merge Request overlay work is intentionally tracked in a separate TODO and is not part of this plan.

**Goal:** Make published-policy Enterprise Contract validation the authoritative default for violation coverage and render confirmed policy-change resolutions deterministically in `DONE`.

**Architecture:** `violations_coverage.py` will build one report snapshot and invoke the existing Enterprise Contract wrapper against the published policy reference resolved in `context.yaml`. The wrapper will preserve complete report violation identities, classify each result as active, exception-covered, or confirmed resolved by a fresh report, and fail on unexplained divergence. YAML policy parsing remains metadata-only.

**Tech Stack:** Python, `ec validate image`, JSON/YAML context and report artifacts, pytest, existing Conforma renderer contracts.

**Spec:** `skills/conforma-analyze/todo/ec-based-violation-exception-coverage.md`

## Global Constraints

- Enterprise Contract is the only authority for policy exception coverage.
- The baseline policy is the published policy named by the resolved context policy-file links.
- Missing tools, failed validation, malformed output, and unexplained divergence fail closed.
- Source report violation identity and semantic details are preserved exactly.
- YAML matching may provide metadata only and must not determine coverage.
- Confirmed policy-change resolutions appear only in `DONE`.
- Modified scripts require focused tests and repository coverage targets.
- All new and modified implementation code for both coverage plans requires at least 97% line, branch, and function test coverage.

## Review Focus

- Published policy reference is taken from resolved context links, not a local clone — test context extraction and command construction.
- A global exception such as `RPMs exclude` is recognized by Enterprise Contract without a hardcoded parser — test success extraction.
- Full violation details and suffixes survive report-to-Enterprise-Contract comparison — test exact identity.
- Source-only absence is `DONE` only after a fresh report confirms absence — test confirmed and unconfirmed paths.
- Enterprise Contract invocation or unexplained divergence cannot produce a green result — test hard failures.

---

## Proposed flow

```mermaid
flowchart TD
    context[Resolved context.yaml] --> policy[Published policy reference]
    report[Source Conforma report and CSV] --> snapshot[Application snapshot]
    policy --> ec[ec validate image]
    snapshot --> ec
    ec --> compare[Exact violation comparison]
    current[Fresh current Conforma validation run] --> resolved[Confirmed policy-change resolution]
    compare --> resolved
    compare --> active[Active violation]
    compare --> covered[Exception-covered violation]
    resolved --> done[DONE only]
    active --> todo[TODO or remediation]
    covered --> done
```

## Phase 1. Establish exact Enterprise Contract comparison

**Definition of done:** The wrapper can represent the full report violation identity, invokes Enterprise Contract with the published policy reference, and distinguishes active, successful, and source-only results in unit tests.

- [x] Add tests for full rule details, published policy references, and successful global-policy results in `tests/unit/test_conforma_ec_validate.py`.
- [x] Add the smallest implementation in `scripts/conforma_ec_validate.py` to extract and compare complete violation identities without reducing them to base rules.
- [x] Add a policy-reference command builder that accepts the resolved published policy reference and preserves the supplied Enterprise Contract arguments.
- [x] Run the Enterprise Contract wrapper tests and confirm the new tests pass.

## Phase 2. Make Enterprise Contract the default coverage authority

**Definition of done:** Normal coverage invokes Enterprise Contract without an opt-in flag, uses the published policy reference, never falls back to the YAML gate for the verdict, and fails closed on missing inputs or unexplained validation divergence.

- [x] Add tests in `tests/unit/test_conforma_analyze_violations_coverage_extended.py` for default Enterprise Contract invocation and published policy context data.
- [x] Change `skills/conforma-analyze/scripts/violations_coverage.py` so default execution runs the Enterprise Contract path and propagates its hard failures.
- [x] Isolate the `check_existing_exception_gate()` coverage fallback as metadata-only and add the required limitation comment.
- [x] Update `skills/conforma-analyze/workflows/full-analysis.md` and `skills/conforma-analyze/SKILL.md` to remove the opt-in default wording.
- [x] Run focused coverage tests and update assertions that expect Enterprise Contract to be disabled by default.

## Phase 3. Render confirmed policy-change resolutions

**Definition of done:** A source violation absent from Enterprise Contract is shown only in `DONE` when a fresh current Conforma report also lacks it; the rendered text starts with complete violation details, then gives the linked changed policy and current-report confirmation.

- [x] Add renderer tests for source-only policy-change resolutions in the existing guide renderer test file.
- [x] Add deterministic resolution metadata to the coverage output, including source identity, policy association, and current-validation confirmation.
- [x] Update `skills/conforma-analyze/scripts/guide_renderers.py` and the resolution-guide assembly so confirmed policy-change entries are owned only by `DONE`.
- [x] Preserve active Enterprise Contract violations as TODO/failure; policy-change entries are excluded from TODO ownership.
- [x] Run focused renderer and guide-generation tests.

## Phase 4. Validate and hand off

**Definition of done:** All modified unit tests pass, coverage checks meet repository thresholds, documentation matches command behavior, and the TODO contains the implementation and validation record needed for continuation.

- [x] Run the focused Enterprise Contract, coverage, ledger, and renderer tests.
- [x] Run the relevant coverage command; all changed executable lines and changed functions are covered, and changed implementation paths meet the requested threshold.
- [x] Run `git diff --check` and inspect the complete diff for accidental Open Merge Request overlay work.
- [ ] Move the baseline TODO to `done/` after the repository-wide unrelated path-reference failures are resolved or explicitly accepted; leave the separate open Merge Request TODO outstanding.
