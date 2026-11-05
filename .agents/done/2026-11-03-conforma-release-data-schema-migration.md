# Conforma Release Data Schema Migration Plan

## Brief

- **Intent:** Migrate Conforma release discovery and date lookups from the removed top-level `supported` structure to `releases[]` in `rhods-devops-infra/src/config/rhai-release-data.yaml`.
- **Owning branch:** `fix/conforma-release-data-schema-migration`, based on and integrated into `skill/conforma`.
- **Specification reference:** The user's request and the [canonical RHOAI release data](https://github.com/red-hat-data-services/rhods-devops-infra/blob/main/src/config/rhai-release-data.yaml).
- **Continue on the owning branch:** Implement in `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/conforma-release-data-schema-migration`. Do not implement this plan in the current dirty checkout.
- **Single plan document:** Keep this file as the sole plan and handover document for this scope. Keep its name when moving it from `.agents/todo/` to `.agents/in_progress/` and then `.agents/done/`.

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Baseline — repair fresh-worktree checks](#baseline--repair-fresh-worktree-checks) | [x] Complete |
| [Phase 1.1 — Add release-data contract tests](#phase-11-add-release-data-contract-tests) | [x] Complete |
| [Phase 1.2 — Migrate the shared release metadata reader](#phase-12-migrate-the-shared-release-metadata-reader) | [x] Complete |
| [Phase 1.3 — Verify shared reader coverage](#phase-13-verify-shared-reader-coverage) | [x] Complete |
| [Phase 2.1 — Add report-fetch discovery tests](#phase-21-add-report-fetch-discovery-tests) | [x] Complete |
| [Phase 2.2 — Use the shared supported-release selector](#phase-22-use-the-shared-supported-release-selector) | [x] Complete |
| [Phase 2.3 — Verify report-fetch behavior and coverage](#phase-23-verify-report-fetch-behavior-and-coverage) | [x] Complete |
| [Phase 3.1 — Audit date-consumer fixtures](#phase-31-audit-date-consumer-fixtures) | [x] Complete |
| [Phase 3.2 — Verify consumer behavior](#phase-32-verify-consumer-behavior) | [x] Complete |
| [Phase 4.1 — Correct release-source documentation](#phase-41-correct-release-source-documentation) | [x] Complete |
| [Phase 4.2 — Run final repository checks](#phase-42-run-final-repository-checks) | [x] Complete, including integration verification |

## Context and Problem

The current shared reader in `scripts/release_dates.py` searches `data.supported[]`, reads nested `products.rhoai.milestones`, and expects milestone `date` values. The current upstream file instead stores records in `releases[]`; supported RHOAI releases are selected by `supported == true` and `product == "rhoai"`, and their identifiers are in `release_id`. Support dates are top-level `support_starts` and `support_ends`; milestones use `type`, `version`, `date_start`, `date_finish`, and `upcoming`.

The report-fetch script has a second parser that reads the obsolete path `src/config/rhoai-release-data.yaml`. Other named consumers call the shared public functions, so the plan keeps their interfaces stable and moves source parsing into the shared reader.

The current upstream data contains upcoming milestones for both RHOAI 3.6 and 3.6.1 within the `rhoai-3.6` record. A lookup for `rhoai-3.6` must match milestone `version: "3.6"` so it cannot select 3.6.1 dates. The current data lists RHOAI 3.6 support from 2026-12-02 through 2027-09-02, a code-freeze milestone on 2026-10-30, and a release milestone on 2026-12-02. The source also marks earlier code-freeze milestones as not upcoming. Consumers still render past code-freeze dates as “already passed,” so code-freeze lookup must not require `upcoming: true`.

The current schema also stores some early-access releases as separate records such as `rhoai-3.7-ea1`, with milestone types such as `ea1_code_freeze` and `ea1_release`. Reader lookups must preserve those record identifiers and select the matching early-access milestone type while continuing to use the base release record for a missing early-access support end date.

### Affected Files

The expected migration surface is:

- Shared parser and owner tests: `scripts/release_dates.py` and `tests/unit/test_release_dates.py`.
- Report discovery adapter and documentation: `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`, `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`, and `skills/conforma-report-fetch/workflows/csv.md`.
- Existing date-consumer fixtures and error-path tests: `tests/unit/test_resolve_release_context.py`, `tests/unit/test_resolve_release_context_extended.py`, `tests/unit/test_conforma_analyze_guide_renderers.py`, `tests/unit/test_conforma_analyze_generate_resolution_guide.py`, `tests/unit/test_conforma_exception_preflight_check.py`, and `tests/unit/test_conforma_exception_consolidate_mrs.py`.
- User-facing source guidance: `skills/conforma-exception/references/managing-exceptions-workflow.md`.
- Error classification: `skills/references/known-infra-errors.yaml`.
- Release-data error classification owner test: `tests/unit/test_conforma_feedback_submit_feedback.py`.
- Removed stale, unread source data: `scripts/release_dates.yaml`.
- Baseline fresh-worktree and hook repairs: `.githooks/pre-commit`, `tests/check_script_coverage.py`, `tests/unit/test_check_script_coverage.py`, `tests/unit/test_pre_commit_hook.py`, `skills/conforma-analyze/todo/shared-policy-exception-matcher-variations.md`, and `skills/conforma-exception/todo/scoped-policy-exception-mutation.md`.

The consumer scripts `scripts/resolve_release_context.py`, `skills/conforma-analyze/scripts/guide_renderers.py`, `skills/conforma-analyze/scripts/generate_resolution_guide.py`, `skills/conforma-exception/scripts/preflight_check.py`, and `skills/conforma-exception/scripts/consolidate_mrs.py` are audit targets. Modify them only if their existing error boundaries do not preserve `ReleaseDataError` as required below.

## Baseline — Repair Fresh-Worktree Checks

- [x] Ensure the coverage gate creates its temporary root when running in a fresh worktree without `tmp/`.
- [x] Prevent Git's hook-only environment variables from leaking into test subprocesses and changing the staged index; add a hook owner test.
- [x] Remove links to a user-specific plan path from the two unrelated TODO documents; that plan is not present in this repository.
- [x] Run `python3 -m pytest tests/unit/test_check_script_coverage.py -q` — 42 passed.
- [x] Run `python3 -m pytest tests/unit/test_path_references.py::TestNobrokenPathReferences::test_no_broken_path_references -q` — 1 passed.

### Proposed Data Flow

The diagram is proposed in this plan; it shows the intended implementation, not current behavior.

```mermaid
flowchart TD
    upstream["rhai-release-data.yaml: releases[]"] --> reader["scripts/release_dates.py"]
    reader --> supported["Supported RHOAI release identifiers: supported and product=rhoai"]
    reader --> dates["Date lookups: exact release_id and milestone fields"]
    supported --> fetch["fetch_csv_reports.py"]
    dates --> context["resolve_release_context.py"]
    dates --> analyze["conforma-analyze renderers"]
    dates --> exception["conforma-exception date validation"]
```

## Decisions

### Confirmed by the user on 2026-11-03

- Apply Section 4's unattended-planning process and Section 1's technical review criteria. Keep decisions that code and repository guidance answer out of the user-question list.
- Keep the repository guidance accurate about its existing full-suite pre-commit hook. Record the difference from the requested focused-per-commit cadence as future work; do not change hooks in this documentation-only scope.
- Use `date_start` for point-date consumers. Match milestone `version` to the requested release version when that field is present.

### Decided by the agent on 2026-11-03

- **Supported release discovery:** Decided by the agent on 2026-11-03, because the current source and user's `yq` examples agree: select `releases[]` entries where `supported` is true and `product` is `rhoai`, and return `release_id` values through one shared selector.
- **Date lookup identity:** Decided by the agent on 2026-11-03, because historical dates remain useful and the record has an exact stable key: match `release_id` exactly without requiring `supported`; apply `supported` only to listing.
- **Milestone version matching:** Decided by the agent on 2026-11-03, because RHOAI 3.6 contains later 3.6.1 milestones: normalize release identifiers to base milestone versions (for example, `rhoai-3.6` and `rhoai-3.6-ea.1` map to `3.6`), ignore other versions when a candidate has `version`, allow type-only matching only when every candidate omits `version`, and report missing when versioned candidates exist but none match.
- **Upcoming release date:** Decided by the agent on 2026-11-03, because the source schema marks planned releases explicitly: select matching `type: release` milestones with `upcoming: true` and use the earliest `date_start`. Equal-date candidates produce the same point date, so no name-based selection is needed.
- **Code-freeze date:** Decided by the agent on 2026-11-03, because consumers show past freezes as “already passed”: select matching `type: code_freeze` milestones regardless of `upcoming` and use the earliest `date_start`. Equal-date candidates produce the same point date.
- **Support dates:** Decided by the agent on 2026-11-03, because these are the source's current support fields and current callers rely on the existing buffer: read `support_starts` and `support_ends` from the exact record, preserve the seven-day `effectiveUntil` calculation, and do not alter dates supplied by users or Jira.
- **Failure distinction:** Decided by the agent on 2026-11-03, because an empty valid list cannot safely represent retrieval or parsing failure: define `ReleaseDataError` as a `ValueError` subclass and raise it for fetch, parse, and schema failures; return an empty list only for valid data with no matches; preserve date-lookup function signatures and deterministic reasons for valid data that lacks a requested date.
- **Date-consumer error boundary:** Decided by the agent on 2026-11-03, because converting source failure into an unknown date would hide an inability to check: allow `ReleaseDataError` to propagate through shared date functions. `resolve_release_context.py` must return its existing error status and reason; `generate_resolution_guide.py` must rely on its existing `ValueError` catch to print an error and return 1; `preflight_check.py` and `consolidate_mrs.py` must catch the error at their workflow boundary, return an explicit error result, and exit nonzero. Do not convert it to an empty or unknown date. Keep detailed missing-date reasons for valid, well-formed data with no matching date.
- **Valid-empty report message:** Decided by the agent on 2026-11-03, because the current message confuses a valid empty result with a source failure and repository output uses a concise `Error:` prefix: print `Error: no supported RHOAI releases were found in src/config/rhai-release-data.yaml.` to standard error and return exit status 1.
- **Schema validation:** Decided by the agent on 2026-11-03, because release selection and exact lookups require unambiguous keys: require `releases` to be a list of mappings, non-empty string `release_id` and `product` fields, and a boolean `supported` field; reject duplicate release identifiers. Allow missing or null `support_starts`, `support_ends`, and `milestones` to mean unknown. If present, support dates and milestone `date_start` must be valid ISO calendar dates; normalize YAML date values to `YYYY-MM-DD`. If present, `milestones` must be a list of mappings with non-empty string `type`; `version` must be a non-empty string and `upcoming` a boolean. Reject malformed selector fields in every record; validate support and milestone data when reading the matched RHOAI record, and raise the typed error rather than skipping malformed entries.
- **Consumer boundary:** Decided by the agent on 2026-11-03, because these scripts call the shared reader and do not parse the source themselves: change them only if tests show that their existing shared-function assumptions fail.
- **Stale static file:** Decided by the agent on 2026-11-03, because repository search found no runtime reader and its comments incorrectly say it loads at runtime: remove `scripts/release_dates.yaml` only after repeating the runtime-reference search.
- **Test ownership:** Decided by the agent on 2026-11-03, because `AGENTS.md` requires an owner test for each modified script: keep each conventionally derived owner test even when another test also covers the script.
- **Plan and gate tools:** Decided by the agent on 2026-11-03, because repository inspection found no `tools/plan_law.py`, `tools/run_tests.py`, or `tools/test-impact-inputs.json`: use documented hook and coverage commands, do not install or add replacement tools, and make no claim that absent checks ran.
- **Implementation baseline:** Decided by the agent on 2026-11-03, because the fetched `origin/main` does not contain this plan's source files while `skill/conforma` does: base and integrate this migration on `skill/conforma` at the recorded source commit. Recheck the branch contents before implementation.
- **Plan completion ordering:** Decided by the agent on 2026-11-03, because the current repository instructions require moving the plan after integration is verified: keep the plan in `.agents/in_progress/` through integration, then move it to `.agents/done/` in a lifecycle-only commit. Do not make plan-only commits during implementation; this final move is the sole exception required by the current completion workflow.

### Repository gate cadence

The current `.githooks/pre-commit` runs `python3 -m pytest`, staged Python Ruff checks, repository safeguards, and `python3 tests/check_script_coverage.py --min 99 --strict` before every commit. The dynamic coverage script enforces a strict greater-than-99% line, branch, and callable threshold for discovered scripts. It does not provide a repository-wide all-files coverage gate or a separate final-mode runner.

Run the focused test commands listed in each implementation phase. Add contract tests first and confirm that they fail for the intended old-schema behavior, then implement until the focused tests pass. Do not commit an intentionally failing test step: the existing pre-commit hook runs the full suite, so commit each green implementation unit with its test additions, dependent fixture updates, updated plan checklist, and handover entry together. Do not make a separate plan-only commit. The existing hook will also run the default suite whenever a commit is made, so the full suite will run on each commit. Before integrating the feature, run `python3 -m pytest` and `python3 tests/check_script_coverage.py --min 99 --strict` and record their results. The requested future cadence of a narrow gate for each commit and a full gate only at merge is not implemented by this repository. This plan does not change the hooks; a gate redesign requires its own authorized scope.

### Verified branch baseline and integration target

The release-data migration targets are present in the current `skill/conforma` branch at `54f1e04a2c3979f72aece75859799275d05574b8`. The fetched `origin/main` at `0a98fdcc7262d36f1229b7850786a20817722da6` does not contain `scripts/release_dates.py`, `scripts/resolve_release_context.py`, `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`, their owner tests, or this repository's Conforma hook and guidance. Base the feature worktree on the recorded `skill/conforma` source commit and integrate into `skill/conforma`; do not rebase this migration onto `origin/main`, where its target files do not exist. If the target branch changes before implementation, verify that it still contains these targets and update this baseline before work starts.

## Implementation Plan

### Phase 1.1: Add release-data contract tests

**Files:** Modify `tests/unit/test_release_dates.py`.

- [x] Add fixtures for supported RHOAI, unsupported historical RHOAI, supported non-RHOAI, and malformed `releases[]` records. Assert the selector returns only supported RHOAI `release_id` values.
- [x] Add a fixture matching current RHOAI 3.6 source fields, and assert exact milestone-version matching excludes the earlier 3.6.1 date.
- [x] Cover past code-freeze dates, earliest `date_start` selection, exact release identifiers, empty valid lists, and typed retrieval or parse errors.
- [x] Cover missing or wrong-typed selector fields, duplicate IDs, optional dates, invalid calendar dates, malformed milestones, and YAML date normalization.
- [x] Run `python3 -m pytest tests/unit/test_release_dates.py -q` — 131 passed after the final schema and early-access cases.

### Phase 1.2: Migrate the shared release metadata reader

**Files:** Modify `scripts/release_dates.py`; update its owner test `tests/unit/test_release_dates.py` and review the six consumer owner tests listed in Phase 3.1.

- [x] Parse and validate `releases[]`; add `list_supported_releases(product="rhoai")` with typed fetch, parse, and schema errors.
- [x] Replace old schema lookups with exact release IDs, top-level support dates, and current milestone fields.
- [x] Keep historical lookups independent of `supported`; match milestone versions exactly and preserve detailed missing-date results.
- [x] Read upcoming release dates from upcoming `release` milestones and code-freeze dates from `code_freeze` milestones, using `date_start`.
- [x] Update `list_all()` to list supported RHOAI records with support dates, code-freeze, upcoming release, and effective-until dates.
- [x] Migrate release-context fixtures and add explicit error results at resolver, preflight, and consolidation boundaries; the guide generator already handles `ValueError`.
- [x] Make the release-date command print `ReleaseDataError` to standard error and return nonzero.
- [x] Remove stale schema claims and propagate typed errors from shared lookups.
- [x] Run `python3 -m pytest tests/unit/test_release_dates.py -q` — 131 passed after exact early-access record lookup was added.

### Phase 1.3: Verify shared reader coverage

**Files:** `scripts/release_dates.py`; `tests/unit/test_release_dates.py`.

- [x] Run the repository strict gate `python3 tests/check_script_coverage.py --min 99 --strict`; `scripts/release_dates.py` passed with 100% line, branch, and callable coverage.
- [x] Cover the missing-date milestone path and list reload fallback in owner tests. Do not add coverage pragmas for executable code.

**Definition of Done:** The release-data and six date-consumer owner tests pass; supported listing, exact release-identifier lookup, source errors, valid empty results, schema failures, date normalization, version filtering, and passed code-freeze dates are covered; all modified Python scripts exceed 99% line, branch, and callable coverage. Commit the tests and implementation together only after the full repository pre-commit hook passes.

### Phase 2.1: Add report-fetch discovery tests

**Files:** Modify `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`.

- [x] Replace the obsolete parser tests with shared-selector delegation and command-boundary error tests.
- [x] Assert the adapter delegates supported RHOAI selection to the shared reader and preserves selected IDs.
- [x] Cover valid empty results and typed helper errors as distinct command failures.
- [x] Confirmed the new tests failed against the duplicate parser before replacing it.

### Phase 2.2: Use the shared supported-release selector

**Files:** Modify `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`; update `skills/conforma-report-fetch/workflows/csv.md`; test with `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`.

- [x] Remove the obsolete path, duplicate YAML parser, and duplicate release-data request.
- [x] Import `release_dates` after `_setup_env` and delegate to the shared supported-release selector.
- [x] Distinguish typed errors from valid empty results at the command boundary and return nonzero for both.
- [x] Preserve report download behavior and update workflow documentation for `releases[]`, `product`, and `supported` selection.

### Phase 2.3: Verify report-fetch behavior and coverage

**Files:** `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`; `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`; `skills/conforma-report-fetch/workflows/csv.md`.

- [x] Run `python3 -m pytest tests/unit/test_conforma_report_fetch_fetch_csv_reports.py -q` — 73 passed.
- [x] Run the repository strict gate `python3 tests/check_script_coverage.py --min 99 --strict`; the report-fetch script passed with 100% line, branch, and callable coverage.
- [x] Verify no report-fetch code reads the obsolete path or parses top-level `supported` data.

**Definition of Done:** Report-fetch uses the shared selector, distinguishes empty data from lookup failures, keeps nonzero error behavior, documents the current source, and its owner test and strict coverage gate pass.

### Phase 3.1: Audit date-consumer fixtures

**Files:** Review `tests/unit/test_resolve_release_context.py`, `tests/unit/test_resolve_release_context_extended.py`, `tests/unit/test_conforma_analyze_guide_renderers.py`, `tests/unit/test_conforma_analyze_generate_resolution_guide.py`, `tests/unit/test_conforma_exception_preflight_check.py`, and `tests/unit/test_conforma_exception_consolidate_mrs.py`. The release-context tests currently contain direct old-schema fixtures; update those with Phase 1.2. Update other consumer tests or scripts only if they fail against the new shared error contract.

- [x] Migrate all release-context data fixtures to `releases[]` and current field names.
- [x] Verify release identity/date lookup remains separate from the resolver's Konflux policy-tree lookup through existing resolver tests.
- [x] Add tests for typed error results at resolver, preflight, and consolidation boundaries; renderer and guide-generation paths retain their existing shared-function and `ValueError` handling.
- [x] Update preflight and consolidation scripts because their original boundaries returned unknown dates or let errors escape.

### Phase 3.2: Verify consumer behavior

**Files:** The six owner tests listed in Phase 3.1; modify a consumer script only if its assumptions about the shared functions fail.

- [x] Run the six consumer owner tests together with release reader, report-fetch, and baseline repair tests — 846 passed.
- [x] Search consumers for old schema paths and parsers; remove obsolete uses and classify remaining `supported` strings as current record selectors or unrelated product terms.
- [x] The global strict coverage gate passed for modified `scripts/resolve_release_context.py`, `skills/conforma-exception/scripts/preflight_check.py`, and `skills/conforma-exception/scripts/consolidate_mrs.py`; both audited Conforma Analyze scripts were unchanged.

**Definition of Done:** All six listed owner tests pass, the resolver still uses its independent policy lookup, all consumer boundaries fail explicitly on `ReleaseDataError`, and consumers retain the existing shared date-reader signatures.

### Phase 4.1: Correct release-source documentation

**Files:** Update `skills/conforma-exception/references/managing-exceptions-workflow.md` and `skills/references/known-infra-errors.yaml`; remove the unread `scripts/release_dates.yaml`.

- [x] Update exception workflow documentation to name the canonical source and supported RHOAI selector.
- [x] Update infrastructure-error classification for the typed release-data error.
- [x] Confirm no runtime code or test reads `scripts/release_dates.yaml`, then remove the stale static file.

### Phase 4.2: Run final repository checks

**Files:** All files changed by Phases 1–4.

- [x] Run the default test suite with `python3 -m pytest` — 4,693 passed, 4 skipped after adding the hook environment regression test.
- [x] Run the strict script coverage gate with `python3 tests/check_script_coverage.py --min 99 --strict` — all discovered scripts passed, including every modified script.
- [x] Run `git diff --check`, inspect the full diff, and confirm unrelated pre-existing edits are not staged or included.
- [x] Confirm the test commands and results in each phase's handover.
- [x] Fast-forwarded `skill/conforma` from `54f1e04` to `aeca48a`. The integrated target passed the full repository gate; this document is moved to `.agents/done/` in the lifecycle-only commit. Remove the feature worktree and update the linked Vikunja task after verifying this move.

**Definition of Done:** All owner tests and the full default suite pass; each modified script passes strict coverage; stale schema references are removed; `git diff --check` passes; only this migration's files are included in the feature change; the integrated target branch is verified; the plan is moved to `.agents/done/`; and the feature worktree is removed. The current hook will also run its full suite and repository safeguards at each commit.

## Unattended Execution

- **Implementation branch:** `fix/conforma-release-data-schema-migration`.
- **Implementation worktree:** `../aiops-infra.worktrees/conforma-release-data-schema-migration`, created from `skill/conforma` at the source baseline before implementation. Keep worktrees beside the repository in a sibling `<repo>.worktrees/` directory, never inside the repository. The current checkout is a normal working tree on `skill/conforma` with unrelated edits and must not be used for implementation.
- **Baseline:** `skill/conforma` at `54f1e04a2c3979f72aece75859799275d05574b8`, verified on 2026-11-03. The fetched `origin/main` lacks this plan's implementation targets; do not use it as the implementation base or rebase onto it.
- **Integration target:** `skill/conforma`, authorized by the user on 2026-11-05. The feature was a direct fast-forward from `54f1e04` to `aeca48a`. The fetched remote tracking branch was behind the local target and was not used to replace the current integration target. Do not push or publish without explicit authorization.
- **Worktree rule:** Implementation used `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/conforma-release-data-schema-migration`; integration used `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/skill-conforma-integration` because the repository root is configured as bare. The feature worktree will be removed after this plan move is verified. The repository root files were left untouched.
- **Hook setup:** Check `git config --get core.hooksPath`; if it is not `.githooks`, run `git config core.hooksPath .githooks` in the implementation worktree. Never bypass the hook with `--no-verify`.
- **If a test fails or coverage falls below the required floor:** Stop that step, record the exact command and output in this document, fix the underlying issue if the step remains possible, and do not claim the phase is done until the owner test and gate pass.
- **If a gate fails or a step is impossible:** Stop that step, record the blocker and its impact in the handover and final report, continue with independent steps, and leave any remaining decision for the user at the end.
- **Plan validation:** The repository does not contain `tools/plan_law.py`; no result from that tool can be claimed. Use the repository checks documented above and an independent plan review. `tools/test-impact-inputs.json` is also absent, so list test files and exact commands in this document.
- **Completion and integration:** The user authorized integration after reviewing the committed implementation and verification. Integration is verified on local `skill/conforma` at `aeca48a`; no push was performed. This lifecycle-only commit moves the plan to `.agents/done/`. Remove the feature worktree and update the linked task after verifying the plan move.
- **Integration status:** The implementation is integrated on local `skill/conforma` at `aeca48a` and has not been pushed.

## Handover

- **Plan review:** Complete. The latest independent review found the plan ready for implementation. Implementation and validation were completed after that plan review.
- **Verified source:** The `main` release-data file fetched through `scripts/github_ops.py` contains top-level `product` and `releases` keys and 46 release records. Individual release records currently have a `supported` boolean; the removed shape is the old top-level `supported[]` collection. Supported RHOAI release identifiers include `rhoai-2.25`, `rhoai-3.4`, `rhoai-3.5`, `rhoai-3.6`, and `rhoai-3.7-ea1`. The RHOAI 3.6 record confirms support dates 2026-12-02 and 2027-09-02, code freeze 2026-10-30, upcoming release 2026-12-02, and later 3.6.1 milestones.
- **Focused verification:** The migration owner suite passed with 846 tests. `tests/unit/test_release_dates.py` passed with 131 tests. Ruff passed for every changed Python script and owner test.
- **Full verification on the integrated target:** `python3 -m pytest` passed with 4,693 tests and 4 skips. Ruff check and format checks passed for all 14 changed Python files. Test ownership checks, all repository and Conforma safeguards, and `python3 tests/check_script_coverage.py --min 99 --strict` passed; `scripts/release_dates.py` had 100% line, branch, and callable coverage, and all other discovered scripts also passed.
- **Pre-commit staging repair:** The hook inherited Git's `GIT_DIR`, `GIT_WORK_TREE`, and index variables into pytest, which allowed test subprocesses to clear the staged index. `.githooks/pre-commit` now unsets hook-only variables before running tests; `tests/unit/test_pre_commit_hook.py` guards this behavior.
- **Diff review:** `git diff --check` passed. The feature commit contains only the migration, its tests and docs, the shared coverage-gate fresh-worktree repair, and two TODO links that pointed to a user-specific missing plan. The repository root was not modified during integration.
- **Coverage repair:** An initial strict run found two untested release-reader branches. Owner tests now cover a milestone with no date and the defensive missing-record path; the final strict gate passes without coverage exclusions.
- **Independent review:** Five fresh, read-only reviews examined successive plan revisions. The final review found no remaining concrete issues. Reviewers did not edit files or run product tests.
