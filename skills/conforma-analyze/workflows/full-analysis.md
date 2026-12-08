## References (load these before executing)

No additional references needed.

---

# Full Analysis Workflow

## Workflow

When the user asks to show violations, analyze violations, fetch conforma reports, or analyze a conforma report URL:

### Handling user-provided URLs

If the user provides a GitHub URL to a specific report (e.g. `https://github.com/red-hat-data-services/conforma-reporter/blob/rhoai-3.4/prod/release_day/conforma-violations-report.csv`), pass the complete user query unchanged to Step 0 (`init_conforma_run.py`). The deterministic release parser extracts the release from prose or a URL and the release context pipeline (Step 2) resolves it automatically from `context.yaml`. Do NOT pass `--releases` to the fetch script — all downstream steps read from `context.yaml`.

### Execution mode and user input

Interactive mode is the default. The agent presents every script-generated display and question verbatim, then uses the host's supported user-input mechanism. It may continue only after the persisted decision authorizes the next action.

For a run explicitly selected as `unattended-all-writes` at initialization, the scripts emit deterministic actions instead of questions. Follow `unattended_action` or `UNATTENDED_ACTION` exactly. Do not request input, infer a release, skip an unavailable required source, or switch to manual analysis. The run's persisted mode applies only to that run.

Unattended mode does not require user authorization or confirmation for the existing Jira label, Jira ticket, and GitHub guide publication steps. Follow each script's continue action; scripts perform active-run, exact-preview, and artifact checks before writing. This mode does not authorize a new write type or a Git push.

When interactive output contains a question, relay the associated script-generated display first and use its exact `question_text` and `question_options`. Never compose questions in the agent. Tool descriptions and interaction APIs are host-specific and are not part of this workflow contract.

### Sequential execution contract (HARD REQUIREMENT)

The full analysis is a stateful dependency chain. Run exactly one workflow command per tool call, wait for it to finish successfully, and only then start the next stage. Never batch commands with `Promise.all`, parallel shell execution, or multiple independent tool calls when one command consumes another command's output.

| Stage | Must complete before | Required handover |
|-------|----------------------|-------------------|
| Initialize run | prerequisites | active `context.yaml` |
| Prerequisites | context resolution | persisted authentication results |
| Resolve release context | tooling health | confirmed release, environment, policy files, and release date |
| Tooling health | fetch | health result |
| Fetch reports | parse | fetched CSVs and metadata |
| Parse violations | analyze | `violations.yaml` |
| Analyze report | coverage | saved analysis output |
| Coverage cross-reference | Jira labelling and sync | `coverage.json` |
| Jira labelling and sync | guide generation | Jira results |
| Guide generation | presentation | resolution guide and TODO/DONE preview |
| Presentation | final workflow result | validated report, write outcomes, and artifact paths |

Internal parallel work performed by a deterministic script is allowed. It does not change this agent-level ordering contract. If any required stage fails, stop immediately and do not start downstream stages or switch to manual exploration. In interactive mode, follow the Script Failure Policy. In unattended mode, report the script's exact remediation and error without asking a question.

Failure handling is explicit:

| Result | Agent action |
|--------|--------------|
| Required script exits non-zero or a long-task wait returns `failed` | Terminal: report the exact deterministic remediation output, command, and error; stop the workflow. |
| Slack is unavailable | Optional: show the prerequisite result and continue with Slack coverage disabled, as already defined by the workflow. |
| Tooling health is `no_runs` | Warning: show the generated display and continue because the report may still exist. |
| Tooling health is `in_progress` | Use only the emitted bounded monitor command. Recheck health after a successful monitor; stop on timeout or monitor failure. |
| Tooling health is `unhealthy` or `error` | Interactive mode follows the emitted user choice. Unattended mode stops. |
| Jira labelling planning fails | Non-blocking for this optional labelling substep: report the error and continue to Jira ticket discovery, as required by step 8. |

No other failure is recoverable by the agent. “Continue” in a step-specific exception above never authorizes skipping a required stage or presenting a partial report.

