#!/usr/bin/env python3
"""Resolve a user's release query into a validated Konflux application context.

Queries the konflux-release-data GitLab tree for actual version directories,
matches against the user's input, and outputs a JSON result with full
environment context for confirmation before proceeding with a conforma workflow.

Usage:
    python3 scripts/resolve_release_context.py --query "rhoai-3.5-ea.1"
    python3 scripts/resolve_release_context.py --query "rhoai.3-5 ea2"
    python3 scripts/resolve_release_context.py --query "3.4"
    python3 scripts/resolve_release_context.py --list
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

import conforma_context_ops
import conforma_context_confirmation_ops
import conforma_release_component_ops
import conforma_jira_ops
import gitlab_ops
import konflux_environment
import release_dates
from conforma_report_source_ops import csv_urls_for_release  # noqa: E402


# ---------------------------------------------------------------------------
# Pure derivation functions
# ---------------------------------------------------------------------------


def version_to_release(version_dir: str) -> str:
    """Derive conforma-reporter branch from version directory name.

    v3.5-ea.1 -> rhoai-3.5-ea.1
    v3.4      -> rhoai-3.4
    """
    return "rhoai-" + version_dir.lstrip("v")


def version_to_konflux_app(version_dir: str) -> str:
    """Derive Konflux Application name from version directory name.

    v3.5-ea.1 -> rhoai-v3-5-ea-1
    v3.4      -> rhoai-v3-4
    """
    return "rhoai-" + version_dir.replace(".", "-")


# ---------------------------------------------------------------------------
# Input parsing
# ---------------------------------------------------------------------------


def extract_environment(raw: str) -> tuple[str, str]:
    """Extract environment (stage/prod) from a user query.

    Returns (cleaned_query, environment).  Environment defaults to "prod"
    when the user does not specify one.
    """
    text = raw.strip()
    env = "prod"
    cleaned = re.sub(r"\b(stage|prod)\b", "", text, flags=re.IGNORECASE)
    if re.search(r"\bstage\b", text, re.IGNORECASE):
        env = "stage"
    elif re.search(r"\bprod\b", text, re.IGNORECASE):
        env = "prod"
    return cleaned.strip(), env


def _normalize_version_candidate(text: str) -> str | None:
    """Normalize one release-shaped string into a version directory name."""
    parsed = conforma_release_component_ops.parse_release(text)
    if not parsed:
        return None
    canonical = parsed["canonical"].removeprefix("rhoai-")
    return f"v{canonical}"


def parse_query(raw: str) -> str | None:
    """Extract and normalize a release from a user query.

    Accepts both a release-shaped query and prose containing one, such as
    ``conforma report for rhoai-3.6-ea2``. Returns the candidate version
    directory name (for example, ``v3.5-ea.1``) or ``None`` if no release is
    present.
    """
    text, _ = extract_environment(raw)
    text = text.strip().lower()
    if not text:
        return None

    # Fast path for the documented release-only forms.
    normalized = _normalize_version_candidate(text)
    if normalized:
        return normalized

    # The workflow stores the original user query in context.yaml. Extract a
    # release-shaped token here so callers do not need to interpret prose.
    release_pattern = re.compile(
        r"(?<![a-z0-9])"
        r"(?:rhoai[\s.\-]*)?v?\d+(?:[.\-]\d+)"
        r"(?:[\s.\-]*ea[\s.\-]*\d+)?"
        r"(?![a-z0-9])",
        re.IGNORECASE,
    )
    for match in release_pattern.finditer(text):
        normalized = _normalize_version_candidate(match.group(0))
        if normalized:
            return normalized
    return None


# ---------------------------------------------------------------------------
# GitLab discovery
# ---------------------------------------------------------------------------


def list_version_dirs(cluster_id: str, tenant: str) -> list[str]:
    """List version directories from the konflux-release-data GitLab tree."""
    gl = gitlab_ops.get_client()
    project_path = os.environ.get("GITLAB_PROJECT", "releng/konflux-release-data")
    project = gl.projects.get(project_path)
    tree_path = f"tenants-config/cluster/{cluster_id}/tenants/{tenant}"

    items: list[dict] = []
    page = 1
    while True:
        batch = project.repository_tree(path=tree_path, per_page=100, page=page, ref="main")
        if not batch:
            break
        items.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    return sorted(item["name"] for item in items if item.get("type") == "tree" and re.match(r"^v\d", item["name"]))


# ---------------------------------------------------------------------------
# Matching logic
# ---------------------------------------------------------------------------


def match_versions(candidate: str, available: list[str]) -> list[str]:
    """Match a candidate against available version directories.

    Returns list of matches. Exact match takes priority; if no exact match,
    returns all prefix matches.
    """
    if candidate in available:
        return [candidate]

    prefix_matches = [v for v in available if v.startswith(candidate)]
    return prefix_matches


# ---------------------------------------------------------------------------
# Output formatting
# ---------------------------------------------------------------------------


def _build_links(
    cluster_domain: str,
    policy_dir: str,
    gitlab_host: str,
    gitlab_project: str,
    policy_files: list[str],
    app_slug: str,
    tenant: str = "",
    konflux_app: str = "",
    environment: str = "",
    self_service_files: list[str] | None = None,
) -> dict:
    """Build clickable URLs for cluster, policy dir, and policy files."""
    links: dict[str, str | list[dict[str, str]]] = {}
    if cluster_domain:
        base = konflux_environment.build_konflux_ui_url(cluster_domain)
        if tenant and konflux_app:
            links["cluster_console"] = f"{base}/ns/{tenant}/applications/{konflux_app}"
        else:
            links["cluster_console"] = f"{base}/"
    if gitlab_host and policy_dir:
        links["policy_dir"] = f"https://{gitlab_host}/{gitlab_project}/-/tree/main/{policy_dir}"
        relevant = [f for f in policy_files if app_slug and app_slug in f]
        if environment and relevant:
            relevant = [f for f in relevant if f"-{environment}." in f]
        if relevant:
            links["policy_files"] = [
                {
                    "name": f,
                    "url": f"https://{gitlab_host}/{gitlab_project}/-/blob/main/{policy_dir}/{f}",
                }
                for f in sorted(relevant)
            ]
    if self_service_files and gitlab_host:
        links["self_service_exception_files"] = [
            {
                "name": f,
                "url": f"https://{gitlab_host}/{gitlab_project}/-/blob/main/exceptions/{f}",
            }
            for f in sorted(self_service_files)
        ]
    return links


def _format_resolved(
    query: str,
    version_dir: str,
    cluster_domain: str,
    tenant: str,
    policy_dir: str,
    environment: str,
    links: dict | None = None,
    end_of_support: str | None = None,
    code_freeze_date: str | None = None,
    code_freeze_source: str = "",
    code_freeze_reason: str = "",
    upcoming_release_date: str | None = None,
    upcoming_release_source: str = "",
    eos_source: str = "",
    current_date: date | None = None,
    source_csv_urls: list[str] | None = None,
    target_version: str | None = None,
) -> str:
    release = version_to_release(version_dir)
    app = version_to_konflux_app(version_dir)

    app_text = app
    cluster_text = cluster_domain
    if links and links.get("cluster_console"):
        console_url = links["cluster_console"]
        app_text = f"[{app}]({console_url})"

    policy_dir_text = policy_dir
    if links and links.get("policy_dir"):
        policy_dir_text = f"[{policy_dir}]({links['policy_dir']})"

    policy_file_links = []
    if links and links.get("policy_files"):
        policy_file_links = [f"[{f['name']}]({f['url']})" for f in links["policy_files"]]
    self_service_file_links = []
    if links and links.get("self_service_exception_files"):
        self_service_file_links = [
            f"[exceptions/{f['name']}]({f['url']})" for f in links["self_service_exception_files"]
        ]

    import release_dates
    from conforma_constants import (
        NOT_YET_AVAILABLE_NOTE,
        NOT_YET_AVAILABLE_SOURCE_CSV_NOTE,
        NOT_YET_AVAILABLE_SOURCE_CSV_GENERATED_NOTE,
        NOT_YET_AVAILABLE_SOURCE_CSV_ROWS_NOTE,
        NOT_YET_AVAILABLE_TOTAL_VIOLATIONS_NOTE,
        ROW_LABEL_GENERATED,
        ROW_LABEL_SOURCE_CSV,
        ROW_LABEL_SOURCE_CSV_SUPPORTED_LOCATIONS,
        ROW_LABEL_SOURCE_CSV_GENERATED,
        ROW_LABEL_SOURCE_CSV_ROWS,
        ROW_LABEL_TOTAL_VIOLATIONS,
        csv_paths_for_environment,
    )

    eos_text = end_of_support if end_of_support else f"Unknown (not in {release_dates.RELEASE_DATA_LINK})"
    version_label = release_dates.format_version_label(release)
    product_pages_url = release_dates.PRODUCT_PAGES_URL
    supported_source_paths = csv_paths_for_environment(environment)
    supported_source_urls = source_csv_urls or csv_urls_for_release(release, environment)
    supported_source_links = "<br>".join(
        f"- [{source_path}]({url})"
        for source_path, url in zip(supported_source_paths, supported_source_urls, strict=True)
    )

    lines = [
        "### Conforma Workflow \u2014 Context Confirmation",
        "",
        "| Field | Value |",
        "|-------|-------|",
        f"| **{ROW_LABEL_GENERATED}** | {NOT_YET_AVAILABLE_NOTE} |",
        f"| **User requested** | {query} |",
        f"| **Release branch** | {release} |",
        f"| **Environment** | {environment} |",
        *(
            [
                f"| **{conforma_context_confirmation_ops.JIRA_ROW_LABEL}** | "
                f"[{conforma_context_confirmation_ops.JIRA_ROW_LABEL}]"
                f"({conforma_context_confirmation_ops.build_conforma_violation_jira_url(target_version)}) |"
            ]
            if target_version
            else []
        ),
        f"| **{ROW_LABEL_SOURCE_CSV_SUPPORTED_LOCATIONS}** | {supported_source_links} |",
        f"| **{ROW_LABEL_SOURCE_CSV}** | {NOT_YET_AVAILABLE_SOURCE_CSV_NOTE} |",
        f"| **{ROW_LABEL_SOURCE_CSV_GENERATED}** | {NOT_YET_AVAILABLE_SOURCE_CSV_GENERATED_NOTE} |",
        f"| **{ROW_LABEL_SOURCE_CSV_ROWS}** | {NOT_YET_AVAILABLE_SOURCE_CSV_ROWS_NOTE} |",
        f"| **{ROW_LABEL_TOTAL_VIOLATIONS}** | {NOT_YET_AVAILABLE_TOTAL_VIOLATIONS_NOTE} |",
        f"| **Konflux Application** | {app_text} |",
        f"| **Cluster domain** | {cluster_text} |",
        f"| **Tenant** | {tenant} |",
        f"| **Conforma policy dir** | {policy_dir_text} |",
    ]
    if policy_file_links:
        files_cell = "<br>".join(f"- {link}" for link in policy_file_links)
        lines.append(f"| **Conforma policy files** | {files_cell} |")
    if self_service_file_links:
        files_cell = "<br>".join(f"- {link}" for link in self_service_file_links)
        lines.append(f"| **Conforma self-service exception files** | {files_cell} |")
    if code_freeze_date:
        comparison_date = current_date or date.today()
        freeze_date = date.fromisoformat(code_freeze_date)
        if freeze_date < comparison_date:
            status = "already passed"
        elif freeze_date == comparison_date:
            status = "today"
        else:
            status = "upcoming"
        cf_source_text = f" based on {code_freeze_source or release_dates.RELEASE_DATA_LINK},"
        lines.append(
            f"| **Code freeze ({version_label})** | {code_freeze_date} — {status}{cf_source_text} "
            f"verify on [Product Pages]({product_pages_url}) |"
        )
    else:
        reason = (
            code_freeze_reason
            or f"code-freeze date was not found in [rhai-release-data.yaml]({release_dates.RELEASE_DATA_LINK})"
        )
        if code_freeze_reason and "rhai-release-data.yaml" not in code_freeze_reason:
            reason = f"{code_freeze_reason} in [rhai-release-data.yaml]({release_dates.RELEASE_DATA_LINK})"
        lines.append(
            f"| **Code freeze ({version_label})** | Unknown — {reason}; source: {release_dates.RELEASE_DATA_LINK} |"
        )
    if upcoming_release_date:
        upcoming_source_text = f" based on {upcoming_release_source}," if upcoming_release_source else ""
        lines.append(
            f"| **Release date ({version_label})** | {upcoming_release_date} —{upcoming_source_text} verify on [Product Pages]({product_pages_url}) |"
        )
    eos_source_text = f" based on {eos_source}," if eos_source else ""
    lines.append(
        f"| **End of Support ({version_label})** | {eos_text} —{eos_source_text} verify on [Product Pages]({product_pages_url}) |"
    )
    lines.append(
        "| **RHOAI Conforma doc** | [Conforma for RHOAI](https://docs.google.com/document/d/1LsHzcZ2TAIIc4slqAdMnDBovYa2EzgOD8bWx-QXR8kM/edit?tab=t.0#heading=h.5j6svfi94fr3)"
        " — reference only, superseded by conforma-* AI skills |"
    )
    lines.extend(
        [
            "",
            "*Source: GitLab tree (konflux-release-data, main branch)*",
        ]
    )
    return "\n".join(lines)


def _format_ambiguous(query: str, candidates: list[str]) -> str:
    lines = [
        "### Conforma Workflow \u2014 Multiple Matches",
        "",
        f"User requested: **{query}**",
        "",
        "| # | Version | Release | Application |",
        "|---|---------|---------|-------------|",
    ]
    for i, v in enumerate(candidates, 1):
        release = version_to_release(v)
        app = version_to_konflux_app(v)
        lines.append(f"| {i} | {v} | {release} | {app} |")
    lines.extend(["", "Please select which version to use."])
    return "\n".join(lines)


def _format_not_found(query: str, available: list[str], tenant: str, cluster_id: str) -> str:
    lines = [
        "### Conforma Workflow \u2014 Version Not Found",
        "",
        f"User requested: **{query}**",
        "",
        f"No matching version found in tenant `{tenant}` on cluster `{cluster_id}`.",
        "",
        "**Available versions:**",
        "",
        "| Version | Release | Application |",
        "|---------|---------|-------------|",
    ]
    for v in available:
        release = version_to_release(v)
        app = version_to_konflux_app(v)
        lines.append(f"| {v} | {release} | {app} |")
    return "\n".join(lines)


def _format_error(messages: list[str]) -> str:
    lines = [
        "### Conforma Workflow \u2014 Context Resolution Failed",
        "",
    ]
    for msg in messages:
        lines.append(msg)
    lines.extend(
        [
            "",
            "Run prerequisites check first:",
            "",
            "```",
            "~/.conforma/bin/conforma_run.sh scripts/verify_conforma_prerequisites.py --fix",
            "```",
        ]
    )
    return "\n".join(lines)


def validate_resolved_context(result: dict) -> list[str]:
    """Validate required context fields and their rendered confirmation table."""
    errors: list[str] = []
    upcoming_release_date = result.get("upcoming_release_date")
    if not upcoming_release_date:
        reason = result.get("upcoming_release_reason") or "the release date could not be resolved"
        errors.append(f"Upcoming release date is required: {reason}")
    else:
        try:
            date.fromisoformat(str(upcoming_release_date))
        except ValueError:
            errors.append(f"Upcoming release date is not a valid YYYY-MM-DD date: {upcoming_release_date}")

    policy_files = sorted(result.get("policy_files") or [])
    self_service_files = sorted(result.get("self_service_files") or [])
    if not policy_files:
        errors.append(
            f"No environment-specific Conforma policy files were resolved for {result.get('environment', '')}"
        )
    if not self_service_files:
        errors.append(
            f"No environment-specific Conforma self-service exception files were resolved for "
            f"{result.get('environment', '')}"
        )

    display = result.get("confirmation_display") or ""
    target_version = result.get("target_version")
    jira_url = (result.get("confirmation") or {}).get("conforma_violation_jira_url")
    if not target_version or not jira_url:
        errors.append("Resolved context is missing the canonical Jira Target Version or Conforma violation Jira URL")
    else:
        jira_row = f"| **{conforma_context_confirmation_ops.JIRA_ROW_LABEL}** | [{conforma_context_confirmation_ops.JIRA_ROW_LABEL}]({jira_url}) |"
        if jira_row not in display.splitlines():
            errors.append("Confirmation display is missing the Conforma violation Jira search row")
    required_display_fields = (
        ("Conforma policy files", policy_files, "policy_files", ""),
        ("Conforma self-service exception files", self_service_files, "self_service_exception_files", "exceptions/"),
    )
    for heading, filenames, link_key, link_prefix in required_display_fields:
        if f"**{heading}**" not in display:
            errors.append(f"Confirmation display is missing the {heading} row")
        linked_files = {
            entry.get("name"): entry.get("url")
            for entry in (result.get("links", {}).get(link_key, []) or [])
            if isinstance(entry, dict)
        }
        for filename in filenames:
            if filename not in display:
                errors.append(f"Confirmation display is missing resolved file: {filename}")
            url = linked_files.get(filename)
            expected_link = f"[{link_prefix}{filename}]({url})" if url else ""
            if not expected_link or expected_link not in display:
                errors.append(f"Confirmation display is missing the resolved link for: {filename}")

    release = result.get("release", "")
    version_label = release_dates.format_version_label(release) if release else ""
    if f"**Code freeze ({version_label})**" not in display:
        errors.append("Confirmation display is missing the code-freeze row")
    if result.get("code_freeze_date") and str(result["code_freeze_date"]) not in display:
        errors.append(f"Confirmation display is missing code-freeze date: {result['code_freeze_date']}")
    if not result.get("code_freeze_date"):
        reason = result.get("code_freeze_reason")
        if "Unknown —" not in display or not reason or reason not in display:
            errors.append("Unknown code-freeze state must include a deterministic reason in the confirmation display")
    if upcoming_release_date and f"Release date ({version_label})" not in display:
        errors.append("Confirmation display is missing the upcoming release-date row")
    if upcoming_release_date and str(upcoming_release_date) not in display:
        errors.append(f"Confirmation display is missing upcoming release date: {upcoming_release_date}")
    return errors


def _selection_prompt(items: list[dict], label: str) -> tuple[str, list[str]]:
    """Build deterministic question text and options for candidate selection."""
    question = f"Select the {label} to use for this Conforma workflow."
    options = [
        f"{index}. {item.get('release', item.get('version_dir', 'unknown'))} ({item.get('version_dir', 'unknown')})"
        for index, item in enumerate(items, start=1)
    ]
    return question, options


# ---------------------------------------------------------------------------
# Main resolution logic
# ---------------------------------------------------------------------------


def resolve(query: str, environment_override: str | None = None) -> dict:
    """Resolve a user query into full release context. Returns JSON-serializable dict.

    Args:
        query: User's release query (e.g. "rhoai-3.5-ea.1", "stage 3.4").
        environment_override: Explicit environment ("stage" or "prod"). When set,
            takes precedence over any environment keyword in *query*.
    """
    konflux_environment.load()

    _, environment = extract_environment(query)
    if environment_override:
        environment = environment_override

    cluster_domain = os.environ.get("KONFLUX_CLUSTER_DOMAIN", "")
    tenant = os.environ.get("KONFLUX_TENANT") or os.environ.get("KONFLUX_NAMESPACE", "")
    policy_dir = os.environ.get("KONFLUX_CONFORMA_POLICY_DIR", "not discovered")

    missing = []
    if not cluster_domain:
        missing.append("KONFLUX_CLUSTER_DOMAIN (not set)")
    if not tenant:
        missing.append("TENANT or KONFLUX_NAMESPACE (not set)")

    if missing:
        display = _format_error(["Missing required environment:"] + [f"  - {m}" for m in missing])
        return {"status": "error", "confirmation_display": display}

    cluster_id = cluster_domain.split(".")[0]

    candidate = parse_query(query)
    if candidate is None:
        display = _format_error(
            [
                f'Could not parse release from query: "{query}"',
                "",
                "Expected formats: rhoai-X.Y, X.Y, X.Y-ea.N, rhoai-X.Y-ea.N",
            ]
        )
        return {"status": "error", "confirmation_display": display}

    try:
        available = list_version_dirs(cluster_id, tenant)
    except Exception as exc:
        display = _format_error(
            [
                f"GitLab tree query failed: {exc}",
                "",
                "Check GITLAB_HOST, GITLAB_TOKEN, and GITLAB_PROJECT in ~/.conforma/.env",
            ]
        )
        return {"status": "error", "confirmation_display": display}

    matches = match_versions(candidate, available)

    if len(matches) == 1:
        v = matches[0]
        gitlab_host = os.environ.get("GITLAB_HOST", "")
        gitlab_project = os.environ.get("GITLAB_PROJECT", "releng/konflux-release-data")
        policy_files_raw = os.environ.get("KONFLUX_CONFORMA_POLICY_FILES", "")
        policy_files = [f.strip() for f in policy_files_raw.split(",") if f.strip()]
        self_service_raw = os.environ.get("KONFLUX_SELF_SERVICE_FILES", "")
        all_self_service = [f.strip() for f in self_service_raw.split(",") if f.strip()]
        app_slug = "rhoai"
        self_service_files = [f for f in all_self_service if app_slug in f and f"-{environment}." in f]
        relevant_policy = [f for f in policy_files if app_slug in f]
        if environment:
            relevant_policy = [f for f in relevant_policy if f"-{environment}." in f]
        release_branch = version_to_release(v)
        konflux_app = version_to_konflux_app(v)
        try:
            eos_date, eos_source = release_dates.get_eos_date_with_source(release_branch)
            upcoming_release_date, upcoming_release_source, upcoming_release_reason = (
                release_dates.get_upcoming_release_date_with_details(release_branch)
            )
            code_freeze_date, code_freeze_source, code_freeze_reason = release_dates.get_code_freeze_date_with_details(
                release_branch
            )
        except release_dates.ReleaseDataError as exc:
            display = _format_error([f"Release data lookup failed: {exc}"])
            return {"status": "error", "confirmation_display": display}
        try:
            target_version = conforma_jira_ops.resolve_target_version(release_branch)
        except Exception as exc:
            display = _format_error(
                [
                    f"Jira Target Version resolution failed: {exc}",
                    "",
                    "Check Jira authentication and available Target Version values in ~/.conforma/.env.",
                ]
            )
            return {"status": "error", "confirmation_display": display}
        if not target_version:
            display = _format_error([f"Jira Target Version resolution returned no value for {release_branch}"])
            return {"status": "error", "confirmation_display": display}
        links = _build_links(
            cluster_domain,
            policy_dir,
            gitlab_host,
            gitlab_project,
            policy_files,
            app_slug,
            tenant=tenant,
            konflux_app=konflux_app,
            environment=environment,
            self_service_files=self_service_files,
        )
        display = _format_resolved(
            query,
            v,
            cluster_domain,
            tenant,
            policy_dir,
            environment=environment,
            links=links,
            end_of_support=eos_date,
            code_freeze_date=code_freeze_date,
            code_freeze_source=code_freeze_source,
            code_freeze_reason=code_freeze_reason,
            upcoming_release_date=upcoming_release_date,
            upcoming_release_source=upcoming_release_source,
            eos_source=eos_source,
            target_version=target_version,
        )
        result = {
            "status": "resolved",
            "release": release_branch,
            "konflux_app": konflux_app,
            "version_dir": v,
            "cluster_domain": cluster_domain,
            "cluster_id": cluster_id,
            "tenant": tenant,
            "conforma_policy_dir": policy_dir,
            "policy_files": relevant_policy,
            "environment": environment,
            "target_version": target_version,
            "confirmation": {
                "target_version": target_version,
                "conforma_violation_jira_url": conforma_context_confirmation_ops.build_conforma_violation_jira_url(
                    target_version
                ),
            },
            "end_of_support": eos_date,
            "upcoming_release_date": upcoming_release_date,
            "upcoming_release_reason": upcoming_release_reason,
            "code_freeze_date": code_freeze_date,
            "code_freeze_reason": code_freeze_reason,
            "code_freeze_already_passed": (
                code_freeze_date is not None and date.fromisoformat(code_freeze_date) < date.today()
            ),
            "self_service_files": self_service_files,
            "available_versions": available,
            "links": links,
            "confirmation_display": display,
            "question_text": (
                f"Are the above details correct for {release_branch}? If not, select 'No, something needs to change'."
            ),
            "question_options": ["Yes, continue", "No, something needs to change"],
        }
        validation_errors = validate_resolved_context(result)
        if validation_errors:
            display = _format_error(
                ["Resolved context validation failed:"] + [f"  - {error}" for error in validation_errors]
            )
            result["status"] = "error"
            result["confirmation_display"] = display
            result["validation_errors"] = validation_errors
            result.pop("question_text", None)
            result.pop("question_options", None)
            return result
        return result

    if len(matches) > 1:
        display = _format_ambiguous(query, matches)
        candidates = [
            {
                "version_dir": v,
                "release": version_to_release(v),
                "konflux_app": version_to_konflux_app(v),
            }
            for v in matches
        ]
        question_text, question_options = _selection_prompt(candidates, "release context")
        return {
            "status": "ambiguous",
            "candidates": candidates,
            "available_versions": available,
            "confirmation_display": display,
            "question_text": question_text,
            "question_options": question_options,
        }

    # No match
    display = _format_not_found(query, available, tenant, cluster_id)
    return {
        "status": "not_found",
        "available_versions": available,
        "confirmation_display": display,
    }


def apply_execution_mode(result: dict, execution_mode: str) -> dict:
    """Apply the active run's interaction policy to a resolver result."""
    if execution_mode == "interactive":
        return result

    output = result.copy()
    output["execution_mode"] = execution_mode
    output.pop("question_text", None)
    output.pop("question_options", None)

    if execution_mode != "unattended_all_writes":
        output["status"] = "error"
        output["confirmation_display"] = _format_error(["Invalid execution_mode in the active run context."])
        output["unattended_action"] = "stop"
        return output

    if output.get("status") == "resolved":
        validation_errors = validate_resolved_context(output)
        if validation_errors:
            output["status"] = "error"
            output["confirmation_display"] = _format_error(
                ["Resolved context validation failed:"] + [f"  - {error}" for error in validation_errors]
            )
            output["validation_errors"] = validation_errors
            output["unattended_action"] = "stop"
            return output
        output["accepted_by_policy"] = "unattended_all_writes"
        output["unattended_action"] = "continue"
        return output

    output["unattended_action"] = "stop"
    return output


