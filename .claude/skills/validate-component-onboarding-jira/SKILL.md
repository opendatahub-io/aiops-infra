---
name: validate-component-onboarding-jira
description: Pre-flight validation tool for ODH component onboarding. Given a Jira issue URL, fetches issue details, downloads the component_onboarding_details.yaml attachment, and validates it against the JSON Schema. Use before invoking the full onboarding automation to confirm a ticket meets all schema requirements.
allowed-tools: Bash
user-invocable: true
---

# Validate Component Onboarding Jira

Pre-flight validation for ODH component onboarding. Given a Jira issue URL, this skill:
1. Fetches all details of the Jira issue and saves them as JSON
2. Downloads the `component_onboarding_details.yaml` attachment from the issue
3. Validates the YAML against the `component_onboarding_details.schema.json` schema in the skill assets

RHOAI tickets must include `architectures`, `target_rhoai_version` (canonical form, e.g. `3.4` or `3.4-ea-2`), and `release_category` (`Generally Available` or `Tech Preview`) in addition to the common required fields. ODH tickets must include `build_type`. When `build_type` is `Release`, ODH tickets must also include `odh_release_tag` (the version tag for the release, e.g. `2.21.0`).

Any failure is a hard blocker. The skill exits with a clear error message.

## Prerequisites

- `uv` must be installed and in PATH
- `JIRA_USER_EMAIL` environment variable must be set to your Atlassian account email
  - Set: `export JIRA_USER_EMAIL='you@example.com'`
- `JIRA_API_TOKEN` environment variable must be set with an Atlassian Cloud API token
  - Create at: https://id.atlassian.com/manage-profile/security/api-tokens
  - Set: `export JIRA_API_TOKEN='your-api-token-here'`
- `GITHUB_TOKEN` is required when validating components in private GitHub repositories
  - The token must have read access to the component repository
- Optional: `JIRA_SERVER` (default: `https://redhat.atlassian.net`)



## Usage

```
/validate-component-onboarding-jira https://redhat.atlassian.net/browse/RHOAIENG-1234
```

The user may also say "validate RHOAIENG-1234" or paste the URL. If only a key is given (e.g., `RHOAIENG-1234`), construct the URL: `https://redhat.atlassian.net/browse/RHOAIENG-1234`.

## Implementation

## Locate Scripts Directory

```bash
SCRIPTS_DIR="${AIOPS_INFRA_DIR:-/tmp/aiops-infra}/scripts"
if [[ ! -d "$SCRIPTS_DIR" ]]; then
  echo "ERROR: scripts directory not found at $SCRIPTS_DIR"
  echo "  Set AIOPS_INFRA_DIR to the root of the aiops-infra checkout."
  exit 1
fi
```

## Step 0: Check prerequisites

Check if `JIRA_USER_EMAIL`, `JIRA_SERVER`, and `JIRA_API_TOKEN` environment variables are set.
If `JIRA_SERVER` is not set then set the default value as https://redhat.atlassian.net
If `JIRA_USER_EMAIL` or `JIRA_API_TOKEN` is not set, tell the user:

> It requires Jira API credentials to be set to validate the jira. Set the environment variables:
> ```
> export JIRA_USER_EMAIL=you@example.com
> export JIRA_API_TOKEN=your-api-token
> export JIRA_SERVER=https://your-site.atlassian.net  # optional
> ```
> To create an Atlassian Cloud API token, go to https://id.atlassian.com/manage-profile/security/api-tokens
>
> After environment variables are set, re-run `/validate-component-onboarding-jira`.

If not set, tell the user and stop.

### Step 2: Create working directory

Extract the issue ID from the URL — the last non-empty path segment.
For `https://redhat.atlassian.net/browse/RHOAIENG-1234`, the issue ID is `RHOAIENG-1234`.

```bash
eval "$(bash "$SCRIPTS_DIR/init_workdir.sh" --jira-url "$JIRA_URL")"
echo "Working directory: $WORKDIR"
```