### Canonical command and path recovery (HARD REQUIREMENT)

Every command after the one-time bootstrap must use the exact `~/.conforma/bin/conforma_run.sh <script-path> [args...]` form shown below. Do not prepend a skill directory to `~/.conforma/bin`, invoke a workflow script directly, or reconstruct a path from the current working directory.

If the shell reports `script not found`, especially for a path under `~/.conforma/bin`, stop and report the exact command and error. Verify the wrapper's resolved repository root with `~/.conforma/bin/conforma_run.sh --help`, then retry the exact canonical command once. If it fails again, interactive mode follows the Script Failure Policy; unattended mode reports the exact error and stops. Do not use a direct `python3` invocation or an ad-hoc fallback.

### Mode-specific transitions

Do not invent confirmation prompts. In interactive mode, use only questions emitted by workflow scripts. In unattended mode, continue only when the script emits `unattended_action: continue` or `UNATTENDED_ACTION: continue`; stop when it emits `stop`, returns an error, or encounters an unresolved state. A resolved release is accepted by unattended policy only after the resolver validates it.

### Steps

**Script path convention**: Every command below uses `~/.conforma/bin/conforma_run.sh` to resolve the aiops-infra repo root and dispatch to the target Python script. Do NOT use bare `python3` paths — always use the wrapper.

**Important**: Step 0 creates a `context.yaml` file in a timestamped run directory under `~/.conforma/` and sets it as the active run via a `.conforma-active` symlink. It stores `execution_mode` for this run. Step 1 persists prerequisite results (including Slack availability) to context.yaml. Step 2 enriches the context with release and environment data. All subsequent scripts auto-discover the active run directory and read the mode, `release`, `environment`, output paths, and intermediate results from `context.yaml`. **Do NOT pass `--release`, `--releases`, `--environment`, `--run-dir`, `--require-slack`, or output paths as CLI arguments** — the scripts resolve them automatically. Only pass arguments that represent behavioral choices not stored in context.yaml (e.g. `--format markdown`, `--apply`, or `--submit`).

**Filesystem permission prerequisite**: Before Step 0, ensure the command execution environment can write to `~/.conforma/` as well as the repository workspace. If an exact Conforma command emits `CONFORMA_RUNTIME_FAILURE=`, interactive mode follows the permission-retry contract in `skills/conforma/SKILL.md`; unattended mode reports the exact marker and stops without requesting elevated execution. Do not pre-emptively use `sudo`, reconstruct commands, or alter writable roots from the workflow.

### Long-running steps (HARD REQUIREMENT)

Some steps exceed the agent's ~30s foreground command cap (fetching CSVs, and the `ec validate` coverage check most notably). **Do NOT run them as plain foreground commands** — they will time out — and **do NOT improvise a `nohup`/`sleep`/`ps` polling loop** — repeated identical poll commands trigger the harness "repeated identical call" loop detector and the task is aborted.

Instead, route them through the deterministic long-task runner, which owns both the background launch and the wait loop:

```bash
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch <step> <script-path>
```

`launch` returns JSON with a `next_command` field. **Run that `next_command` verbatim.** It is a `wait` call that blocks up to ~25s, returns `status` (`running` / `done` / `failed`) plus a new `next_command` whose `--seq` has incremented. Repeat the returned `next_command` verbatim — never editing it — until `status` is `done` or `failed`. The incrementing `--seq` guarantees no two wait calls are byte-identical, so the loop detector cannot fire no matter how long the step runs.

State is persisted to `<run_dir>/<step>.state.json`, `<run_dir>/<step>.log`, and `<run_dir>/<step>.exit`, so a restarted agent can resume from the files. On `failed`, read `<run_dir>/<step>.log` and report the error before continuing. This mechanism is defined in `scripts/run_long_task.py` and applies to any conforma skill.

0. **Initialize conforma run (REQUIRED before any script)**: Choose the mode for this run. Use the default `interactive` unless the request explicitly selects unattended execution. For an unattended run, pass `--execution-mode unattended-all-writes`; this records the choice in this run's `context.yaml` and enables the existing Jira and GitHub write stages after their scripts authorize them. Never infer this selection from an ordinary analysis request or a previous run.

