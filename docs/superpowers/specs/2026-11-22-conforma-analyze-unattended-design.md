# Conforma Analyze Unattended Execution Design

## Goal

Allow an agent to complete the existing Conforma analysis workflow without waiting for a person to answer questions. An explicitly selected unattended mode authorizes every existing Jira and GitHub write in that run, including publishing the generated guide. Interactive runs keep their current confirmation behavior.

## User-approved decisions

- The user selected **Allow all existing writes** for unattended runs and approved the design on 2026-11-25.
- The run must opt into unattended behavior explicitly. The default remains interactive.
- The unattended policy is stored in the run's `context.yaml` and is the authorization for the run's existing write steps.
- The policy covers the Jira label updates, Jira ticket and checklist changes, and GitHub guide publication already present in the analysis workflow. Guide publication also performs its existing cleanup and follow-up Jira comments.
- No separate confirmation is required for those writes in a run that explicitly selected unattended mode.
- Missing required inputs, ambiguous release selection, required prerequisite failures, unsafe tooling health, or failed validation stop the run with deterministic status and remediation. The agent does not guess, silently skip required data sources, or fall back to manual analysis.
- The current interactive path remains available and keeps its separate confirmation gates.

## Current behavior and problem

The full analysis instructions are a stateful sequence of commands, but several transitions require a person. `skills/conforma-analyze/workflows/full-analysis.md` requires `AskQuestion` for resolved release context, ambiguous release selection, certain tooling-health states, Jira labeling, Jira changes, and guide submission. Its final steps require the agent to ask about publishing the guide before the workflow can be considered complete. The same publication question appears in `workflows/regenerate-guide.md`.

The instructions also depend on Claude Code concepts such as Bash descriptions and the Claude Code permission dialog. This leaves Codex without a shared interaction contract. The skill's no-custom-analysis section says the complete workflow is steps 1–7 while the full workflow runs through step 12, creating a second source of uncertainty for an autonomous run.

The write boundary is enforced mainly by the instructions. `skills/conforma-analyze/scripts/submit_resolution_guide.py` defaults `dry_run` to false, and `scripts/conforma_jira_ticket_ops.py create-jiras-for-conforma-violations` applies changes when `--dry-run` is absent. A caller can therefore reach a write path without the documented question unless the active run state is also checked by the scripts.

There is already a pending Jira confirmation-gates plan at `.agents/plans/2026-09-30-conforma-analyze-confirmation-gates-plan.md`. The implementation must reconcile its terminal decision states with this design. An automatic decision must be recorded as authorization by the explicit unattended policy, not misrepresented as a person's confirmation.

The source inspected for this design is on `skill/conforma` at commit `d65a1c6`. The fetched `origin/main` branch does not contain the Conforma analysis skill. The original `skill/conforma` checkout has unrelated staged, unstaged, and untracked changes; those changes were preserved and must be reviewed before implementation. The implementation target and integration branch must be verified again when the implementation plan is prepared.

## Scope

### Included

- Full analysis and guide regeneration, including their current Jira and GitHub write steps.
- Explicit run-mode selection and persistence in `context.yaml`.
- Script-enforced authorization for external writes.
- Deterministic unattended handling for questions, ambiguous inputs, prerequisite failures, tooling health, long-running commands, and final results.
- Platform-neutral skill instructions that Codex and other agents can follow.
- Regression tests for both interactive and unattended behavior.
- Coordination with the pending confirmation-gates work so the two designs share one consistent state model.

### Excluded

- New Jira or GitHub actions beyond the writes already performed by these workflows.
- Changes to the read-only violation-history workflow.
- Changes to report content, violation analysis, coverage semantics, or external data sources.
- Unattended execution for other Conforma skills.
- Authentication provisioning or storing credentials in the run context.
- Automatically starting a full analysis when the user only asks whether a report exists.

## Execution policy

The run initializer should accept an explicit execution-mode choice and persist it in `context.yaml`. The two modes are:

| Mode | Behavior |
|---|---|
| `interactive` | Default. The agent presents deterministic previews and waits for the user's explicit decision before each existing write. |
| `unattended_all_writes` | The agent asks no questions. The explicit mode authorizes the existing Jira and GitHub writes after their previews and state checks pass. |

No ambient environment variable, inferred user intent, or prior run may select `unattended_all_writes`. Each run must carry its own policy. A guide regeneration must use the policy stored on its active run; a prior interactive run does not gain write authorization implicitly.

The scripts, rather than agent interpretation, own authorization and state transitions. A write command must verify the active run's mode or a recorded interactive confirmation, verify that the exact preview is present and current, and record the authorization source and result. A direct script call with no valid authorization must fail without making an external change. Existing preview fingerprints, stale-preview rejection, per-ticket reconciliation, and retry limits remain in force.

## Unattended workflow behavior

1. **Initialize:** Persist the explicit mode and the original user request in the active run context. A missing or invalid mode is an error; the documented default is `interactive`.
2. **Check prerequisites:** Required credentials, dependencies, network access, and local runtime access must pass before analysis proceeds. Missing required prerequisites produce a terminal result with the script's remediation. Slack remains optional; when unavailable, continue with Slack coverage disabled and record that choice without asking.
3. **Resolve release context:** Accept only a validated, resolved context. Preserve documented deterministic defaults, such as the existing environment default, when they are unambiguous. Stop on an ambiguous release, missing release, empty selection list, or failed context validation. Never select a release candidate by guesswork.
4. **Check tooling health:** Continue for `healthy` and the existing warning-only `no_runs` outcome. For `in_progress`, use the existing bounded monitor path automatically and recheck health. Stop for `unhealthy`, `error`, timeout, or failed monitor result; do not ask whether to proceed with an unhealthy report source.
5. **Fetch and analyze:** Run each dependent stage in its established order through `~/.conforma/bin/conforma_run.sh`. Long-running work uses `run_long_task.py` and its emitted wait commands. Required failures stop the run and preserve exact deterministic remediation. No manual polling, ad-hoc analysis, or silent source omission is allowed.
6. **Plan and apply Jira writes:** Generate each existing Jira preview first. In `interactive` mode, keep the current confirmation contract. In `unattended_all_writes`, apply only the exact persisted preview after validating its fingerprint and current target state. Record policy authorization, proposed changes, applied changes, verification, and any uncertain or failed result. Preserve the existing separation between Jira labeling and ticket synchronization. A Jira-label planning failure remains the documented optional non-blocking case and must be reported; a failed or uncertain write prevents later mutations and guide publication. Existing per-ticket retry and reconciliation behavior remains within the Jira synchronization stage, and a final partial result is not a completed run.
7. **Generate and validate the guide:** Preserve the current complete TODO/DONE report contract and its validation. A pending or failed required stage cannot be rendered as a successful completed run.
8. **Publish the guide:** In `interactive` mode, require the existing explicit publication decision. In `unattended_all_writes`, publish only when the active context carries that policy and the current guide and metadata pass validation. Record the destination branch and file, returned content identifier and publication metadata, follow-up Jira comment outcomes, and cleanup outcomes.
9. **Complete:** Persist a deterministic final run outcome containing the selected mode, completed and failed stages, applied writes, verified results, and artifact paths. The agent relays generated output verbatim and does not invent a summary from intermediate data.

## State model and data flow

