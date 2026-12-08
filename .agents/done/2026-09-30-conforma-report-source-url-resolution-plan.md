# Conforma Report Source URL Resolution Implementation Plan

> **For agentic workers:** Implement this plan task-by-task with the native implementation workflow. Steps use checkbox (`- [ ]`) syntax for tracking. Preserve the existing unrelated worktree changes and edit only the files listed below.

**Goal:** Make Conforma report source links reflect the fetcher’s actual fallback locations before fetching and the fetched path plus recorded provenance commit after fetching.

**Architecture:** Existing neutral constants remain the source of candidate path data and fallback order; a dependency-free `conforma_report_source_ops.py` module owns URL construction and fetched-metadata validation. `fetch_csv_reports.py` uses that module for candidate URLs and exposes the same candidates through `--list-csv-urls`; `resolve_release_context.py` imports only that dependency-free module to render all supported locations and a pre-fetch placeholder. After fetching, all resolution-guide source-link construction uses the same module and validated fetch metadata (`source_path` plus `source_sha`).

**Tech Stack:** Python 3, `argparse`, JSON, Markdown renderers, pytest, repository `coverage.py --branch` and callable coverage gate.

**Spec:** User-approved design in the conversation: list all fetch candidates before fetching, show `resolved after fetch` in the pre-fetch `Source CSV` row, and populate the final source URL from the fetched report metadata.

