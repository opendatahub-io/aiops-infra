# Conforma Jira Semantic Title Alignment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make newly created and repaired Conforma Jira titles carry the same semantic violation detail shown by the resolution/TODO guide while preserving the current Jira grouping behavior.

**Architecture:** The existing parser output in `violations.yaml` remains the source of truth. The existing `build_semantic_detail_lookup()` implementation used by `generate_resolution_guide.py` and `guide_renderers.py` will be made reusable by the Jira workflow through the active run’s `steps.parse.violations_yaml` path; Jira will not extract semantic details from Jira text or reimplement catalog rules. The current one-ticket-per-rule/Jira-component grouping remains unchanged, while each group receives only the details belonging to its Konflux components.

**Tech Stack:** Python, `pytest`, `coverage.py --branch`, JSON/YAML run context, Jira Python client.

**Spec:** User requirements in this task; existing identity contract in `skills/conforma-analyze/todo/conforma-jira-violation-identity.md`.

## Context and Problem

The resolution guide already renders atomic semantic identities such as:

```text
rpm_signature.allowed (05b555b38483c65d)
```

The Jira creation path currently receives rule-level aggregate details from `coverage.json`, and its summary path can therefore omit or misapply the detail. Existing tickets such as `RHAI-6497` also need confirmation-gated repair when their canonical Conforma violation label identifies the ticket but their title lacks the semantic detail.

The current grouping behavior is intentionally preserved: one Jira remains associated with the existing rule/Jira-component group. Semantic details are normalized for titles as follows:

- Non-URL details remain unchanged.
- URL details are reduced to the final non-empty path component, preserving the filename and discarding the scheme, host, directories, query, and fragment. For example, `https://registry.npmjs.org/pnpm/-/pnpm-11.22.0.tgz` becomes `pnpm-11.22.0.tgz`.
- Multiple normalized details retain the existing deterministic order and are deduplicated once.
- If the normalized title still exceeds Jira’s 255-character limit, retain the rule, as many complete normalized details as fit, and an explicit deterministic count marker; keep the complete details in the description and structured preview.

## Proposed Flow

The following Mermaid diagram is proposed in this document:

```mermaid
flowchart TD
    Y[Active run violations.yaml] --> L[Existing build_semantic_detail_lookup]
    C[coverage.json rule/component groups] --> G[Current Jira grouping]
    L --> G
    G --> T[Normalize URL details and stable deduplicate]
    T --> P[Persist group semantic_details in preview]
    P --> S[Build Jira summary and description]
    P --> V[Validate exact preview before confirmation]
    V --> J[Create Jira ticket]
    Q[Unique Conforma violation labels] --> R[Discover existing Jira tickets]
    R --> I[Ignore title wording for identity]
    I --> A[Propose append-only semantic-title repair]
    A --> X[Explicit confirmation and verification]
```

## Phase Checklist

