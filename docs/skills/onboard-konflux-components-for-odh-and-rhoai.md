# onboard-konflux-components-for-odh-and-rhoai

Master orchestrator that runs the full ODH/RHOAI component onboarding pipeline.
Idempotent — each invocation syncs PR/MR state, executes newly-unblocked steps, and
posts a progress update to Jira. Re-running it for the same Jira is safe and expected.

## What it does

The orchestrator does not edit files or raise PRs directly. Instead it:

1. Runs `server_onboarding_validation.py` on every invocation with the current
   checkout, current Jira attachment and Dockerfile. The standalone
   [validate-component-onboarding-jira](validate-component-onboarding-jira.md)
   remains available for local feedback but cannot authorize server writes.
2. Reads the current state of all tracked PRs/MRs from Jira labels and GitHub/GitLab APIs.
3. Determines which steps are unblocked (all `depends_on` steps are merged/done).
4. Invokes the relevant child skill for each unblocked step.
5. Posts a consolidated progress table to the Jira ticket as a comment.
6. Transitions the Jira status: `Open -> In Progress -> Review -> Resolved`.

The server checks `server-validation-successful` against Jira changelog and the
account allowlist; it reuses validation only if a trusted receipt matches the
attachment, component commit and validator revision. The local success label
never authorizes server execution. The server checks schema, branch consistency,
Dockerfile digest/PQC and RHEL stage policy. A detected RHEL version mismatch
sets `onboarding-rhel-version-mismatch` and blocks onboarding; an allowlisted
user may approve any RHEL-version mismatch, including builder and final runtime
stages, for that exact input revision by removing it. Other validation
errors cannot be approved by removing the mismatch label. If someone outside
the allowlist removes it, the next check restores it and keeps onboarding
blocked; failure to restore it also blocks the run. A changed input or
validator requires fresh checks. The RHEL target defaults to 9; authorized
target-version override labels are separate work.

The Jira credentials must belong to an account in
`config/onboarding-jira-identities.yaml`. An allowlisted human may run the
preflight, but only configured bot accounts produce reusable receipts. A later
run repeats Dockerfile validation if its only receipt was written by a human.

## Steps orchestrated

### ODH

| Step | Skill | Blocked by |
|------|-------|------------|
| 1 | [create-quay-repo](create-quay-repo.md) | — |
| 2 | [add-component-to-odh-konflux-central](add-component-to-odh-konflux-central.md) | — |
| 3 | [onboard-component-to-konflux-release-data](onboard-component-to-konflux-release-data.md) | quay merged |
| 4 | [run-odh-konflux-onboarder-workflow](run-odh-konflux-onboarder-workflow.md) | krd + okc merged |
| 5 | [integrate-component-with-bundle](integrate-component-with-bundle.md) | onboarder_workflow merged |
| 6 | [integrate-component-with-odh-operator](integrate-component-with-odh-operator.md) | bundle merged *(operators only)* |

### RHOAI

| Step | Skill | Blocked by |
|------|-------|------------|
| 1 | [create-quay-repo](create-quay-repo.md) | — |
| 2 | [create-rhoai-delivery-repo](create-rhoai-delivery-repo.md) | — |
| 3 | [enable-renovate-on-rhoai-component-repo](enable-renovate-on-rhoai-component-repo.md) | — |
| 4 | [setup-auto-merge](setup-auto-merge.md) | — |
| 5 | [onboard-component-to-konflux-release-data](onboard-component-to-konflux-release-data.md) | quay + delivery_repo merged |
| 6 | [update-rhoai-product-listing](update-rhoai-product-listing.md) | delivery_repo merged |
| 7 | [sync-rhoai-renovate-configs](sync-rhoai-renovate-configs.md) | renovate merged |
| 8a | [add-component-to-rhoai-konflux-central](add-component-to-rhoai-konflux-central.md) | krd merged |
| 8b | [create-pull-pipelines-in-rhoai-konflux-central](create-pull-pipelines-in-rhoai-konflux-central.md) | krd merged |
| 9 | [integrate-component-with-bundle](integrate-component-with-bundle.md) | okc merged |
| 10 | [integrate-component-with-odh-operator](integrate-component-with-odh-operator.md) | bundle merged *(operators only)* |
| 11 | Register GAP component/image map | `konflux-central/config/component_repo_map.json` PR | all applicable RHOAI steps complete; final action |

Step 8b opens its GitHub PR against `konflux-central` `main`. The PipelineRun's
application, component, service account, and `rhoai-version` come from
`target_rhoai_version` (`3.6` → `rhoai-v3-6`, `<component>-v3-6`,
`build-pipeline-<component>-v3-6`, `3.6.0`). An older target keeps that older
version's identifiers.

RHOAI krd registration covers both P01 and P02. PR PipelineRuns select P01 and
push PipelineRuns select P02. Their service-account names stay identical
(`build-pipeline-<component>-<version>`), with separate cluster-local accounts
provisioned from each cluster's versioned Component. ODH remains single-cluster.

The final RHOAI action adds each component/image delivery repository association to
`config/component_repo_map.json` on `konflux-central` `main`. GAP uses this map to
select required builds for child PRs. It uses canonical, release-independent component
keys, the shared OS-specific image suffix, and actual delivery repository paths;
conflicts fail without overwriting existing
data. An open PR keeps onboarding in review, and a merged PR is marked done only after
its entries are verified on main. Optional additional components can be listed in
`inputs.component_repo_map` with `component_name` and `image_repository`.

## Jira progress comment

Each run appends a table like the following to the Jira ticket (only when something changed):

```
| Step | Skill              | Status  | Link |
|------|--------------------|---------|------|
| 1    | create-quay-repo   | Done    | MR#123 |
| 2    | konflux-release-data | PR open | MR#456 |
| 3    | odh-konflux-central | Pending | — |
```

## Jira status transitions

| Condition | Jira transition |
|-----------|----------------|
| First step starts | `Open -> In Progress` |
| All PRs/MRs raised, some pending merge | `In Progress -> Review` |
| All steps complete | `Review -> Resolved` |

## Invocation

```
/onboard-konflux-components-for-odh-and-rhoai https://redhat.atlassian.net/browse/RHOAIENG-1234
```

Re-run any number of times. The orchestrator uses Jira labels set by each child skill
(e.g. `quay-mr-raised`, `krd-mr-raised`) as state — it will not re-raise a PR that
has already been raised.