```bash
python3 scripts/bootstrap_conforma_runtime.py
~/.conforma/bin/conforma_run.sh scripts/init_conforma_run.py "<user_query>"
```

For an explicitly unattended run, add `--execution-mode unattended-all-writes` to the initializer command.

   Pass the complete user query unchanged; the deterministic release parser extracts and normalizes any release embedded in prose. The mode option is the only behavioral choice at initialization. All subsequent steps read parameters and mode from `context.yaml`. The script creates a timestamped run directory under `~/.conforma/`, writes `aiops_infra_root` and `user_query` to `context.yaml`, and sets the `.conforma-active` symlink.

1. **Prerequisites check**: Run `~/.conforma/bin/conforma_run.sh scripts/verify_conforma_prerequisites.py --format json`. Parse the JSON output object.

   If the command exits non-zero, this is a required presentation sequence, not a plain failure message:

   1. Render the JSON `display` field directly as markdown, verbatim and in full. This includes the exact remediation instructions produced by the prerequisite script, including credential URLs and the designated environment-file path. Do not replace it with a paraphrase such as “fix authentication”.
   2. After the display, report the exact failing check and error from the JSON `checks` field.
   3. Stop the workflow. In interactive mode, follow the Script Failure Policy choices. In unattended mode, report the deterministic remediation and stop without asking a question or proceeding with a partial report.

   Do not interpret, reformat, or summarize the `display` field. The user must fix failures before the workflow can continue.

   **Slack is optional.** In interactive mode, if the JSON contains `user_question`, render `display` first and use the emitted question and options verbatim. In unattended mode, the script records Slack as disabled when unavailable and emits no question. Continue with Slack coverage disabled only when the script reports that deterministic action. Required prerequisite failures stop both modes.

2. **Resolve release context**: The script reads `user_query` from context.yaml automatically (written by Step 0). Environment is auto-detected from the query text by `extract_environment()` (parses "stage"/"prod" keywords, defaults to "prod"). The script enriches the existing context.yaml in merge mode (since Step 0 already created it).

   ```bash
   ~/.conforma/bin/conforma_run.sh scripts/resolve_release_context.py
   ```

   The resolver persists its complete result under `steps.resolve.result` in the active `context.yaml`. Do not relay its JSON stdout, parse it manually, reconstruct its Markdown, or compose a question from it.

   Immediately after the resolver command, run the deterministic presenter:

   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py context-confirmation
   ```

   Relay the presenter output exactly as emitted, including all markers. In interactive mode, relay the emitted question before using the host's input mechanism. In unattended mode, follow `UNATTENDED_ACTION`; if the presenter exits non-zero, report its exact error and stop.

   Route using the emitted `BEGIN_CONTEXT_CONFIRMATION_STATUS` marker and `UNATTENDED_ACTION` when present:
   - **`resolved`**: In interactive mode, relay the complete context block and use its exact emitted question. In unattended mode, proceed only with `UNATTENDED_ACTION: continue`. The persisted resolver result must contain the validated upcoming release date; the display must contain every environment-specific policy and self-service exception file, and a missing code-freeze date must include its deterministic reason.
   - **`ambiguous`**: Interactive mode relays the candidate block and asks the exact emitted selection question. Unattended mode stops without selecting a candidate. After an interactive selection, put the selected version directory into `user_query` and rerun context resolution and presentation sequentially:
     Run each command in a separate tool call, waiting for successful completion before starting the next:
     ```bash
     ~/.conforma/bin/conforma_run.sh scripts/conforma_context_ops.py put user_query "<selected_version_dir>"
     ```
     ```bash
     ~/.conforma/bin/conforma_run.sh scripts/resolve_release_context.py
     ```
     ```bash
     ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py context-confirmation
     ```
   - **`list`**: Interactive mode relays the complete available-version block and uses its exact emitted selection question. Unattended mode stops without selecting a release. After an interactive selection, use the same `conforma_context_ops.py put user_query`, resolver, and presenter commands above. If the list is empty, relay the deterministic block and stop; do not guess a version.
   - **`not_found`** or **`error`**: Relay the complete deterministic failure block and stop. Do not guess a release or continue with incomplete context.

   If the user did not mention any release and no version can be extracted, use the resolver’s `--list` mode. It persists the list result when run in the active workflow context:

   ```bash
   ~/.conforma/bin/conforma_run.sh scripts/resolve_release_context.py --list
   ```
   ```bash
   ~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py context-confirmation
   ```

3. **Check tooling health**: Before fetching reports, check the health of conforma infrastructure tools:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-tooling-health/scripts/check_tooling_health.py
```

   The script reads release, environment, and output path from `context.yaml` automatically.

   Parse the JSON output and act on `overall_health` and `unattended_action`. For **all non-healthy states**, render the `display` field from the JSON **as markdown** (not in a code block), then follow the mode-specific behavior:

   - **`"healthy"`** -- proceed silently to step 4 (fetch reports).
   - **`"unhealthy"` or `"error"`** -- interactive mode uses the emitted question and options verbatim; unattended mode stops.
   - **`"in_progress"`** -- follow the emitted bounded monitor command when `unattended_action` is `wait`; after successful monitoring, rerun the health check. Interactive mode may follow its emitted choice instead. Stop on timeout, monitor failure, or an unsafe health result.
   - **`"no_runs"`** -- render the `display` field as markdown, warn ("No conforma-reporter runs found for this branch -- report may not exist") and proceed.