def list_all() -> dict:
    """List all available versions without matching."""
    konflux_environment.load()

    cluster_domain = os.environ.get("KONFLUX_CLUSTER_DOMAIN", "")
    tenant = os.environ.get("KONFLUX_TENANT") or os.environ.get("KONFLUX_NAMESPACE", "")

    missing = []
    if not cluster_domain:
        missing.append("KONFLUX_CLUSTER_DOMAIN (not set)")
    if not tenant:
        missing.append("KONFLUX_TENANT (not set)")

    if missing:
        display = _format_error(["Missing required environment:"] + [f"  - {m}" for m in missing])
        return {"status": "error", "confirmation_display": display}

    cluster_id = cluster_domain.split(".")[0]

    try:
        available = list_version_dirs(cluster_id, tenant)
    except Exception as exc:
        display = _format_error([f"GitLab tree query failed: {exc}"])
        return {"status": "error", "confirmation_display": display}

    lines = [
        "### Conforma Workflow \u2014 Available Versions",
        "",
        f"**Tenant:** {tenant} | **Cluster:** {cluster_id}",
        "",
        "| Version | Release | Application |",
        "|---------|---------|-------------|",
    ]
    for v in available:
        release = version_to_release(v)
        app = version_to_konflux_app(v)
        lines.append(f"| {v} | {release} | {app} |")

    result = {
        "status": "list",
        "available_versions": available,
        "versions": [
            {
                "version_dir": v,
                "release": version_to_release(v),
                "konflux_app": version_to_konflux_app(v),
            }
            for v in available
        ],
        "confirmation_display": "\n".join(lines),
    }
    if result["versions"]:
        result["question_text"] = "Select the release version to use for this Conforma workflow."
        result["question_options"] = [
            f"{index}. {version['release']} ({version['version_dir']})"
            for index, version in enumerate(result["versions"], start=1)
        ]
    return result


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def create_rundir(output_dir: str) -> str:
    """Create a timestamped run directory under *output_dir*.

    Returns the absolute path of the created directory.
    """
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rundir = Path(output_dir) / timestamp
    rundir.mkdir(parents=True, exist_ok=True)
    return str(rundir)


