# Show Conforma-violation Jira tickets in context confirmation — Implementation Plan

> **For agentic workers:** Execute this plan task-by-task. Keep this document
> in `todo/` until implementation, strict validation, handover, and the user's
> explicit completion confirmation are complete. Do not move it to `done/` only
> because tests pass.

**Goal:** Add a release-specific Jira JQL link named **conforma-violation JIRAs
for this release** to the context-confirmation and final resolution-guide
metadata table, with both tables generated from one shared implementation.

The context-confirmation code-freeze row must also always contain an explicit
clickable link to the `rhai-release-data.yaml` source, for both known and
unknown code-freeze dates.

**Architecture:** Move the context-confirmation table contract and Markdown
table rendering into one shared deterministic module; callers retain ownership
of surrounding headings, source metadata, provenance, and guide-only values.
The release resolver will obtain the canonical Jira Target Version through the
existing live Jira version-resolution behavior, persist a structured
`resolve.confirmation` object in the active `context.yaml`, and render the
table from that object. The resolution-guide renderer will consume the same
structured object instead of maintaining a fallback copy of the table.

**Tech Stack:** Python, `urllib.parse`, existing Jira client primitives,
`context.yaml`, pytest, coverage.py with branch coverage, and the repository
Conforma wrapper.

**Jira:** [RHAIENG-7627 — Show released versions by default in ORG Pulse](https://redhat.atlassian.net/browse/RHAIENG-7627)

## Checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Map the existing table paths and contracts](#phase-11--map-the-existing-table-paths-and-contracts) | NOT STARTED |
| [Phase 1.2 — Add failing tests for one-table ownership](#phase-12--add-failing-tests-for-one-table-ownership) | NOT STARTED |
| [Phase 1.3 — Define the shared table data and URL interfaces](#phase-13--define-the-shared-table-data-and-url-interfaces) | NOT STARTED |
| [Phase 2.1 — Implement canonical Target Version resolution reuse](#phase-21--implement-canonical-target-version-resolution-reuse) | NOT STARTED |
| [Phase 2.2 — Implement the release-specific Jira JQL builder](#phase-22--implement-the-release-specific-jira-jql-builder) | NOT STARTED |
| [Phase 2.3 — Persist and validate Target Version context](#phase-23--persist-and-validate-target-version-context) | NOT STARTED |
| [Phase 3.1 — Centralize context-confirmation table rendering](#phase-31--centralize-context-confirmation-table-rendering) | NOT STARTED |
| [Phase 3.2 — Make the resolution guide consume the shared table](#phase-32--make-the-resolution-guide-consume-the-shared-table) | NOT STARTED |
| [Phase 3.3 — Add the Jira row to both user-visible tables](#phase-33--add-the-jira-row-to-both-user-visible-tables) | NOT STARTED |
| [Phase 4.1 — Validate all success and failure paths](#phase-41--validate-all-success-and-failure-paths) | NOT STARTED |
| [Phase 4.2 — Complete handover and request confirmation](#phase-42--complete-handover-and-request-confirmation) | NOT STARTED |

## Context and problem

The initial context confirmation is assembled by
`scripts/resolve_release_context.py`. The final resolution-guide metadata is
normally based on its persisted `confirmation_display`, but
`skills/conforma-analyze/scripts/guide_renderers.py` also contains fallback
metadata-table construction and row mutation. This means the two user-visible
tables can diverge when the confirmation display is empty or lacks a newer row.
`generate_resolution_guide.py` and `present_conforma_output.py` are additional
adapters and validators of this persisted display and must be included in the
contract change.

The new row needs the canonical Jira Target Version display value, for example
`3.6 GA RHOAI RELEASE`, rather than the Conforma branch name
`rhoai-3.6`. The existing Target Version resolver queries the live Jira version
list and rejects missing, ambiguous, or unverified matches. That behavior must
be reused, not duplicated or replaced with a hardcoded release list.

The resulting JQL must remain tenant-wide as requested. The exact product
Target Version clause limits the result set to the relevant release:

```text
labels in (conforma-violation) and
"Target Version[Version Picker (multiple versions)]" = "3.6 GA RHOAI RELEASE"
```

The saved Jira filter `118431` remains part of the URL. For the example Target
Version, the expected clickable URL is:

[Jira search for Conforma-violation tickets for 3.6 GA RHOAI RELEASE](https://redhat.atlassian.net/issues?filter=118431&jql=labels%20in%20%28conforma-violation%29%20and%20%22Target%20Version%5BVersion%20Picker%20%28multiple%20versions%29%5D%22%20%3D%20%223.6%20GA%20RHOAI%20RELEASE%22)

The following diagram is proposed in this document:

```mermaid
flowchart TD
    query[Release query] --> resolve[resolve_release_context.py]
    resolve --> release[Canonical Conforma release branch]
    release --> jira[Shared Jira Target Version resolver]
    jira --> context[Persist target_version in context.yaml]
    context --> model[Shared confirmation table model]
    model --> jql[Build tenant-wide Jira JQL URL]
    jql --> table[Shared context-confirmation renderer]
    table --> initial[Initial context confirmation]
    table --> guide[Final resolution-guide metadata]
    jira -->|auth, lookup, or ambiguity failure| stop[Deterministic hard stop]
```

## Global constraints

- The initial context confirmation and final resolution-guide metadata table
  MUST use one shared table model and renderer. The shared renderer owns only
  the table; callers own headings, source metadata, provenance, and guide-only
  values.
- The Jira URL MUST remain tenant-wide and MUST include the
  `conforma-violation` label and the exact Jira Target Version field clause.
- Target Version MUST come from the live Jira version-resolution behavior; do
  not hardcode product versions or maintain a static release list.
- Missing Jira authentication, Jira lookup failures, missing Target Version
  values, and ambiguous Target Version matches MUST fail closed.
- The Jira row remains visible even when its query returns zero tickets; the
  URL itself is the manual verification path.
- All context rows and URLs are deterministic and are relayed verbatim by the
  workflow. Generated timestamps and run provenance remain caller-owned dynamic
  metadata and are excluded from byte-equivalence assertions.
- Any new or modified Python script MUST have its conventionally derived owner
  test file under `tests/unit/`.
- Every modified script MUST exceed 99% line, branch, and callable coverage,
  including `main()`, private helpers, nested functions, methods, and error
  handlers, where the repository coverage analyzer measures them.
- Do not add a new external dependency.
- Preserve unrelated user changes already present in the worktree.
- During implementation, complete and test each checkbox step before moving to
  the next step; commit each completed step, and run the full repository gate
  at each phase delivery commit.

## Review focus

- **Initial versus final rendering:** both outputs must contain the same stable
  row labels, ordering, and Jira row value for the same resolved context; the
  guide's generated timestamp and analysis-result values are allowed to differ.
- **Canonical version mapping:** a fixture whose live Jira versions include
  `3.6 GA RHOAI RELEASE` must resolve `rhoai-3.6` to that exact value; test
  exact, unique fuzzy, missing, malformed, and ambiguous matches.
- **JQL safety:** quotes, brackets, spaces, and special characters in a Target
  Version must be URL-encoded without changing the JQL semantics.
- **Zero search results:** a Jira URL must still be rendered when no ticket
  matches; no live ticket count is required for this row.
- **Jira failure:** authentication, network, malformed version data, and
  resolution errors must produce a deterministic error and prevent an
  apparently valid confirmation.
- **Markdown safety:** Target Version values containing pipes, brackets,
  backticks, or newlines must not corrupt the table cell, even when their JQL
  URL is correctly encoded.
- **Code-freeze provenance:** known and unknown code-freeze rows must both link
  directly to `rhai-release-data.yaml`; the source link must not appear only in
  the unknown-date error text.

## File map

### Shared implementation

- **Create:** `scripts/conforma_context_confirmation_ops.py` — shared table
  row model, Jira JQL URL builder, table renderer, and rendered-table
  validation. Keep it dual-mode and importable according to repository
  `*_ops.py` conventions.
- **Modify:** `scripts/conforma_constants.py` — stable row label and Jira
  field/query constants only; no release-specific values.
- **Modify:** `scripts/resolve_release_context.py` — resolve and persist the
  canonical Target Version, build the shared table input, and remove the local
  duplicate table construction.
- **Modify:** `scripts/conforma_jira_ops.py` — own the reusable Target Version
  resolver without importing the ticket-creation workflow into context
  resolution. Preserve the existing public behavior for ticket creation through
  a compatibility call from `conforma_jira_ticket_ops.py`.
- **Modify:** `schemas/context.schema.json` — document `resolve.target_version`
  and the structured `resolve.confirmation` object.
- **Modify:** `skills/conforma-analyze/scripts/generate_resolution_guide.py` —
  pass the structured confirmation contract through the guide-generation
  adapter and fail deterministically for legacy contexts that cannot provide it.
- **Modify:** `skills/conforma-analyze/scripts/present_conforma_output.py` —
  validate the structured confirmation and its serialized display before
  presentation.
- **Modify:** `skills/conforma-analyze/scripts/guide_renderers.py` — consume
  the shared table model/renderer and remove fallback row construction that can
  diverge from the initial confirmation.

### Tests

- **Create:** `tests/unit/test_conforma_context_confirmation_ops.py` — owner
  tests for every new shared helper and CLI branch.
- **Modify:** `tests/unit/test_conforma_constants.py` — constants and stable row
  label assertions if constants change.
- **Modify:** `tests/unit/test_resolve_release_context.py` and
  `tests/unit/test_resolve_release_context_extended.py` — resolver persistence,
  validation, and hard-stop behavior.
- **Modify:** `tests/unit/test_conforma_jira_ops.py` or the existing owner test
  for the extracted Target Version resolver — exact, fuzzy, missing, and
  ambiguous mappings.
- **Modify:** `tests/unit/test_conforma_analyze_guide_renderers.py` — shared
  table reuse and no-divergence assertions for final metadata.
- **Modify:** `tests/unit/test_conforma_analyze_generate_resolution_guide.py` —
  structured confirmation pass-through and legacy-context failure behavior.
- **Modify:** `tests/unit/test_conforma_analyze_present_conforma_output.py` —
  structured confirmation validation and hard-stop behavior.
- **Modify:** `tests/unit/test_conforma_context_ops.py` and
  `tests/unit/test_conforma_context_ops_extended.py` — context round-trip and
  schema-compatible persistence.
- **Modify or create:** the repository's existing schema-validation owner test
  for `schemas/context.schema.json` — exact structured confirmation fields.

## Phase 1: Establish the contracts

### Phase 1.1 — Map the existing table paths and contracts

**Files:** Inspect the files in the file map plus `schemas/context.schema.json`,
`skills/conforma-analyze/workflows/full-analysis.md`, and the existing context
and guide tests.

- [ ] Record the exact inputs currently accepted by `_format_resolved()` and
  `render_metadata_header()`.
- [ ] Record which rows are emitted by the resolver, which are inserted or
  replaced by the guide renderer, and which fallback path runs when
  `confirmation_display` is empty.
- [ ] Record the current context keys and the correct location for a new
  `target_version` value in `context.yaml`.
- [ ] Confirm the existing Target Version resolver's owner, imports, Jira
  project scope, and error messages.
- [ ] Confirm whether the context schema rejects additional resolved fields;
  if it does, plan the minimal schema update and its owner test.

**Definition of done:** The implementation plan's file map and interfaces are
confirmed against the current code, and no implementation behavior changes in
this step. The existing owner tests pass; any baseline failure is recorded
verbatim before proceeding.

### Phase 1.2 — Add failing tests for one-table ownership

**Files:** The guide and resolver owner tests listed in the file map.

- [ ] Add a test proving the initial resolver output contains a structured
  table representation or an equivalent shared-renderer input.
- [ ] Add a test proving the final guide metadata is generated from that same
  representation, not from a second hardcoded row list.
- [ ] Add a regression test for the current empty-confirmation fallback and
  specify the expected shared output rather than accepting a divergent table.
- [ ] Add a test that fails if the Jira row is present in one output and absent
  from the other.

**Run:**

```bash
python3 -m pytest tests/unit/test_resolve_release_context.py tests/unit/test_resolve_release_context_extended.py tests/unit/test_conforma_analyze_guide_renderers.py -q
```

**Expected:** The new tests fail because shared table ownership and the Jira
row do not yet exist.

**Definition of done:** The failing tests pin the shared-table contract and
cover both initial and final rendering. No test weakens the existing distinct
error-path coverage. Modified scripts remain above 99% coverage after the
implementation phase is complete.

### Phase 1.3 — Define the shared table data and URL interfaces

**File:** `scripts/conforma_context_confirmation_ops.py`.

Define and test concrete interfaces before wiring callers. `resolved_context`
is the complete `resolve` result dictionary; `mutable_values` contains only
guide-time values such as `Generated`, source timestamp, source-row count, and
deduplicated violation count. The shared module owns the ordered stable rows;
it does not own document headings or provenance:

```python
def build_conforma_violation_jira_url(target_version: str) -> str:
    """Return the tenant-wide Jira JQL URL for one exact Target Version."""

def build_context_confirmation_rows(
    resolved_context: dict,
    mutable_values: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Return ordered rows for one resolved context."""

def render_context_confirmation_table(rows: list[dict[str, str]]) -> str:
    """Render the complete Markdown table deterministically."""

def validate_context_confirmation_table(table: str, rows: list[dict[str, str]]) -> list[str]:
    """Return deterministic errors for missing or divergent rows."""
```

- [ ] Keep the row order stable and preserve all existing row labels.
- [ ] Represent links as complete Markdown values in the row model so callers
  do not reconstruct them differently.
- [ ] Persist the following exact structured object under `resolve.confirmation`:

  ```yaml
  target_version: string
  conforma_violation_jira_url: string
  rows:
    - label: string
      value: string
  ```

  The actual persisted `rows` list must contain every stable row, in display
  order, rather than only the Jira row.
- [ ] Define the exact error for empty, missing, or ambiguous Target Version
  metadata before implementation.
- [ ] Provide a CLI `--help` path if the new `*_ops.py` module is executable.

**Definition of done:** Interfaces, return types, row ordering, URL encoding,
and validation errors are pinned by unit tests, with all new branches covered.

## Phase 2: Resolve and persist the canonical Jira Target Version

### Phase 2.1 — Implement canonical Target Version resolution reuse

**Files:** Existing Jira primitive owner and its owner test.

- [ ] Move or expose the existing `resolve_target_version(release)` behavior
  in `scripts/conforma_jira_ops.py`; do not copy its normalization or fuzzy
  matching logic.
- [ ] Preserve exact-match preference, unique product/version matching,
  minimum fuzzy score, and ambiguity failures.
- [ ] Keep ticket creation calling the same function after the move.
- [ ] Ensure context resolution can call the function without importing
  `conforma_jira_ticket_ops.py`.
- [ ] Keep `conforma_jira_ticket_ops.resolve_target_version` as a compatibility
  wrapper or direct alias and test both callers.
- [ ] Add tests with an explicit live-version fixture containing
  `3.6 GA RHOAI RELEASE`, plus one unique fuzzy match, no numeric Target
  Versions, malformed names, no match, and ambiguous matches.

**Definition of done:** One Target Version resolver exists in
`conforma_jira_ops.py`, both context resolution and ticket creation use it, and
the modified owner scripts exceed 99% line, branch, and callable coverage.

### Phase 2.2 — Implement the release-specific Jira JQL builder

**File:** `scripts/conforma_context_confirmation_ops.py` and its owner test.

- [ ] Build the logical JQL exactly as:

```text
labels in (conforma-violation) and "Target Version[Version Picker (multiple versions)]" = "<target_version>"
```

- [ ] Use `urllib.parse.urlencode` or an equivalent standard-library encoder
  to encode the `jql` query parameter while preserving the `filter=118431`
  parameter.
- [ ] Do not add a project clause, status clause, ticket-count request, or
  hardcoded product-version list.
- [ ] Test the exact supplied `3.6 GA RHOAI RELEASE` URL.
- [ ] Parse generated URLs with `urllib.parse.parse_qs` and assert the JQL
  semantics independently of serialized query-parameter ordering or space
  encoding.
- [ ] Test a version with spaces, quotes, brackets, punctuation, and Markdown
  cell metacharacters.
- [ ] Test rejection of an empty Target Version rather than generating a broad
  or misleading search.

**Definition of done:** The builder returns a clickable deterministic URL with
the exact label and Target Version predicates, and its owner test exceeds 99%
line, branch, and callable coverage.

### Phase 2.3 — Persist and validate Target Version context

**Files:** `scripts/resolve_release_context.py`, `schemas/context.schema.json`,
and resolver owner tests.

- [ ] After the release branch is selected and before successful context
  confirmation, call the shared Target Version resolver. Do not call Jira for
  `ambiguous` or `not_found` release results because those statuses return
  before a unique release context exists.
- [ ] Persist the exact display value under `resolve.target_version` and the
  complete structured object under `resolve.confirmation`, including the
  generated URL and ordered rows.
- [ ] Treat missing Jira authentication, network errors, empty version lists,
  no match, and ambiguous match as resolver errors with sanitized deterministic
  remediation text.
- [ ] Never return a successful context with a null or branch-name-only Target
  Version.
- [ ] Add tests for successful persistence and every hard-stop path.
- [ ] Assert that failed Jira resolution does not write a successful
  `context.yaml` state or an apparently valid `confirmation_display`.

**Definition of done:** `context.yaml`, resolver JSON, and the confirmation
table agree on one exact Target Version; schema round-trip tests cover the
structured contract; and all modified scripts and schema-validation paths meet
the repository coverage floor.

## Phase 3: Make both outputs use one renderer

### Phase 3.1 — Centralize context-confirmation table rendering

**Files:** `scripts/resolve_release_context.py`,
`scripts/conforma_context_confirmation_ops.py`, constants, and tests.

- [ ] Convert the resolver's current row assembly into the shared row-model
  input without changing unrelated release, policy, date, or source-link
  semantics.
- [ ] Move the ordered Markdown table rendering into the shared module.
- [ ] Keep code-freeze, release-date, policy-file, self-service-file, and
  source rows in the existing order unless a test demonstrates a required
  placement for the new Jira row.
- [ ] Render the `rhai-release-data.yaml` source as a clickable link in every
  code-freeze row, including rows with a fetched date and rows with an unknown
  date/reason.
- [ ] Add the new row after the release/environment identity rows and before
  mutable analysis-result rows, documenting the chosen order in the test.
- [ ] Validate the rendered table against the structured rows before returning
  successful context.

**Definition of done:** The resolver has no independent table-formatting path,
the shared renderer produces the complete initial table, and all changed code
meets greater-than-99% line, branch, and callable coverage.

### Phase 3.2 — Make the resolution guide consume the shared table

**Files:** `skills/conforma-analyze/scripts/guide_renderers.py`,
`skills/conforma-analyze/scripts/generate_resolution_guide.py`,
`skills/conforma-analyze/scripts/present_conforma_output.py`,
`tests/unit/test_conforma_analyze_guide_renderers.py`,
`tests/unit/test_conforma_analyze_generate_resolution_guide.py`, and
`tests/unit/test_conforma_analyze_present_conforma_output.py`.

- [ ] Replace guide-local row insertion and replacement with the shared table
  representation and renderer.
- [ ] Preserve guide-only values such as generation time, source CSV rows, and
  total violations by updating the shared row model before one final render.
- [ ] Require the structured `resolve.confirmation` object for the full table.
  If an older context has only `confirmation_display`, fail with a
  deterministic instruction to rerun context resolution; do not silently
  reconstruct a divergent table.
- [ ] Ensure the final guide contains the same Jira label and URL as the
  initial confirmation for the same context.
- [ ] Update presenter validation to require the structured confirmation fields
  and the serialized table row before emitting user-visible output.
- [ ] Add tests for normal confirmation input, empty confirmation input, and
  older confirmation input without the structured confirmation object.

**Definition of done:** There is one table renderer and one row contract for
both outputs. Legacy contexts fail deterministically instead of diverging, and
changed guide code is above 99% line, branch, and callable coverage.

### Phase 3.3 — Add the Jira row to both user-visible tables

**Files:** Shared renderer, constants, resolver, guide renderer, and tests.

- [ ] Render the exact label `conforma-violation JIRAs for this release`.
- [ ] Render the value as the clickable Jira URL, not as a ticket count or a
  list of discovered ticket keys.
- [ ] Preserve the row when the JQL returns zero tickets because no live Jira
  search is needed to construct the URL.
- [ ] Confirm the generated example contains the predicates and Target Version
  from the supplied URL.
- [ ] Add an end-to-end fixture assertion that initial and final tables have
  the same row label, URL, and ordering.

**Definition of done:** Both user-visible tables contain the same release-
specific clickable JQL row, with no hardcoded release value and no duplicated
renderer logic.

## Phase 4: Validate, document, and hand over

### Phase 4.1 — Validate all success and failure paths

**Files:** All modified owner tests and relevant workflow/documentation tests.

- [ ] Run focused tests for the shared confirmation module, Target Version
  resolver, release context, and guide renderer.
- [ ] Run the strict modified-script coverage checks:

```bash
python3 tests/check_script_coverage.py --min 99 --strict
```

- [ ] Run the repository default suite:

```bash
python3 -m pytest
```

- [ ] Run `git diff --check`.
- [ ] Inspect a deterministic generated confirmation for
  `rhoai-3.6` and verify the exact `3.6 GA RHOAI RELEASE` JQL URL.
- [ ] Inspect known-date and unknown-date code-freeze confirmations and verify
  that both contain the direct `rhai-release-data.yaml` link.
- [ ] Report any unrelated baseline failure with its exact command and output;
  never downgrade it to a warning or silently skip it.

**Definition of done:** Focused tests, strict coverage, repository tests, and
diff checks pass, or every unrelated failure is preserved in the handover with
the workflow step it blocks.

### Phase 4.2 — Complete handover and request confirmation

- [ ] Add a handover section to this document recording files changed, shared
  interfaces, test commands, coverage results, generated-output verification,
  failures, and remaining risks.
- [ ] Update the relevant workflow or presentation documentation if the
  shared-table contract changes what the skill must render or validate.
- [ ] Keep this document in `todo/` with its checklist and implementation
  record until the user explicitly confirms completion.
- [ ] Only after that confirmation may the document move to
  `skills/conforma-analyze/done/` and the done index be updated.

**Definition of done:** The next agent can continue from this document without
reconstructing decisions from chat, and the user receives a compact summary of
changed files, validation results, and remaining risks.

## Handover

Not started. No implementation changes have been made for this plan.

## Independent review record

On 2026-10-08, a fresh-session read-only reviewer inspected this plan and the
current repository. The plan was revised to address the review findings:

- The shared implementation now owns only the table model and Markdown table;
  headings, provenance, timestamps, and guide-only values remain caller-owned.
- `resolve.confirmation` now has an explicit structured persistence contract,
  with `resolve.target_version` and `conforma_violation_jira_url` documented.
- `generate_resolution_guide.py` and `present_conforma_output.py` are included
  in the file map, phases, and test plan.
- Legacy contexts without structured confirmation fail deterministically rather
  than silently reconstructing a divergent table.
- Target Version resolution is explicitly reused from a small Jira primitive,
  while ticket-creation compatibility is preserved.
- URL query semantics and Markdown-cell escaping have separate test coverage.
- Dynamic generated metadata is excluded from stable-row equivalence checks.