```mermaid
flowchart TD
    Q[Original user request and explicit execution mode] --> I[Initialize active context]
    I --> P[Check required prerequisites]
    P -->|failure| F[Persist terminal failure and remediation]
    P --> R[Resolve and validate release context]
    R -->|ambiguous or invalid| F
    R --> H[Check tooling health]
    H -->|unsafe or timed out| F
    H --> A[Fetch, parse, analyze, and cross-reference]
    A -->|required stage failure| F
    A --> J[Create exact Jira previews]
    J --> W{Execution policy}
    W -->|interactive| C[Wait for explicit user confirmation]
    W -->|unattended all writes| U[Authorize from persisted run policy]
    C --> V[Validate preview and current targets]
    U --> V
    V -->|invalid or stale| F
    V --> X[Apply and verify Jira changes]
    X --> G[Generate and validate complete guide]
    G --> S{Execution policy}
    S -->|interactive| T[Wait for explicit publication confirmation]
    S -->|unattended all writes| D[Authorize publication from persisted run policy]
    T --> B[Validate guide and active run state]
    D --> B
    B -->|invalid| F
    B --> M[Publish guide and record external outcomes]
    M --> O[Persist final outcome and artifact paths]
```

## Safety and correctness invariants

- Interactive remains the default and preserves the existing person-confirmed behavior.
- An unattended write is possible only when that same active run explicitly records `unattended_all_writes`.
- The mode is not treated as a false person confirmation. Audit state identifies that the run policy authorized the action.
- Every external write is tied to a current, validated preview or generated artifact. Missing, stale, changed, malformed, or incomplete state stops the write.
- No required failure is converted into a successful, partial, or green report. No unhealthy source is silently treated as current.
- Each Jira and GitHub write is verified using the existing read-back or result checks. Partial and uncertain outcomes remain explicit and are not retried as new work.
- Secrets remain in the designated environment file and are never copied into prompts, run metadata, or reports.
- All scripts continue using the canonical Conforma wrapper. Unattended execution assumes the wrapper is installed; it does not invoke `python3` directly as a fallback.
- User-facing instructions are platform-neutral. Interactive integrations may use a platform's supported question mechanism, but the unattended path has no dependency on `AskQuestion`, a Bash description field, or a permission dialog.
- The deterministic scripts remain the source of analysis and presentation content. The agent does not calculate, reinterpret, or replace report data.

## Review focus

- A default interactive run continues to require explicit decisions and cannot write through direct script invocation without recorded confirmation.
- An unattended run with an unambiguous release, healthy inputs, valid previews, and complete results applies each existing Jira action and publishes the validated guide exactly once.
- Missing required authentication or a failed context, tooling-health, fetch, analysis, or validation stage returns a deterministic terminal result and performs no downstream writes.
- Ambiguous release context and empty candidate lists stop without selecting a candidate or prompting the user.
- Slack unavailability is recorded as disabled coverage and does not block otherwise valid unattended analysis.
- A stale, missing, or altered Jira preview or guide cannot be applied by an unattended run.
- Re-running after a completed or uncertain write uses existing reconciliation and idempotency behavior and does not duplicate Jira tickets, labels, guide commits, comments, or cleanup.
- Guide regeneration cannot inherit unattended authorization from an unrelated or previously active run.
- Workflow contract tests contain no requirement to call `AskQuestion` in unattended mode and do not permit an incomplete run to be reported as complete.

## Verification approach

- Add or update an owner test for every modified script, following the repository's canonical test naming and strict line, branch, and callable coverage requirements.
- Use mocked Jira and GitHub clients for every write-path test. Do not perform live Jira writes or publish a guide during implementation validation.
- Cover both execution modes, every question-producing state, each terminal failure path, authorization checks, preview freshness, idempotency, partial writes, and final outcome persistence.
- Update the workflow contract tests to assert the mode-specific command sequence and to reject interactive-tool dependencies in unattended mode.
- Before implementation, verify the correct source and integration branch again. At the time of this specification, `origin/main` does not contain the target Conforma skill, and `skill/conforma` has a separate set of uncommitted edits in the user's checkout.

## Approval boundary

This specification records the approved design and the user's choice that unattended mode authorizes all existing writes. It does not authorize live external writes, integration into a target branch, or publication of this specification. The implementation plan was approved and in-session implementation was authorized on 2026-11-25. Implementation proceeds on the plan's owning branch; integration still requires a separate review and authorization.
