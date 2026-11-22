# Conforma Policy Namespace Resolution

> **For agentic workers:** Continue on branch `fix/conforma-policy-namespace-resolution` in `/home/wznoinsk/dev/opendatahub-io/aiops-infra.worktrees/fix-conforma-policy-namespace-resolution`.

**Intent:** Build published Enterprise Contract policy references from each refreshed policy manifest's declared namespace and name, instead of using the release source tenant.

**Owning branch:** `fix/conforma-policy-namespace-resolution`

**Integration target:** `skill/conforma`

**Specification reference:** User request to determine the production and staging tenant mapping from current GitLab data and prepare coverage scripts to use the verified mapping.

**Continue on the named branch and worktree.**

## Verified context and design

Current `konflux-release-data` `main` at `50b4b8c0f3df8ac2d863d7b5ab9b4613fdbe7294` declares `metadata.namespace: rhtap-releng-tenant` on both RHOAI production and staging EnterpriseContractPolicy files. The RHOAI 3.6 production and staging ReleasePlanAdmission resources also declare `metadata.namespace: rhtap-releng-tenant` and `spec.origin: rhoai-tenant`. The source tenant is not the published policy namespace.

`skills/conforma-analyze/scripts/violations_coverage.py` currently constructs `<resolve.tenant>/<filename-stem>`, causing coverage to request `rhoai-tenant/registry-rhoai-chart-prod`. Use the refreshed policy clone already supplied to coverage, read the selected policy manifest's `metadata.namespace` and `metadata.name`, validate those values, and build the published reference from them. Fail clearly for missing files or malformed metadata. Keep validation against the published policy and preserve the current coverage result shape.

## Requirements

- Use the policy files selected by the confirmed production or staging context.
- Read them only after the policy clone has been refreshed.
- Use each file's `metadata.namespace` and `metadata.name` for the published Enterprise Contract reference.
- Do not infer a production/staging namespace from `resolve.tenant` or hardcode a tenant mapping.
- Fail clearly when the selected file is absent, unreadable, malformed, or lacks non-empty namespace/name metadata.
- Preserve component assignment, snapshots, validation comparison, and result metadata.
- Remove the now-unused `policy_tenant` dependency from the coverage call path.
- Document that the published policy reference comes from the refreshed policy manifest.

## Files

- Modify `skills/conforma-analyze/scripts/violations_coverage.py`.
- Modify `skills/conforma-analyze/SKILL.md` and `skills/conforma-analyze/workflows/full-analysis.md` where they describe policy tenant inputs.
- Modify `tests/unit/test_conforma_analyze_violations_coverage_extended.py` and any contract assertions in `tests/unit/test_conforma_analyze_workflow_contract.py`.

## Steps and verification

- [x] Add regression tests that provide production and staging policy manifests whose source tenant differs from the policy namespace; assert references use the manifest namespace/name.
- [x] Run the focused regression test and confirm it fails because the current code uses the supplied tenant (`rhoai-tenant/fbc-rhoai-stage`).
- [x] Implement manifest lookup from the refreshed clone, validation of policy metadata, and removal of `policy_tenant` from the coverage call path.
- [x] Update workflow and skill documentation to name the manifest namespace as the source for the published reference.
- [x] Run focused tests: `pytest tests/unit/test_conforma_analyze_violations_coverage_extended.py tests/unit/test_conforma_analyze_workflow_contract.py -q` → 101 passed.
- [x] Run the script coverage gate: `python3 tests/check_script_coverage.py --min 99 --strict` → all scripts passed; `violations_coverage.py` line 100%, branch 100%, callable 100%.
- [x] Run the full default suite: `python3 -m pytest` → 4,699 passed, 4 skipped.
- [x] Stage only task files and commit; the active pre-commit hook reran the full default suite and repository safeguards. Focused-per-commit/full-at-merge cadence is not supported by that hook.
- [x] Review only this branch's diff, preserve unrelated changes in the original checkout, and commit the implementation and updated plan together.
- [x] Fetch `origin` and confirm the local `skill/conforma` target is at the implementation's base before integration.
- [x] Obtain explicit user approval and cherry-pick `9f7d5060c03e8c008f04d54b7cf188662558179c` onto `skill/conforma` as `063b6da`.
- [x] Run the target worktree's `.githooks/pre-commit`: 4,699 tests passed, 4 skipped, and all repository safeguards and strict script coverage checks passed. The implementation commit's hook also passed staged Ruff checks.
- [x] Complete a read-only review of the implementation. The reviewer found no Critical or Important issues; one minor test gap is recorded below.

## Definition of done

- Regression tests prove the production and staging references are derived from their manifests, not `resolve.tenant`.
- Missing or invalid policy metadata fails with a deterministic error.
- Focused tests, script coverage gate, and full repository checks pass.
- Implementation and plan are committed on the owning branch; integration into `skill/conforma` is separately reviewed and authorized.
- Integrated commit `063b6da` is present on `skill/conforma`, and the target branch's final repository checks pass.

## Handover

- Baseline GitLab evidence: both RHOAI production and staging Enterprise Contract policy manifests declare `rhtap-releng-tenant`; RHOAI 3.6 release plans use `rhoai-tenant` as `spec.origin`.
- Current checkout contains unrelated pre-existing changes; implementation is isolated in the named worktree.
- The regression test failed first with `rhoai-tenant/fbc-rhoai-stage` and then passed using the fixture manifest namespace. Strict coverage and the final full default suite are green.
- Removed unreachable cached-source branches from prefetch closures; cache status already prevents those closures from being scheduled. Simplified the final result-key dispatch because the task list returns only Merge Request, Jira, or Slack keys.
- Integration: fetched `origin`; target `skill/conforma` was at base `8a806b0`. With user approval, cherry-picked the fix as `063b6da`. The target worktree's pre-existing untracked `konflux_snapshot_for_ec_validate.json` and the original checkout's unrelated changes were preserved.
- Final target verification: `.githooks/pre-commit` completed with 4,699 passed and 4 skipped; all safeguards and strict script coverage checks passed. The implementation commit had already passed staged Ruff checks on the owning branch.
- Read-only review: no Critical or Important findings. Minor deferred: production and staging fixtures set `metadata.name` to the filename stem, so they do not independently prove that a differing manifest name is used. The implementation reads `metadata.name` directly.
