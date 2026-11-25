#!/usr/bin/env python3
"""check_tooling_health — Check the health of conforma infrastructure tools.

PUBLIC API:
    load_catalog(catalog_path) -> dict  [line 45]
    classify_failure(log_text, tool_config) -> dict | None  [line 239]
    check_tool_health(tool_id, repo, workflow_file, release, max_runs, token, catalog, environment) -> dict  [line 266]
    check_all_tools(release, environment, max_runs, catalog_path) -> dict  [line 375]
    main() -> int  [line 476]

INTERNAL SECTIONS:
    Main: _get_tool_config, _fetch_workflow_runs, _parse_run, _classify_health, _count_consecutive_failures, ... (+3 more)

DEPENDENCIES: argparse, conforma_context_ops, datetime, github_ops, json, pathlib, requests, sys, yaml

"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _setup_env  # noqa: F401, E402

import conforma_context_ops  # noqa: E402
import requests  # noqa: E402
import yaml  # noqa: E402

import github_ops  # noqa: E402

GITHUB_API = "https://api.github.com"
CATALOG_PATH = Path(__file__).resolve().parent.parent.parent / "references" / "tooling-health-catalog.yaml"


# ---------------------------------------------------------------------------
# Catalog loading
# ---------------------------------------------------------------------------


def load_catalog(catalog_path: Path | None = None) -> dict:
    """Load the tooling-health-catalog.yaml."""
    path = catalog_path or CATALOG_PATH
    if not path.exists():
        return {"tools": []}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {"tools": []}


def _get_tool_config(catalog: dict, tool_id: str) -> dict | None:
    """Get tool configuration from the catalog."""
    for tool in catalog.get("tools", []):
        if tool.get("id") == tool_id:
            return tool
    return None


# ---------------------------------------------------------------------------
# GitHub Actions API
# ---------------------------------------------------------------------------


def _fetch_workflow_runs(
    repo: str,
    workflow_file: str,
    release: str,
    max_runs: int,
    token: str,
    environment: str,
) -> dict:
    """Fetch recent workflow runs from GitHub Actions API, filtered by release and environment.

    The conforma-reporter workflow runs on ``main`` via workflow_dispatch and
    encodes the target release and environment in the run's ``display_title`` (e.g.
    ``"Conforma Reporter (target env: prod): rhoai-3.5-ea.2 (nightly)"``).
    We fetch a larger page of runs without a branch filter and then filter
    client-side to those whose display_title contains both the release name
    and the target environment.

    Returns dict with either 'runs' key (list) or 'error' key (str).
    """
    url = f"{GITHUB_API}/repos/{repo}/actions/workflows/{workflow_file}/runs"
    fetch_size = max(max_runs * 5, 30)
    params = {"per_page": fetch_size}
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
    except requests.RequestException as exc:
        return {"error": f"GitHub API request failed: {exc}"}

    if resp.status_code == 404:
        return {"error": f"Workflow not found (HTTP 404): {repo}/{workflow_file}"}
    if resp.status_code == 401:
        return {"error": "GitHub authentication failed (HTTP 401). Check GITHUB_TOKEN."}
    if resp.status_code == 403:
        text = resp.text[:200]
        if "rate limit" in text.lower():
            return {"error": f"GitHub API rate limit exceeded: {text}"}
        return {"error": f"GitHub API access denied (HTTP 403): {text}"}
    if resp.status_code != 200:
        return {"error": f"GitHub API error (HTTP {resp.status_code}): {resp.text[:300]}"}

    try:
        data = resp.json()
    except (ValueError, KeyError) as exc:
        return {"error": f"Failed to parse GitHub API response: {exc}"}

    all_runs = data.get("workflow_runs", [])
    env_marker = f"target env: {environment}"
    matched = [
        r
        for r in all_runs
        if release in (r.get("display_title") or "") and env_marker in (r.get("display_title") or "")
    ]

    return {"runs": matched[:max_runs]}


def _parse_run(run: dict) -> dict:
    """Extract relevant fields from a workflow run object."""
    return {
        "id": run.get("id"),
        "status": run.get("status", ""),
        "conclusion": run.get("conclusion"),
        "created_at": run.get("created_at", ""),
        "updated_at": run.get("updated_at", ""),
        "url": run.get("html_url", ""),
        "head_sha": run.get("head_sha", "")[:12],
        "run_attempt": run.get("run_attempt", 1),
    }


# ---------------------------------------------------------------------------
# Health classification
# ---------------------------------------------------------------------------

HEALTH_PRIORITY = {
    "error": 0,
    "unhealthy": 1,
    "in_progress": 2,
    "no_runs": 3,
    "healthy": 4,
}
REPORT_FRESHNESS_WINDOW = timedelta(days=3)


def _run_is_recent(run: dict, now: datetime, freshness_window: timedelta) -> bool:
    """Return whether a workflow run timestamp is within the freshness window."""
    if run.get("status") == "completed":
        timestamp_text = run.get("updated_at") or run.get("created_at") or ""
    else:
        timestamp_text = run.get("created_at") or ""
    if not timestamp_text:
        return False
    if not isinstance(timestamp_text, str):
        return False

    try:
        timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp >= now - freshness_window


def _classify_health(
    runs: list[dict], now: datetime | None = None, freshness_window: timedelta = REPORT_FRESHNESS_WINDOW
) -> dict:
    """Classify health status from a list of parsed runs.

    Returns a health dict with status, reason, consecutive_failures, last_success.
    """
    reference_time = now or datetime.now(timezone.utc)
    freshness = {
        "recent_run_within_window": any(_run_is_recent(run, reference_time, freshness_window) for run in runs),
        "recent_run_cutoff": (reference_time - freshness_window).isoformat().replace("+00:00", "Z"),
    }

    if not runs:
        return {
            "status": "no_runs",
            "reason": "No workflow runs found for this branch",
            "consecutive_failures": 0,
            "last_success": None,
            **freshness,
        }

    latest = runs[0]

    if latest["status"] != "completed":
        return {
            "status": "in_progress",
            "reason": f"Run #{latest['id']} is {latest['status']} (started {latest['created_at'][:10]})",
            "consecutive_failures": 0,
            "last_success": _find_last_success(runs[1:]),
            "in_progress_run": {
                "id": latest["id"],
                "status": latest["status"],
                "created_at": latest["created_at"],
                "url": latest["url"],
            },
            **freshness,
        }

    if latest["conclusion"] == "success":
        return {
            "status": "healthy",
            "reason": f"Latest run #{latest['id']} succeeded ({latest['updated_at'][:10]})",
            "consecutive_failures": 0,
            "last_success": {
                "id": latest["id"],
                "completed_at": latest["updated_at"],
                "url": latest["url"],
            },
            **freshness,
        }

    consecutive = _count_consecutive_failures(runs)
    last_success = _find_last_success(runs)

    reason = f"Latest run failed ({latest['updated_at'][:10]})"
    if latest["conclusion"] == "cancelled":
        reason = f"Latest run was cancelled ({latest['updated_at'][:10]})"

    return {
        "status": "unhealthy",
        "reason": reason,
        "consecutive_failures": consecutive,
        "last_success": last_success,
        **freshness,
    }


def _count_consecutive_failures(runs: list[dict]) -> int:
    """Count consecutive non-success completed runs from the start."""
    count = 0
    for run in runs:
        if run["status"] != "completed":
            continue
        if run["conclusion"] == "success":
            break
        count += 1
    return count


def _find_last_success(runs: list[dict]) -> dict | None:
    """Find the most recent successful run in the list."""
    for run in runs:
        if run["status"] == "completed" and run["conclusion"] == "success":
            return {
                "id": run["id"],
                "completed_at": run["updated_at"],
                "url": run["url"],
            }
    return None


# ---------------------------------------------------------------------------
# Symptom matching
# ---------------------------------------------------------------------------


def classify_failure(log_text: str, tool_config: dict) -> dict | None:
    """Match log text against known failure mode symptoms.

    Returns the matching failure_mode dict or None (falls back to unknown_failure).
    """
    failure_modes = tool_config.get("failure_modes", [])
    unknown = None

    for mode in failure_modes:
        if mode.get("id") == "unknown_failure":
            unknown = mode
            continue
        symptoms = mode.get("symptoms", [])
        if not symptoms:
            continue
        for symptom in symptoms:
            if symptom.lower() in log_text.lower():
                return mode

    return unknown


# ---------------------------------------------------------------------------
# Main check logic
# ---------------------------------------------------------------------------


def check_tool_health(
    tool_id: str,
    repo: str,
    workflow_file: str,
    release: str,
    max_runs: int,
    token: str,
    catalog: dict,
    environment: str,
    now: datetime | None = None,
) -> dict:
    """Check health for a single tool. Returns a tool status dict."""
    tool_config = _get_tool_config(catalog, tool_id) or {}
    workflow_url = f"https://github.com/{repo}/actions/workflows/{workflow_file}"

    result = _fetch_workflow_runs(repo, workflow_file, release, max_runs, token, environment=environment)

    if "error" in result:
        failure_info = classify_failure(result["error"], tool_config)
        return {
            "name": tool_id,
            "type": "github_actions_workflow",
            "workflow_url": workflow_url,
            "total_runs_checked": 0,
            "latest_run": None,
            "recent_runs": [],
            "health": {
                "status": "error",
                "reason": result["error"],
                "consecutive_failures": 0,
                "last_success": None,
            },
            "failure_classification": failure_info,
        }

    raw_runs = result["runs"]
    parsed_runs = [_parse_run(r) for r in raw_runs]
    health = _classify_health(parsed_runs, now=now)

    tool_result = {
        "name": tool_id,
        "type": "github_actions_workflow",
        "workflow_url": workflow_url,
        "total_runs_checked": len(parsed_runs),
        "latest_run": parsed_runs[0] if parsed_runs else None,
        "recent_runs": parsed_runs,
        "health": health,
    }

    if health["status"] == "unhealthy":
        tool_result["failure_classification"] = classify_failure(health.get("reason", ""), tool_config)

    return tool_result


def _render_display(tools_results: list[dict]) -> str:
    """Render a markdown table summarising tool health with clickable run links.

    No section header is included — consumers prepend their own.
    Returns empty string when *tools_results* is empty.
    """
    if not tools_results:
        return ""

    lines = [
        "| Tool | Status | Latest Run | Consecutive Failures | Last Success |",
        "|------|--------|------------|---------------------|--------------|",
    ]

    for tool in tools_results:
        name = tool.get("name", "unknown")
        health = tool.get("health", {})
        status = health.get("status", "unknown").upper()
        consecutive = health.get("consecutive_failures", 0)

        latest_run = tool.get("latest_run")
        if latest_run:
            run_id = latest_run.get("id", "")
            run_url = latest_run.get("url", "")
            conclusion = latest_run.get("conclusion") or latest_run.get("status", "")
            run_date = latest_run.get("updated_at", "")[:10]
            latest_cell = f"[#{run_id}]({run_url}) -- {conclusion} ({run_date})"
        else:
            latest_cell = "N/A"

        last_success = health.get("last_success")
        if last_success:
            ls_id = last_success.get("id", "")
            ls_url = last_success.get("url", "")
            ls_date = last_success.get("completed_at", "")[:10]
            success_cell = f"[#{ls_id}]({ls_url}) ({ls_date})"
        else:
            success_cell = "None found"

        lines.append(f"| {name} | {status} | {latest_cell} | {consecutive} | {success_cell} |")

    unhealthy_tools = [t for t in tools_results if t.get("health", {}).get("status") in ("unhealthy", "error")]
    if unhealthy_tools:
        names = ", ".join(t.get("name", "unknown") for t in unhealthy_tools)
        lines.extend(
            [
                "",
                f"**⚠ WARNING: The violation data in this report may be stale because the {names} workflow is failing.**",
            ]
        )

    lines.append("")
    return "\n".join(lines)


def check_all_tools(
    release: str,
    environment: str,
    max_runs: int = 5,
    catalog_path: Path | None = None,
    now: datetime | None = None,
) -> dict:
    """Check health for all tools defined in the catalog.

    Returns the full tooling-health JSON structure.
    """
    token = github_ops.get_token()
    if not token:
        return {
            "release": release,
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tools": [],
            "overall_health": "error",
            "error": "No GitHub token found (set GITHUB_TOKEN in ~/.conforma/.env)",
        }

    catalog = load_catalog(catalog_path)
    tools_results = []

    for tool_def in catalog.get("tools", []):
        tool_result = check_tool_health(
            tool_id=tool_def["id"],
            repo=tool_def["repo"],
            workflow_file=tool_def["workflow_file"],
            release=release,
            max_runs=max_runs,
            token=token,
            catalog=catalog,
            environment=environment,
            now=now,
        )
        tools_results.append(tool_result)

    overall = _compute_overall_health(tools_results)

    result: dict = {
        "release": release,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tools": tools_results,
        "overall_health": overall,
        "display": _render_display(tools_results),
    }

    problematic_tools = [
        tool for tool in tools_results if tool.get("health", {}).get("status") in ("unhealthy", "error", "in_progress")
    ]
    has_stale_problematic_tool = any(
        not tool.get("health", {}).get("recent_run_within_window", False) for tool in problematic_tools
    )

    if overall in ("unhealthy", "error") and has_stale_problematic_tool:
        unhealthy = [t for t in tools_results if t.get("health", {}).get("status") in ("unhealthy", "error")]
        parts = []
        for t in unhealthy:
            health = t.get("health", {})
            n = health.get("consecutive_failures", 0)
            ls = health.get("last_success") or {}
            ls_date = ls.get("completed_at", "")[:10] if ls else "unknown"
            ls_url = ls.get("url", "")
            ls_info = f"last success {ls_date} ({ls_url})" if ls_url else f"last success {ls_date}"
            parts.append(f"{t['name']}: {n} consecutive failure(s), {ls_info}")
        result["question_text"] = (
            f"Conforma reporter is UNHEALTHY for {release}: {'; '.join(parts)}. "
            "The violation report may be stale or incomplete. Proceed with analysis anyway?"
        )
        result["question_options"] = ["Yes, continue", "No, stop here"]
    elif overall == "in_progress" and has_stale_problematic_tool:
        in_progress = [t for t in tools_results if t.get("health", {}).get("status") == "in_progress"]
        parts = []
        for t in in_progress:
            latest = t.get("latest_run", {})
            run_id = latest.get("id", "unknown")
            started = latest.get("created_at", "")[:16].replace("T", " ") if latest.get("created_at") else "unknown"
            health = t.get("health", {})
            ls = health.get("last_success") or {}
            ls_date = ls.get("completed_at", "")[:10] if ls else "unknown"
            parts.append(f"{t['name']}: run #{run_id} started {started}")
        result["question_text"] = f"A conforma-reporter run is in progress for {release} ({'; '.join(parts)}). Choose:"
        result["question_options"] = [
            f"Use last completed report ({ls_date})",
            "Wait for current run to finish (up to 60 min)",
        ]

    return result


def _monitor_launch_command(tool: dict) -> str | None:
    """Build the bounded monitor command for one in-progress workflow run."""
    latest_run = tool.get("latest_run")
    workflow_url = tool.get("workflow_url")
    if not isinstance(latest_run, dict) or not isinstance(workflow_url, str):
        return None

    run_id = latest_run.get("id")
    if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id <= 0:
        return None

    parsed_url = urlsplit(workflow_url)
    path_parts = [part for part in parsed_url.path.split("/") if part]
    if (
        parsed_url.scheme != "https"
        or parsed_url.netloc != "github.com"
        or len(path_parts) < 5
        or path_parts[2:4] != ["actions", "workflows"]
        or not all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in path_parts)
    ):
        return None

    repo_url = f"https://github.com/{path_parts[0]}/{path_parts[1]}"
    return (
        "~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch tooling-health-monitor "
        "scripts/run_github_workflow.py -- monitor "
        f"--repo-url {repo_url} --run-id {run_id} --timeout 60 --poll-interval 60"
    )


def apply_execution_mode(result: dict, execution_mode: str) -> dict:
    """Attach deterministic unattended health actions while preserving interactive results."""
    if execution_mode == "interactive":
        return result

    output = result.copy()
    output.pop("question_text", None)
    output.pop("question_options", None)
    if execution_mode != "unattended_all_writes":
        output["unattended_action"] = "stop"
        output["unattended_reason"] = "invalid_execution_mode"
        return output

    health = output.get("overall_health")
    actions = {
        "healthy": ("continue", "reporter_healthy"),
        "no_runs": ("continue", "no_reporter_runs"),
        "unhealthy": ("stop", "reporter_unhealthy"),
        "error": ("stop", "tooling_health_error"),
    }
    if health in actions:
        output["unattended_action"], output["unattended_reason"] = actions[health]
        if health == "no_runs":
            output["unattended_warning"] = "No conforma-reporter runs were found; a violation report may not exist."
        return output

    if health == "in_progress":
        tools_in_progress = [
            tool for tool in output.get("tools", []) if tool.get("health", {}).get("status") == "in_progress"
        ]
        monitor_commands = [_monitor_launch_command(tool) for tool in tools_in_progress]
        if not tools_in_progress or any(command is None for command in monitor_commands):
            output["unattended_action"] = "stop"
            output["unattended_reason"] = "monitor_target_unavailable"
            return output
        output["unattended_action"] = "wait"
        output["unattended_reason"] = "reporter_run_in_progress"
        output["monitor_launch_commands"] = monitor_commands
        return output

    output["unattended_action"] = "stop"
    output["unattended_reason"] = "unknown_tooling_health"
    return output


def _compute_overall_health(tools: list[dict]) -> str:
    """Compute worst health status across all tools."""
    if not tools:
        return "error"

    worst_priority = max(HEALTH_PRIORITY.values())
    for tool in tools:
        status = tool.get("health", {}).get("status", "error")
        priority = HEALTH_PRIORITY.get(status, 0)
        worst_priority = min(worst_priority, priority)

    for status, priority in HEALTH_PRIORITY.items():
        if priority == worst_priority:
            return status
    return "error"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="Check health of conforma infrastructure tools")
    parser.add_argument(
        "--run-dir",
        default=None,
        help="Conforma run directory (auto-discovered from ~/.conforma/.conforma-active if omitted)",
    )
    parser.add_argument(
        "--release",
        default=None,
        help="Release branch name (e.g. rhoai-3.5-ea.1)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output JSON file path (default: stdout)",
    )
    parser.add_argument(
        "--max-runs",
        type=int,
        default=5,
        help="Maximum number of recent runs to check per tool (default: 5)",
    )
    parser.add_argument(
        "--environment",
        default=None,
        choices=["prod", "stage"],
        help="Target environment to filter workflow runs",
    )
    parser.add_argument(
        "--catalog",
        default=None,
        help="Path to tooling-health-catalog.yaml (default: auto-detect)",
    )
    args = parser.parse_args()

    context = None
    run_dir = None
    try:
        run_dir = conforma_context_ops.discover_run_dir(args.run_dir)
        context = conforma_context_ops.load(run_dir)
    except FileNotFoundError:
        if args.run_dir:
            raise

    environment = conforma_context_ops.resolve_arg(args, "environment", context, "environment")
    release = conforma_context_ops.resolve_arg(args, "release", context, "application.release")

    output_file = args.output
    if output_file is None and run_dir:
        output_file = str(Path(run_dir) / "tooling-health.json")

    catalog_path = Path(args.catalog) if args.catalog else None
    result = check_all_tools(release, environment=environment, max_runs=args.max_runs, catalog_path=catalog_path)
    execution_mode = context.get("execution_mode", "interactive") if context else "interactive"
    result = apply_execution_mode(result, execution_mode)

    output_json = json.dumps(result, indent=2)

    if output_file:
        output_path = Path(output_file)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(output_json, encoding="utf-8")
        print(f"Tooling health written to {output_path}", file=sys.stderr)
    else:
        print(output_json)

    if run_dir:
        step_outputs: dict = {"health_json": "tooling-health.json"}
        if "unattended_action" in result:
            step_outputs["unattended_action"] = result["unattended_action"]
            step_outputs["unattended_reason"] = result["unattended_reason"]
            step_status = {
                "continue": "completed",
                "wait": "in_progress",
                "stop": "failed",
            }[result["unattended_action"]]
        else:
            step_status = "completed"
        conforma_context_ops.update_step(run_dir, "tooling_health", step_status, **step_outputs)

    return 0


if __name__ == "__main__":
    sys.exit(main())
