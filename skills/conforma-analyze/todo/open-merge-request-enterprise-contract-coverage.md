# Validate open Merge Request policy exceptions with Enterprise Contract

Status: **NOT STARTED**

Depends on: [ec-based-violation-exception-coverage.md](ec-based-violation-exception-coverage.md)

## Goal

Determine, for every reported violation and every relevant open GitLab Merge
Request, whether the exact policy change in that Merge Request would cover the
violation if merged. The check must preserve the Merge Request's original
changes and semantics, apply each Merge Request independently to an isolated
policy checkout, and use Enterprise Contract validation as the only coverage
authority.

## Problem

The baseline report may contain violations for which an exception Merge
Request is open but not yet merged. Textual rule matching and Merge Request
titles cannot prove coverage, especially when the policy change uses a global
configuration key or changes multiple related policy structures. The policy
change must be evaluated by Enterprise Contract against the exact report
inputs.

## Required work

### 1. Resolve relevant Merge Requests and their exact policy changes

- Reuse the existing open Merge Request discovery and GitLab diff retrieval in
  `scripts/conforma_mr_ops.py`.
- Retain the complete Merge Request identity and source details: URL, project,
  internal identifier, source branch, target branch, source revision, target
  revision, changed policy paths, and complete diff metadata.
- Use the violation values exactly as they appear in the report, including the
  full rule code, suffixes, package or RPM details, image details, and message
  semantics. Do not normalize them to a base rule for the Enterprise Contract
  comparison.
- Use rule or component matching only to select candidate Merge Requests for
  evaluation. It must never be the final coverage verdict.
- Fail if a candidate Merge Request's policy path, revision, or diff cannot be
  retrieved. Do not silently omit the candidate.

### 2. Apply each Merge Request without changing its semantics

- Start from an isolated fresh checkout of the policy repository at the target
  revision used for the published-policy baseline.
- Prefer checking out the Merge Request source revision and cherry-picking the
  exact Merge Request commit range when the GitLab metadata provides a stable
  source and target revision. This preserves multi-file and multi-commit
  changes and produces useful Git conflict diagnostics.
- If cherry-picking is not possible for a particular Merge Request, apply the
  exact GitLab diff to the isolated checkout. Preserve all added, removed, and
  modified lines; do not reconstruct the change from parsed rule values.
- Do not edit the Merge Request contents, reformat policy files, resolve
  conflicts automatically, or apply unrelated changes.
- Give every Merge Request its own temporary checkout and working directory.
  No Merge Request may observe another Merge Request's applied changes.
- Fail closed on checkout, fetch, cherry-pick, diff application, or policy-file
  resolution errors. Emit the Merge Request identity, command, and exact
  failure details in deterministic output.

### 3. Validate each applied policy with Enterprise Contract

- Reuse the Enterprise Contract invocation and report parsing from
  `conforma_ec_validate.py` and the baseline coverage implementation.
- Run `ec validate image` against the unchanged report snapshot and the local
  policy checkout containing exactly one Merge Request's changes.
- Preserve the supplied command semantics, including the public key, release
  rule data, Rekor setting, informational output, YAML output, and timeout.
- Compare each report violation as-is with the Enterprise Contract result,
  preserving all details and semantics. A Merge Request covers a violation
  only when Enterprise Contract reports that exact violation as successful
  under the applied policy.
- Distinguish at least these outcomes per violation and Merge Request:
  - covered by the published baseline policy;
  - not covered by the published baseline policy but covered by this Merge
    Request's applied policy;
  - still active after applying the Merge Request;
  - validation divergent or unavailable.
- A missing Enterprise Contract result, malformed output, or unexplained
  report-to-validation divergence is a failed result, never an uncovered or
  covered result.

### 4. Update deterministic output and tests

- Add structured output containing the Merge Request identity, policy source
  revision, application method (`cherry-pick` or `diff`), changed policy paths,
  application status, Enterprise Contract status, and exact per-violation
  comparison results.
- Update the resolution guide and TODO/DONE renderers so open Merge Request
  coverage is reported separately from published-policy coverage.
- Add tests for:
  - preserving full report violation details and suffixes;
  - selecting a candidate Merge Request without using textual matching as the
    verdict;
  - source revision checkout and exact multi-commit cherry-pick;
  - diff application fallback with multiple changed policy files;
  - independent temporary checkouts for multiple Merge Requests;
  - cherry-pick conflicts and diff-application failures;
  - a global policy configuration such as `RPMs exclude` applied by a Merge
    Request;
  - a Merge Request whose title mentions a rule but whose Enterprise Contract
    result leaves the violation active;
  - Enterprise Contract report divergence and invocation failure;
  - exact distinction between baseline coverage and Merge Request-only
    coverage.
- Run focused unit tests after each implementation step and the complete unit
  suite after the phase is complete. Modified scripts must retain at least
  97% line, statement, and branch coverage where the repository coverage
  checks measure those metrics.

## Relevant existing implementation

- `scripts/conforma_mr_ops.py` provides GitLab Merge Request discovery, diff
  retrieval, and Merge Request metadata.
- `scripts/gitlab_ops.py` provides repository cloning primitives; extend the
  shared primitive only if checkout or revision retrieval is genuinely generic.
- `scripts/conforma_ec_validate.py` provides Enterprise Contract invocation,
  output extraction, and report comparison.
- `skills/conforma-analyze/scripts/violations_coverage.py` owns the analysis
  workflow and should consume the baseline Enterprise Contract contract from
  the prerequisite TODO.
- Relevant tests include:
  - `tests/unit/test_conforma_mr_ops_coverage.py`
  - `tests/unit/test_conforma_analyze_violations_coverage.py`
  - `tests/unit/test_conforma_analyze_violations_coverage_extended.py`
  - `tests/unit/test_conforma_ec_validate.py`
  - `tests/unit/test_gitlab_ops.py`

## Enterprise Contract command reference

After applying one Merge Request to the isolated local policy checkout:

```bash
ec validate image \
  --file-path "$SNAPSHOT_FILE" \
  --policy "$POLICY_REFERENCE" \
  --public-key k8s://openshift-pipelines/public-key \
  --extra-rule-data pipeline_intention=release \
  --ignore-rekor true \
  --info \
  --output yaml \
  --timeout 30m0s \
  | tee "ec-report-merge-request.yaml"
```

The local policy path, target revision, application method, and Merge Request
identity must be included in the structured result.

## Definition of done

- All new and modified implementation code for this plan reaches at least 97%
  line, branch, and function test coverage, measured with the repository's
  coverage tooling; uncovered branches must be tested or removed.
- Every relevant open Merge Request is checked out and applied independently
  without changing its code, details, or semantics.
- Cherry-pick is used when stable revision metadata permits it; exact GitLab
  diff application is the controlled fallback.
- Enterprise Contract, not rule matching or Merge Request text, determines
  whether the exact reported violation is covered.
- Failures and divergence are explicit and fail closed.
- Multiple Merge Requests cannot contaminate one another's temporary policy
  state.
- The output distinguishes published-policy coverage, Merge Request-only
  coverage, active violations, and failed or divergent validation.
- Tests cover the application and validation paths with at least 97% coverage
  for modified scripts where repository checks enforce that threshold.
