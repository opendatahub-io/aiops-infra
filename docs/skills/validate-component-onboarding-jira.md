# validate-component-onboarding-jira

Pre-flight validation used at the start of every onboarding run. Fetches
`component_onboarding_details.yaml` from the Jira attachment, validates it against
the JSON schema, and runs additional checks against live systems.

## What it checks

| Check | Detail |
|-------|--------|
| Jira attachment | `component_onboarding_details.yaml` must be present |
| JSON schema | YAML is validated against `assets/component_onboarding_details.schema.json` |
| Dockerfile | Runtime PQC setup and digest pins for RHOAI only |
| Konflux component *(optional)* | Checks whether the component already exists on the target cluster via `oc get component` |

## Dockerfile validation

For RHOAI, Jira creation and validation check the configured `dockerfile_path` regardless of filename. ODH CI and Release skip both checks. To check a local copy, run

```bash
uv run --script scripts/check_dockerfile_digests.py --dockerfile-path Dockerfile.konflux --require-pqc
```

**PQC.** RHOAI onboarding requires the shipped stage (last `FROM` or `--target NAME`) to run

```dockerfile
RUN update-crypto-policies --set DEFAULT:PQ --no-reload
```

Simple `&&` chains are accepted. Place setup after any policy resets or writes to
`/etc/crypto-policies`. Inherited PQC support, including `ubi9/ubi-minimal-pqc` and
`ubi10/ubi-minimal:10.2`, does not waive this instruction. Check that the image supports
the command before using it. This static check cannot verify the built image.

**Digest pinning (RHOAI only).** Pin each external `FROM` to `@sha256:` plus 64 lowercase hex digits.
Global `ARG` defaults are resolved. Supply image overrides via the optional `inputs.build_args`
mapping in component_onboarding_details.yaml (passed as `--build-arg NAME=VALUE`).

## Outputs

- Prints a pass/fail summary to stdout.
- On success: sets Jira label `yaml-validated` (if not already present).
- On failure: lists each failing check with a remediation hint; does not modify Jira.

## Used by

The orchestrator ([onboard-konflux-components-for-odh-and-rhoai](onboard-konflux-components-for-odh-and-rhoai.md))
runs this skill as its first step before any repo changes are made.