## Phase Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Add the dependency-free source contract](#phase-11--add-the-dependency-free-source-contract) | Complete |
| [Phase 1.2 — Expose the fetcher URL-list command](#phase-12--expose-the-fetcher-url-list-command) | Complete |
| [Phase 2.1 — Delegate candidate discovery to the source contract](#phase-21--delegate-candidate-discovery-to-the-source-contract) | Complete |
| [Phase 3.1 — Consume fetched provenance in the renderer](#phase-31--consume-fetched-provenance-in-the-renderer) | Complete |
| [Phase 4.1 — Verify the complete workflow contract](#phase-41--verify-the-complete-workflow-contract) | Complete |
| [Phase 4.2 — Record handover and independent review](#phase-42--record-handover-and-independent-review) | Complete |

## Global Constraints

- Keep `scripts/conforma_constants.py` as the source of candidate path data and fallback order, and keep `scripts/conforma_report_source_ops.py` as the sole owner of source URL construction and fetched-metadata validation; make the fetcher, resolver, and guide generator consume those shared authorities.
- Do not construct a pre-fetch link by selecting `csv_paths_for_environment(environment)[0]`.
- The pre-fetch context confirmation must contain separate rows named `Source CSV - supported locations` and `Source CSV`.
- The pre-fetch `Source CSV` value must be exactly `resolved after fetch`.
- The post-fetch source link must use the fetched `source_path` and recorded `source_sha` from `fetch-metadata.json`; fall back to the release branch only when no SHA exists, matching existing metadata behavior.
- The recorded SHA is provenance for the fetch operation; this plan does not claim byte-level immutability across a moving branch between download and metadata lookup.
- A fetched metadata release entry is valid only when it is an object with a nonempty string `source_path` matching one of the configured paths for the environment and a `source_sha` that is either empty or 7–64 lowercase hexadecimal characters.
- Missing release entries, non-object `releases`, non-string metadata fields, unknown source paths, and invalid SHA values are errors, not empty-result fallbacks.
- Preserve the stable visible filename `conforma-violations-report.csv`; the actual path belongs in the link target.
- Use deterministic script output and existing context handover mechanisms; do not add manual interpretation to skill instructions.
- Every modified Python script must retain a conventionally derived owner test and exceed 99% line, branch, and callable coverage.
- Do not modify or stage unrelated Jira, hook, documentation, or local-runtime changes already present in the worktree.
- This work covers context confirmation and resolution-guide source links only; existing Jira-ticket source-link consumers remain out of scope and must not be described as fixed by this plan.
- Use full terminology in user-facing text; do not introduce abbreviations such as “MR” or “PR”.

## Review Focus

1. **A candidate path is missing:** the supported-location list must still show every configured fetch attempt in order; test the complete production list and the stage list.
2. **The first candidate returns 404:** the final source link must use the fallback path recorded by the fetcher, not the first configured path; test with metadata containing a non-first `source_path`.
3. **Commit metadata is available:** the final link must target the exact commit SHA used for provenance; test SHA precedence over the release branch.
4. **Commit metadata is unavailable:** the final link must retain the fetched path and use the release branch fallback without failing; test the existing fallback contract.
5. **The URL-list command is invoked without an active run:** explicit `--releases` and `--environment` must be sufficient, and the command must emit valid JSON without downloading or requiring authentication.
6. **The resolver imports source metadata:** importing the resolver must not install dependencies, discover credentials, access the network, or execute fetcher setup code.
7. **Fetched metadata is malformed or absent:** the final guide must fail closed with deterministic remediation rather than silently retaining a pre-fetch placeholder.

---

## Context and Problem

The release resolver currently builds a GitHub link from the first configured CSV fallback path. The fetcher independently tries several paths and records the path that succeeds. For `rhoai-3.6`, the resolver advertised `prod/future/build_type_latest/conforma-violations-report.csv`, which returns 404 even though another fallback may be the report actually fetched.

The fix must remove this duplicated path-selection behavior while preserving the workflow order: release context is confirmed before report fetching, and the final guide is rendered only after fetch metadata exists.

## Proposed Data Flow

The following diagram is proposed in this document.

```mermaid
flowchart TD
    Query[User release query] --> Resolver[resolve_release_context.py]
    Resolver --> FetchAuthority[csv_urls_for_release / conforma_report_source_ops.py]
    FetchAuthority --> Candidates[Source CSV - supported locations]
    Resolver --> Placeholder[Source CSV: resolved after fetch]
    Candidates --> Fetch[fetch_csv_reports.py fallback fetch]
    Fetch --> Metadata[fetch-metadata.json and context.yaml]
    Metadata --> Guide[guide_renderers.render_metadata_header]
    Guide --> Actual[Source CSV link: fetched path at recorded provenance commit]
```

## Files and Responsibilities

- Create `scripts/conforma_report_source_ops.py`: provide dependency-free candidate URLs, fetched-source URL formatting, and metadata validation for the fetcher, resolver, and guide generator.
- Test `tests/unit/test_conforma_report_source_ops.py`: candidate ordering, environment selection, URL construction, metadata validation, and pure-import behavior.
- Modify `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`: consume the source contract and expose a read-only `--list-csv-urls` JSON command; keep download behavior unchanged.
- Modify `scripts/resolve_release_context.py`: consume the dependency-free source contract and render the two source rows.
- Modify `scripts/conforma_constants.py`: centralize stable context-confirmation row labels used by both resolver and guide renderer.
- Modify `skills/conforma-analyze/scripts/guide_renderers.py`: replace the pre-fetch source placeholder with the fetched metadata URL while retaining the stable CSV filename label.
- Test `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`: candidate ordering and CLI JSON contract.
- Test `tests/unit/test_resolve_release_context.py`: supported-location row, placeholder row, and no stale first-path link.
- Test `tests/unit/test_conforma_analyze_guide_renderers.py`: fetched source path and SHA are reflected in the final link.
- Test `tests/unit/test_conforma_analyze_generate_resolution_guide.py`: malformed and incomplete fetch metadata fail with the specified deterministic errors.
- Keep `.agents/done/2026-09-30-conforma-report-source-url-resolution-plan.md` as the durable plan and implementation handover.

## Phase 1 — Establish the Source URL Contract

### Definition of Done

The source contract is dependency-free and is the sole owner of source URL construction and metadata validation; `conforma_constants.csv_paths_for_environment()` remains the owner of candidate path order. The fetcher exposes a read-only CLI command over those authorities. Production and stage candidate order are tested, the command emits valid JSON, no download is attempted, and all modified scripts exceed 99% line, branch, and callable coverage.

### Phase 1.1 — Add the dependency-free source contract

**Files:**
- Create: `scripts/conforma_report_source_ops.py`
- Test: `tests/unit/test_conforma_report_source_ops.py`
- Modify: `scripts/conforma_constants.py`

- [ ] Reuse `conforma_constants.csv_paths_for_environment(environment)` as the sole owner of candidate selection and fallback order; do not move or duplicate its path tuples in the new module.
- [ ] Define `conforma_report_source_ops.csv_urls_for_release(release: str, environment: str) -> list[str]` that returns GitHub blob URLs in exactly the same order as `conforma_constants.csv_paths_for_environment(environment)`.
- [ ] Define `conforma_report_source_ops.fetched_report_url(release: str, source_path: str, source_sha: str = "") -> str` using `source_sha or release` as the URL ref.
- [ ] Define `conforma_report_source_ops.validate_fetched_metadata(release: str, environment: str, metadata: object) -> dict` with exact failures: raise `ValueError("fetch metadata must contain a releases mapping")`, `ValueError("fetch metadata is missing release '<release>'")`, `ValueError("fetch metadata release '<release>' must be an object")`, `ValueError("fetch metadata release '<release>' has an invalid source_path")`, or `ValueError("fetch metadata release '<release>' has an invalid source_sha")` as applicable.
- [ ] Keep existing public imports working for out-of-scope consumers by leaving `conforma_constants` path helpers intact; the new source-operations module imports constants only and `conforma_constants` must not import it, avoiding a cycle.
- [ ] Test production and stage paths, URL ordering, SHA precedence, release fallback, unsupported environment behavior, metadata schema/path/SHA validation, and importing the module without fetcher setup or network access.
- [ ] Run `python3 -m pytest tests/unit/test_conforma_report_source_ops.py tests/unit/test_conforma_constants.py -q`.
- [ ] Run `ruff check` on the new module, constants, and owner test.
- [ ] Commit the phase step only after tests pass, using `feat: centralize conforma report source URLs`.

### Phase 1.2 — Expose the fetcher URL-list command

**Files:**
- Modify: `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`
- Test: `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`

- [ ] Import the dependency-free source contract and remove any duplicate URL-building logic from the fetcher.
- [ ] Add `--list-csv-urls` to the existing argument parser. In this mode require explicit `--releases` and `--environment`, handle the mode before active-run discovery, authentication, network access, output-directory creation, or downloader calls, and reject `--all`, `--run-dir`, `--local-dir`, `--output-dir`, and `--metadata-file` with exit status 1 and `--list-csv-urls requires explicit --releases and --environment and does not accept context, fetch, or output options` on stderr.
- [ ] Emit JSON with this exact shape:

  ```json
  {
    "environment": "prod",
    "releases": {
      "rhoai-3.6": [
        "https://github.com/red-hat-data-services/conforma-reporter/blob/rhoai-3.6/prod/future/build_type_latest/conforma-violations-report.csv"
      ]
    }
  }
  ```

- [ ] Add tests for production ordering, the complete stage list, explicit release/environment CLI arguments, rejected implicit/context selection, no active run, and zero downloader/token/network/output-directory side effects.
- [ ] Run `python3 -m pytest tests/unit/test_conforma_report_fetch_fetch_csv_reports.py -q` and confirm it passes.
- [ ] Run `ruff check` on the modified fetcher and owner test.
- [ ] Commit the phase step only after tests pass, using `feat: expose conforma report candidate urls`.

## Phase 2 — Render Correct Pre-Fetch Context

### Definition of Done

The resolver no longer imports or calls a helper that chooses only the first fallback path. Its resolved confirmation displays all fetcher candidate URLs in order in `Source CSV - supported locations`, displays `resolved after fetch` in `Source CSV`, and tests prove the stale first-path link is absent. All modified resolver/constants code exceeds 99% line, branch, and callable coverage.

### Phase 2.1 — Delegate candidate discovery to the source contract

**Files:**
- Modify: `scripts/resolve_release_context.py`
- Modify: `scripts/conforma_constants.py`
- Test: `tests/unit/test_resolve_release_context.py`

- [ ] Import the dependency-free source contract through the existing repository module layout; do not import `fetch_csv_reports.py`, duplicate the fallback list, or select an index in the resolver.
- [ ] Remove the resolver’s `build_report_url(release, environment)` call and any resolver-only source URL construction.
- [ ] Add the stable constants `ROW_LABEL_SOURCE_CSV` and `ROW_LABEL_SOURCE_CSV_SUPPORTED_LOCATIONS` and use them in the resolver’s table.
- [ ] Render the supported-location cell exactly as the documented location-list pattern in fetch order, with no raw newline or alternate labels.
- [ ] Render the separate `Source CSV` row as `resolved after fetch`.
- [ ] Preserve all existing policy, release-date, code-freeze, and application rows unchanged.
- [ ] Add assertions that the display contains all production candidates, the placeholder, and no stale single-candidate assumption.
- [ ] Run `python3 -m pytest tests/unit/test_resolve_release_context.py -q` and the relevant constants tests.
- [ ] Commit the phase only after tests pass, using a focused message such as `fix: show all conforma report source locations`.

## Phase 3 — Populate the Actual Post-Fetch Source Link

### Definition of Done

The final resolution-guide metadata table replaces the pre-fetch placeholder with the fetched report’s repository path and recorded provenance URL. Existing visible filename and row ordering remain stable, SHA-present and SHA-absent cases are covered, and malformed or missing source metadata fails closed with deterministic remediation. All modified guide-renderer and guide-generation code exceeds 99% line, branch, and callable coverage.

### Phase 3.1 — Consume fetched provenance in the renderer

**Files:**
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py`
- Modify: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Modify: `scripts/conforma_report_source_ops.py`
- Modify: `scripts/conforma_constants.py`
- Test: `tests/unit/test_conforma_analyze_guide_renderers.py`
- Test: `tests/unit/test_conforma_analyze_generate_resolution_guide.py`

- [ ] Import `CSV_FILENAME` and the shared source-row label.
- [ ] Validate the authoritative release metadata before rendering with `validate_fetched_metadata`; the metadata file is authoritative whenever `confirmation_display` contains `resolved after fetch`, and direct command-line provenance must not override it in that mode.
- [ ] In the branch that reuses `confirmation_display`, locate the existing `Source CSV` row and replace only its value with the fetched report link when validated `source_path` is available.
- [ ] Build every final source URL through `conforma_report_source_ops.fetched_report_url(source_release, source_path, source_sha)`: the metadata-header row, the URL passed to `render_resolution_guide`, and every per-violation `source CSV` link. Remove direct `CONFORMA_REPORTER_URL/blob/...` formatting from `guide_renderers.py` and `generate_resolution_guide.py`.
- [ ] On validation failure, emit the exact `ValueError` message to stderr and exit status 1 from the guide-generation command; do not warn and continue, do not silently fall back to context, and do not retain `resolved after fetch` in the final guide. For malformed JSON, use `ValueError("fetch metadata file '<metadata_file>' is not valid JSON")`, emit that message to stderr, and exit 1.
- [ ] Preserve the existing `Source CSV generated`, raw-row, and total-violation row order.
- [ ] Add tests for a non-first fetched path with a SHA, a fetched path without a SHA, missing release entries, malformed JSON, non-object releases, unknown paths, invalid SHA values, and all three final URL-consumer paths.
- [ ] Run the two owner test files and the focused resolver/fetcher tests together.
- [ ] Commit the phase only after tests pass, using a focused message such as `fix: link guides to fetched conforma reports`.

## Phase 4 — Integrated Verification and Handover

### Definition of Done

The complete default test suite passes, strict coverage exceeds 99% for every modified script in lines, branches, and callables, lint and diff checks pass, and the handover records exact commands, results, remaining risks, and any test consolidation. The plan and implementation are included together in the eventual implementation commit, while unrelated worktree changes remain untouched.

### Phase 4.1 — Verify the complete workflow contract

- [ ] Run the focused suite:

  ```bash
  python3 -m pytest \
    tests/unit/test_conforma_report_source_ops.py \
    tests/unit/test_conforma_constants.py \
    tests/unit/test_conforma_report_fetch_fetch_csv_reports.py \
    tests/unit/test_resolve_release_context.py \
    tests/unit/test_conforma_analyze_guide_renderers.py \
    tests/unit/test_conforma_analyze_generate_resolution_guide.py -q
  ```

- [ ] Run the complete default suite with `python3 -m pytest`; do not truncate output.
- [ ] Run `git diff --check`.
- [ ] Run `ruff check` and `ruff format --check` on this exact set: `scripts/conforma_report_source_ops.py`, `scripts/conforma_constants.py`, `scripts/resolve_release_context.py`, `skills/conforma-report-fetch/scripts/fetch_csv_reports.py`, `skills/conforma-analyze/scripts/guide_renderers.py`, `skills/conforma-analyze/scripts/generate_resolution_guide.py`, `tests/unit/test_conforma_report_source_ops.py`, `tests/unit/test_conforma_constants.py`, `tests/unit/test_resolve_release_context.py`, `tests/unit/test_conforma_report_fetch_fetch_csv_reports.py`, `tests/unit/test_conforma_analyze_guide_renderers.py`, and `tests/unit/test_conforma_analyze_generate_resolution_guide.py`.
- [ ] Generate branch coverage with `python3 -m pytest tests/unit/ --cov --cov-branch --cov-report=term-missing`, then run `python3 tests/check_script_coverage.py --min 99 --strict` and verify every modified script is above 99% for lines, branches, and callables.
- [ ] Use `~/.conforma/bin/conforma_run.sh` for Conforma workflow scripts; use the repository’s documented `python3 -m pytest` command for local unit tests and the existing pre-commit test hook.
- [ ] Run the pre-commit hook command or equivalent repository check before committing.
- [ ] Inspect `git diff --name-only` and confirm no unrelated Jira, hook, documentation, local runtime, or generated files were added to the implementation commit.

### Phase 4.2 — Record handover and independent review

- [ ] Update this plan’s checklist and add a handover subsection recording each phase’s files, commands, pass/fail result, coverage percentages, and remaining risks.
- [ ] Record any equivalent-test consolidation explicitly, preserving distinct fallback, SHA, missing-metadata, and stage-environment coverage.
- [ ] Dispatch a fresh-context reviewer with this plan and the current diff, requiring feedback on ambiguous interfaces, missing error paths, incorrect assumptions, and implementation order. The reviewer must not edit files.
- [ ] Resolve reviewer findings or record them as explicit remaining risks before final handoff.
- [ ] Obtain user confirmation before moving any related TODO document to a `done/` directory; green tests alone do not establish user confirmation.

## Handover

### Current Planning State

- Scope confirmed by the user: source-URL workflow only.
- Plan location confirmed by the user: `.agents/done/` after integration and verification.
- Existing implementation edits are present in the worktree but are not committed by this planning document.
- Unrelated Jira and repository maintenance edits are preserved and excluded from this plan.

### Completed Implementation Handover

- Phase 1.1: Added the dependency-free `scripts/conforma_report_source_ops.py` authority and owner tests for candidate ordering, URL construction, provenance validation, and pure import behavior.
- Phase 1.2: Added `fetch_csv_reports.py --list-csv-urls`, with explicit release and environment arguments and deterministic JSON output.
- Phase 2.1: Updated the resolver to show all candidate paths in fallback order. Link text is the relative repository path after `/blob/`; `Source CSV` is `resolved after fetch`.
- Phase 3.1: Updated final guide links to use the fetched source path, commit SHA, and creation timestamp. Fetched metadata is authoritative in placeholder mode; malformed or absent metadata returns status 1 with an error.
- Phase 4 verification: focused tests passed; the full suite passed with `4289 passed, 5 skipped`; strict per-script coverage passed above 99% for lines, branches, and callables; `ruff check` and `git diff --check` passed.
- `ruff format --check` still reports formatting differences in several already-dirty files. No broad formatter rewrite was applied because unrelated worktree changes must remain untouched.
- Independent review found three post-fetch issues, all fixed and re-reviewed with no remaining findings. No test consolidation was performed. Related TODO documents were not moved because that requires explicit user confirmation.

### Implementation Handover Template

For each phase, record:

```text
Phase: record the exact phase number and title
Files changed: record exact paths
Tests run: record exact commands
Result: record pass or fail and test counts
Coverage: record line, branch, and callable percentages per modified script
Test consolidation: record none, or the demonstrated equivalence and preserved cases
Reviewer feedback: record each finding and its resolution, or state that there were none
Remaining risks: record an explicit list, or state that there are none
```

## Self-Review Checklist

- [x] Scope is limited to the source-URL workflow and excludes unrelated dirty-worktree changes.
- [x] The plan uses existing constants as the fallback-order authority and the source-operations module as the sole URL/metadata authority.
- [x] Pre-fetch and post-fetch states are represented separately.
- [x] SHA-present, SHA-absent, missing-path, stage, and no-active-run cases are assigned tests.
- [x] Side-effect-free resolver imports and malformed metadata failure behavior are assigned tests.
- [x] Every implementation task names exact files, interfaces, tests, commands, and expected behavior.
- [x] Each phase has a Definition of Done with the repository’s strict 99% coverage requirement.
- [x] The Mermaid diagram appears after the problem statement and is marked proposed.
- [x] No placeholder implementation steps remain.