4. **Fetch reports** *(long-running step)*: Fetch CSVs into the active run directory. **This step can take several minutes** and exceeds the ~30s foreground command cap, so it MUST run through the long-task runner (see the "Long-running steps" rule below) — do NOT run it as a plain foreground command, and do NOT improvise a `nohup`/`sleep`/`ps` polling loop.

   If `context.yaml` explicitly contains `environment: prod` and
   `build_type: nightly`, use the gated comparison command below. It fetches
   the production nightly report, production resolution guide, and same-branch
   stage latest report. Otherwise use the ordinary command.

   ```bash
   # 1. Launch the fetch in the background:
   ~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch fetch skills/conforma-report-fetch/scripts/fetch_csv_reports.py
   ```

   For the explicit production-nightly comparison:

   ```bash
   ~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch fetch-nightly-comparison \
     skills/conforma-report-fetch/scripts/fetch_csv_reports.py -- --nightly-comparison
   ```

   Then run the **exact `next_command` string from the JSON output** (a `wait` call). Each round blocks up to ~25s and returns `status` plus a new `next_command` whose `--seq` has incremented. Repeat the returned `next_command` verbatim until `status` is `done` or `failed`:

   ```bash
   # 2. Repeat the returned next_command verbatim until status becomes "done":
   ~/.conforma/bin/conforma_run.sh scripts/run_long_task.py wait fetch --seq 1 --timeout 25
   ```

   If `status` is `failed`, read `<run_dir>/fetch.log`, report the error, and stop the workflow under the Script Failure Policy.

    The script reads release, environment, output directory, and metadata file path from `context.yaml` automatically.

   **Do NOT pass `--releases`** for the standard single-release workflow — the script reads the release from `context.yaml` automatically. The `--releases` flag is ONLY for the rare cross-release comparison use case (when the user explicitly asks to compare multiple releases side by side):

```bash
# ONLY for cross-release comparison — never for the standard workflow:
# (long-running: launch + repeat next_command, as above)
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch fetch skills/conforma-report-fetch/scripts/fetch_csv_reports.py -- --releases rhoai-2.25,rhoai-3.4
```

   To fetch ALL supported releases (rare — only for full-portfolio audits). Use the `--all` target arg (note the `--` separator before the target) and a distinct step name so it does not collide with a standard `fetch`:

