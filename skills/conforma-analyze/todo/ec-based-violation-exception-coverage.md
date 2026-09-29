# Use Enterprise Contract to determine violation exception coverage

Status: **IMPLEMENTED — focused validation complete; repository-wide validation has unrelated path-reference failures**

## Goal

Make Enterprise Contract validation the authoritative source for determining
whether each reported violation is covered by the published policy, including
policy exceptions expressed through global or otherwise non-standard
configuration keys.

## Problem

The current default coverage path is based on parsing policy files and matching
the reported rule against known structures such as `exclude`, `config`, and
`volatileConfig`. This is incomplete: policy files can contain global
configuration such as `RPMs exclude`, which permanently accepts matching RPMs
or RPM identifiers without appearing in the normal rule exception list. There
are other valid policy keys with the same problem, and the coverage logic must
not grow a hardcoded catalogue of them.

The existing Enterprise Contract path already runs `ec validate image`, builds
an image snapshot, extracts individual violations and successes, and compares
the results with the report. It was previously opt-in through
`--run-ec-validation`; the normal workflow now uses the Enterprise Contract
result by default and keeps the structural policy gate metadata-only. The
default and remains authoritative for each violation. The baseline policy must
be the published policy identified in the context confirmation's policy-files
detail, not an unverified local policy clone.

## Required work

### 1. Retire incomplete structural coverage as an authority

- Identify the YAML-only and rule-matching-only coverage code in
  `scripts/conforma_policy_ops.py` and the corresponding fallback branches in
  `skills/conforma-analyze/scripts/violations_coverage.py`.
- Remove that code when it is no longer needed for metadata enrichment, or
  comment out the deprecated coverage sections temporarily if a staged change
  is required.
- Leave an explicit source comment at every retained deprecated section:

  > This YAML/rule-matching method does not cover global policy keys and other
  > configurations such as `RPMs exclude`; it must not be used to determine
  > violation exception coverage. Use Enterprise Contract validation instead.

- Do not add special cases for `RPMs exclude` or any future policy key. The
  Enterprise Contract engine must interpret policy semantics.
- Keep policy parsing only where it is still needed to display source files,
  line numbers, expiry metadata, or other non-authoritative context, and make
  sure those fields cannot change the coverage verdict.

### 2. Enable authoritative Enterprise Contract coverage by default

- Reuse the existing `conforma_ec_validate.py` helpers and
  `_run_ec_coverage()` path in `violations_coverage.py`.
- Change the workflow and command-line contract so ordinary analysis runs
  Enterprise Contract coverage without requiring an opt-in flag. Remove the
  old default/fallback behavior or clearly mark any compatibility option as a
  deprecated transition path.
- Preserve hard failures. Missing Enterprise Contract, failed validation,
  missing policy files, or an unexplained divergence between the source report
  and validation output must not silently produce a partial coverage report.
- Confirm that the extracted Enterprise Contract result retains enough identity
  to evaluate each distinct violation: component or image, rule code, and any
  rule-specific detail or suffix.
- Evaluate whether one validation run over the complete snapshot can replace
  the current per-base-image batches. Enterprise Contract output includes the
  individual images and their results, so use one run when it is correct and
  materially reduces execution time. Keep batching only if required by
  Enterprise Contract limits or correctness, and document that reason in code.
- Keep the existing report-to-validation comparison as a guard: every source
  violation must be classified as still active, covered by an exception,
  resolved by a confirmed policy change, or divergent/unverified.

### 3. Classify confirmed policy-change resolutions as `DONE`

- When a violation is present in the source report but appears in neither the
  violation nor success results from the Enterprise Contract coverage run,
  retain its complete source identity and semantic details for resolution
  reporting.
- The current Enterprise Contract validation is the fresh Conforma validation
  run for this workflow. Missing or malformed validation output is not
  confirmation.
- Once the current Enterprise Contract validation confirms the violation is gone, assign it exclusively
  to a `DONE` section. Do not leave it in a TODO section, unresolved-warning
  section, or exception-coverage work item.
- Render the `DONE` entry in this order:
  1. the violation name, complete rule code, affected component or image, and
     all available semantic details from the source report;
  2. a clear statement that the policy named in the context confirmation has
     changed recently, with a link to that policy;
  3. a clear statement that a Conforma report run performed now confirms the
     violation is gone and solved.
- If the current validation does not confirm absence, or if either report is
  missing, stale, divergent, or failed, keep the item out of `DONE` and fail
  or classify it as unresolved according to the deterministic report contract.
- Add regression tests proving that confirmed policy-change resolutions appear
  only in `DONE`, preserve the full violation details, place those details
  before the policy-change explanation, and include the policy link and fresh
  report confirmation.

### 4. Update workflow, output, and tests

- Treat Enterprise Contract absence, invocation failure, malformed output, or
  unexplained report-to-validation divergence as a failed coverage result. A
  source-only absence is the documented exception when the current Enterprise
  Contract validation confirms that the violation is gone; that
  result is classified as a confirmed policy-change resolution rather than a
  failed coverage run. All other coverage runs remain failed unless
  Enterprise Contract produces a complete, explainable result.