| Phase | Status |
|---|---|
| [Phase 1.1 — Centralize the existing semantic lookup](#phase-11--centralize-the-existing-semantic-lookup) | DONE |
| [Phase 1.2 — Add URL filename normalization](#phase-12--add-url-filename-normalization) | DONE |
| [Phase 2.1 — Wire source-YAML details into Jira groups](#phase-21--wire-source-yaml-details-into-jira-groups) | DONE |
| [Phase 2.2 — Align creation summaries and descriptions](#phase-22--align-creation-summaries-and-descriptions) | DONE |
| [Phase 2.3 — Validate persisted and confirmed previews](#phase-23--validate-persisted-and-confirmed-previews) | DONE |
| [Phase 3.1 — Remove title equality from identity matching](#phase-31--remove-title-equality-from-identity-matching) | DONE |
| [Phase 3.2 — Add label-driven append-only title repair](#phase-32--add-label-driven-append-only-title-repair) | DONE |
| [Phase 4.1 — End-to-end artifact validation](#phase-41--end-to-end-artifact-validation) | IN PROGRESS |

## Global Constraints

- Reuse the existing resolution-guide semantic-detail extraction and lookup; do not add a second extractor.
- The active run’s `steps.parse.violations_yaml` is the authoritative source-YAML path; missing or malformed source data is a hard failure, not an empty-detail fallback.
- Preserve the current Jira grouping behavior.
- Search open existing tickets through the existing unique Conforma violation labels, including labels created by older workflow versions; never repair closed tickets.
- Title wording and semantic-detail differences are presentation differences, not Jira identity differences.
- Jira writes remain confirmation-gated, including title repairs.
- Every modified script must retain its conventionally derived owner test and exceed 99% line, branch, and callable coverage.
- Preserve the user’s existing modifications in `scripts/jira_ops.py` and `tests/unit/test_jira_ops.py`.

## Review Focus

- A rule with details differing by component must produce group-specific details rather than a rule-wide aggregate.
- URL details must become filenames consistently in the guide/Jira title path without changing the full detail retained in descriptions.
- Missing source-YAML data must fail deterministically rather than silently producing rule-only titles.
- A legacy ticket found by its unique label must be repairable without making title equality part of identity again.
- A stale or tampered preview must be rejected before any Jira write.

---

### Phase 1.1 — Centralize the Existing Semantic Lookup

**Files:**
- Modify: `skills/conforma-analyze/scripts/parse_violations.py`
- Modify: `scripts/conforma_violation_presentation.py`
- Modify: `scripts/conforma_jira_ticket_ops.py`
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py`
- Modify: `skills/conforma-analyze/scripts/generate_resolution_guide.py`
- Test: `tests/unit/test_conforma_analyze_parse_violations.py`
- Test: `tests/unit/test_conforma_analyze_guide_renderers.py`
- Test: `tests/unit/test_conforma_analyze_generate_resolution_guide.py`
- Test: `tests/unit/test_conforma_violation_presentation.py`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes: `violations.yaml` with `violation_data.violations_by_rule[*].semantic_violations`.
- Produces: one reusable `build_semantic_detail_lookup()` contract mapping `(base_rule, component)` to stable, unique details; the function is moved from `parse_violations.py` to `scripts/conforma_violation_presentation.py`, and parser, guide, and Jira callers import that one implementation. The lookup preserves first appearance order and removes duplicates per `(rule, component)` key.

- [ ] **Step 1: Add failing lookup tests.** Test two components with different details, repeated source details, an unknown component, and a rule with no details. Assert stable ordering and no cross-component leakage.
- [ ] **Step 2: Run the focused parser/guide tests.** Run `uv run pytest tests/unit/test_conforma_analyze_parse_violations.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_violation_presentation.py -q`. Expected: the new contract assertions fail before implementation or expose the exact existing behavior that must be preserved.
- [ ] **Step 3: Make the existing lookup reusable without duplicating extraction.** Move the current `build_semantic_detail_lookup()` implementation to `scripts/conforma_violation_presentation.py`, change it to preserve first-seen order while deduplicating each lookup value, import it from `parse_violations.py`, `guide_renderers.py`, and `generate_resolution_guide.py`, and import it from `conforma_jira_ticket_ops.py`. Keep the parser-generated `semantic_violations` model and delete the duplicate function body from `parse_violations.py`.
- [ ] **Step 4: Run focused tests and strict owner coverage.** Run the focused test command, then `uv run python tests/check_script_coverage.py --min 99 --strict`. Expected: PASS and no modified-script coverage below 99% for lines, branches, or callables.

**Definition of Done:** The guide and Jira workflow have one importable lookup implementation, all new/error branches are tested, and modified scripts exceed the repository’s strict 99% coverage floor.

### Phase 1.2 — Add URL Filename Normalization

**Files:**
- Modify: `scripts/conforma_violation_presentation.py`
- Test: `tests/unit/test_conforma_violation_presentation.py`

**Interfaces:**
- Consumes: raw semantic-detail strings from the existing lookup.
- Produces: deterministic display details; URLs become final path filenames, ordinary values remain unchanged, duplicates are removed without changing first-seen order. Raw details remain available to the description formatter.

- [ ] **Step 1: Add failing normalization tests.** Assert `normalize_semantic_detail("https://registry.npmjs.org/pnpm/-/pnpm-11.22.0.tgz") == "pnpm-11.22.0.tgz"`, `normalize_semantic_detail("https://example.test/a/b/file.tar.xz?sha=abc#part") == "file.tar.xz"`, and `normalize_semantic_detail("05b555b38483c65d") == "05b555b38483c65d"`. Detect only URLs with `http` or `https` schemes and a network location; percent-decode the final path component, strip trailing slashes, and retain the raw value for host-only, pathless, empty, or non-HTTP values. Also cover duplicate details.
- [ ] **Step 2: Run focused presentation tests and verify failure.** Run `uv run pytest tests/unit/test_conforma_violation_presentation.py -q`.
- [ ] **Step 3: Implement URL normalization and separate display/raw formatting.** Use standard URL parsing, strip query/fragment, percent-decode the final non-empty path component, and retain the original detail only when no usable filename exists. Make `format_violation_title()` use normalized details and add a separate raw-detail formatter for Jira descriptions so URL shortening never removes source provenance from the description or structured metadata.
- [ ] **Step 4: Run focused tests and strict coverage.** Run the focused presentation tests and `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** Every title consumer gets the same normalized detail representation, while raw details remain available for complete provenance; all normalization branches exceed 99% coverage.

### Phase 2.1 — Wire Source-YAML Details into Jira Groups

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`_load_context`, `_build_preview`, `prepare_violation_groups`)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

**Interfaces:**
- Consumes: `steps.parse.violations_yaml` from the active run context and the current `coverage.json` group/component data.
- Produces: each current Jira group with explicit `semantic_details` selected by `(rule, group Konflux component)` from the shared lookup; source-YAML load failures are explicit errors.

- [ ] **Step 1: Add failing wiring tests.** Create a temporary run context whose `steps.parse.violations_yaml` points to YAML containing detail `05b555b38483c65d` for component A and another detail for component B. Assert that A receives only the first detail, B only the second, and missing source YAML raises a deterministic error rather than producing `[]`.
- [ ] **Step 2: Run focused tests and verify failure.** Run `uv run pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_violations_coverage.py -q`.
- [ ] **Step 3: Implement the exact source-YAML handoff.** Add `_load_semantic_detail_lookup(run_dir)` to `conforma_jira_ticket_ops.py`; it reads `conforma_context_ops.get(run_dir, "steps.parse.violations_yaml", None)`, resolves a relative path beneath `run_dir`, accepts an absolute path only when it resolves beneath `run_dir`, requires a mapping root with `violation_data.violations_by_rule`, fails on missing/unreadable/malformed data, and returns the shared lookup plus the source-file SHA-256. In `prepare_violation_groups()`, add `semantic_details_for_group(rule, group_components, lookup)` and select details for each group’s actual components; persist raw `semantic_details` and normalized title details. Do not use rule-wide `coverage.json.semantic_details` as the Jira title source.
- [ ] **Step 4: Run focused tests and strict coverage.** Run the focused tests and `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** Jira receives exactly the same component-specific semantic details as the resolution guide’s existing lookup, with hard failure on unavailable source data and full owner coverage.

### Phase 2.2 — Align Creation Summaries and Descriptions

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`build_ticket_summary_metadata`, `build_ticket_description`, `build_create_fields`, `build_prefill_url`, `_prepare_creation_group`)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Test: `tests/unit/test_conforma_analyze_guide_renderers.py`

- [ ] **Step 1: Add failing cross-path title tests.** Assert target titles include `rpm_signature.allowed (05b555b38483c65d)`, `sbom_spdx.allowed_package_sources (pnpm-11.22.0.tgz)`, and `tasks.successful_pipeline_tasks (fips-check)` with their actual components. Assert the guide’s displayed violation title and Jira’s violation-title portion are identical for the same group.
- [ ] **Step 2: Define and test deterministic long-title compaction.** For normalized details that still exceed 255 characters, retain the rule, complete details in first-seen order while they fit, and append `; +N details` for omitted details. Compact components with the existing `(+N components)` suffix. If the rule itself leaves no room for a complete detail, retain the rule and use `; +N details`; never silently omit the fact that details exist. Assert exact output strings and `summary_compacted` metadata.
- [ ] **Step 3: Implement the shared summary/description path.** Change `_prepare_creation_group()` to accept the group’s raw `semantic_details` explicitly and pass that argument to `build_ticket_description()`, `build_ticket_summary_metadata()`, `build_prefill_url()`, `create_violation_ticket_with_retries()`, and the `creation` record. Use normalized filename details only in the summary/title formatter; use the raw-detail formatter for the Jira description and persist both raw and normalized values.
- [ ] **Step 4: Run focused tests and strict coverage.** Run `uv run pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_conforma_analyze_guide_renderers.py -q`, then `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** Normal titles match the guide exactly; URL titles use filenames; long titles have specified exact compaction; descriptions and structured records preserve raw details; all modified scripts exceed 99% coverage.

### Phase 2.3 — Validate Persisted and Confirmed Previews

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`_preview_fingerprint`, `validate_jira_creation_preview`, `_apply_preview`)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

- [ ] **Step 1: Add failing preview lifecycle tests.** Assert semantic details survive the proposal, preview fingerprint, persisted context, `validate_jira_creation_preview()`, `_apply_preview()`, `create_violation_ticket_with_retries()`, final Jira description, and final result. Change only the semantic detail and assert stale-preview validation rejects the old preview.
- [ ] **Step 2: Implement lifecycle preservation.** Include raw and normalized semantic identity plus the source-YAML SHA-256 in the existing fingerprinted payload. Extend `validate_jira_creation_preview()` to reload and hash the same `steps.parse.violations_yaml` file and reject missing, malformed, changed, or out-of-run source input before any write. Preserve the confirmation gate and fail closed on missing or mismatched fields.
- [ ] **Step 3: Run lifecycle tests and strict coverage.** Run `uv run pytest tests/unit/test_conforma_jira_ticket_ops.py -q` and `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** No confirmed Jira write can consume a preview whose semantic identity differs from the current source run, and every lifecycle branch is covered above 99%.

### Phase 3.1 — Remove Title Equality from Identity Matching

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (`is_managed_conforma_ticket`, `match_violation_to_tickets`, and relevant candidate classification)
- Modify: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md`
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`

- [ ] **Step 1: Add failing identity tests.** A ticket found through the canonical unique violation label must remain a matching candidate when its title lacks the semantic detail. A title with the detail, a legacy prefix, and unrelated title wording must be presentation variants. Wrong label/rule/component evidence must not match merely because title text looks similar.
- [ ] **Step 2: Implement structured identity matching.** Remove exact summary equality from the hard identity gate for this title-alignment change. Treat the existing unique Conforma violation label plus the current rule/component/release evidence as the identity authority; keep the current label/evidence checks and use title text only as supporting evidence. Do not expand this plan into the separate broader hard-field-repair TODO for security, priority, Target Version, or Jira-component governance.
- [ ] **Step 3: Run identity tests and strict coverage.** Run `uv run pytest tests/unit/test_conforma_jira_ticket_ops.py -q` and `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** Existing legacy tickets suppress duplicate creation based on structured/label identity without requiring semantic title text, with every identity branch covered above 99%.

### Phase 3.2 — Add Label-Driven Append-Only Title Repair

**Files:**
- Modify: `scripts/conforma_jira_ticket_ops.py` (new deterministic repair preview/apply entry point integrated with existing `repair` workflow)
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`
- Modify: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md`

- [ ] **Step 1: Define the repair result contract in failing tests.** Discovery must use existing unique Conforma violation labels, filter to open tickets, and retain ticket key, current summary, desired summary, raw details, normalized details, and reason. Test a legacy ticket such as `RHAI-6497`, an already-correct ticket, unrelated title text, a closed ticket that is explicitly skipped, ambiguous open candidates, and Jira retrieval/update failure.
- [ ] **Step 2: Add a persisted read-only repair preview.** Add `plan_semantic_title_repairs()` and `apply_semantic_title_repairs()` as a dedicated `repair-conforma-titles` command, leaving the existing `repair` label/priority/component workflow unchanged. The dry run filters discovered tickets with `is_open()`, writes `jira_title_repair.json` through `conforma_context_ops.update_step(run_dir, "jira_title_repair", ...)`, and persists `preview_id`, source-YAML SHA-256, label discovery identity, current summaries, desired summaries, and proposed actions. The apply command requires the persisted `preview_id`, reloads and validates the source digest and preview fingerprint, and its `--help` output states the open-ticket-only scope.
- [ ] **Step 3: Add append-only application and verification.** Update only the missing semantic-detail presentation portion, preserving unrelated title text. Re-fetch each updated ticket and verify the desired semantic detail is present. Report failures explicitly and never treat unavailable Jira responses as success; closed tickets remain skipped and untouched.
- [ ] **Step 4: Run repair tests and strict coverage.** Run `uv run pytest tests/unit/test_conforma_jira_ticket_ops.py -q` and `uv run python tests/check_script_coverage.py --min 99 --strict`.

**Definition of Done:** Open tickets found through unique Conforma labels can be safely previewed and, after confirmation, repaired append-only with verified results; closed tickets are never mutated; duplicate suppression no longer depends on title equality; all new branches exceed 99% coverage.

### Phase 4.1 — End-to-End Artifact Validation

**Files:**
- Modify: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md` (validation record)
- Modify: `skills/conforma-analyze/todo/README.md` and `skills/conforma-analyze/done/README.md` only when the TODO is confirmed complete

- [ ] **Step 1: Run all affected unit tests.** Run `uv run pytest tests/unit/test_conforma_analyze_parse_violations.py tests/unit/test_conforma_analyze_guide_renderers.py tests/unit/test_conforma_analyze_generate_resolution_guide.py tests/unit/test_conforma_analyze_violations_coverage.py tests/unit/test_conforma_violation_presentation.py tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py -q`.
- [ ] **Step 2: Run the complete default suite and strict coverage.** Run `uv run pytest` and `uv run python tests/check_script_coverage.py --min 99 --strict`.
- [ ] **Step 3: Validate representative real artifacts read-only.** Use `/home/wznoinsk/.conforma/20261007T080930Z/conforma-todo-and-done.md` and its active-run inputs to verify `05b555b38483c65d`, `pnpm-11.22.0.tgz`, archive filenames from long `sbom_spdx.allowed_package_sources` details, and rule-only `hermetic_task.hermetic`. Compare guide title, Jira dry-run title, pre-filled URL summary, description, and structured preview.
- [ ] **Step 4: Run label-driven repair preview read-only.** Confirm open tickets discovered by unique labels produce proposed repairs, while closed tickets are reported as skipped without mutation. Apply only after explicit user confirmation.
- [ ] **Step 5: Record validation and wait for user confirmation before archiving.** Record exact commands, results, coverage, preview output, and live Jira limitations. Keep the TODO record in `todo/` until user confirmation; only then move it to `done/` and update the done index.

**Definition of Done:** The full suite and strict coverage pass; real guide/Jira previews agree for short, URL, multiple, and absent details; label-driven legacy repair is confirmed safe; durable TODO records contain the validation handover.

### Current validation handover

- `python3 -m pytest -q`: **4486 passed, 5 skipped**.
- `python3 tests/check_script_coverage.py --strict`: **PASS** for every discovered script.
- Read-only artifact validation against `/home/wznoinsk/.conforma/20261007T080930Z` confirms `rpm_signature.allowed` produces `05b555b38483c65d` in the Jira title and `hermetic_task.hermetic` remains rule-only when no semantic detail exists.
- `repair-conforma-titles --dry-run` is implemented and confirmation-gated, but live preview validation is pending an active run with `coverage.json`; the active `/home/wznoinsk/.conforma/20261012T122149Z` run is incomplete and stops deterministically before Jira discovery.
