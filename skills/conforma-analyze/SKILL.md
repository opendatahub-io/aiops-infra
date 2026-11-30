---
name: conforma-analyze
description: Fetch and expose RHOAI Conforma violation report data from conforma-reporter. Trace when specific violations appeared or disappeared via CSV git history. Handles violation analysis and deterministic report cross-reference with Jira and GitLab Merge Requests, but not policy exception management.
user-invocable: true
---

# Conforma Analyze

Fetch and expose Conforma violation report data for RHOAI releases. This skill retrieves CSV violation reports from the private [conforma-reporter](https://github.com/red-hat-data-services/conforma-reporter) repository and parses them into a structured YAML index.

## HARD RULE: No Custom Analysis

**Every Conforma report analysis MUST follow the complete deterministic workflow (steps 0–13) in `workflows/full-analysis.md`. No exceptions.**

Prohibited actions — the agent MUST NEVER:
- Run `analyze_csv_report.py --csv <file>` directly to produce ad-hoc summaries
- Truncate script output (e.g. `| head`, `| tail`, `2>&1 | head -N`)
- Skip any required workflow step (parse, analyze, exception cross-reference, generate resolution guide)
- Summarize or paraphrase CSV contents manually instead of running the scripts
- Present partial results as a "quick summary" before completing all steps
- Invent or compose analysis output that was not produced by the deterministic scripts
- Interpret, reformat, or summarize script output
- Write its own version of the resolution guide instead of rendering the script-generated file verbatim
- Show only a subset of violations (e.g. only "uncovered" ones) — the FULL guide for ALL violations must be presented
- In interactive mode, ask about submission before the complete generated TODO/DONE preview is presented

## Execution modes

Interactive mode is the default. It presents generated confirmation questions and waits for the user's response before applying Jira changes or publishing the guide.

Select `unattended-all-writes` explicitly when initializing a run to let the scripts continue without questions. This mode does not require user authorization or confirmation for existing Jira and GitHub write stages. Scripts apply those writes when active-run, exact-preview, and artifact checks pass. The choice is persisted in that run's `context.yaml`; it does not carry over to another run. Unattended execution stops on ambiguous release data, failed required checks, invalid artifacts, missing authentication, unsafe tooling health, or any failed script stage. It must not switch to manual analysis.

The run initializer accepts `--execution-mode unattended-all-writes`. Omit this option for interactive mode. A running workflow reads the persisted mode; do not infer it from the request or an earlier run.

**Output presentation**: See [script-output-presentation.md](../references/script-output-presentation.md). In short: plain-text output goes in a code block (copy-to-clipboard), markdown output is rendered directly. Content is always verbatim — no LLM interpretation. If output is not informative enough, the fix belongs in the script.

**Presentation gate**: Use `present_conforma_output.py context-confirmation` immediately after release-context resolution, `present_conforma_output.py jira-creation` immediately after the Jira preview, and `present_conforma_output.py todo-done` after resolution-guide generation. These presenter modes are the only scripts that add presentation markers or relay-envelope instructions. Relay their complete marked output verbatim; never relay resolver JSON, stop after the TODO group, omit DONE sections, reconstruct, summarize, or replace any generated table with prose. In interactive mode, use the emitted `question_text` and `question_options` without changing them. In unattended mode, follow the emitted `UNATTENDED_ACTION` and do not request input.

If the user only asks "does a report exist?" — answer the existence question (branch check + fetch attempt) and then **ask** whether to run the full analysis. Never produce partial analysis output as a substitute for the full workflow.

**Violation of this rule is a hard failure.** If you catch yourself about to do any of the above, STOP immediately and follow the workflow from step 1.

## Execution Contract: One Workflow Stage at a Time

The full analysis workflow is stateful. Every stage writes inputs for later stages, so dependent stages MUST run in order and in separate tool calls. Complete one command successfully before starting the next command.

The agent MUST NOT use `Promise.all`, parallel shell commands, ad-hoc backgrounding, manual polling, or a manually reconstructed path for workflow stages. Use the exact wrapper command shown by the workflow. The only permitted background execution is the deterministic `run_long_task.py` runner, and every wait command it emits MUST be copied verbatim.

Internal parallelism implemented by a deterministic workflow script, such as independent prefetches inside `violations_coverage.py`, is script-owned and does not permit the agent to run workflow stages concurrently.

If a command reports `script not found` or a path under `~/.conforma/bin` instead of the repository root, STOP. Report the exact command and error, then retry only the canonical `~/.conforma/bin/conforma_run.sh <script-path> [args...]` command after confirming the wrapper's resolved repository root. Never bypass the wrapper or switch to manual exploration.

For a `CONFORMA_RUNTIME_FAILURE=` marker, interactive mode follows the exact one-time, user-approved elevated-execution retry contract in `skills/conforma/SKILL.md`. Unattended mode must not request elevated execution; report the exact command, marker, and error, then stop. A long-task result marked `origin: long_task` and `retryable: false` is terminal in both modes: report its log and do not relaunch the target.

### Required prerequisite-failure presentation

The prerequisite command returns a JSON object even when it exits with status 1. On a required-check failure, always present its `display` field verbatim first. That field is the authoritative, deterministic remediation message and must not be reduced to a generic authentication summary. Then report the exact failed check and error. In interactive mode, ask the user to choose the applicable Script Failure Policy option. In unattended mode, stop without asking a question or continuing with a partial report.

---

This skill analyzes **violations** and performs the report workflow's deterministic cross-reference with Enterprise Contract coverage, Merge Requests, Jira tickets, and Slack. It does not manage policy exceptions; for exception management, see the `conforma-exception` skill. Output from this skill is consumed by `conforma-exception`'s `--assess-expired` mode -- see the "Managing Expired Exceptions" section in `conforma-exception`'s SKILL.md for the full cross-skill workflow.

## Violations-First Philosophy

When presenting violation data — whether standalone or when handing off to the `conforma-exception` skill — always frame violations as issues to be **resolved in component code first**. Conforma exceptions are a last resort for cases where the violation genuinely cannot be fixed within the release timeline (e.g., third-party RPM signing keys that Red Hat cannot control). Never default to suggesting "create an exception" without first acknowledging the code-fix path.

## Prerequisites

**Setup:** See [README.md](README.md) for installation and one-time authentication setup.

**Execution rules:** Read and follow [`skills/references/script-execution-rules.md`](../references/script-execution-rules.md) — all scripts in this workflow require unrestricted network access and must not be run in a restricted sandbox.

**Output presentation:** Read and follow [`skills/references/script-output-presentation.md`](../references/script-output-presentation.md) — all script output must be presented verbatim using the format rules defined there.

**Step 0 — Initialize run**: Before running any analysis script, initialize a conforma run with `init_conforma_run.py` (see `workflows/full-analysis.md`). This creates `context.yaml` with `aiops_infra_root`, `user_query`, and the selected execution mode. The bootstrap command is the one direct pre-wrapper setup command; all workflow commands after it use `~/.conforma/bin/conforma_run.sh`. The initializer is the only workflow command where user input appears on the command line. All subsequent steps use fixed commands that read parameters from `context.yaml`. The prerequisites check (step 1) persists authentication results, including Slack availability, to `context.yaml` via `update_step()`. Slack coverage is disabled by default. Published-policy Conforma validation coverage is mandatory for ordinary analysis and builds each policy reference from `metadata.namespace` and `metadata.name` in the refreshed policy file resolved into `context.yaml`.

**Always run the unified prerequisite check first**:

```bash
~/.conforma/bin/conforma_run.sh scripts/verify_conforma_prerequisites.py --fix
```

This single command verifies:
- Python dependencies installed
- `~/.conforma/.env` exists with tokens
- Infrastructure discovered (GITLAB_HOST, KONFLUX_CLUSTER_DOMAIN)
- GitHub authentication (conforma-reporter access)
- GitLab authentication (VPN + token)
- Jira authentication (token + email)
- Slack authentication (slackdump + session)

All required checks must pass before proceeding to the workflow. Slack is optional: follow its emitted question when present, and continue with Slack coverage disabled when the user declines or Slack is unavailable. If any required check fails, the `--fix` flag shows remediation instructions. For first-time setup, the primary path is infrastructure discovery (GITLAB_HOST + TENANT) — see the conforma [README.md](README.md).

**Component-maturity catalog** (required for Jira Component enrichment): The parse step enriches every component with its owning Jira Component from the component-maturity catalog. This requires VPN and GitLab auth. The parse script will clone/refresh the catalog automatically and fail hard if the catalog is unreachable:

```bash
~/.conforma/bin/conforma_run.sh scripts/component_catalog_ops.py ensure-repo
```

**Context confirmation gate:** Release context resolution must provide the upcoming release date before the workflow can continue. The confirmation display must list all environment-specific Conforma policy files and self-service exception files used by downstream checks. A code-freeze date is optional, but when unavailable it must be displayed as `Unknown` with a deterministic reason; `Already passed` is valid only when a fetched code-freeze date is earlier than today. Relay the generated confirmation display verbatim.

## Remote Data Access Policy

When fetching data from remote repositories (GitLab, GitHub):

- **ALWAYS** use the skill scripts (which use Python `requests` + API tokens internally)
- **NEVER** use `find` to locate local clones, `cd` into them, or `git checkout`/`git show` on a local working tree
- **NEVER** assume a local clone is up-to-date or on the correct branch
- **NEVER** shell out to `gh`, `curl`, or `glab` — all API access is handled by Python scripts

Local clones on a dev workstation may be on a feature branch, days out of date, or modified with uncommitted changes. The scripts use remote APIs to guarantee you always read the canonical, production state of the repository.

## Data Sources

Reports are fetched from:
- **Repo**: `red-hat-data-services/conforma-reporter` (private)
- **Branch per release**: `rhoai-2.25`, `rhoai-3.3`, `rhoai-3.4`, etc.
- **Violations file**: `prod/release_day/conforma-violations-report.csv`
- **Warnings file**: `prod/release_day/conforma-warnings-report.csv`
- **Columns**: `type`, `component_name`, `image`, `message`, `effective_on`, `code`, `title`, `description`, `solution`

Both files are fetched and analyzed by default:

- **Violations CSV**: rows with `type=violation` — current policy violations.
- **Warnings CSV**: rows with `type=warning` — policies not yet enforced. Once a warning's `effective_on` enforcement date passes, it becomes an enforced violation. Warnings enforced **within 3 weeks** (21 days) are surfaced as **warnings becoming violations**, giving teams time to act before enforcement begins.

## Counting Model

- **Violation** = code + component + details. Each distinct failing check is one violation. The "details" are rule-specific (e.g. specific package for sbom rules, nothing extra for hermetic). In the CSV, the `message` field encodes the details — same message on different image digests = same violation, different message = different violation.
- Each violation corresponds to one exception entry if an exception is needed.
- **Image occurrences** (CSV rows) include digest-level duplication and are reported as context only ("Source CSV rows" in the Summary table).
- All TODO, analysis, and resolution guide metrics MUST use violation counts, not code counts.
- Violation codes (e.g. `hermetic_task.hermetic`) are grouping labels, not counting units.
- Coverage is binary: each violation either has an exception or does not. There is no "partially covered" category.
- All counting uses `scripts/conforma_counting.py` — no script may independently compute violation counts.
- All counting, formatting, and presentation is done by scripts. The agent presents script output verbatim. The agent MUST NOT compute violation counts, percentages, or coverage metrics itself.

## Resolution report contract

The generated resolution guide and `conforma-todo-and-done.md` preview are
two presentations of the same deterministic report block. The block always
contains the complete fixed section inventory, with every logical section
rendered exactly once under either `## TODO` or `## DONE`. A section is TODO
when it has outstanding work, a required input is missing or unknown, or its
evaluation failed. Only deterministic evidence of no remaining work is DONE.
Missing release dates, missing coverage data, malformed tooling data, and
other technical uncertainty are TODO conditions and MUST never become false
green DONE sections.

The fixed TODO/DONE inventory is: Tooling health; violations without an
exception or open Merge Request; expiring exceptions without an open Merge
Request; expiring exceptions whose open Merge Request expires before release;
expiring exceptions whose open Merge Request extends past release; violations
with an open Merge Request expiring before release; violations addressed by
open Merge Requests not yet merged; warnings becoming violations before
release; and warnings becoming violations after release. Generic exception
expiry records are informational and appear separately in a `## WARNINGS`
section after `## DONE`; they are not TODO/DONE inventory sections.

Each section has a stable machine-readable marker immediately before its
heading, such as `<!-- conforma-section: tooling -->`. Validators use these
markers and the generated bodies, not human titles or a variable heading list.
TODO and DONE numbering is independent and starts at `#0`; Tooling is always
`TODO #0` when it needs work and `DONE #0` when healthy. The covered reported
violations evidence section is always present in DONE, including when its
count is zero.

Source violation accounting uses atomic identities containing violation code,
component, and semantic detail, while retaining the full violation code for
policy matching. Every source CSV violation has exactly one owning section.
Other sections may show secondary references, including overlapping expiry or
warning evidence, but those references MUST NOT count as additional owners.
The generator MUST fail if an identity is missing, duplicated, or left
unclassified. Exception and warning work-item counts remain separate from the
source CSV violation count and must be labelled as such.


## Workflow Routing

| Intent | Workflow file |
|--------|---------------|
| Full violation analysis (fetch, parse, analyze, coverage, Jira sync, guide) | Read `workflows/full-analysis.md` |
| Regenerate/refresh the resolution guide for the active run (rendering only, no re-fetch) | Read `workflows/regenerate-guide.md` |
| Trace when a violation appeared/disappeared | Read `workflows/violation-history.md` |

## Output Format

The output is a YAML file (human-reviewable, supports inline comments for annotation between skill runs). It is wrapped in a `violation_data` top-level key for future handover document embedding.

The `violations_by_rule` index uses **full rule codes** (with extracted suffixes, e.g. `rpm_signature.allowed:9386b48a1a693c5c`) as keys. Each rule entry includes a `base_code` field to support fallback prefix matching by downstream consumers.

Each entry in `violations_by_component` includes a `jira_component` field (string or null) mapping the Konflux component to its owning Jira Component from the component-maturity catalog. A top-level `catalog_enriched: true/false` flag indicates whether catalog enrichment was performed. This data is consumed by `analyze_csv_report.py` (via `--violations-yaml`) and `violations_coverage.py` to annotate outputs with ownership information.

When warnings CSVs are present, the output also includes an `upcoming_violations` section with `by_rule`, `by_component`, and `summary` sub-keys. These are warnings that will become enforced violations once their `effective_on` date passes. Each rule entry includes `effective_on` (the enforcement deadline) and `days_until_effective` (countdown to enforcement). Upcoming `by_component` entries also carry `jira_component` when catalog enrichment is active.

See `parse_violations.py` for the complete output schema.

## Rule Code Extraction

The CSV `code` column contains base rules only (e.g. `rpm_signature.allowed`), while policy files use full rules with suffixes (e.g. `rpm_signature.allowed:9386b48a1a693c5c`). The `parse_violations.py` script deterministically extracts the full rule code from the `message` column using regex patterns per rule family. If no suffix can be extracted, the base code is used as-is.

## CSV Fetch Mechanism

CSV fetching is delegated to the **`conforma-report-fetch`** skill (`fetch_csv_reports.py`). See that skill's SKILL.md for data source details, fallback paths, and release auto-detection.

When the active context explicitly contains `environment: prod` and
`build_type: nightly`, the workflow uses the fetcher's gated comparison mode.
The guide then compares the production nightly CSV with the same-branch stage
latest CSV and renders newly absent violations as TODO #1. Missing artifacts or
source metadata fail the workflow; they are never interpreted as resolved
violations.

This skill's parsing layer (`parse_violations.py`) is decoupled from the fetch layer and accepts any directory of CSV files via `--reports-dir`, making it compatible with any fetch method.
