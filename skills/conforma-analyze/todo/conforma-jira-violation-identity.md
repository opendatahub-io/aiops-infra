# Conforma Jira violation identity and hard-field repair

Status: **IN PROGRESS — LABEL AND REOPEN CONTRACT ADDED**

Jira: [RHAIENG-6190 — improve conforma-analyze skill](https://redhat.atlassian.net/browse/RHAIENG-6190)

This document still tracks the broader hard-identity, ownership-marker, and
confirmation-gate work. The following scoped contract is implemented and
validated: Conforma-owned exception creation and reconciliation require the
`conforma` label; supported exception projects are `RHAI`, `PSX`, and
`OCPEXCEPT`; closed RHAI exception tickets are reconciled to `Refinement`,
while open RHAI and all PSX/OCPEXCEPT statuses are preserved. The remaining
identity work below is still outstanding.

## Context and problem

`RHOAIENG-97592` was a valid existing ticket for
`test.no_failed_tests` on `rhoai-fbc-fragment-v3-6-ea-2`, but its older title
lacked the semantic detail. Exact title equality classified it as only related,
so `RHOAIENG-98979` was created unnecessarily. The title is a human-facing
reference, not a deterministic identity key.

The workflow must identify an existing Jira by hard Conforma fields, repair
missing hard fields through an explicit user-approved preview, and create a
new Jira only when no compliant existing ticket can cover the violation.

## Decisions

- The title is a loose reference. Ignore title wording, semantic-detail
  differences, and any legacy `[conforma]` prefix when determining identity.
- The required creation-suppression gate is:
  - labels `conforma-violation` and `conforma`;
  - the canonical Conforma violation label for the violation group;
  - Jira component `DevOps`;
  - priority `Blocker`;
  - the structured Jira Target Version equal to the current release's resolved
    Jira version;
  - the discovered Jira component when one is known.
- Rule, Konflux component, and release matching remain deterministic evidence
  checks. Free-text title/description text is supporting evidence only; the
  structured Target Version is the release authority.
- A compliant existing ticket suppresses creation. Multiple compliant tickets
  do not abort the workflow; they suppress creation and are reported.
- A closed ticket may be reopened only when it contains the stable machine-
  readable ownership marker written by this skill at creation time and its
  canonical violation identity and exact Target Version still match.
- A closed ticket without the ownership marker remains prior evidence and does
  not suppress creation or qualify for reopening.
- A matching ticket missing required fields becomes an explicit repair action.
  Repairs are shown in the dry-run and require user approval before writes.
- Repair may add semantic violation detail to an existing title when missing,
  preserving all existing title text. It must not rewrite unrelated title text.
- Do not enforce or repair security level, assignee, or issue type in this
  identity gate.
- Existing Jira components and labels are preserved; required values are
  appended or corrected without destructive replacement.
- Conforma-owned Jira creation and reconciliation always require the `conforma`
  label in addition to existing labels.
- Exception-ticket creation supports `RHAI`, `PSX`, and `OCPEXCEPT`; `RHOAIENG`
  is no longer a supported exception-ticket creation project.
- Reconciliation of a closed, eligible exception ticket transitions it to
  `Refinement` and verifies the final state. Reconciliation of an already-open
  ticket preserves its existing status.
- The ownership marker is an HTML comment in the generated description and
  contains the workflow name, canonical violation identity, and run identity.

## Proposed flow

The following Mermaid diagram is proposed in this document:

```mermaid
flowchart TD
    V[Analyzed violation] --> C[Discover candidate Jira tickets]
    C --> E{Rule, component, and release evidence match?}
    E -- no --> R[Keep as unrelated evidence]
    E -- yes --> H{Required labels, DevOps, Blocker,
    Target Version, and known component correct?}
    H -- yes --> S[Skip creation and report existing ticket]
    H -- no --> P[Show deterministic repair actions]
    P --> A{User approves repairs?}
    A -- yes --> U[Apply repairs and verify fields]
    A -- no --> N[Do not mutate; report pending action]
    U --> S
    E -->|no compliant candidate| Q[Show create proposal]
    Q --> B{User approves creation?}
    B -- yes --> T[Create and verify ticket]
    B -- no --> N
```

## Phase checklist

| Phase and step | Status |
|---|---|
| [Phase 1.1 — Define hard identity contract](#phase-11--define-hard-identity-contract) | NOT STARTED |
| [Phase 1.2 — Separate loose title evidence](#phase-12--separate-loose-title-evidence) | NOT STARTED |
| [Phase 1.3 — Add identity regression tests](#phase-13--add-identity-regression-tests) | NOT STARTED |
| [Phase 2.1 — Build deterministic repair actions](#phase-21--build-deterministic-repair-actions) | NOT STARTED |
| [Phase 2.2 — Add repair confirmation and verification](#phase-22--add-repair-confirmation-and-verification) | NOT STARTED |
| [Phase 2.3 — Test compliant and repairable candidates](#phase-23--test-compliant-and-repairable-candidates) | NOT STARTED |
| [Phase 3.1 — Validate end-to-end duplicate suppression](#phase-31--validate-end-to-end-duplicate-suppression) | NOT STARTED |

## Phase 1.1 — Define hard identity contract

- Use the existing canonical Conforma label function as the deterministic
  violation-group identity. Do not introduce a second label format in this
  change.
- Require the three labels, `DevOps`, Blocker priority, exact structured
  Target Version, and known Jira component when applicable before suppressing
  creation.
- The required label set is `conforma`, `conforma-violation`, and every
  canonical label generated for the group's components; unrelated labels are
  allowed and preserved.
- Hard release identity reads only Jira `customfield_10855` (Target Version)
  and compares it exactly with the dynamically resolved current release
  version. Fix Version, Affected Version, title, description, comments, and
  history remain supporting evidence only.
- Rule evidence must match the analyzed Conforma rule, and component evidence
  must match the analyzed Konflux component or its discovered Jira component
  using the existing evidence classifier. These predicates are required before
  hard-field evaluation.
- If multiple candidates are present, inspect all of them. Any compliant
  candidate suppresses creation; compliant multiplicity is reported rather
  than treated as a workflow-fatal error.
- Return explicit candidate groups such as `compliant_candidates`,
  `repair_candidates`, `related_candidates`, and `prior_issues`; do not hide
  precedence in a single `existing` field.

### Definition of done

The hard-field contract is represented by deterministic helpers with explicit
success, missing-field, and multiple-candidate results. The owner test suite
covers every executable branch and exceeds 99% line, branch, and callable
coverage for modified scripts.

## Phase 1.2 — Separate loose title evidence

- Remove exact summary equality from managed-ticket identity.
- Continue accepting title text as evidence for rule/component discovery, but
  never require semantic details or a particular prefix for identity.
- Keep existing titles unchanged during adoption unless the approved repair
  explicitly appends missing semantic detail.
- Ensure create, reconcile, and existing-ticket matching use the same identity
  decision rather than reconstructing a stricter title-based identity.
- Reconciliation must fetch and compare the same hard fields as normal
  matching; it must not use exact summary equality as its identity key.

### Definition of done

Legacy and semantic-detail title variants follow the same hard-field decision,
and no create path can reintroduce exact-title identity. Modified code remains
above the 99% line, branch, and callable coverage floor.

## Phase 1.3 — Add identity regression tests

Add tests covering:

- the `RHOAIENG-97592` title variant matching the current violation;
- a title with semantic detail matching;
- a legacy `[conforma]` title being ignored as title decoration;
- wrong rule, component, or release evidence not matching;
- missing each required label, `DevOps`, Blocker, Target Version, and known
  Jira component;
- multiple compliant tickets suppressing creation without aborting the run;
- a closed skill-owned ticket qualifying for reopen;
- a closed ticket without the ownership marker remaining prior evidence;
- no compliant candidate resulting in a creation proposal.

### Definition of done

Tests fail against the current exact-title behavior, pass after the change, and
preserve distinct input/error-path coverage without redundant assertions.

## Phase 2.1 — Build deterministic repair actions

- Produce field-level repair actions for missing or incorrect required labels,
  `DevOps`, discovered Jira components, Blocker priority, and Target Version.
- Produce an optional title-append action only when semantic violation detail is
  absent. Append exactly ` (<semantic detail>)` to the existing title,
  preserving all existing title text and avoiding duplicate detail.
- Produce an ownership marker on every newly created ticket; the marker must be
  stable and include the workflow name, canonical violation identity, and run
  identity.
- Do not generate repair actions for security level, assignee, or issue type.
- Include every proposed repair in the persisted dry-run preview and in the
  user-facing deterministic output.

### Definition of done

Repair plans are pure, stable, and complete for every supported candidate
state. Tests cover no-op, one-field, multi-field, and title-append repairs;
modified scripts exceed 99% line, branch, and callable coverage.

## Phase 2.2 — Add repair confirmation and verification

- Require explicit user approval before applying repairs to existing Jira
  tickets.
- Apply repairs append-only for labels and components, and set exact values for
  priority and Target Version.
- Reopen only closed tickets with the ownership marker and exact canonical
  identity plus Target Version. Never reopen a closed ticket based only on
  copied labels, title text, or ordinary Jira fields.
- Re-fetch each updated Jira and verify the hard-field contract.
- When reopening a closed eligible ticket, transition to `Refinement` and
  verify that status; leave already-open ticket statuses unchanged.
- Keep compliant existing tickets as skips; do not mutate them unnecessarily.
- Surface failed or ambiguous repair verification as an explicit workflow
  failure without creating a duplicate.

### Definition of done

Every mutation is confirmation-gated, persisted, verified, and represented in
the final result. Success and failure handlers are covered above the 99% line,
branch, and callable coverage floor.

## Phase 2.3 — Test compliant and repairable candidates

Add tests covering:

- a fully compliant existing ticket being skipped;
- an existing ticket missing labels or `DevOps` receiving a proposed repair;
- incorrect Blocker priority and Target Version repairs;
- known Jira component repair;
- semantic detail appended only when missing;
- ownership marker required for closed-ticket reopen;
- closed non-owned ticket remaining a prior reference;
- user rejection causing no Jira mutation;
- failed verification producing an explicit failure;
- multiple candidates where at least one is compliant allowing the workflow to
  continue without creating a duplicate.
- closed-ticket reopening to `Refinement`, open-ticket status preservation,
  missing `conforma` repair, and preservation of unrelated labels.

### Definition of done

The tests assert both the proposed field changes and the no-write rejection
path, with strict coverage above 99% for modified scripts.

## Phase 3.1 — Validate end-to-end duplicate suppression

- Run the deterministic Jira dry-run against the active violation shape using
  mocked Jira responses for the legacy `RHOAIENG-97592` title.
- Confirm the preview proposes no replacement ticket when the existing ticket
  is hard-field compliant, and proposes only the missing repairs otherwise.
- Run the full affected unit suite and the repository's script coverage gate.
- Request an independent review of the implementation and test evidence.

### Definition of done

The regression demonstrates that an `RHOAIENG-98979`-style duplicate is not
proposed for a compliant `RHOAIENG-97592`-style ticket, while incomplete
tickets receive explicit approved repairs. All affected scripts meet the
repository's greater-than-99% line, branch, and callable coverage requirement.

## Completion rule

Keep this document in `todo/` until implementation, strict validation, and the
user's explicit completion confirmation are complete. Then move it to the
adjacent `done/` directory and index the completed record.
