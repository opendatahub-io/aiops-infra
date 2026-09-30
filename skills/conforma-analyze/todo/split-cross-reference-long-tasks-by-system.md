# Split cross-reference coverage into three system routes

## Goal

Split the current single long-task invocation for cross-reference coverage into
separate deterministic routes for Enterprise Contract validation, GitLab
discovery, and Jira discovery. Keep the final coverage result unified, while
allowing progress and failures to identify the affected route precisely.

## Current evidence

- `skills/conforma-analyze/workflows/full-analysis.md` launches
  `violations_coverage.py` once as the `coverage` long-running step.
- `skills/conforma-analyze/scripts/violations_coverage.py` already contains
  independent GitLab Merge Request and Jira discovery functions and persists
  separate `merge-request-discovery.json` and `jira-discovery.json` artifacts.
- The same function also runs published-policy Enterprise Contract validation
  through `_run_published_ec_coverage` and uses that result for the authoritative
  coverage verdict. This is a third workload, not Jira coverage.
- The current long-task state, log, exit, and wait command are keyed by one
  step name, so a slow route makes the overall cross-reference step appear to
  be waiting even when another route has completed.
- The observed workflow output showed GitLab discovery complete while Jira
  discovery was still in progress. Because Enterprise Contract validation is
  also performed in that same task, its progress can be incorrectly associated
  with the Jira route.

## Scope

- Define separate long-task steps for Enterprise Contract validation, GitLab
  discovery, and Jira discovery, using distinct step names and independently
  generated `next_command` wait commands.
- Start all three routes in parallel when their resolved inputs are available.
  If a route has a genuine prerequisite, make that dependency explicit rather
  than serializing unrelated work.
- Preserve the exact deterministic wrapper and verbatim wait-command contract;
  do not replace it with manual polling, backgrounding, or ad-hoc retries.
- Persist and reuse the existing GitLab and Jira discovery artifacts, plus the
  Enterprise Contract result, so a completed route is not rerun when another
  route is still running or is retried.
- Add a deterministic aggregation step that combines the completed Enterprise
  Contract, GitLab, and Jira results into the existing coverage model and
  rendered output.
- Keep strict authentication and validation failure behavior: a required route
  failure must remain explicit and must not produce a partial report presented
  as complete.
- Update workflow documentation, context state, result metadata, and tests to
  describe the three-route execution and aggregation contract.

## Acceptance criteria

- Enterprise Contract, GitLab, and Jira each have their own long-task state,
  log, exit code, and wait sequence.
- The user-facing progress state can show one or two routes complete while the
  remaining route is still running, including the exact next wait command for
  each active route.
- The three routes run in parallel whenever their inputs are ready; any
  unavoidable dependency is represented explicitly in the workflow state.
- A completed route's artifact is reused when another route is rerun or still
  pending.
- The aggregation step does not begin until all required routes finish
  successfully.
- Enterprise Contract, GitLab, Jira, authentication, timeout, and aggregation
  failures identify the route and preserve the existing deterministic
  failure/remediation output.
- The final coverage table and JSON contract remain compatible for successful
  runs, with metadata identifying the three separate routes and their status.
- Workflow instructions use the exact emitted wait commands for each step and
  do not instruct the agent to manually poll or launch multiple commands in an
  uncontrolled way.
- Tests cover independent completion, artifact reuse, per-system failure,
  aggregation ordering, and successful end-to-end rendering.

## Candidate implementation paths

- `skills/conforma-analyze/scripts/violations_coverage.py`: expose or compose
  separate Enterprise Contract, GitLab discovery, Jira discovery, and
  deterministic aggregation operations.
- `scripts/run_long_task.py`: extend the runner only if the existing separate
  step-name support is insufficient; avoid changing its wait semantics without
  regression coverage.
- `skills/conforma-analyze/workflows/full-analysis.md`: document the three
  launches/waits, parallel execution, and aggregation sequence.
- `tests/unit/test_violations_coverage.py`: cover per-route execution,
  parallel readiness, artifact reuse, failures, and aggregation.
- `tests/unit/test_run_long_task.py` and workflow contract tests: verify
  distinct step names and exact wait-command handling.

## Open decisions

- Decide whether per-system discovery should be separate subcommands of
  `violations_coverage.py` or separate focused scripts, while retaining the
  repository's canonical owner-test requirement.
- Decide whether the aggregation should be a short foreground command or a
  fourth deterministic long task; it must remain deterministic either way.
- Define the persisted context schema for `ec_coverage`, `gitlab_discovery`,
  `jira_discovery`, and the final aggregation status without breaking existing
  successful-run consumers.
- Confirm which inputs must be materialized before the three routes can start,
  especially the CSV, policy references, policy tenant, and discovery query
  inputs required by Enterprise Contract validation.

## Validation record

- Run focused coverage, long-task, and workflow-contract tests.
- Run the complete default test suite and the repository's strict per-script
  coverage and safety checks.
- Exercise runs where each route finishes first, verify that the user sees
  independent route state, and confirm that the final result is assembled only
  after all three required routes complete.
