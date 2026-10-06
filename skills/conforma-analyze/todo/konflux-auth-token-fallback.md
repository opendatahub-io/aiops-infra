# Konflux authentication token fallback

Status: **NOT STARTED**

## Goal

Allow the Conforma workflow to continue deterministically when the current
Konflux kubeconfig authentication has expired, by retrying with the
`KONFLUX_TOKEN` value loaded from `~/.conforma/.env`.

The fallback must cover the Konflux preflight, live `oc` operations, direct
Tekton Results API requests, and Enterprise Contract operations that require
Konflux-backed policy access.

## Scope

- Add a shared Konflux authentication and transport primitive under `scripts/`.
- Make preflight distinguish an expired or rejected kubeconfig credential from
  a successful `KONFLUX_TOKEN` fallback.
- Route Konflux `oc` subprocesses through the shared primitive.
- Route direct Tekton Results API calls through the shared primitive.
- Provide Enterprise Contract execution with the same scoped authentication
  context and classify authentication failures separately from policy results.
- Retry authentication fallback at most once and fail closed when both
  credentials are unavailable or rejected.
- Add corresponding unit tests and preserve token redaction in diagnostics.

## Authentication contract

1. Try the existing kubeconfig credential first.
2. On a recognized authentication failure, retry with `KONFLUX_TOKEN`.
3. Reuse the successful credential for subsequent operations in the workflow.
4. Do not silently return partial reports or classify authentication failures
   as policy violations.
5. Do not modify the user’s default kubeconfig implicitly; use an isolated
   authentication context for token-backed retries.

## Explicitly out of scope

`scripts/login_to_konflux_cluster.sh` belongs to another skill and must not be
modified as part of this work. Its `INT_OC_TOKEN` and `EXT_OC_TOKEN` behavior
remain unchanged.

## Implementation tasks

- [ ] Identify every in-scope Konflux `oc`, HTTP, preflight, and Enterprise
  Contract call site.
- [ ] Define the shared credential resolution and authentication-error
  classification contract.
- [ ] Implement isolated token-backed retries without changing the default
  kubeconfig.
- [ ] Integrate preflight and report the credential source without exposing
  token values.
- [ ] Integrate live `oc` and Tekton Results API operations.
- [ ] Integrate Enterprise Contract execution and preserve structured output.
- [ ] Add owner tests for every modified script and cover success, fallback,
  rejected token, missing token, transport failure, and redaction paths.
- [ ] Run the relevant unit tests and repository validation checks.

## Definition of done

- Preflight succeeds when kubeconfig authentication is unavailable but a valid
  `KONFLUX_TOKEN` is present.
- Later Konflux and Enterprise Contract operations use the same successful
  credential context.
- Invalid or missing fallback credentials produce deterministic remediation
  output and stop the workflow.
- The default kubeconfig is not modified by fallback handling.
- No token appears in command output, reports, exceptions, or test diagnostics.
- All modified scripts meet the repository coverage requirements.