### Step 3: Fetch Jira issue details

Run from inside the working directory so the output file lands there:

```bash
(cd <absolute_path>/<issue_id> && uv run --script "$SCRIPTS_DIR/fetch_jira_details.py" <jira_url>)
```

On success: `<issue_id>/component_onboarding_details.json` is created.
On failure (exit code 1): display the script's stderr, then attempt a best-effort Jira update (it may also fail if credentials are the root cause — suppress any error from the update call), then stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 1 (Fetch Jira Details).

Could not fetch issue details. This is typically caused by:
- An invalid or expired JIRA_API_TOKEN
- An incorrect issue key
- A network or permissions issue

Please check your credentials and issue key, then re-run /validate-component-onboarding-jira." 2>/dev/null || true
```

Then stop with: `"ERROR in Step 1 (Fetch Jira Details): <message>. Aborting."`

### Step 4: Download YAML attachment

Run from inside the working directory:

```bash
(cd <absolute_path>/<issue_id> && uv run --script "$SCRIPTS_DIR/download_jira_attachment.py" <jira_url> component_onboarding_details.yaml)
```

On success: `<issue_id>/component_onboarding_details.yaml` is created.
On failure (exit code 1): display stderr, update the Jira issue, then stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 2 (Download Attachment).

The required attachment 'component_onboarding_details.yaml' was not found on this issue.

Please attach a valid 'component_onboarding_details.yaml' file to this ticket and re-run /validate-component-onboarding-jira."
```

Then stop with: `"ERROR in Step 2 (Download Attachment): <message>. Aborting."`

### Step 5: Validate YAML against schema

```bash
uv run --script "$SCRIPTS_DIR/validate_yaml_schema.py" \
  "$WORKDIR/component_onboarding_details.yaml" \
  "${AIOPS_INFRA_DIR:-/tmp/aiops-infra}/schemas/component_onboarding_details.schema.json"
```

On success (exit code 0): print "Validation passed." and continue to the branch check below.
On failure (exit code 1): capture all stderr output as `<validation_errors>`, display them, update the Jira issue with the specific errors, then stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 3 (Schema Validation).

The 'component_onboarding_details.yaml' attachment did not pass schema validation.

Errors found:
<validation_errors>

Please fix the YAML, re-upload it as an attachment to this ticket, and re-run /validate-component-onboarding-jira."
```

Then stop with: `"ERROR in Step 3 (Schema Validation): The YAML failed validation. See errors above. Aborting."`

#### Step 5b: Cross-validate repo_branch for RHOAI

Read `inputs.product_context` and `inputs.repo_branch` from the downloaded YAML.

If `product_context == "RHOAI"`:
- Read `inputs.target_rhoai_version` (canonical form, e.g. `3.5` or `3.5-ea-1`).
- Derive the expected branch using this exact bash:
  ```bash
  TARGET_RHOAI_VERSION=$(grep -m1 'target_rhoai_version:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"'"'")
  if echo "$TARGET_RHOAI_VERSION" | grep -qE '^[0-9]+\.[0-9]+-ea-[0-9]+$'; then
    EXPECTED_BRANCH="rhoai-$(echo "$TARGET_RHOAI_VERSION" | sed 's/-ea-/-ea./')"
  elif echo "$TARGET_RHOAI_VERSION" | grep -qE '^[0-9]+\.[0-9]+$'; then
    EXPECTED_BRANCH="rhoai-$TARGET_RHOAI_VERSION"
  else
    echo "ERROR: Cannot parse target_rhoai_version '${TARGET_RHOAI_VERSION}'" >&2; exit 1
  fi
  REPO_BRANCH=$(grep -m1 'repo_branch:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}')
  ```
- If `repo_branch != expected_branch`, update Jira and stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 3b (Branch Cross-Validation).

For RHOAI components, repo_branch must match the target version.
  target_rhoai_version : <target_rhoai_version>
  expected repo_branch : <expected_branch>
  actual repo_branch   : <repo_branch>

Please correct repo_branch in the YAML, re-upload it, and re-run /validate-component-onboarding-jira."
```