```bash
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch fetch-all skills/conforma-report-fetch/scripts/fetch_csv_reports.py -- --all
```

   The ordinary output directory will contain `{release}.csv` (violations) and `{release}-warnings.csv` (warnings) for each release. In gated nightly mode it additionally contains `{release}-stage-latest.csv` and `{release}-prod-conforma-resolution-guide.md`; missing gated artifacts fail the workflow. The `fetch-metadata.json` and `context.yaml` contain source paths, build types, and commit metadata needed by downstream steps.

5. **Parse violations and warnings**: Parse the fetched CSVs into a structured YAML. **Warnings CSVs are parsed by default** — any warning with an enforcement date within 21 days is included as a warning becoming a violation. The parse step also **enriches each component with its owning Jira Component** from the component-maturity catalog (requires VPN + GitLab auth). If the catalog is unreachable, the script fails hard — ensure VPN is active:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/parse_violations.py
```

   The script reads release, environment, reports directory, and output path from `context.yaml` automatically.

   To customize the enforcement threshold:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/parse_violations.py --upcoming-threshold-days 14
```

   For CI/testing only (no catalog enrichment):

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/parse_violations.py --no-catalog
```

6. **Analyze and save**: **Save the output to a file** — do NOT present the analysis in the chat (the complete TODO/DONE preview in step 10 shows the resolution status; the full analysis is in the resolution guide):

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/analyze_csv_report.py --format markdown
```

   The script reads reports directory, violations YAML, metadata file, release, and output path from `context.yaml` automatically. The only required CLI arg is `--format markdown` (default is `text`).

   The script automatically prepends a report header (source CSV URL + generation date) and a staleness warning (if the report is >3 days old).

   The analysis covers:
   - Totals and breakdown by violation code (count, %, affected components)
   - Root cause extraction (untrusted task names, signing keys)
   - Per-component violation patterns (code combinations)
   - **Warnings becoming violations** — policies nearing their enforcement date (within 21 days by default)
   - Prioritized remediation recommendations with resolution %
   - **Jira Component ownership** — component names are annotated with their owning Jira Component (e.g. `odh-vllm-rhel9 (vLLM)`)

   **No chat output from this step.** The analysis is saved to the run directory and included in the full resolution guide.

