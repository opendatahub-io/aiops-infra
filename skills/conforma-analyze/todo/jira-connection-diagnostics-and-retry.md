# Improve Jira connection diagnostics and retry handling

## Goal

Improve deterministic Jira troubleshooting and transient-failure recovery used by Conforma workflows without exposing credentials or silently skipping Jira coverage.

## Current evidence

- `scripts/jira_ops.py verify-auth` can succeed while later Jira issue, comment, or changelog requests hang.
- Jira client initialization can stall while requesting `serverInfo`.
- Conforma Jira label planning currently fetches comments and changelog history one ticket at a time, so a single slow endpoint can block the workflow without useful diagnostics.

## Scope

- Add bounded Jira connection diagnostics and retry handling in `scripts/jira_ops.py`.
- Probe `serverInfo` and `myself` with the configured credentials when client initialization or a Jira request fails.
- Classify failures as network, authentication, authorization, or server failures using endpoint, status, timing, and sanitized error details.
- Retry client initialization and transient Jira requests with a short deterministic backoff.
- Preserve strict failure behavior: Jira failures must not be reported as empty data or silently omitted.
- Add unit coverage for recovery, failure classification, retry exhaustion, and credential redaction.

## Acceptance criteria

- A transient `serverInfo` or issue endpoint failure gets bounded retries before the deterministic workflow stops.
- Invalid credentials are reported distinctly from network or Jira availability failures.
- Diagnostics identify the endpoint and HTTP status or exception category without exposing tokens, authorization headers, or credential values.
- `verify-auth` and downstream Jira errors expose the same structured troubleshooting information.
- A failed comment or changelog request identifies the affected issue and operation.
- Existing successful Jira behavior and strict non-empty failure semantics remain unchanged.

## Candidate implementation paths

- `scripts/jira_ops.py`: shared diagnostic probes, retry policy, error classification, and sanitized error payloads.
- `scripts/conforma_jira_ticket_ops.py`: propagate operation and issue-key context when comment or changelog enrichment fails.
- `tests/unit/test_jira_ops.py`: connection, retry, classification, timeout, and redaction tests.
- `tests/unit/test_conforma_jira_ticket_ops.py`: issue-level enrichment diagnostics and strict failure behavior.

## Validation record

- Reproduce a working `verify-auth` check and a failing or slow issue endpoint in a controlled test double.
- Run focused Jira unit tests, then the repository test and coverage checks required by the pre-commit workflow.
- Re-run the `rhoai-3.6` Conforma workflow and confirm Jira failures include actionable diagnostics.
