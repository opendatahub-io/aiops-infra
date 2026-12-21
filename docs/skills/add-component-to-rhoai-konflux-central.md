# add-component-to-rhoai-konflux-central

Adds the push-event Tekton PipelineRun definition for a new RHOAI component to
`rhoai-konflux-central`, targeting the version-specific release branch.

**Applies to:** RHOAI only
**Pipeline step:** 5a (push pipeline)
**Blocked by:** `onboard-component-to-konflux-release-data` (krd) must merge.

## Repository touched

**`red-hat-data-services/konflux-central`** — `https://github.com/red-hat-data-services/konflux-central`

## File created

```
pipelineruns/<repo-name>/.tekton/<component-name>-<version>-push.yaml
```

The PipelineRun YAML configures:
- Source repo, branch, context path, and Dockerfile from `component_onboarding_details.yaml`
- Target architectures (multi-arch build matrix)
- Konflux push-event trigger with `konflux_cluster == "stone-prod-p02"`
- Git authentication through the Pipelines as Code secret workspace

## Git authentication workspace

Generated push PipelineRuns include the following binding under `spec`, matching
the pull-request PipelineRuns:

```yaml
workspaces:
- name: git-auth
  secret:
    secretName: '{{ git_auth_secret }}'
```

Pipelines as Code resolves `git_auth_secret` to the Git credentials secret for
the run. The shared build pipeline uses this workspace for repository cloning
and dependency prefetch.

## PR raised

| Field | Value |
|-------|-------|
| Target repo | `red-hat-data-services/konflux-central` |
| Target branch | `rhoai-<VERSION_X>.<VERSION_Y>` (e.g. `rhoai-3.5`) |
| Title | `Add <component_name>-<version> PipelineRun for <repo_name>` |

## Jira update

Label added: `rkc-pr-raised`  
Comment: PR URL posted to the onboarding ticket.

## Pull-request pipeline

This skill creates only the push PipelineRun. The pull-request PipelineRun is handled
separately by [create-pull-pipelines-in-rhoai-konflux-central](create-pull-pipelines-in-rhoai-konflux-central.md),
which opens its PR against `main`. Both files take application, component, and
service account from the same `target_rhoai_version`.

Both use `build-pipeline-<component_name>-<VERSION_VAR>` in `rhoai-tenant`.
The push run uses the P02 account; the PR run uses the separate P01 account
with the same name. Konflux provisions these from each cluster's versioned
Component. No P02 service-account token or hardcoded
`redhat-appstudio-staginguser-pull-secret` pod override is copied to P01.

Both PipelineRun files are rendered by the same script
(`scripts/render_rhoai_pipelinerun.sh`). The push file uses the ticket's
`architectures`; the PR file always builds `linux/x86_64` and
`linux-m2xlarge/arm64`. Both include the
`rpms-signature-scan` resource override, `build-source-image`, and
`build-image-index`, and neither sets PipelineRun-level `timeouts`. The PR file
also emits `version=on-pr-{{revision}}` and
`io.openshift.tags=<component_name>` as `additional-labels`; the push file does
not. Component-specific `build-args` are intentionally not generated and can be
added manually when a component needs them.

After the `okc` and `pull_pipelines` PRs merge, the `bundle` step verifies the
P02 push build and then the pull-request build on its configured cluster. The PR verification opens a
temporary `DO NOT MERGE` PR in the component repository and closes it after the
build result is known.