Then stop with: `"ERROR in Step 3b (Branch Cross-Validation): repo_branch '<repo_branch>' does not match expected '<expected_branch>'. Aborting."`

### Step 5c: Dockerfile validation

When isolated test mode is enabled, validate `repo_url` against the test GitHub
organization before accessing the component repository:

```bash
if [[ "${AIOPS_TEST_REPO_MODE:-false}" == "true" ]]; then
  REPO_URL=$(grep -m1 'repo_url:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"')
  bash "$SCRIPTS_DIR/check_test_repo_overrides.sh" --component-repo-url "$REPO_URL"
fi
```

**For ODH CI and Release, skip Dockerfile validation and proceed to Step 6.**
For RHOAI, check PQC and digest pins for the configured build file.

Read `inputs.repo_url`, `inputs.repo_branch`, `inputs.context_path`, and
`inputs.dockerfile_path` from the downloaded YAML using `awk` — do NOT use
`sed 's/.*: *//'` as it strips the `https:` prefix:

```bash
REPO_URL=$(grep -m1 'repo_url:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"'"'")
REPO_BRANCH=$(grep -m1 'repo_branch:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"'"'")
CONTEXT_PATH=$(grep -m1 'context_path:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"'"'")
DOCKERFILE_PATH=$(grep -m1 'dockerfile_path:' "$WORKDIR/component_onboarding_details.yaml" | awk '{print $2}' | tr -d '"'"'")
```

Set `BUILD_TARGET` from the onboarding build's configured `--target`, if available.
Otherwise leave it unset and report the script's last-stage assumption.
Pass image ARG overrides from the optional `inputs.build_args` mapping in the YAML
via `--build-arg NAME=VALUE` when present (e.g. a digest-pinned `BASE_IMAGE`).
Construct the raw GitHub URL and run both checks:

```bash
REPO_RAW_BASE="${REPO_URL/github.com/raw.githubusercontent.com}"
CLEAN_CTX="${CONTEXT_PATH%/}"; CLEAN_CTX="${CLEAN_CTX#./}"
if [[ -z "$CLEAN_CTX" || "$CLEAN_CTX" == "." ]]; then
  DOCKERFILE_RAW_URL="${REPO_RAW_BASE}/${REPO_BRANCH}/${DOCKERFILE_PATH}"
else
  DOCKERFILE_RAW_URL="${REPO_RAW_BASE}/${REPO_BRANCH}/${CLEAN_CTX}/${DOCKERFILE_PATH}"
fi

TARGET_ARGS=()
IMAGE_OVERRIDES=()
# Populate IMAGE_OVERRIDES from the optional inputs.build_args mapping in the
# YAML (NAME -> VALUE), e.g. a digest-pinned BASE_IMAGE.
while IFS= read -r pair; do
  IMAGE_OVERRIDES+=("$pair")
done < <(awk '
  /^  build_args:[[:space:]]*$/ { in_args = 1; next }
  in_args && (/^[^ ]/ || /^  [^ ]/) { in_args = 0 }
  in_args {
    line = $0; sub(/^ +/, "", line)
    name = line; sub(/:.*/, "", name)
    value = line; sub(/^[^:]*:[[:space:]]*/, "", value)
    gsub(/^["'\''"]|["'\''"]$/, "", value)
    if (name != "" && value != "") print name "=" value
  }
' "$WORKDIR/component_onboarding_details.yaml")
for override in "${IMAGE_OVERRIDES[@]}"; do
  TARGET_ARGS+=(--build-arg "$override")
done
if [[ -n "${BUILD_TARGET:-}" ]]; then
  TARGET_ARGS+=(--target "$BUILD_TARGET")
fi
uv run --script "$SCRIPTS_DIR/check_dockerfile_digests.py" \
  --dockerfile-url "$DOCKERFILE_RAW_URL" --require-pqc "${TARGET_ARGS[@]}"
```

