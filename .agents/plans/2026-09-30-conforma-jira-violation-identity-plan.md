# Conforma Jira Violation Identity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use the repository's task-by-task execution and review workflow to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align Conforma Jira ticket grouping, stable labels, Target Version resolution, component ownership, two-pass discovery, and exact-version reopening.

**Architecture:** A violation is grouped by mapped Jira component when a mapping exists; otherwise each Konflux component forms its own group. Each group gets one stable label, `conforma-violation-<normalized-rule>-<normalized-owner-component>`, where the owner component is the mapped Jira component or the version-stripped Konflux component fallback. Every created or adopted Conforma violation ticket appends `DevOps` to Jira components without deleting or replacing existing values. Jira discovery preserves all current C14 passes and adds an exact-label pass; a closed ticket is reopened only when its canonical label and resolved `Target Version` match exactly.

**Tech Stack:** Python 3.11, Jira Python client wrappers, existing Conforma context and catalog helpers, JSON/YAML run artifacts, Markdown workflow instructions, pytest, `coverage.py --branch`, repository callable-coverage checks, and Ruff.

**Spec:** Approved design decisions in the conversation on 2026-09-30 and 2026-10-01; tracked by [`skills/conforma-analyze/todo/conforma-jira-violation-identity.md`](../../skills/conforma-analyze/todo/conforma-jira-violation-identity.md).

## Context and problem statement

The current implementation combines all unmapped components into one `Unmapped`
group, creates release-scoped labels per Konflux component, and treats closed
matches as prior context. It also has useful C14 candidate passes that must be
preserved. The new identity must keep mapped ownership grouping, split every
unmapped component, populate `Target Version` for remediation work, and retain
text-based discovery without allowing text-only evidence to reopen a ticket.

## Proposed flow

```mermaid
flowchart TD
    report[Conforma report + context release] --> catalog[Load catalog]
    catalog --> mapped[Group mapped components by Jira component]
    catalog --> fallback[One group per unmapped Konflux component]
    mapped --> identity[Canonical label + append DevOps]
    fallback --> identity
    identity --> version[Resolve Jira Target Version dynamically]
    version --> exact[Exact canonical-label pass]
    exact --> c14[Existing C14 discovery passes]
    c14 --> match[Match label + Target Version + evidence]
    match --> preview[Preview create, reopen, and additive repair]
    preview --> confirm{Explicit confirmation}
    confirm -->|No| pending[Persist pending result]
    confirm -->|Yes| writes[Append-only writes and verified transitions]
    writes --> output[Persist Jira and guide results]
```

*The diagram is proposed in this document.*

## Global Constraints

- `conforma` and `conforma-violation` remain on Conforma Jira tickets.
- Do not include the release in the canonical violation label; a returning violation must find and reuse the same Jira ticket across releases.
- Jira-component mapping determines grouping only when it exists; every unmapped Konflux component is its own group and ticket.
- Use the existing version-stripping convention for an unmapped Konflux-component label identity; never use `Unmapped` as the owner token.
- Exact canonical labels are authoritative; text-field matching remains a supplementary second pass for historical and manually created tickets.
- A closed ticket is reopened only when its canonical label and resolved `Target Version` match exactly.
- Ambiguous evidence matches are reported as related candidates and never silently treated as authoritative matches.
- Label updates remain additive and must preserve unrelated and legacy labels.
- Append `DevOps` to the Jira components of every created or adopted Conforma violation ticket; preserve every existing component value.
- Populate Jira `Target Version` (`customfield_10855`) for created tickets; do not populate `Affected Version` as the remediation target.
- Resolve Jira versions dynamically, recognizing equivalent forms such as `rhoai-3.5` and `3.5 GA RHOAI Release`, and write only the numeric-starting Jira version notation.
- All Jira writes, including reopening and label repair, require the existing explicit confirmation boundary.
- Missing Jira authentication, discovery errors, and write errors remain explicit; no empty result may be presented as successful discovery.
- Every added or modified script must have its canonical owner test and exceed 99% line, branch, and callable coverage.
- No executable coverage pragmas may exclude otherwise measurable code.
- No live Jira write is permitted during validation; use mocks and read-only discovery unless the user separately approves a live action.

