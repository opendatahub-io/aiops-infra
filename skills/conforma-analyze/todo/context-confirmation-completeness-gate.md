# Conforma Context Confirmation Completeness Gate Implementation Plan

> **For agentic workers:** Execute this plan task-by-task. Do not begin implementation until the user has reviewed this TODO plan. Keep all behavior deterministic and present generated script output verbatim.

**Goal:** Make Conforma context confirmation fail closed for missing release dates and deterministically display every environment-specific policy and self-service exception file, while never claiming a code freeze has passed without a fetched date compared with today.

**Architecture:** `resolve_release_context.py` will resolve release, environment, policy-file, exception-file, release-date, and code-freeze metadata into structured context. A reusable validation function will verify required structured fields and the rendered confirmation table before the resolver reports success. The confirmation renderer will always emit policy files and self-service exception files as separate bullet lists, always emit a code-freeze row, and distinguish dated status from unknown status. Existing downstream scripts will continue reading the central `context.yaml`.

**Tech Stack:** Python, Markdown, `datetime`, existing `release_dates.py`, `conforma_context_ops.py`, pytest, repository Conforma wrapper.

**Spec:** Approved in chat on 2026-09-28; this TODO document records the approved design and implementation contract.

## Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Confirm current contracts and test seams](#phase-11--confirm-current-contracts-and-test-seams) | [x] |
| [Phase 1.2 — Add failing context validation tests](#phase-12--add-failing-context-validation-tests) | [x] |
| [Phase 1.3 — Implement structured and rendered confirmation validation](#phase-13--implement-structured-and-rendered-confirmation-validation) | [x] |
| [Phase 2.1 — Add date-aware code-freeze rendering](#phase-21--add-date-aware-code-freeze-rendering) | [x] |
| [Phase 2.2 — Enforce the release-date hard stop](#phase-22--enforce-the-release-date-hard-stop) | [x] |
| [Phase 2.3 — Render all environment-specific policy files](#phase-23--render-all-environment-specific-policy-files) | [x] |
| [Phase 3.1 — Update workflow and presentation contracts](#phase-31--update-workflow-and-presentation-contracts) | [x] |
| [Phase 3.2 — Run focused and repository validation](#phase-32--run-focused-and-repository-validation) | [x] |
| [Phase 3.3 — Record handover and request confirmation](#phase-33--record-handover-and-request-confirmation) | [x] |

## Context and problem

The resolver currently reports `Already passed` when the code-freeze milestone is absent, based on the presence of an upcoming release date. That is not evidence that the code-freeze date was fetched or compared with today. The resolver also conditionally renders policy files and has no gate that checks the rendered Markdown against the structured context. This allowed a caller or agent presentation layer to omit policy files without a deterministic failure.

The upcoming release date is mandatory because downstream Merge Request, Jira, exception, warning, and release-readiness decisions compare dates against it. A missing upcoming release date must therefore return a resolver error and prevent the workflow from progressing. A missing code-freeze date does not block the report, but must render as unknown with the exact deterministic reason and must never imply that the freeze passed.

The following diagram is proposed in this document:

```mermaid
flowchart TD
    query[User query] --> resolve[resolve_release_context.py]
    resolve --> metadata[Release and environment metadata]
    metadata --> dates[Upcoming release and code-freeze dates]
    metadata --> files[Environment-specific policy and exception files]
    dates --> render[Deterministic confirmation renderer]
    files --> render
    render --> validate[Structured plus rendered-table gate]
    validate -->|missing upcoming release date| stop[Resolver error; workflow stops]
    validate -->|missing code-freeze date| unknown[Resolved context with Unknown reason]
    validate -->|complete| confirmed[Context confirmation]
    unknown --> confirmed
    confirmed --> context[context.yaml]
```

## Global constraints

- The upcoming release date is mandatory; a missing or unfetchable date is a hard resolver failure.
- A missing code-freeze date is not a hard resolver failure, but it must render as `Unknown` with the deterministic fetch/source reason.
- `Already passed` is valid only when a code-freeze date was fetched and is earlier than today.
- A known code-freeze date must always be shown, with status based on comparison to the current date.
- Policy files are environment-specific: stage displays stage files and prod displays prod files.
- Self-service exception files are environment-specific and are displayed alongside policy files as Conforma inputs visible to the user.
- The gate validates both structured context fields and the generated Markdown confirmation table.
- All script behavior is deterministic; the agent relays generated output verbatim.
- Modified implementation paths require unit tests and at least 99% line, branch, and statement coverage for the changed behavior where the coverage tooling supports those metrics.
- No new external dependency, hardcoded release list, or manual data source is introduced.

## Review focus

- Release-data fetch failure versus missing milestone: upcoming release date must fail; code-freeze date must become unknown with a reason.
- Today, past, and future code-freeze dates: every known date is rendered and receives the correct status.
- Environment filtering: stage and prod never display each other’s policy or self-service exception files.
- Empty or incomplete resolved file lists: the resolver cannot silently emit a confirmation without the required file inventory.
- Rendered Markdown regression: a structured policy-file value that is omitted from the display must fail validation.

## Phase 1: Establish the validation contract

### Phase 1.1 — Confirm current contracts and test seams

**Files:**

- Inspect: `scripts/resolve_release_context.py`
- Inspect: `scripts/release_dates.py`
- Inspect: `scripts/conforma_context_ops.py`
- Inspect: `tests/unit/test_resolve_release_context.py`
- Inspect: `tests/unit/test_resolve_release_context_extended.py`

**Definition of done:** Existing resolver inputs, output keys, merge-mode behavior, and test fixtures are documented in the implementation handover; no implementation behavior is changed in this step.

- [ ] Verify the current `resolve()` return contract and the merge-mode context keys.
- [ ] Verify how `KONFLUX_CONFORMA_POLICY_FILES`, `KONFLUX_SELF_SERVICE_FILES`, and environment filtering are populated.
- [ ] Verify the existing release-date test fixtures and current-date patching strategy.
- [ ] Identify the exact resolver exit behavior for missing upcoming release dates.

### Phase 1.2 — Add failing context validation tests

**Files:**

- Modify: `tests/unit/test_resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context_extended.py`

**Interfaces:** Tests will target a reusable validation function in `resolve_release_context.py`, plus the public resolver result and rendered `confirmation_display`.

**Definition of done:** Tests fail for each approved contract before implementation begins.

- [ ] Add a test that rejects a resolved context with no upcoming release date and asserts the error includes the fetch/source reason.
- [ ] Add a test that accepts missing code-freeze data only when the display contains `Unknown` and the deterministic reason.
- [ ] Add tests for a past, current-day, and future code-freeze date using a patched current date.
- [ ] Add tests requiring the code-freeze row to contain the fetched date.
- [ ] Add stage and prod tests requiring only the matching policy and self-service exception files.
- [ ] Add a test that removes policy-file links from the rendered display while retaining structured files and asserts validation failure.
- [ ] Add a test requiring the rendered policy and self-service file lists to match the structured context exactly.

### Phase 1.3 — Implement structured and rendered confirmation validation

**Files:**

- Modify: `scripts/resolve_release_context.py`
- Test: `tests/unit/test_resolve_release_context.py`
- Test: `tests/unit/test_resolve_release_context_extended.py`

**Interfaces:**

- Add a focused validator with a stable interface such as `validate_resolved_context(result: dict) -> list[str]`.
- The validator returns deterministic error strings and does not mutate the result.
- `resolve()` or its caller invokes the validator before returning a successful resolved context.

**Definition of done:** A resolved context cannot be reported successful when required upcoming release metadata or rendered confirmation inventory is absent.

- [ ] Validate the upcoming release date as a required ISO date before success.
- [ ] Validate that the environment is supported and that the environment-specific policy and self-service lists are present in the structured result.
- [ ] Validate that the confirmation table contains the required headings and every structured file link/name.
- [ ] Validate that the code-freeze row is present regardless of date availability.
- [ ] Preserve unknown code-freeze results as non-blocking only when the row explains why the date is unavailable.
- [ ] Return a structured `status: error` result with the deterministic display when a hard validation fails.

## Phase 2: Correct dates and file inventory

### Phase 2.1 — Add date-aware code-freeze rendering

**Files:**

- Modify: `scripts/resolve_release_context.py`
- Modify: `scripts/release_dates.py` only if the existing source-result API cannot expose a deterministic reason without changing its public behavior.
- Test: `tests/unit/test_resolve_release_context.py`
- Test: `tests/unit/test_release_dates.py` if `release_dates.py` changes.

**Definition of done:** The confirmation row never claims a passed code freeze without a fetched date and compares known dates with today.

- [ ] Obtain the current date through an injectable or patchable date boundary, preserving timezone consistency with the repository runtime.
- [ ] Render a fetched past date as `YYYY-MM-DD — already passed`.
- [ ] Render today’s date as `YYYY-MM-DD — today`.
- [ ] Render a future date as `YYYY-MM-DD — upcoming`.
- [ ] Render missing data as `Unknown — <deterministic reason>`.
- [ ] Remove the current inference that missing code-freeze data plus an upcoming release date means `Already passed`.
- [ ] Preserve the source link when a date is fetched or when the source lookup failed.

### Phase 2.2 — Enforce the release-date hard stop

**Files:**

- Modify: `scripts/resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context_extended.py`

**Definition of done:** No workflow can continue from context confirmation without an upcoming release date.

- [ ] Make missing upcoming release date a resolver error with the exact remediation/source reason.
- [ ] Ensure merge mode does not write an apparently valid resolved application when this validation fails.
- [ ] Ensure downstream context consumers cannot observe a successful context with a null upcoming release date.
- [ ] Test both remote-fetch failure and missing milestone cases.

### Phase 2.3 — Render all environment-specific policy files

**Files:**

- Modify: `scripts/resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context.py`
- Modify: `tests/unit/test_resolve_release_context_extended.py`

**Definition of done:** The confirmation display contains the exact environment-specific Conforma policy and self-service exception file inventory used by downstream checks.

- [ ] Keep only policy files matching the requested environment, such as `*-stage.yaml` for stage and `*-prod.yaml` for prod.
- [ ] Keep only self-service exception files matching the requested environment.
- [ ] Render policy files as a Markdown bullet list.
- [ ] Render self-service exception files as a separate Markdown bullet list.
- [ ] Preserve clickable GitLab links and exact file names.
- [ ] Fail validation if the structured inventory is unexpectedly empty for a resolved environment.

## Phase 3: Integrate, validate, and hand over

### Phase 3.1 — Update workflow and presentation contracts

**Files:**

- Modify: `skills/conforma-analyze/SKILL.md`
- Modify: `skills/conforma-analyze/workflows/full-analysis.md`
- Modify: `skills/references/script-output-presentation.md` only if required to state the confirmation completeness contract.
- Test: `tests/unit/test_conforma_analyze_present_conforma_output.py` if the preview validator is extended to validate the confirmation inventory.

**Definition of done:** Skill instructions require the exact generated confirmation display to be rendered verbatim, and the report presentation gate rejects incomplete confirmation metadata.

- [ ] State that context confirmation includes all environment-specific policy and self-service exception files.
- [ ] State that missing upcoming release date stops the workflow.
- [ ] State that missing code-freeze date is displayed as unknown and never as passed.
- [ ] Extend the presentation validator only if the generated report path can otherwise bypass resolver validation.
- [ ] Add tests for any presentation-validator contract changes.

### Phase 3.2 — Run focused and repository validation

**Files:**

- Test: all modified unit-test files.

**Definition of done:** Focused tests, coverage, formatting checks, and the relevant repository test suite pass; failures are reported rather than bypassed.

- [ ] Run the resolver and release-date focused tests.
- [ ] Run the presentation and resolution-guide tests affected by context metadata.
- [ ] Run coverage for modified implementation paths and confirm the 99% target where measurable.
- [ ] Run `git diff --check`.
- [ ] Run the repository-required unit test and script-coverage checks.
- [ ] Inspect the generated `rhoai-3.6-ea.2` stage confirmation output from the deterministic resolver.

### Phase 3.3 — Record handover and request confirmation

**Definition of done:** The TODO contains an implementation and validation record, remains in `todo/` until the user confirms completion, and the user receives a compact summary of changed files and test results.

- [ ] Add a Handover section recording completed steps, test commands, results, and any unresolved limitation.
- [ ] Update `skills/conforma-analyze/todo/README.md` with this TODO document and its status.
- [ ] Do not move this document to `done/` merely because tests pass; wait for user confirmation.
- [ ] Do not submit or push changes without explicit user confirmation.

## Handover

Implementation completed in this session.

- Modified `scripts/resolve_release_context.py` to require the upcoming release date, validate structured and rendered context metadata, render environment-specific policy inventories, and compare known code-freeze dates with today.
- Modified `scripts/release_dates.py` to expose deterministic reasons for missing upcoming release and code-freeze dates.
- Updated the Conforma Analyze skill and full-analysis workflow to document the hard-stop and verbatim confirmation-display contracts.
- Updated resolver and release-date unit tests for policy-file rendering, link omission detection, missing-date behavior, unknown code-freeze reasons, and date status rendering.
- Focused validation: `220 passed`; resolver coverage is 99% line coverage with branch coverage enabled, and the new release-date detail branches are covered.
- Full unit validation: `2865 passed, 5 skipped, 1 failed` due to the pre-existing broken path references in `skills/conforma-remedy/todo/README.md`, `skills/conforma/TODO.md`, and `skills/conforma/todo/README.md`.
- `ruff check` and `git diff --check` passed.
- No commit, push, report submission, or TODO move to `done/` has been performed. The TODO remains active until user confirmation.