On **exit 0**: print `Dockerfile validation passed.` and continue.

On **exit 2** (Dockerfile not reachable): update Jira and stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 5c (Dockerfile Validation).

Could not fetch the Dockerfile at:
  $DOCKERFILE_RAW_URL

Ensure the repo_url, repo_branch, context_path, and dockerfile_path in the YAML are correct
and that the Dockerfile exists on the specified branch. For private repositories, ensure
GITHUB_TOKEN is set and has read access to the repository."
```

Then stop with: `ERROR in Step 5c (Dockerfile Validation): Could not fetch Dockerfile. Aborting.`

On **exit 1** (policy or digest violation): capture stderr as `<dockerfile_errors>`, update Jira and stop:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-failed" \
  --remove-label "validation-successful" \
  --comment "Validation failed at Step 5c (Dockerfile Validation).

The Dockerfile at $DOCKERFILE_RAW_URL failed validation:

<dockerfile_errors>

RHOAI onboarding requires the shipped stage to run update-crypto-policies --set DEFAULT:PQ --no-reload after any policy changes.

Please update the Dockerfile and re-run /validate-component-onboarding-jira."
```

Then stop with: `ERROR in Step 5c (Dockerfile Validation): Dockerfile policy or digest check failed. Aborting.`

---

### Step 6: Update Jira on success and report

Check whether the `validation-successful` label is already present on the issue
(from the JSON fetched in Step 3):

```bash
ALREADY_VALIDATED=$(jq -r '[.fields.labels[] | select(. == "validation-successful")] | length > 0' \
  "$WORKDIR/component_onboarding_details.json")
```

If `ALREADY_VALIDATED == "true"`, skip the comment — just update labels and status silently:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-successful" \
  --remove-label "validation-failed" \
  --status "In Progress"
```

If `ALREADY_VALIDATED != "true"`, post the full success comment:

```bash
uv run --script "$SCRIPTS_DIR/update_jira_issue.py" <jira_url> \
  --add-label "validation-successful" \
  --remove-label "validation-failed" \
  --comment "Validation passed for <issue_id>.

All pre-flight checks completed successfully:
- Jira issue details fetched
- component_onboarding_details.yaml attachment downloaded
- Schema validation passed

This ticket is ready for onboarding automation. Moving to In Progress." \
  --status "In Progress"
```

Then print:

```
Validation complete for <issue_id>.

  component_onboarding_details.json  — Jira issue details saved
  component_onboarding_details.yaml  — Attachment downloaded
  Schema validation            — PASSED
  Jira issue updated           — label: validation-successful, status: In Progress

The Jira ticket is valid and ready for onboarding automation.
Output files are in: ./<issue_id>/
```

## Error reference

| Error | Message |
|-------|---------|
| JIRA_USER_EMAIL not set | "JIRA_USER_EMAIL is not set. Set it to your Atlassian account email: export JIRA_USER_EMAIL='you@example.com'." |
| JIRA_API_TOKEN not set | "JIRA_API_TOKEN is not set. Create an API token at https://id.atlassian.com/manage-profile/security/api-tokens, then export JIRA_API_TOKEN='your-token'." |
| Issue not found / no access | Script 1 exits 1; display its stderr |
| Attachment not found | Script 2 exits 1; display its stderr (includes list of available attachments) |
| YAML fails schema | Script 3 exits 1; display all field-level errors from stderr |
| `repo_branch` / `target_rhoai_version` mismatch | Step 5b; correct the YAML and re-upload |
| Dockerfile not reachable (exit 2) | Step 5c; check repo_url, repo_branch, context_path, dockerfile_path, and `GITHUB_TOKEN` access for private repositories |
| Dockerfile validation failed (exit 1) | Follow Step 5c diagnostics for digest pins and runtime PQC policy |
| uv not installed | "uv is not installed. Install with: curl -LsSf https://astral.sh/uv/install.sh | sh" |