## Phase checklist

| Phase and step | Status |
|---|---|
| [Phase 0.1 — Baseline and repository review](#phase-01--baseline-and-repository-review) | READY |
| [Phase 1.1 — Grouping and canonical identity](#phase-11--grouping-and-canonical-identity) | READY |
| [Phase 1.2 — Jira Target Version resolution](#phase-12--jira-target-version-resolution) | READY |
| [Phase 2.1 — Exact-label and C14 discovery union](#phase-21--exact-label-and-c14-discovery-union) | READY |
| [Phase 2.2 — Exact-version matching and append-only writes](#phase-22--exact-version-matching-and-append-only-writes) | READY |
| [Phase 3.1 — Preview, reopen, and renderer integration](#phase-31--preview-reopen-and-renderer-integration) | READY |
| [Phase 3.2 — Workflow and durable records](#phase-32--workflow-and-durable-records) | READY |
| [Phase 4.1 — Full validation and handover](#phase-41--full-validation-and-handover) | READY |

## Review Focus

1. Two Konflux components mapped to the same Jira component must share one ticket and one Jira-component identity label; test this in Phase 1.1.
2. Two unmapped Konflux components must produce two separate groups and tickets; test this in Phase 1.1.
3. A closed exact-label plus exact-Target-Version match must be reopened, not duplicated; test this in Phase 2.2.
4. A historical ticket found only through rule/component/release text must remain discoverable without outranking an exact-label match; test this in Phase 2.1.
5. A text candidate mentioning multiple unmapped components must not be silently reused for multiple new component tickets; test this ambiguity in Phase 2.1.

## File Map

- Modify: `scripts/conforma_jira_ticket_ops.py` — canonical label generation, component grouping, two-pass discovery, matching precedence, Jira create payloads, reopening, and deterministic result metadata.
- Modify: `scripts/conforma_jira_ops.py` — preserve C14 candidate-pass metadata and coverage-adapter behavior.
- Modify: `scripts/jira_ops.py` — only if the existing transition primitive cannot return a structured, verifiable reopen result.
- Modify: `skills/conforma-analyze/scripts/guide_renderers.py` — render created, reopened, related, and ambiguous Jira outcomes correctly.
- Modify: `skills/conforma-analyze/workflows/full-analysis.md` — document preview, confirmation, reopening, and exact-label-first discovery behavior.
- Modify: `skills/conforma-analyze/SKILL.md` — document the stable ticket identity and reopening semantics if the current skill contract describes the old grouping.
- Create: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md` — active work record and phase handovers.
- Modify: `skills/conforma-analyze/todo/README.md` — index the active work record.
- Test: `tests/unit/test_conforma_jira_ticket_ops.py` — pure label/grouping tests, discovery query tests, matching precedence, migration cases, and create/reopen behavior.
- Test: `tests/unit/test_conforma_jira_ops.py` — C14 pass preservation and candidate metadata.
- Test: `tests/unit/test_jira_ops.py` — only if `jira_ops.py` changes for transition verification.
- Test: the canonical owner test for `skills/conforma-analyze/scripts/guide_renderers.py` — Jira outcome rendering.
- Test: `tests/unit/test_conforma_analyze_workflow_contract.py` — workflow confirmation and command contract assertions.

## Data and Interface Contract

The canonical label function must have one source of truth:

```python
def build_violation_label(rule: str, owner_component: str) -> str:
    """Return conforma-violation-<rule>-<owner-component>."""
```

The owner component is selected deterministically:

```python
owner_component = jira_component if jira_component else konflux_component
```

The Target Version resolver fetches available versions from the creation
project. It compares normalized product/release forms, accepts exact canonical
equality first, and accepts fuzzy matching only when one candidate remains.
No match or more than one fuzzy match is an explicit failure. The value written
to Jira must begin with a number, for example `3.5 GA` or `3.6 EA2`.

Each prepared group must expose:

```python
{
    "group_id": str,
    "rule": str,
    "jira_component": str | None,
    "konflux_components": list[str],
    "owner_component": str,
    "unique_labels": [str],
    "jira_components_to_set": list[str],  # DevOps first, mapped owner second
}
```

The group invariants are:

- mapped components with the same Jira component share a group;
- mapped components with different Jira components use different groups;
- each unmapped component has its own group;
- an unmapped group contains exactly one Konflux component;
- `jira_components_to_set` appends `DevOps` and the mapped owner without removing existing values;
- one group produces at most one Jira ticket.

Discovery metadata must identify the matching source for every candidate:

```python
{
    "match_sources": list[str],
    "matched_labels": list[str],
    "target_version_evidence": list[dict],
    "component_evidence": list[dict],
    "classification": "confirmed_conforma_violation" | "possible_conforma_related" | "ambiguous",
}
```

## Phase 0.1 — Baseline and repository review

**Files:**

- Read: `AGENTS.md`, `ARCHITECTURE.md`, `CONTRIBUTING.md`, this plan, C13, and the current Jira workflow.
- Inspect: `scripts/conforma_jira_ticket_ops.py`, `scripts/conforma_jira_ops.py`, `scripts/jira_ops.py`, and their owner tests.
- Modify: none.

**Interfaces:**

- Consumes: the current dirty worktree and existing Jira discovery/creation behavior.
- Produces: a recorded baseline and confirmed ownership boundaries for Phases 1.1–3.2.

- [ ] **Step 1: Capture repository state without changing files.**

  ```bash
  git status --short
  git diff --stat
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [ ] **Step 2: Run the strict script coverage gate and record pre-existing failures.**

  ```bash
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

- [ ] **Step 3: Confirm current behavior from code and tests.**

  Record that `group_components_by_jira()` currently combines every unmapped component under one `None` key, current unique labels include the release and are generated per Konflux component, closed tickets currently become `prior_issues`, and text-based rule/component/release matching already exists.

- [ ] **Step 4: Record the field and live-search handover.**

  Record that `Target Version` is `customfield_10855`, `Affected Version` is
  the read-only `versions` field, and the prior read-only Jira search was
  interrupted after 90 seconds with no output and exit code `130`. Do not
  treat that inventory as completed.

- [ ] **Step 5: Commit the baseline TODO/handover update.**

  Commit only the TODO/index/handover documentation for this phase; do not
  include implementation code.

**Definition of Done:** The baseline commands and exact pre-existing failures are recorded in the phase handover; no unrelated worktree file is assigned to this plan.

## Phase 1.1 — Grouping and canonical identity

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`.
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`.

**Interfaces:**

- Consumes: `component_catalog_ops.resolve_jira_components()` and current violation group preparation.
- Produces: `build_violation_label(rule, owner_component)`, revised `group_components_by_jira()`, and prepared groups with one canonical label.

- [ ] **Step 1: Add failing pure tests for canonical label normalization.**

  Cover lower-casing, punctuation/whitespace replacement, version-like component names, deterministic unknown handling, no release token, and the exact expected labels:

  ```python
  assert build_violation_label(
      "hermetic_task.hermetic", "Model Registry"
  ) == "conforma-violation-hermetic-task-hermetic-model-registry"
  ```

- [ ] **Step 2: Add failing grouping tests.**

  Assert that two components mapped to `Model Registry` produce one group containing both Konflux components; two components mapped to different Jira components produce two groups; and two unmapped components produce two separate groups, each with one Konflux component and no Jira component.

- [ ] **Step 3: Add failing prepared-group and append-only payload tests.**

  Assert that a mapped group gets one Jira-component label, an unmapped group gets one Konflux-component label, `DevOps` is added alongside a mapped Jira component or alone for an unmapped group, and the ticket summary/description still list the group’s Konflux components.

- [ ] **Step 4: Run the focused tests and verify the new contract fails.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  ```

- [ ] **Step 5: Implement the smallest grouping change.**

  Keep mapped grouping keyed by Jira component. For an unresolved mapping, use the Konflux component itself as the grouping key rather than the shared `None` key. Preserve deterministic input order. Do not create an `Unmapped` owner token.

- [ ] **Step 6: Implement the canonical label helper and use it at every creation/reconciliation site.**

  Remove release from the new label signature and payload generation. Generate one label from each prepared group’s `owner_component`; do not generate one label per Konflux component inside a mapped multi-component group.

- [ ] **Step 7: Make all component changes append-only.**

  Fetch existing Jira components before an adoption or repair, union `DevOps`
  and the mapped owner component, and set the union without removing or
  replacing any existing value. Verify the complete post-write set.

- [ ] **Step 8: Run focused tests, Ruff, and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Grouping and ticket creation share the same owner boundary; unmapped components are never combined; canonical labels are stable across releases and match the ticket group exactly.

## Phase 1.2 — Jira Target Version resolution

**Files:** `scripts/conforma_jira_ticket_ops.py`, `scripts/jira_ops.py` only if required, and their owner tests.

- [ ] **Step 1: Add failing tests for dynamic version resolution.**

  Cover exact canonical matching, equivalent `rhoai-3.5` and `3.5 GA RHOAI
  Release` matching, numeric-starting output, no-match failure, and ambiguous
  fuzzy-match failure.

- [ ] **Step 2: Fetch available Jira versions dynamically.**

  Query the creation project’s available versions; do not hardcode release
  names. Normalize product prefix, case, separators, and stage wording only
  for comparison. Preserve the original Jira version name for evidence.

- [ ] **Step 3: Implement fail-closed selection.**

  Prefer exact canonical equality. Accept fuzzy matching only when one
  candidate remains. Require the selected Jira name to begin with a number and
  use that value for `Target Version`. Do not populate `Affected Version`.

- [ ] **Step 4: Run focused tests, Ruff, and strict coverage; commit the phase.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Created tickets receive a deterministically resolved numeric-starting Target Version; no affected-version value is written; no-match and ambiguous-match paths fail explicitly; modified scripts exceed 99% line, branch, and callable coverage.

## Phase 2.1 — Exact-label and C14 discovery union

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`.
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`.

**Interfaces:**

- Consumes: prepared violation groups from Phase 1.1, resolved Target Version from Phase 1.2, all current C14 candidate passes, and existing matching helpers.
- Produces: deterministic candidate records retaining all `match_sources`, exact labels, version evidence, component evidence, and classification.

- [ ] **Step 1: Add failing exact-label query tests.**

  Assert that discovery builds exact-label clauses for both forms where applicable:

  - the mapped Jira-component label;
  - each Konflux-component label in the mapped group, to find older tickets created under the previous per-Konflux labeling model;
  - the Konflux-component label for an unmapped single-component group.

  Assert that exact-label clauses are combined with the existing project scope and generic Conforma labels without dropping closed tickets. Preserve the generic-label, rule-label, rule-text, component-version, and direct Jira-reference C14 passes.

- [ ] **Step 2: Add failing two-pass precedence tests.**

  Cover:

  - exact label match wins over a text-only candidate;
  - text-only rule + component + matching release remains discoverable;
  - old/manual tickets with no unique label remain visible;
  - a text candidate matching multiple unmapped components is marked ambiguous and is not reused for multiple groups;
  - exact matches and text candidates are deduplicated by Jira key;
  - extra text candidates are retained as related context rather than silently discarded.

- [ ] **Step 3: Run focused tests to verify failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  ```

- [ ] **Step 4: Implement exact-label discovery as the first pass.**

  Query the canonical labels for the current violation groups and collect all statuses. Record exact-label candidates with `match_source="exact_label"` and `confidence="authoritative"`.

- [ ] **Step 5: Preserve the current evidence-based search as the second pass.**

  Retain rule matching, component overlap, and product-version/release evidence. Run it after exact-label discovery, merge by Jira key, and record `match_source="text_evidence"` only when deterministic evidence confirms the candidate. Record `ambiguous_text_evidence` candidates separately when multiple component identities or insufficient release evidence prevent safe reuse.

- [ ] **Step 6: Fail closed on retrieval and mapping failures.**

  A catalog failure, Jira field-mapping failure, incomplete pagination, or
  failed candidate pass must remain an explicit error; it must never become an
  empty candidate set.

- [ ] **Step 7: Update matching precedence without deleting historical discovery.**

  Match in this order: authoritative exact label plus Target Version, confirmed text evidence, ambiguous related candidate. Open authoritative matches suppress creation; closed candidates are reopen-eligible only when both exact values match. Ambiguous candidates do not suppress creation but must appear in the output for review.

- [ ] **Step 8: Run focused tests, Ruff, and strict coverage; commit the phase.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** Both discovery passes are deterministic, exact labels have precedence, historical/manual tickets remain discoverable, and ambiguous candidates cannot silently cause cross-component ticket reuse.

## Phase 2.2 — Exact-version matching and append-only writes

**Files:**

- Modify: `scripts/conforma_jira_ticket_ops.py`.
- Modify: `scripts/jira_ops.py` only if transition verification is not already sufficient.
- Test: `tests/unit/test_conforma_jira_ticket_ops.py`.
- Test: `tests/unit/test_jira_ops.py` only if `jira_ops.py` changes.

**Interfaces:**

- Consumes: Phase 2.1 candidates, resolved Target Version, existing Jira transition primitives, and the standard preview/confirmation state.
- Produces: deterministic create/reopen/repair proposals and verified outcomes in the Jira sync result.

- [ ] **Step 1: Add failing reopen-plan tests.**

  Assert that a closed exact-label plus exact-Target-Version match produces a `reopen` action, does not produce a create action, preserves its key and canonical label, and records the prior status. Assert that label-only, version-only, and text-only matches do not reopen.

- [ ] **Step 2: Add failing safety tests.**

  Cover already-open exact matches, ambiguous closed candidates, missing transition permissions, failed transitions, and post-transition verification. Assert that no duplicate create request is made in any closed-match path.

- [ ] **Step 3: Run the focused tests to verify failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py -q
  ```

- [ ] **Step 4: Add a deterministic reopen operation.**

  Use the existing `jira_ops` transition capability, select the configured reopen transition deterministically, and verify the resulting status with `get_issue()`. Return structured fields including `key`, `previous_status`, `status`, `transition`, `verified`, and sanitized `error` when applicable.

- [ ] **Step 5: Integrate reopen actions into the existing preview and confirmation gate.**

  Show proposed reopens, creations, and label/component repairs before asking for confirmation. On confirmation, process exact-label plus exact-Target-Version reopen actions before any create for the same group. Persist per-group outcomes so an interrupted run can reconcile without repeating a successful transition.

- [ ] **Step 6: Add additive canonical-label repair after match adoption.**

  When an old/manual ticket is adopted and lacks the canonical label or `DevOps`, propose adding them in the same confirmed write phase. Preserve all existing labels and components, including release-scoped legacy values.

- [ ] **Step 7: Run focused tests and strict coverage.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_jira_ticket_ops.py tests/unit/test_jira_ops.py -q
  python3 tests/check_script_coverage.py --min 99 --strict
  ```

**Definition of Done:** A returning violation reopens its existing ticket, no duplicate is created, old tickets can be adopted safely, and all reopen/label writes remain behind explicit confirmation.

## Phase 3.1 — Preview, reopen, and renderer integration

**Files:** `scripts/conforma_jira_ticket_ops.py`, `skills/conforma-analyze/scripts/guide_renderers.py`, and their owner tests.

- [ ] Add failing tests for create-only, reopen-only, label-repair-only, and mixed previews.
- [ ] Add `proposed_reopens` and `proposed_label_repairs` to preview, question, fingerprint, progress, final result, and guide metadata contracts.
- [ ] Render reopened tickets as active Jira work, not prior issues; render text-only related and ambiguous candidates separately.
- [ ] Show `DevOps` and canonical-label repairs before confirmation and never write them before confirmation.
- [ ] Run renderer, Jira, Ruff, and strict coverage tests; commit the phase and record its handover.

**Definition of Done:** All create/reopen/repair combinations are previewed, confirmed, persisted, rendered, and verified deterministically; no reopened ticket is presented as historical context; modified scripts exceed 99% line, branch, and callable coverage.

## Phase 3.2 — Workflow and durable records

**Files:**

- Modify: `skills/conforma-analyze/workflows/full-analysis.md`.
- Modify: `skills/conforma-analyze/SKILL.md` if its contract mentions the old behavior.
- Test: `tests/unit/test_conforma_analyze_workflow_contract.py`.
- Update after implementation: `skills/conforma-analyze/todo/conforma-jira-violation-identity.md`; move it to `done/` only after user confirmation.

**Interfaces:**

- Consumes: the finalized script output and confirmation state from Tasks 2–4.
- Produces: tool-agnostic deterministic workflow instructions and a durable validation record.

- [ ] **Step 1: Add failing workflow-contract assertions.**

  Assert that the workflow describes canonical labels without release tokens, mapped grouping, per-unmapped-component grouping, dynamic Target Version resolution, exact-label-first discovery, retained C14 fallback, exact label/version reopening, append-only DevOps updates, and confirmation before every Jira write.

- [ ] **Step 2: Run the workflow tests to verify failure.**

  ```bash
  python3 -m pytest tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [ ] **Step 3: Update workflow instructions.**

  Document the exact emitted command/output contract. State that the second evidence pass is intentionally retained for historical/manual tickets, but ambiguous candidates are reported rather than silently reused. State that only exact label plus Target Version matches are reopened after confirmation.

- [ ] **Step 4: Update skill documentation and the new TODO completion record.**

  Keep the skill README short. Put operational matching details in the workflow. Record the final label format, grouping rules, Target Version resolution, two-pass discovery, exact reopen behavior, append-only DevOps handling, tests, and validation commands in the new TODO record. Do not mark it complete until implementation and user confirmation are complete.

- [ ] **Step 5: Run documentation and focused validation.**

  ```bash
  python3 tests/check_workflow_determinism.py
  python3 tests/check_path_references.py
  python3 -m pytest tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

**Definition of Done:** Workflow instructions and durable records describe the implemented behavior exactly, with no manual interpretation required for label selection, grouping, matching, or reopening.

## Phase 4.1 — Full validation and handover

**Files:**

- Test: all affected owner tests and repository validation checks.
- Modify: only files identified by failing validation, preserving unrelated worktree changes.

- [ ] **Step 1: Run all focused tests.**

  ```bash
  python3 -m pytest \
    tests/unit/test_conforma_jira_ticket_ops.py \
    tests/unit/test_jira_ops.py \
    tests/unit/test_conforma_analyze_workflow_contract.py -q
  ```

- [ ] **Step 2: Run the complete default test suite.**

  ```bash
  python3 -m pytest
  ```

- [ ] **Step 3: Run strict per-script coverage and repository checks.**

  ```bash
  python3 tests/check_script_coverage.py --min 99 --strict
  python3 tests/check_workflow_determinism.py
  python3 tests/check_path_references.py
  python3 tests/check_no_internal_refs.py
  python3 tests/check_no_secrets_in_examples.py
  python3 tests/check_no_dotwork_paths.py
  ruff check scripts/conforma_jira_ticket_ops.py scripts/conforma_jira_ops.py scripts/jira_ops.py
  git diff --check
  ```

- [ ] **Step 4: Review the final diff against this plan.**

  Verify that no code path still combines multiple unmapped components, no canonical label includes a release, Target Version is resolved dynamically, exact label/version and text-evidence sources remain distinguishable, closed mismatches cannot reopen, DevOps and existing component values are preserved, and no Jira write occurs before confirmation.

- [ ] **Step 5: Prepare the handover.**

  Report files changed, tests run, coverage results, workflow checks, any pre-existing failures, and remaining live-environment risks in the TODO handover. Do not run a live write or publish changes without explicit confirmation.

## Self-Review Record

- Spec coverage: grouping, canonical labels, dual discovery, ambiguity handling, reopening, additive migration, confirmation gates, documentation, and validation each have an owning task.
- Placeholder scan: no unfinished markers or unspecified implementation step is required by this plan.
- Interface consistency: `build_violation_label(rule, owner_component)` and prepared-group `owner_component` are defined before their consumers; discovery metadata and reopen result fields are defined before workflow integration.
- Review focus coverage: all five high-risk inputs have explicit tests in Tasks 2–4.
