# validate-dockerfile-policy

Validates a Dockerfile against the RHOAI onboarding policy before any onboarding
infrastructure is created.

The validator checks:

- Dockerfile filename patterns recognized by MintMaker/Renovate
- `FROM` image references, including stage aliases and `ARG` defaults
- Required tag and SHA-256 digest pinning
- Allowed base-image registries
- RHEL/UBI major version for every stage
- Dockerfile escape directives, comments inside continuations, and heredoc bodies
- Final runtime stage selection and expected RHEL version
- Optional mixed-stage exception handling

## Usage

```bash
uv run --script scripts/validate_dockerfile_policy.py \
  --dockerfile-path path/to/Dockerfile.konflux \
  --rhel-version 9
```

Use `--dockerfile-url` for a remote Dockerfile, `--target` to select a runtime
stage by alias or zero-based stage number, and
`--skip-mixed-ubi-version-check` only when the policy resolver has verified an
authorized mixed-stage exception.