- Update `skills/conforma-analyze/workflows/full-analysis.md` and
  `skills/conforma-analyze/SKILL.md` so the normal workflow describes
  Enterprise Contract coverage as mandatory and authoritative.
- Update output labels and metadata to distinguish covered by the published
  policy, not covered by the published policy, and validation divergent or
  unavailable.
- Add unit coverage for:
  - a global policy configuration such as `RPMs exclude` covering a violation
    that YAML rule matching cannot find;
  - ordinary `exclude` and `volatileConfig` exceptions as Enterprise Contract
    successes;
  - one validation result containing multiple images and multiple violations;
  - report-to-Enterprise-Contract divergence and hard validation failures;
  - default workflow invocation with no opt-in flag and the published policy
    reference from context confirmation;
  - an Enterprise Contract-missing source violation that is confirmed absent
    by a fresh current Conforma report and rendered only in `DONE`;
  - the same divergence without fresh confirmation remaining unresolved;
  - preservation of source file and expiry metadata without using it as the
    verdict.
- Update existing tests that assert the structural policy gate is the default.
  Tests for deprecated YAML matching should either be removed with the code or
  explicitly document that they cover metadata-only behavior, not coverage
  authority.

## Relevant existing implementation

- `skills/conforma-analyze/scripts/violations_coverage.py`
  - `_run_ec_coverage()` currently runs Enterprise Contract validation and
    merges extracted results.
  - `_ec_coverage_for_rule()` maps extracted results to rule/component
    coverage.
  - `check_violations_coverage()` currently enables Enterprise Contract only
    when `run_ec_validation` is true and otherwise uses
    `check_existing_exception_gate()` for the verdict.
- `scripts/conforma_ec_validate.py`
  - `build_snapshot_from_csv()` and `build_snapshot_from_entries()` create
    validation inputs.
  - `run_ec_validate()` invokes the Enterprise Contract command.
  - `extract_ec_violations()` and `extract_ec_successes()` read individual
    image results.
  - `validate_ec_against_csv()` checks that every source violation is
    evaluated.
- `scripts/conforma_policy_ops.py`
  - `check_existing_exception_gate()` and its helper match policy structures
    directly. Retain only the portions needed for context or metadata after
    Enterprise Contract becomes authoritative.
- `skills/conforma-analyze/scripts/guide_renderers.py`
  - `render_divergence_warning()` currently renders these cases as unresolved
    warnings; replace or branch this behavior for confirmed fresh-report
    policy-change resolutions.
- `skills/conforma-analyze/scripts/generate_resolution_guide.py`
  - preserve the deterministic section ownership contract while adding the
    confirmed policy-change `DONE` classification.
- Tests:
  - `tests/unit/test_conforma_analyze_violations_coverage.py`
  - `tests/unit/test_conforma_analyze_violations_coverage_extended.py`
  - `tests/unit/test_conforma_ec_validate.py`
  - `tests/unit/test_conforma_policy_ops.py`

## Enterprise Contract command references

Use the published policy for baseline coverage:

```bash
ec validate image \
  --file-path "$SNAPSHOT_FILE" \
  --policy rhtap-releng-tenant/registry-rhoai-stage \
  --public-key k8s://openshift-pipelines/public-key \
  --extra-rule-data pipeline_intention=release \
  --ignore-rekor true \
  --info \
  --output yaml \
  --timeout 30m0s \
  | tee "ec-report-baseline.yaml"
```

The implementation should compare the command behavior and output shape with
the existing `conforma_ec_validate.py` wrapper rather than introducing a
second invocation mechanism. The published policy reference must be explicit
in the resulting coverage metadata.

## Definition of done

- All new and modified implementation code for this plan reaches at least 97%
  line, branch, and function test coverage, measured with the repository's
  coverage tooling; uncovered branches must be tested or removed.
- Normal Conforma analysis runs Enterprise Contract coverage by default.
- Coverage verdicts are based on Enterprise Contract results for each
  violation, not on a hardcoded list of policy keys or YAML rule matching.
- A global policy exception such as `RPMs exclude` is recognized when the
  Enterprise Contract engine reports the corresponding violation as covered.
- Enterprise Contract validation confirms that every source violation was
  evaluated, or the workflow fails with deterministic divergence details.
- A source violation missing from the current Enterprise Contract result is
  shown only in `DONE` when a fresh current Conforma report independently
  confirms that it is gone and solved.
- Confirmed policy-change `DONE` entries show complete violation details first,
  then the linked changed policy, then the fresh-report confirmation.
- Output distinguishes published-policy coverage from unverified or failed
  validation.
- The workflow documentation, command-line behavior, unit tests, and output
  contracts all describe the same authoritative path.
- No user credentials or runtime files from `~/.conforma/` are committed.
