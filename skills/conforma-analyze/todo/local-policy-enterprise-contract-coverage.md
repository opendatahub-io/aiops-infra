# Run Enterprise Contract coverage with local policy copies

Status: **NOT STARTED**

## Goal

Keep Enterprise Contract as the authoritative source for Conforma violation
coverage, but validate against local copies of the policy files resolved during
context confirmation instead of published policy references that require
Konflux or OpenShift authentication.

## Problem

The current coverage workflow refreshes the `konflux-release-data` policy clone
and maps components to policy files, but then invokes `ec validate image` with
the remote policy reference `{tenant}/{policy-name}`. Enterprise Contract
therefore attempts to fetch the published policy and fails when the local
environment is not logged in to Konflux or OpenShift:

```text
Error: unable to fetch EnterpriseContractPolicy: Unauthorized
```

The context confirmation already resolves the applicable policy-file list, and
the existing component-policy mapping identifies which policy file applies to
each component. The coverage run should use those two deterministic inputs.

## Required work

### 1. Resolve and copy the confirmed policy files locally

- Use `resolve.policy_files` from the active context as the only allowed policy
  file list for the coverage run.
- Refresh the existing `konflux-release-data` clone before reading policy
  files, preserving the repository clone policy and GitLab authentication
  checks.
- Locate each confirmed policy file under the refreshed policy directory and
  copy it into the run's `ec-validate` working directory before invoking
  Enterprise Contract.
- Do not use the policy tenant, a published policy reference, Konflux API
  access, or OpenShift credentials to load the policy contents.
- Fail deterministically if a context-confirmed policy file is missing,
  unreadable, outside the expected policy directory, or does not have a YAML
  policy extension. Do not silently use another policy file or stale local
  content.
- Record the source policy path, copied policy path, source revision, and
  policy filename in coverage metadata so the resolution guide can identify
  exactly which policy was validated.

### 2. Preserve component-to-policy assignment

- Continue using `skills/references/component-policy-mapping.yaml` and the
  existing top-to-bottom first-match behavior.
- Build the component groups from the copied policy paths, retaining the
  current mapping for FBC fragments, chart components, and regular registry
  components.
- Include the resulting `policy_by_component` map in the coverage result.
- Fail before Enterprise Contract runs if any snapshot component is not mapped
  to exactly one confirmed policy file.
- Ensure a policy file with no assigned components is not validated, while its
  confirmed presence remains available in context and report metadata.

### 3. Invoke Enterprise Contract with local policy input

- Add or reuse a `conforma_ec_validate.py` helper for `ec validate image`
  against a local policy file, using the existing structured output and
  extractor contract.
- Keep the current per-policy snapshots: each local policy validation receives
  only the images assigned to that policy.
- Preserve the existing validation comparison against every source violation,
  including hard failures for missing output, invalid output, incomplete
  evaluation, and unexplained divergence.
- Keep published-policy terminology out of the coverage verdict and replace it
  with local policy copy metadata.
- Remove the dependency on `policy_tenant` from the local validation execution
  path. It may remain in context for other workflow uses, but coverage must not
  require it for Enterprise Contract invocation.
- Keep self-service exception handling and metadata-only policy inspection
  behavior unchanged unless tests show that the local policy path requires a
  focused adjustment.

### 4. Update workflow contracts and documentation

- Update `skills/conforma-analyze/scripts/violations_coverage.py` to use local
  policy copies and expose the component-to-policy map and copy metadata.
- Update `scripts/conforma_ec_validate.py` documentation and command helpers
  to distinguish local policy validation from published-policy validation.
- Update `skills/conforma-analyze/workflows/full-analysis.md` and
  `skills/conforma-analyze/SKILL.md` to state that Enterprise Contract coverage
  uses policy files copied from the refreshed policy repository and does not
  require Konflux or OpenShift login for policy retrieval.
- Update generated coverage labels, metadata, and resolution-guide text so a
  report clearly identifies the validated local policy copy and its source
  revision.
- Preserve the requirement that the agent presents deterministic script output
  verbatim and never substitutes manual policy interpretation.

### 5. Add regression tests

Add or update unit tests for:

- Copying every context-confirmed policy file into the run directory.
- Rejecting a missing, unreadable, malformed, or unexpected policy path.
- Rejecting a policy path that is outside the refreshed policy directory.
- Mapping FBC, chart, and regular components to their intended local policy
  copies.
- Failing when a component has no policy mapping.
- Invoking Enterprise Contract with a local policy path rather than a tenant
  and published policy reference.
- Confirming that no Konflux or OpenShift authentication argument is required
  for local policy validation.
- Running separate local validations for multiple policy files with the
  correct component-specific snapshots.
- Preserving `policy_by_component`, copied policy metadata, and source revision
  in the coverage result.
- Retaining hard failures for missing Enterprise Contract output and
  report-to-validation divergence.
- Keeping existing authoritative coverage behavior for policy exceptions,
  self-service exception handling, and confirmed policy-change resolutions.

Relevant existing files include:

- `skills/conforma-analyze/scripts/violations_coverage.py`
- `scripts/conforma_ec_validate.py`
- `skills/references/component-policy-mapping.yaml`
- `tests/unit/test_conforma_analyze_violations_coverage.py`
- `tests/unit/test_conforma_analyze_violations_coverage_extended.py`
- `tests/unit/test_conforma_ec_validate.py`

## Definition of done

- The ordinary Conforma analysis workflow completes Enterprise Contract
  coverage without Konflux or OpenShift login for policy retrieval.
- Every validated policy is a copy of a policy file explicitly resolved in the
  context confirmation and read from the refreshed policy clone.
- Every snapshot component is assigned to exactly one local policy file by the
  deterministic mapping.
- Coverage metadata identifies each component's policy file, copied path, and
  source revision.
- A missing or ambiguous policy mapping fails closed with deterministic error
  output.
- Enterprise Contract remains authoritative for violation coverage; no YAML
  rule-matching fallback is used as the verdict.
- Existing unit tests pass, and new or modified testable code has corresponding
  unit coverage.
- No runtime files, credentials, or files from `~/.conforma/` are committed.