def _ensure_result_run(args: argparse.Namespace, execution_mode: str) -> Path | None:
    """Return an active run for non-resolved results when one can be created."""
    try:
        return conforma_context_ops.discover_run_dir()
    except FileNotFoundError:
        if not args.output_dir:
            return None

    base_dir = Path(args.output_dir)
    existing_context = base_dir / "context.yaml"
    if existing_context.is_file():
        rundir_path = base_dir
    else:
        rundir_path = Path(create_rundir(str(base_dir)))
        conforma_context_ops.create(
            rundir_path,
            {"user_query": args.query or "", "execution_mode": execution_mode},
        )
    conforma_context_ops.set_active(rundir_path)
    return rundir_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve a release query into Konflux application context.")
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument(
        "--query",
        help="Release identifier from user (e.g. 'rhoai-3.5-ea.1', '3.4'). "
        "Falls back to user_query in context.yaml if omitted.",
    )
    group.add_argument("--list", action="store_true", help="List all available versions")
    parser.add_argument(
        "--environment",
        choices=["stage", "prod"],
        help="Explicit environment override. When set, takes precedence over "
        "any environment keyword extracted from --query.",
    )
    parser.add_argument(
        "--output-dir",
        help="Use an existing run under this path or create a timestamped run there when no active run can be reused; "
        "save context.yaml for every resolver status.",
    )
    args = parser.parse_args()

    execution_mode = "interactive"
    try:
        active_run = conforma_context_ops.discover_run_dir(args.output_dir)
        execution_mode = conforma_context_ops.get(active_run, "execution_mode", "interactive")
    except FileNotFoundError:
        pass

    if args.list:
        result = apply_execution_mode(list_all(), execution_mode)
    else:
        query = args.query
        if query is None:
            try:
                run_dir = conforma_context_ops.discover_run_dir()
                query = conforma_context_ops.get(run_dir, "user_query")
            except (FileNotFoundError, KeyError):
                parser.error("--query is required when no context.yaml with user_query exists")
        result = apply_execution_mode(resolve(query, environment_override=args.environment), execution_mode)

    result_status = result.get("status")
    if result_status == "resolved":
        context_data = {
            "application": {
                "name": "rhoai",
                "version": result["version_dir"].lstrip("v"),
                "release": result["release"],
                "konflux_app": result["konflux_app"],
            },
            "environment": result["environment"],
            "resolve": {
                "version_dir": result["version_dir"],
                "cluster_domain": result["cluster_domain"],
                "cluster_id": result["cluster_id"],
                "tenant": result["tenant"],
                "conforma_policy_dir": result.get("conforma_policy_dir", ""),
                "policy_files": result.get("policy_files", []),
                "self_service_files": result.get("self_service_files", []),
                "end_of_support": result.get("end_of_support"),
                "upcoming_release_date": result.get("upcoming_release_date"),
                "upcoming_release_reason": result.get("upcoming_release_reason", ""),
                "code_freeze_date": result.get("code_freeze_date"),
                "code_freeze_reason": result.get("code_freeze_reason", ""),
                "links": result.get("links", {}),
                "confirmation_display": result.get("confirmation_display", ""),
            },
        }

        # Check if Step 0 already created a minimal context.yaml (has
        # aiops_infra_root but no application key yet) — merge into it
        # rather than creating a new run directory.
        merge_mode = False
        try:
            active_run_dir = conforma_context_ops.discover_run_dir()
            existing = conforma_context_ops.load(active_run_dir)
            if "aiops_infra_root" in existing and "application" not in existing:
                merge_mode = True
        except (FileNotFoundError, KeyError):
            pass

        if merge_mode:
            rundir_path = active_run_dir
            conforma_context_ops.put(rundir_path, "steps.resolve.result", result.copy())
            for key, value in context_data.items():
                conforma_context_ops.put(rundir_path, key, value)
            print(f"Enriched existing run directory: {rundir_path}", file=sys.stderr)
        else:
            if args.output_dir:
                base_dir = Path(args.output_dir)
            else:
                base_dir = conforma_context_ops.discover_work_dir()

            existing_context = base_dir / "context.yaml"
            if existing_context.is_file():
                rundir = str(base_dir)
                print(f"Reusing existing run directory: {rundir}", file=sys.stderr)
            else:
                rundir = create_rundir(str(base_dir))
                print(f"Run directory created: {rundir}", file=sys.stderr)

            rundir_path = Path(rundir)
            if not existing_context.is_file():
                conforma_context_ops.create(rundir_path, {"execution_mode": execution_mode})
            conforma_context_ops.set_active(rundir_path)
            conforma_context_ops.put(rundir_path, "steps.resolve.result", result.copy())
            for key, value in context_data.items():
                conforma_context_ops.put(rundir_path, key, value)

        result["rundir"] = str(rundir_path)
    else:
        result_run_dir = _ensure_result_run(args, execution_mode)
        if result_run_dir is not None:
            conforma_context_ops.put(result_run_dir, "steps.resolve.result", result)
            result["rundir"] = str(result_run_dir)

    json.dump(result, sys.stdout, indent=2)
    print()

    if result["status"] in ("error", "not_found") or result.get("unattended_action") == "stop":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