7. **Cross-reference with exceptions, open Merge Requests, open Jira, and Slack**: After the analysis, run the exception and cross-reference coverage check. This produces a unified table showing each violation alongside its authoritative published-policy Enterprise Contract result, existing exception context, open Merge Requests (classified as *exception* or *remedy*), open Jira tickets, Slack threads (if available), and recommended next steps — which is the **primary output** the user expects when asking to "analyze" a report.

   **Target version checking (HARDCODED — always performed)**: Every Jira ticket found is automatically classified by its `fixVersion` relevance to the currently-analyzed release. Tickets are annotated as:
   - (no annotation) — fixVersion targets the currently analyzed release
   - `⚠️ targets {version}` — fixVersion is set but targets a different/future release (fix exists but won't land in the analyzed release)
   - `⚠️ no fixVersion` — no fixVersion set (unclear which release the fix targets)

   This ensures the user can distinguish between "this violation has a fix landing in the current release" vs "there's a Jira for this but it targets a future release and is NOT a solution for the current report".

   All required auth (GitLab, Jira) was already verified in step 1. Slack coverage is disabled by default. The coverage script retains the opt-in `--require-slack true` flag for runs that explicitly request Slack cross-referencing.

   The script reads violations YAML, CSV path, release, environment, clone directory, metadata file, and output path from `context.yaml` automatically. The script manages the `~/.conforma/konflux-release-data` clone (fresh fetch + reset). It enforces the repo clone policy: it will `git fetch` any existing clone and abort if the remote is unreachable (e.g. VPN down). Never silently use stale data.

    The coverage check always invokes published-policy `ec validate image` using policy files resolved during context confirmation. It refreshes the policy clone, then reads each selected manifest's `metadata.namespace` and `metadata.name` to construct its published policy reference; the release source tenant is not used as the policy namespace. The check can take several minutes and MUST use the long-task runner (see the "Long-running steps" rule below) — do NOT run it as a plain foreground command, and do NOT improvise a `nohup`/`sleep`/`ps` polling loop. The old `--run-ec-validation` flag is retained only as a deprecated compatibility spelling and is not required.

    ```bash
    # 1. Launch the coverage check in the background:
    ~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch coverage skills/conforma-analyze/scripts/violations_coverage.py
    ```

    Then run the **exact `next_command` string from the JSON output**. Each round blocks up to ~25s and returns `status` plus a new `next_command` whose `--seq` has incremented — run the returned command verbatim, and **do NOT stop or change it**, until `status` is `done` or `failed`. The incrementing `--seq` is what keeps this from tripping a harness "repeated identical command" loop detector:

    ```bash
    # 2. Repeat the returned next_command verbatim until status becomes "done":
    ~/.conforma/bin/conforma_run.sh scripts/run_long_task.py wait coverage --seq 1 --timeout 25
    ```

    If `status` is `failed`, read `<run_dir>/coverage.log`, report the error, and stop the workflow under the Script Failure Policy.

    The coverage table is the primary deliverable and is included in the complete TODO/DONE preview (step 11). If needed separately, read `coverage.json` from the run directory and extract the `markdown_table` field — render it directly as markdown (not in a code block).

8. **Plan independent Conforma Jira labelling**: This action is independent of ticket creation and Jira sync. It discovers the currently available Conforma-related tickets, plans additive `conforma` and `conforma-violation` labels, and writes `jira_labelling.json` plus `steps.jira_labelling` to the run context. The preview is read-only.

```bash
~/.conforma/bin/conforma_run.sh scripts/conforma_jira_ticket_ops.py label-conforma-tickets
```

   Render the script's `display` field. If the result has `unattended_action: continue`, immediately apply the exact preview. In interactive mode, relay its `user_question` verbatim and apply only after the user confirms. If there are no planned changes, continue without applying. Stop later write stages and guide publication if an authorized label write fails or is uncertain.

```bash
~/.conforma/bin/conforma_run.sh scripts/conforma_jira_ticket_ops.py label-conforma-tickets --apply
```

   If the user declines, continue with the remaining analysis. A label-planning error is a read-only failure and must be reported independently; it does not prevent Jira ticket discovery. A failed or uncertain label write stops later mutations and guide publication.

9. **Preview and create Jira tickets for Conforma violations**: After the independent labelling action, run the Jira ticket command without `--apply`. This default is read-only and matches tickets independently for every Jira-component group. The preview persists in `context.yaml`; interactive mode includes its exact user question, while unattended mode records `unattended_action: continue` without a question.

The Jira discovery can take several minutes, so run it through the deterministic long-task runner. Launch it first, then run each emitted `next_command` verbatim until the status is `done` or `failed`; if the status is `running`, continue with the newly emitted wait command:

```bash
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch jira-creation-preview scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations
```

```bash
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py wait jira-creation-preview --seq 1 --timeout 25
```

Do not run the presenter until the Jira dry-run has completed successfully. If the long-task status is `failed`, read its log, report the exact error, and stop under the Script Failure Policy.

   The script reads release, environment, coverage violations, and output path from `context.yaml` automatically. The dry-run preview is persisted in `context.yaml` with status `jira_creation_pending_confirmation`; `jira_sync.json` is not written. It proposes new tickets and component-checklist and Jira-component updates for matched open ordinary Conforma violation tickets. Tickets created by `conforma-exception` are excluded. New tickets are created in `RHAI`, assigned the Team value `Rakesh's Team+`, and transitioned to `Refinement`; their Jira Components remain the discovered Konflux-component-to-Jira-component mapping. Their descriptions use an ADF table with `Component`, `violation resolved`, and `Notes` columns; each task item remains labeled `Done`. Existing checklist updates preserve all nodes outside the managed checklist section, refuse stale descriptions, preserve unrelated Jira components, add only missing mapped components, and have both description and component fields read back for verification. Related-ticket links remain part of the creation path; label updates and links are separate operations.

   **Mandatory presentation gate:** In a separate tool call immediately after the dry-run, run:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py jira-creation
```

   Relay the presenter output completely and verbatim. In unattended mode it emits `UNATTENDED_ACTION: continue` when there are proposed changes and no question. In interactive mode it emits the exact question and options from the preview; do not compose or paraphrase them. Apply only after the positive option `Yes, apply Jira changes`. When the presenter emits `no_action_required`, continue without a write. If the presenter exits non-zero or emits an error, stop and do not run the write command.

   If unattended mode emitted `continue`, or the interactive user selected the exact positive option, apply the persisted preview using `--apply`. The script rejects a missing, stale, or changed preview rather than silently rediscovering work. Creation retries each independent group up to three total attempts and reconciles an ambiguous response before retrying. A failed, uncertain, authentication, or permission outcome stops later mutations and publication.

```bash
~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch jira-creation-apply scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations --apply
```

   the standard sync performs ticket creation only. New tickets must be verified in `RHAI`, with Team `Rakesh's Team+`, status `Refinement`, and the discovered Jira Components mapping. If creation succeeds but status or Team verification fails, the created key is recorded as uncertain for reconciliation and is not created again. Label updates, extensions, and links are separate operations, and initial labels and required fields on new tickets are part of ticket creation. The confirmed result writes `jira_sync.json`; the dry-run does not. `jira_sync.json` is authoritative only after the confirmed write run.

10. **Resolution Guide**: The resolution guide is generated deterministically by script and saved to a file. The complete **TODO and DONE preview** is presented in the response; the full guide is published to GitHub only when the run is authorized and the guide passes validation. See step 11 for generation and presentation rules.

11. **Generate the resolution guide**: Run the resolution guide generator on the intermediate outputs from steps 3-9. This produces a unified markdown file combining tooling health, coverage, per-violation resolution guidance (from [`skills/references/violation-catalog.yaml`](../../references/violation-catalog.yaml) with fallback references for uncataloged violations), warnings, and statistical analysis:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/generate_resolution_guide.py
```

   The script reads all inputs (violations YAML, coverage JSON, reports directory, release, metadata file, tooling health JSON, analysis output file) and output paths (guide file, TODO file) from `context.yaml` automatically.

   ---

### Presentation and final result

After guide generation, run the deterministic presenter:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py todo-done
```

Relay the complete content between `BEGIN_VERBATIM_TODO_AND_DONE` and `END_VERBATIM_TODO_AND_DONE` verbatim. The presenter validates every section marker, TODO and DONE inventory, numbering, and source identity accounting before emitting the report. If it fails, stop and report its exact error; never present a partial report.

The presenter also emits the current submission action. In interactive mode, relay its exact question and options after the full report, then continue only after the user selects the positive option. In unattended mode, continue only when it emits `UNATTENDED_ACTION: continue`. Do not ask a question in unattended mode.

12. **Preview and publish the guide**: Run the submit script without arguments to create a read-only preview and persist its current fingerprint. In interactive mode, relay its generated question and wait for the positive answer. In unattended mode, require `unattended_action: continue`. Both modes publish only through `--submit`, which validates the same run's guide, release, environment, metadata, and authorization before writing.

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/submit_resolution_guide.py
```

If authorized, run:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/submit_resolution_guide.py --submit
```

Guide publication also performs its existing cleanup and follow-up Jira comments after a successful publication. Report its deterministic results. If publication fails, do not retry with manual API calls or perform other writes; record the failed stage in the final result.

13. **Persist and present the final workflow result**: After all stages finish, or after a stage stops with failure, persist the deterministic result from the active run:

```bash
~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py workflow-result
```

If a failure is not reflected by a persisted stage status, pass its stage name with `--failed-stage <stage>`. Relay the returned JSON verbatim. It records execution mode, completed and failed stages, warnings, authorized and verified writes, and generated artifact paths. `completed` requires every required stage and authorized write to succeed; `partial` records a generated report with an incomplete write; `failed` records a required-stage or validation failure. Never infer a successful result from the presence of a report alone.
