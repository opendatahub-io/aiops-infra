#!/usr/bin/env python3
"""create_jira_ticket — Create a Jira ticket for a Conforma exception request.

PUBLIC API:
    list_template_categories() -> list[dict]  [line 82]
    list_justifications() -> list[dict]  [line 98]
    match_template_category(rule) -> str | None  [line 112]
    lookup_rule_in_catalog(rule) -> dict | None  [line 133]
    resolve_template(category_id, variables, justification_id) -> dict[str, str]  [line 157]
    build_provenance_footer() -> str  [line 434]
    fetch_template_description() -> str  [line 443]
    build_exception_label(rule, components) -> str  [line 457]
    create_ticket(project, rule, components, rhoai_version, effective_until, rhoaieng_url, psx_url, link_to, summary_context, vendor_tag, exception_scope, exception_risk, exception_remediation, exception_impact, authorized_party, watcher_names, purpose, assignee, jira_components, fix_target_version, violation_jira_url, remediation_jira_url, dry_run) -> dict  [line 890]
    reconcile_ticket(ticket_key, project, rule, components, rhoai_version, effective_until, rhoaieng_url, psx_url, link_to, summary_context, vendor_tag, exception_scope, exception_risk, exception_remediation, exception_impact, authorized_party, jira_components) -> dict  [line 1506]
    parse_args() -> argparse.Namespace  [line 1703]
    main() -> int  [line 1814]

INTERNAL SECTIONS:
    Main: _load_templates, _ensure_jira_env, _jira_auth, _jira_rest_get, _jira_rest_put, ... (+21 more)

DEPENDENCIES: add_jira_watchers, argparse, getpass, jira_ops, json, os, pathlib, platform, re, sys

"""

from __future__ import annotations

import _setup_env  # noqa: F401 -- adds shared scripts/ to sys.path

import argparse
import json
import os
import re
import sys
from pathlib import Path

import jira_ops
import conforma_jira_ops
import conforma_constants
from add_jira_watchers import add_watchers_to_tickets as _add_jira_watchers

from jira_description_builders import build_provenance_footer  # noqa: F401 — backward compat re-export
from jira_description_builders import build_exception_label  # noqa: F401 — backward compat re-export
from jira_description_builders import build_rhoaieng_description as _build_rhoaieng_description  # noqa: F401 — backward compat re-export
from jira_description_builders import build_rhoaieng_remediation_description as _build_rhoaieng_remediation_description  # noqa: F401 — backward compat re-export
from jira_description_builders import (
    build_rhoaieng_violation_report_description as _build_rhoaieng_violation_report_description,
)  # noqa: F401 — backward compat re-export
from jira_description_builders import build_psx_description as _build_psx_description  # noqa: F401 — backward compat re-export
from jira_description_builders import build_psx_filled_adf as _build_psx_filled_adf  # noqa: F401 — backward compat re-export
from jira_description_builders import fill_psx_template as _fill_psx_template  # noqa: F401 — backward compat re-export
from jira_description_builders import build_summary as _build_summary  # noqa: F401 — backward compat re-export

TEMPLATE_TICKET = "RHOAIENG-62569"
PROVENANCE_REPO = "opendatahub-io/aiops-infra"
PROVENANCE_LABEL = "conforma-exception-ai-skill"
VIOLATION_LABEL = "conforma-violation"
CONFORMA_LABEL = conforma_constants.CONFORMA_LABEL
VALID_PROJECTS = ("RHAI", "PSX", "OCPEXCEPT")
REFINEMENT_STATUS = "Refinement"

PSX_MANDATORY_WATCHERS = ["Jay Koehler", "Lindani Phiri"]

MAX_VERIFY_RETRIES = 2

_TEMPLATES_FILE = Path(__file__).parent / "exception_templates.yaml"
_SKILL_DIR = Path(__file__).resolve().parent.parent
WORK_DIR = _SKILL_DIR / ".work"


# ---------------------------------------------------------------------------
# Exception template loader
# ---------------------------------------------------------------------------


def _load_templates() -> dict:
    """Load exception_templates.yaml and return the parsed dict."""
    import yaml

    if not _TEMPLATES_FILE.is_file():
        raise FileNotFoundError(f"Template file not found: {_TEMPLATES_FILE}")
    with open(_TEMPLATES_FILE) as f:
        return yaml.safe_load(f)


def list_template_categories() -> list[dict]:
    """Return a list of available template categories with applicable justifications."""
    data = _load_templates()
    result = []
    for cat_id, cat in data.get("categories", {}).items():
        result.append(
            {
                "id": cat_id,
                "display_name": cat["display_name"],
                "matches_rules": cat.get("matches_rules", []),
                "applicable_justifications": cat.get("applicable_justifications", []),
            }
        )
    return result


def list_justifications() -> list[dict]:
    """Return a list of available justification templates."""
    data = _load_templates()
    result = []
    for j_id, j in data.get("justifications", {}).items():
        result.append(
            {
                "id": j_id,
                "display_name": j.get("display_name", j_id),
            }
        )
    return result


def match_template_category(rule: str) -> str | None:
    """Auto-detect the best template category for a given rule value.

    Tries specific categories first (via matches_rules globs). If none
    match, falls back to the 'other' catch-all category (if it exists).
    """
    import fnmatch

    data = _load_templates()
    for cat_id, cat in data.get("categories", {}).items():
        if cat.get("is_catch_all"):
            continue
        for pattern in cat.get("matches_rules", []):
            if fnmatch.fnmatch(rule, pattern):
                return cat_id

    if "other" in data.get("categories", {}):
        return "other"
    return None


def lookup_rule_in_catalog(rule: str) -> dict | None:
    """Look up a rule code in the Conforma release policy rules catalog.

    Returns a dict with 'code', 'name', and 'docs' if found, or None.
    Handles colon-suffixed rules (e.g. 'rpm_signature.allowed:abc123')
    by matching on the base code.
    """
    import yaml

    catalog_path = Path(__file__).resolve().parent.parent / "references" / "conforma-release-policy-rules.yaml"
    if not catalog_path.is_file():
        return None

    with open(catalog_path) as f:
        catalog = yaml.safe_load(f)

    base_rule = rule.split(":")[0] if ":" in rule else rule

    for entry in catalog.get("rules", []):
        if entry["code"] == base_rule or entry["code"] == rule:
            return entry
    return None


def resolve_template(
    category_id: str,
    variables: dict[str, str],
    justification_id: str | None = None,
) -> dict[str, str]:
    """Resolve template fields for a category+justification with the given variables.

    Category provides: summary_context, scope, impact, violation_summary.
    Justification provides: risk, remediation.

    The category's violation_summary is injected as {violation_summary} into the
    justification text before other variables are resolved.

    If justification_id is None, the first entry in applicable_justifications is used.

    Returns a dict with keys: summary_context, scope, risk, remediation, impact.
    """
    data = _load_templates()
    categories = data.get("categories", {})
    if category_id not in categories:
        raise ValueError(f"Unknown template category: {category_id}")
    cat = categories[category_id]

    applicable = cat.get("applicable_justifications", [])
    if justification_id is None and applicable:
        justification_id = applicable[0]

    justifications = data.get("justifications", {})

    result = {}
    for field in ("summary_context", "scope", "impact"):
        template_str = cat.get(field, "")
        try:
            result[field] = template_str.format_map(variables)
        except KeyError:
            result[field] = template_str

    violation_summary_raw = cat.get("violation_summary", "")
    try:
        violation_summary = violation_summary_raw.format_map(variables)
    except KeyError:
        violation_summary = violation_summary_raw

    just_vars = {**variables, "violation_summary": violation_summary}

    if justification_id and justification_id in justifications:
        just = justifications[justification_id]
        for field in ("risk", "remediation"):
            template_str = just.get(field, "")
            try:
                result[field] = template_str.format_map(just_vars)
            except KeyError:
                result[field] = template_str
    else:
        result["risk"] = ""
        result["remediation"] = ""

    return result


# ---------------------------------------------------------------------------
# Credential bridging
# ---------------------------------------------------------------------------


def _ensure_jira_env() -> None:
    """Ensure jira env vars are available (konflux_environment.load() already handles this)."""
    pass


# ---------------------------------------------------------------------------
# REST API helpers
# ---------------------------------------------------------------------------


def _jira_auth() -> tuple[str, str] | None:
    """Return (email, base64-encoded auth header value) or None if not configured."""
    import base64

    token = os.environ.get("JIRA_API_TOKEN", "")
    email = os.environ.get("JIRA_EMAIL", "")
    if not token or not email:
        return None
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    return email, auth


def _jira_rest_get(path: str, fields: str | None = None) -> dict | None:
    """GET a Jira REST API endpoint. Returns parsed JSON or None on failure."""
    import urllib.request

    creds = _jira_auth()
    if not creds:
        return None
    _, auth = creds

    url = f"https://redhat.atlassian.net/rest/api/3/{path}"
    if fields:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}fields={fields}"

    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Basic {auth}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read())
    except Exception:
        return None


def _jira_rest_put(path: str, payload: dict) -> dict:
    """PUT to a Jira REST API endpoint. Returns {ok: bool, status: int, error: str}."""
    import urllib.error
    import urllib.request

    creds = _jira_auth()
    if not creds:
        return {"ok": False, "status": 0, "error": "JIRA_API_TOKEN/EMAIL not configured"}
    _, auth = creds

    url = f"https://redhat.atlassian.net/rest/api/3/{path}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return {"ok": resp.status in (200, 204), "status": resp.status, "error": ""}
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode()[:300]
        except Exception:
            pass
        return {"ok": False, "status": e.code, "error": body}
    except Exception as e:
        return {"ok": False, "status": 0, "error": str(e)}


# ---------------------------------------------------------------------------
# Verification contract
# ---------------------------------------------------------------------------


def _verify_ticket_state(
    ticket_key: str,
    expected_summary: str | None = None,
    expected_labels: list[str] | None = None,
    expected_links: list[str] | None = None,
    expected_description_min_nodes: int | None = None,
    expected_authorized_party: bool = False,
    expected_status: str | None = None,
    expected_components: list[str] | None = None,
) -> dict:
    """Read ticket via REST API and verify all expected fields.

    Returns:
        {
            "verified": bool,
            "checks": [{"field": str, "expected": str, "actual": str, "ok": bool}],
            "unmet": [str],  # human-readable list of unmet expectations
        }
    """
    checks: list[dict] = []
    unmet: list[str] = []

    data = _jira_rest_get(
        f"issue/{ticket_key}",
        fields="summary,labels,issuelinks,description,customfield_10938,status,components",
    )
    if not isinstance(data, dict) or not isinstance(data.get("fields"), dict):
        return {
            "verified": False,
            "checks": [],
            "unmet": [f"Cannot read {ticket_key} via REST API"],
        }

    fields = data["fields"]

    if expected_summary:
        actual = fields.get("summary", "")
        ok = expected_summary in actual or actual == expected_summary
        checks.append(
            {
                "field": "summary",
                "expected": expected_summary,
                "actual": actual,
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"summary mismatch: expected contains '{expected_summary}'")

    if expected_labels:
        actual_labels = fields.get("labels", [])
        labels_are_valid = isinstance(actual_labels, list) and all(isinstance(label, str) for label in actual_labels)
        missing = [lb for lb in expected_labels if not labels_are_valid or lb not in actual_labels]
        ok = labels_are_valid and not missing
        checks.append(
            {
                "field": "labels",
                "expected": expected_labels,
                "actual": actual_labels,
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"labels missing: {missing}")

    if expected_links:
        actual_links_raw = fields.get("issuelinks", [])
        actual_keys, links_are_valid = _extract_issue_link_keys(actual_links_raw)
        missing_links = [lk for lk in expected_links if lk not in actual_keys]
        ok = links_are_valid and not missing_links
        checks.append(
            {
                "field": "issuelinks",
                "expected": expected_links,
                "actual": list(actual_keys),
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"links missing: {missing_links}")

    if expected_description_min_nodes is not None:
        desc = fields.get("description", {})
        node_count = len(desc.get("content", [])) if isinstance(desc, dict) else 0
        ok = node_count >= expected_description_min_nodes
        checks.append(
            {
                "field": "description_nodes",
                "expected": f">= {expected_description_min_nodes}",
                "actual": node_count,
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"description has {node_count} nodes, expected >= {expected_description_min_nodes}")

    if expected_authorized_party:
        ap = fields.get("customfield_10938")
        ok = ap is not None and ap != ""
        checks.append(
            {
                "field": "customfield_10938",
                "expected": "set",
                "actual": ap.get("displayName", "") if isinstance(ap, dict) else str(ap),
                "ok": ok,
            }
        )
        if not ok:
            unmet.append("authorized_party (customfield_10938) not set")

    if expected_components is not None:
        actual_components = fields.get("components", [])
        component_names: list[str] = []
        components_are_valid = isinstance(actual_components, list)
        if components_are_valid:
            for component in actual_components:
                if not isinstance(component, dict) or not isinstance(component.get("name"), str):
                    components_are_valid = False
                    break
                component_names.append(component["name"])
        missing_components = [component for component in expected_components if component not in component_names]
        ok = components_are_valid and not missing_components
        checks.append(
            {
                "field": "components",
                "expected": expected_components,
                "actual": component_names if components_are_valid else actual_components,
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"components missing: {missing_components}")

    if expected_status:
        status_value = fields.get("status")
        actual_status = status_value.get("name", "") if isinstance(status_value, dict) else ""
        status_is_valid = isinstance(status_value, dict) and isinstance(status_value.get("name"), str)
        ok = status_is_valid and bool(actual_status.strip()) and actual_status == expected_status
        checks.append(
            {
                "field": "status",
                "expected": expected_status,
                "actual": actual_status,
                "ok": ok,
            }
        )
        if not ok:
            unmet.append(f"status mismatch: expected '{expected_status}', got '{actual_status}'")

    return {
        "verified": len(unmet) == 0,
        "checks": checks,
        "unmet": unmet,
    }


def _normalize_verification(verification: object) -> dict:
    """Return a safe verification result, failing closed for malformed data."""
    if (
        isinstance(verification, dict)
        and isinstance(verification.get("verified"), bool)
        and isinstance(verification.get("unmet"), list)
        and all(isinstance(issue, str) for issue in verification["unmet"])
        and not (verification["verified"] and verification["unmet"])
    ):
        return verification
    return {
        "verified": False,
        "checks": [],
        "unmet": ["verification result was malformed"],
    }


def _validate_reconciliation_fields(project: str, fields: object) -> dict:
    """Validate Jira project and status before reconciliation can mutate."""
    if not isinstance(fields, dict):
        return {"ok": False, "error": "Jira issue fields are missing or malformed"}

    actual_project = fields.get("project")
    if not isinstance(actual_project, dict):
        return {"ok": False, "error": "Jira issue project is missing or malformed"}

    actual_project_key = actual_project.get("key")
    if not isinstance(actual_project_key, str) or actual_project_key not in VALID_PROJECTS:
        return {"ok": False, "error": "Jira issue project key is missing or unsupported"}
    if actual_project_key != project:
        return {
            "ok": False,
            "error": f"Jira issue project mismatch: expected {project}, got {actual_project_key}",
        }

    status = fields.get("status")
    if not isinstance(status, dict):
        return {"ok": False, "error": "Jira issue status is missing or malformed"}
    status_name = status.get("name")
    if not isinstance(status_name, str) or not status_name.strip():
        return {"ok": False, "error": "Jira issue status name is missing or malformed"}

    return {"ok": True, "status_name": status_name}


def fetch_template_description() -> str:
    """Fetch the description of the legacy RHOAIENG template ticket."""
    issue_data = jira_ops.get_issue(TEMPLATE_TICKET, fields=["description"])
    if issue_data.get("error"):
        print(
            f"Error: Failed to fetch template {TEMPLATE_TICKET}: {issue_data['error']}",
            file=sys.stderr,
        )
        sys.exit(1)

    description = issue_data.get("description", "")
    return description if isinstance(description, str) else json.dumps(description) if description else ""


def _set_authorized_party_field(ticket_key: str, authorized_party: str) -> dict:
    """Set the Authorized Party user picker field (customfield_10938) via REST API.

    Searches for the user via jira_ops.search_user(), then sets the field.
    Falls back to raw REST user search if jira_ops fails.
    Returns structured dict with operation details.
    """
    _ensure_jira_env()
    account_id = None
    matched_name = None

    try:
        result = jira_ops.search_user(authorized_party)
        if result.get("found"):
            account_id = result["account_id"]
            matched_name = result["display_name"]
    except Exception:
        pass

    if not account_id:
        import urllib.parse
        import urllib.request

        creds = _jira_auth()
        if not creds:
            return {
                "ok": False,
                "action": "set_authorized_party",
                "error": "JIRA auth not configured",
            }
        _, auth = creds

        search_url = (
            f"https://redhat.atlassian.net/rest/api/3/user/search"
            f"?query={urllib.parse.quote(authorized_party)}&maxResults=5"
        )
        req = urllib.request.Request(
            search_url,
            headers={
                "Authorization": f"Basic {auth}",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                users = json.loads(resp.read())
        except Exception as e:
            return {
                "ok": False,
                "action": "set_authorized_party",
                "error": f"user search failed: {e}",
            }

        for user in users:
            if user.get("displayName", "").lower() == authorized_party.lower():
                account_id = user["accountId"]
                matched_name = user.get("displayName", "")
                break

    if not account_id:
        return {
            "ok": False,
            "action": "set_authorized_party",
            "error": f"user '{authorized_party}' not found (0 results)",
        }

    put_result = _jira_rest_put(
        f"issue/{ticket_key}",
        {"fields": {"customfield_10938": {"accountId": account_id}}},
    )
    return {
        "ok": put_result["ok"],
        "action": "set_authorized_party",
        "ticket_key": ticket_key,
        "user_matched": matched_name,
        "account_id": account_id,
        "error": put_result.get("error", ""),
    }


def _set_assignee(ticket_key: str, assignee: str) -> dict:
    """Set the assignee via Jira user search + REST PUT."""
    user_result = jira_ops.search_user(assignee)
    if not user_result.get("found"):
        return {
            "action": "set_assignee",
            "ticket_key": ticket_key,
            "ok": False,
            "error": f"user '{assignee}' not found",
        }
    account_id = user_result["account_id"]
    put_result = _jira_rest_put(
        f"issue/{ticket_key}",
        {"fields": {"assignee": {"accountId": account_id}}},
    )
    return {
        "action": "set_assignee",
        "ticket_key": ticket_key,
        "assignee": user_result.get("display_name", assignee),
        "ok": put_result["ok"],
        "error": put_result.get("error", ""),
    }


def _set_jira_components(ticket_key: str, jira_components: list[str]) -> dict:
    """Set the Jira Component field via REST PUT.

    Returns {ok: bool, action: str, ...}.
    """
    normalized = conforma_jira_ops.normalize_conforma_components("RHAI", jira_components)
    payload = {"fields": {"components": [{"name": c} for c in normalized]}}
    put_result = _jira_rest_put(f"issue/{ticket_key}", payload)
    if not isinstance(put_result, dict) or put_result.get("ok") is not True:
        return {
            "action": "set_jira_components",
            "ticket_key": ticket_key,
            "components": normalized,
            "ok": False,
            "error": (
                put_result.get("error", "component update failed")
                if isinstance(put_result, dict)
                else "component update result was malformed"
            ),
        }
    return {
        "action": "set_jira_components",
        "ticket_key": ticket_key,
        "components": normalized,
        "ok": put_result["ok"],
        "error": put_result.get("error", ""),
    }


def _resolve_jira_components_from_catalog(
    konflux_components: list[str],
) -> tuple[list[str], list[str]]:
    """Auto-resolve Konflux component names to Jira Component values.

    Returns (resolved_jira_components, unmapped_konflux_names).
    Raises RuntimeError if the catalog repo is not available.
    """
    import component_catalog_ops

    catalog = component_catalog_ops.load_catalog()
    mapping = component_catalog_ops.resolve_jira_components(konflux_components, catalog)
    resolved = sorted(set(v for v in mapping.values() if v))
    unmapped = [k for k, v in mapping.items() if v is None]
    return resolved, unmapped


def create_ticket(
    project: str,
    rule: str,
    components: list[str],
    rhoai_version: str,
    effective_until: str,
    rhoaieng_url: str | None = None,
    psx_url: str | None = None,
    link_to: str | None = None,
    summary_context: str | None = None,
    vendor_tag: str | None = None,
    exception_scope: str | None = None,
    exception_risk: str | None = None,
    exception_remediation: str | None = None,
    exception_impact: str | None = None,
    authorized_party: str | None = None,
    watcher_names: list[str] | None = None,
    purpose: str = "approval",
    assignee: str | None = None,
    jira_components: list[str] | None = None,
    fix_target_version: str | None = None,
    violation_jira_url: str | None = None,
    remediation_jira_url: str | None = None,
    dry_run: bool = False,
) -> dict:
    """Create a Jira ticket in the specified project.

    For RHAI tickets, purpose controls the ticket type:
      - "violation_report": Blocker Bug describing the Conforma violation
      - "remediation": Blocker Bug for tracking the component fix
      - "approval": Blocker Task for Senior Management exception approval
    """
    if project not in VALID_PROJECTS:
        return {
            "status": "failed",
            "error": f"Invalid project: {project}. Must be one of {VALID_PROJECTS}",
            "project": project,
            "ticket_key": None,
            "ticket_url": None,
        }

    if assignee:
        return {
            "status": "failed",
            "error": "Conforma exception Jira tickets must remain unassigned for Engineering triage",
            "project": project,
            "ticket_key": None,
            "ticket_url": None,
        }

    # --- Jira Component resolution (RHAI only, mandatory) ---
    jira_components_unmapped: list[str] = []
    if project == "RHAI" and not jira_components:
        try:
            jira_components, jira_components_unmapped = _resolve_jira_components_from_catalog(components)
        except Exception as exc:
            print(f"Warning: catalog resolution failed: {exc}", file=sys.stderr)

        if jira_components_unmapped:
            return {
                "status": "failed",
                "error": (
                    f"Jira Component is required but could not be resolved for: "
                    f"{', '.join(jira_components_unmapped)}. "
                    f"Provide --jira-components explicitly."
                ),
                "project": project,
                "ticket_key": None,
                "ticket_url": None,
                "jira_components_unmapped": jira_components_unmapped,
            }

    if project == "RHAI" and not jira_components:
        return {
            "status": "failed",
            "error": (
                "Jira Component is required for RHAI tickets. "
                "Provide --jira-components or ensure the component-maturity catalog is available."
            ),
            "project": project,
            "ticket_key": None,
            "ticket_url": None,
        }

    tag_prefix = f"[{vendor_tag}] " if vendor_tag else ""
    purpose_tags = {
        "violation_report": "[Conforma Violation] ",
        "remediation": "[Code Fix] ",
        "approval": "[Exception Approval] ",
    }
    purpose_tag = purpose_tags.get(purpose, "[Exception Approval] ")
    comp_str = ", ".join(components[:3])
    if len(components) > 3:
        comp_str += f" (+{len(components) - 3} more)"
    if summary_context:
        summary = f"{tag_prefix}{purpose_tag}{rule} - {comp_str} - {rhoai_version} - {summary_context}"
    else:
        summary = f"{tag_prefix}{purpose_tag}{rule} - {comp_str} - {rhoai_version}"
    labels = [CONFORMA_LABEL, PROVENANCE_LABEL, VIOLATION_LABEL]

    if project == "RHAI" and purpose == "violation_report":
        exception_label = build_exception_label(rule, components)
        labels.append(exception_label)
        description_adf = _build_rhoaieng_violation_report_description(
            rule,
            components,
            rhoai_version,
            effective_until,
            fix_target_version=fix_target_version,
            exception_scope=exception_scope,
        )
        issue_json: dict = {
            "projectKey": project,
            "summary": summary,
            "type": "Bug",
            "priority": "Blocker",
            "description": description_adf,
            "additionalAttributes": {
                "labels": labels,
            },
        }
        if fix_target_version:
            issue_json["additionalAttributes"]["fixVersions"] = [fix_target_version]
    elif project == "RHAI" and purpose == "remediation":
        exception_label = build_exception_label(rule, components)
        labels.append(exception_label)
        description_adf = _build_rhoaieng_remediation_description(
            rule,
            components,
            rhoai_version,
            effective_until,
            violation_jira_url or rhoaieng_url,
            exception_scope=exception_scope,
            exception_remediation=exception_remediation,
        )
        issue_json = {
            "projectKey": project,
            "summary": summary,
            "type": "Bug",
            "priority": "Blocker",
            "description": description_adf,
            "additionalAttributes": {
                "labels": labels,
            },
        }
        if fix_target_version:
            issue_json["additionalAttributes"]["fixVersions"] = [fix_target_version]
    elif project == "RHAI":
        fetch_template_description()
        exception_label = build_exception_label(rule, components)
        labels.append(exception_label)
        description_adf = _build_rhoaieng_description(
            rule,
            components,
            rhoai_version,
            effective_until,
            psx_url,
            exception_scope=exception_scope,
            exception_risk=exception_risk,
            exception_remediation=exception_remediation,
        )
        issue_json = {
            "projectKey": project,
            "summary": summary,
            "type": "Task",
            "priority": "Blocker",
            "description": description_adf,
            "additionalAttributes": {
                "labels": labels,
            },
        }
    elif project == "PSX":
        description_adf = _build_psx_description(
            rule,
            components,
            rhoai_version,
            effective_until,
            rhoaieng_url or "",
        )
        issue_json = {
            "projectKey": project,
            "summary": summary,
            "type": "PSRD Exception",
            "description": description_adf,
            "additionalAttributes": {
                "labels": labels,
            },
        }
    else:  # OCPEXCEPT
        description_adf = _build_psx_description(
            rule,
            components,
            rhoai_version,
            effective_until,
            rhoaieng_url or "",
        )
        issue_json = {
            "projectKey": project,
            "summary": summary,
            "type": "Task",
            "description": description_adf,
            "additionalAttributes": {
                "labels": labels,
            },
        }

    if dry_run:
        return {
            "status": "dry_run",
            "project": project,
            "ticket_key": None,
            "ticket_url": None,
            "summary": summary,
            "labels": labels,
            "issue_json": issue_json,
            "jira_components_resolved": jira_components or [],
        }

    issue_type = issue_json.get("type", "Task")
    priority_name = issue_json.get("priority")
    create_result = conforma_jira_ops.create_conforma_issue(
        project=project,
        summary=summary,
        description=description_adf,
        issue_type=issue_type,
        labels=labels,
        priority=priority_name,
    )
    if not isinstance(create_result, dict):
        return {
            "status": "failed",
            "project": project,
            "error": "Jira create result was malformed",
            "ticket_key": None,
            "ticket_url": None,
        }
    if create_result.get("error"):
        return {
            "status": "failed",
            "project": project,
            "error": create_result["error"],
            "ticket_key": None,
            "ticket_url": None,
        }

    ticket_key = create_result.get("key")
    ticket_url = create_result.get("url")
    if not isinstance(ticket_key, str) or not ticket_key.strip():
        return {
            "status": "failed",
            "project": project,
            "error": "Jira create result did not contain a ticket key",
            "ticket_key": None,
            "ticket_url": ticket_url,
        }

    # --- Post-creation: apply all fields with retry ---
    apply_result = _apply_and_verify(
        ticket_key=ticket_key,
        project=project,
        summary=summary,
        labels=labels,
        rhoaieng_url=rhoaieng_url,
        psx_url=psx_url,
        link_to=link_to,
        rule=rule,
        components=components,
        rhoai_version=rhoai_version,
        effective_until=effective_until,
        exception_scope=exception_scope,
        exception_risk=exception_risk,
        exception_remediation=exception_remediation,
        exception_impact=exception_impact,
        authorized_party=authorized_party,
    )
    apply_result_valid = isinstance(apply_result, dict)
    if not isinstance(apply_result, dict):
        apply_result = {"operations": [], "verification": None}

    # --- Post-creation: set Jira Component (RHAI only) ---
    post_creation_operations: list[dict] = []
    if ticket_key and project == "RHAI" and jira_components:
        comp_result = _set_jira_components(ticket_key, jira_components)
        apply_result.setdefault("operations", []).append(comp_result)
        post_creation_operations.append(comp_result)

    # --- Post-creation: add watchers ---
    watcher_result = None
    is_psx = project in ("PSX", "OCPEXCEPT")
    all_watchers = list(PSX_MANDATORY_WATCHERS) if is_psx else []
    if watcher_names:
        for name in watcher_names:
            if name not in all_watchers:
                all_watchers.append(name)
    if all_watchers:
        batch = _add_jira_watchers([ticket_key], all_watchers)
        tickets = batch.get("tickets") if isinstance(batch, dict) else None
        watcher_result = tickets[0] if isinstance(tickets, list) and tickets else None
        if watcher_result:
            watcher_ok = isinstance(watcher_result, dict) and (
                watcher_result.get("ok") is True or watcher_result.get("status") in ("updated", "no_change")
            )
            watcher_operation = {**watcher_result, "ok": watcher_ok} if isinstance(watcher_result, dict) else None
            if watcher_operation is not None:
                apply_result.setdefault("operations", []).append(watcher_operation)
                post_creation_operations.append(watcher_operation)
            else:
                watcher_result = None
                watcher_operation = None
            if watcher_operation is None:
                watcher_operation = {
                    "action": "add_watchers",
                    "ticket_key": ticket_key,
                    "watchers": all_watchers,
                    "ok": False,
                    "error": "watcher operation result was malformed",
                }
                apply_result.setdefault("operations", []).append(watcher_operation)
                post_creation_operations.append(watcher_operation)
        else:
            watcher_operation = {
                "action": "add_watchers",
                "ticket_key": ticket_key,
                "watchers": all_watchers,
                "ok": False,
                "error": "watcher operation result was malformed",
            }
            apply_result.setdefault("operations", []).append(watcher_operation)
            post_creation_operations.append(watcher_operation)

    post_creation_operations_ok = all(
        isinstance(operation, dict) and operation.get("ok") is True for operation in post_creation_operations
    )
    expected_links = []
    link_target = _resolve_link_target(project, rhoaieng_url, psx_url)
    if link_target:
        expected_links.append(link_target)
    if link_to:
        expected_links.append(link_to)
    final_verification = _normalize_verification(
        _verify_ticket_state(
            ticket_key,
            expected_labels=labels,
            expected_links=expected_links or None,
            expected_description_min_nodes=15 if project in ("PSX", "OCPEXCEPT") else None,
            expected_authorized_party=bool(authorized_party),
            expected_components=jira_components if project == "RHAI" else None,
        )
    )
    apply_result["verification"] = final_verification

    verification = apply_result.get("verification")
    creation_verified = bool(
        ticket_key
        and apply_result_valid
        and post_creation_operations_ok
        and isinstance(verification, dict)
        and verification.get("verified") is True
    )
    result = {
        "status": "created" if creation_verified else "failed",
        "project": project,
        "ticket_key": ticket_key,
        "ticket_url": ticket_url,
        "summary": summary,
        "labels": labels,
        "jira_components_resolved": jira_components or [],
        "linked_to": apply_result.get("linked_to", []),
        "description_filled": apply_result.get("description_filled", False),
        "authorized_party_set": apply_result.get("authorized_party_set", False),
        "watchers": watcher_result,
        "verification": apply_result.get("verification"),
        "operations": apply_result.get("operations", []),
    }
    if not creation_verified:
        result["error"] = "Ticket creation final verification did not confirm the required state"
    return result


def _set_labels_rest(ticket_key: str, labels: list[str]) -> dict:
    """Set labels on a ticket via REST API PUT (replaces all labels).

    Returns structured result with operation status.
    """
    data = _jira_rest_get(f"issue/{ticket_key}", fields="labels")
    if not data:
        return {"ok": False, "action": "set_labels", "error": "cannot read ticket"}

    existing = data.get("fields", {}).get("labels", [])
    all_labels = list(set(existing + labels))

    result = _jira_rest_put(f"issue/{ticket_key}", {"fields": {"labels": all_labels}})
    return {
        "ok": result["ok"],
        "action": "set_labels",
        "ticket_key": ticket_key,
        "labels_set": all_labels,
        "error": result.get("error", ""),
    }


def _enforce_labels(ticket_key: str, required_labels: list[str]) -> dict:
    """Verify labels are on the ticket. If missing, set them via REST API.

    Returns structured dict with what was attempted and the result.
    """
    data = _jira_rest_get(f"issue/{ticket_key}", fields="labels")
    if not isinstance(data, dict) or not isinstance(data.get("fields"), dict):
        return {
            "ok": False,
            "action": "enforce_labels",
            "ticket_key": ticket_key,
            "error": "cannot read ticket labels",
        }

    existing = data["fields"].get("labels")
    if not isinstance(existing, list) or any(not isinstance(label, str) for label in existing):
        return {
            "ok": False,
            "action": "enforce_labels",
            "ticket_key": ticket_key,
            "error": "ticket labels are malformed",
        }

    missing = [lbl for lbl in required_labels if lbl not in existing]
    if not missing:
        return {
            "ok": True,
            "action": "enforce_labels",
            "ticket_key": ticket_key,
            "already_present": True,
            "labels_verified": True,
        }

    all_labels = list(dict.fromkeys(existing + required_labels))
    put_result = _jira_rest_put(f"issue/{ticket_key}", {"fields": {"labels": all_labels}})

    if not isinstance(put_result, dict) or put_result.get("ok") is not True:
        update_result = jira_ops.update_issue(ticket_key, labels=all_labels)
        if not isinstance(update_result, dict) or update_result.get("error"):
            return {
                "ok": False,
                "action": "enforce_labels",
                "ticket_key": ticket_key,
                "method": "jira_ops_fallback",
                "error": (
                    update_result.get("error", "label update failed")
                    if isinstance(update_result, dict)
                    else "label update result was malformed"
                ),
            }
        method = "jira_ops_fallback"
    else:
        method = "rest_api"

    readback = _jira_rest_get(f"issue/{ticket_key}", fields="labels")
    readback_fields = readback.get("fields") if isinstance(readback, dict) else None
    readback_labels = readback_fields.get("labels") if isinstance(readback_fields, dict) else None
    if (
        not isinstance(readback_labels, list)
        or any(not isinstance(label, str) for label in readback_labels)
        or any(label not in readback_labels for label in required_labels)
    ):
        return {
            "ok": False,
            "action": "enforce_labels",
            "ticket_key": ticket_key,
            "method": method,
            "labels_set": all_labels,
            "error": "label write could not be verified",
        }

    return {
        "ok": True,
        "action": "enforce_labels",
        "ticket_key": ticket_key,
        "method": method,
        "labels_set": all_labels,
        "labels_verified": True,
    }


def _verify_link_exists(ticket_key: str, target_key: str) -> bool:
    """Verify a link exists between ticket_key and target_key via REST API."""
    data = _jira_rest_get(f"issue/{ticket_key}", fields="issuelinks")
    if not isinstance(data, dict):
        return False

    fields = data.get("fields") if isinstance(data, dict) else None
    raw_links = fields.get("issuelinks") if isinstance(fields, dict) else None
    links, valid = _extract_issue_link_keys(raw_links)
    return valid and target_key in links


def _extract_issue_link_keys(raw_links: object) -> tuple[set[str], bool]:
    """Extract linked issue keys without raising on malformed Jira data."""
    if not isinstance(raw_links, list):
        return set(), False
    keys: set[str] = set()
    for link in raw_links:
        if not isinstance(link, dict):
            return set(), False
        directions = [direction for direction in ("inwardIssue", "outwardIssue") if direction in link]
        if not directions:
            return set(), False
        for direction in directions:
            issue = link[direction]
            if not isinstance(issue, dict):
                return set(), False
            key = issue.get("key")
            if not isinstance(key, str) or not key:
                return set(), False
            keys.add(key)
    return keys, True


def _apply_and_verify(
    ticket_key: str,
    project: str,
    summary: str,
    labels: list[str],
    rhoaieng_url: str | None,
    psx_url: str | None,
    link_to: str | None,
    rule: str,
    components: list[str],
    rhoai_version: str,
    effective_until: str,
    exception_scope: str | None = None,
    exception_risk: str | None = None,
    exception_remediation: str | None = None,
    exception_impact: str | None = None,
    authorized_party: str | None = None,
) -> dict:
    """Apply all post-creation mutations and verify the final state.

    Orchestrates: labels, links, description, authorized party.
    Retries failed operations up to MAX_VERIFY_RETRIES times.
    Returns structured result with operations log and verification outcome.
    """
    operations: list[dict] = []
    linked_to: list[str] = []
    description_filled = False
    authorized_party_set = False

    # --- Step 1: Enforce labels via REST ---
    label_result = _enforce_labels(ticket_key, labels)
    operations.append(label_result)

    # --- Step 2: Create links ---
    expected_links: list[str] = []
    link_target = _resolve_link_target(project, rhoaieng_url, psx_url)
    if link_target:
        expected_links.append(link_target)
        ok = _link_tickets(ticket_key, link_target)
        operations.append(
            {
                "action": "link_create",
                "from": ticket_key,
                "to": link_target,
                "ok": ok,
            }
        )
        if ok:
            linked_to.append(link_target)

    if link_to:
        expected_links.append(link_to)
        ok = _link_tickets(ticket_key, link_to)
        operations.append(
            {
                "action": "link_create",
                "from": ticket_key,
                "to": link_to,
                "ok": ok,
            }
        )
        if ok:
            linked_to.append(link_to)

    # --- Step 3: Fill PSX/OCPEXCEPT description + authorized party ---
    if project in ("PSX", "OCPEXCEPT"):
        desc_result = _fill_psx_template(
            ticket_key,
            rule,
            components,
            rhoai_version,
            effective_until,
            rhoaieng_url or "",
            exception_scope=exception_scope,
            exception_risk=exception_risk,
            exception_remediation=exception_remediation,
            exception_impact=exception_impact,
            authorized_party=authorized_party,
        )
        description_filled = desc_result.get("ok", False)
        authorized_party_set = desc_result.get("authorized_party_set", False)
        operations.append(desc_result)

    # --- Step 4: Verify final state ---
    verification = _normalize_verification(
        _verify_ticket_state(
            ticket_key,
            expected_labels=labels,
            expected_links=expected_links if expected_links else None,
            expected_description_min_nodes=15 if project in ("PSX", "OCPEXCEPT") else None,
            expected_authorized_party=bool(authorized_party),
        )
    )

    # --- Step 5: Retry unmet expectations ---
    if not verification["verified"]:
        for attempt in range(MAX_VERIFY_RETRIES):
            for issue in verification["unmet"]:
                if "labels missing" in issue:
                    r = _enforce_labels(ticket_key, labels)
                    operations.append({**r, "retry": attempt + 1})
                elif "links missing" in issue:
                    for lk in expected_links:
                        if not _verify_link_exists(ticket_key, lk):
                            ok = _link_tickets(ticket_key, lk)
                            operations.append(
                                {
                                    "action": "link_retry",
                                    "to": lk,
                                    "ok": ok,
                                    "retry": attempt + 1,
                                }
                            )
                elif "authorized_party" in issue and authorized_party:
                    _set_authorized_party_field(ticket_key, authorized_party)
                    operations.append(
                        {
                            "action": "set_authorized_party_retry",
                            "retry": attempt + 1,
                        }
                    )
                elif "description" in issue and project in ("PSX", "OCPEXCEPT"):
                    desc_r = _fill_psx_template(
                        ticket_key,
                        rule,
                        components,
                        rhoai_version,
                        effective_until,
                        rhoaieng_url or "",
                        exception_scope=exception_scope,
                        exception_risk=exception_risk,
                        exception_remediation=exception_remediation,
                        exception_impact=exception_impact,
                        authorized_party=authorized_party,
                    )
                    operations.append(
                        {
                            "action": "fill_description_retry",
                            "ok": desc_r.get("ok", False),
                            "retry": attempt + 1,
                        }
                    )

            import time

            time.sleep(2)
            verification = _normalize_verification(
                _verify_ticket_state(
                    ticket_key,
                    expected_labels=labels,
                    expected_links=expected_links if expected_links else None,
                    expected_description_min_nodes=(15 if project in ("PSX", "OCPEXCEPT") else None),
                    expected_authorized_party=bool(authorized_party),
                )
            )
            if verification["verified"]:
                break

    return {
        "linked_to": linked_to,
        "description_filled": description_filled,
        "authorized_party_set": authorized_party_set,
        "operations": operations,
        "verification": verification,
    }


def _resolve_link_target(project: str, rhoaieng_url: str | None, psx_url: str | None) -> str | None:
    """Determine which ticket to link the newly created one to.

    PSX/OCPEXCEPT tickets link to the legacy RHOAIENG ticket.
    RHAI tickets link to the PSX ticket if available.
    """
    if project in ("PSX", "OCPEXCEPT") and rhoaieng_url:
        return _extract_key_from_url(rhoaieng_url)
    if project == "RHAI" and psx_url:
        return _extract_key_from_url(psx_url)
    return None


def _link_tickets(from_key: str, to_key: str, link_type: str = "Related") -> bool:
    """Create a link between two Jira tickets. Returns True on success.

    Uses jira_ops.link_issues() (python-jira library) with acli fallback.
    """
    _ensure_jira_env()
    link_result = jira_ops.link_issues(from_key, to_key, link_type=link_type)
    if not isinstance(link_result, dict):
        return False
    if link_result.get("ok") is True:
        return True

    error = link_result.get("error", "")
    if isinstance(error, str) and "already exists" in error.lower():
        return True

    return False


def _delete_link(ticket_key: str, target_key: str, link_type: str | None = None) -> bool:
    """Delete a link between two Jira tickets by finding its ID via REST API.

    acli link delete requires --id (numeric), not --out/--in/--type.
    This function fetches links via REST, finds the matching one, and deletes by ID.

    Args:
        ticket_key: The ticket to look up links on.
        target_key: The linked ticket to find and remove.
        link_type: Optional link type name to match (e.g. 'Related', 'Blocks').
                   If None, deletes ANY link to target_key.
    """
    issue_data = jira_ops.get_issue(ticket_key)
    if issue_data.get("error"):
        return False

    try:
        client = jira_ops.get_client()
        issue = client.issue(ticket_key, fields="issuelinks")
        for link in issue.fields.issuelinks:
            inward_key = (
                getattr(link.inwardIssue, "key", "") if hasattr(link, "inwardIssue") and link.inwardIssue else ""
            )
            outward_key = (
                getattr(link.outwardIssue, "key", "") if hasattr(link, "outwardIssue") and link.outwardIssue else ""
            )
            lt_name = link.type.name if link.type else ""

            if target_key not in (inward_key, outward_key):
                continue
            if link_type and lt_name != link_type:
                continue

            del_result = jira_ops.delete_issue_link(str(link.id))
            return del_result.get("ok", False)
    except Exception:
        return False

    return False


def _extract_ticket_key(output: str, project: str) -> str | None:
    """Extract ticket key from acli output."""
    match = re.search(rf"({re.escape(project)}-\d+)", output)
    return match.group(1) if match else None


def _extract_key_from_url(url: str) -> str | None:
    """Extract Jira ticket key from a URL."""
    match = re.search(r"([A-Z]+-\d+)", url)
    return match.group(1) if match else None


def reconcile_ticket(
    ticket_key: str,
    project: str,
    rule: str,
    components: list[str],
    rhoai_version: str,
    effective_until: str,
    rhoaieng_url: str | None = None,
    psx_url: str | None = None,
    link_to: str | None = None,
    summary_context: str | None = None,
    vendor_tag: str | None = None,
    exception_scope: str | None = None,
    exception_risk: str | None = None,
    exception_remediation: str | None = None,
    exception_impact: str | None = None,
    authorized_party: str | None = None,
    jira_components: list[str] | None = None,
) -> dict:
    """Reconcile an existing ticket to match expected state.

    Reads the ticket, computes what's missing, applies only the needed changes,
    and verifies the final state. Idempotent -- safe to re-run.
    """
    data = _jira_rest_get(
        f"issue/{ticket_key}",
        fields="summary,labels,issuelinks,description,customfield_10938,components,project,status",
    )
    if not isinstance(data, dict):
        return {
            "status": "failed",
            "ticket_key": ticket_key,
            "error": f"Cannot read {ticket_key} via REST API -- check auth",
        }

    fields = data.get("fields")
    validation = _validate_reconciliation_fields(project, fields)
    if not validation["ok"]:
        return {
            "status": "failed",
            "ticket_key": ticket_key,
            "error": validation["error"],
        }
    assert isinstance(fields, dict)
    operations: list[dict] = []

    _build_summary(
        project,
        rule,
        components,
        rhoai_version,
        summary_context,
        vendor_tag,
    )

    # Determine expected labels
    labels = [CONFORMA_LABEL, PROVENANCE_LABEL, VIOLATION_LABEL]
    if rule:
        labels.append(build_exception_label(rule, components))

    # Determine expected links and validate their shape before any write.
    expected_links: list[str] = []
    link_target = _resolve_link_target(project, rhoaieng_url, psx_url)
    if link_target:
        expected_links.append(link_target)
    if link_to:
        expected_links.append(link_to)
    actual_keys: set[str] = set()
    if expected_links:
        actual_keys, links_are_valid = _extract_issue_link_keys(fields.get("issuelinks"))
        if not links_are_valid:
            return {
                "status": "failed",
                "ticket_key": ticket_key,
                "error": "Jira issue links are missing or malformed",
            }

    # --- Reconcile labels ---
    existing_labels = fields.get("labels", [])
    if not isinstance(existing_labels, list) or any(not isinstance(label, str) for label in existing_labels):
        return {
            "status": "failed",
            "ticket_key": ticket_key,
            "error": "Jira issue labels are missing or malformed",
        }
    missing_labels = [lb for lb in labels if lb not in existing_labels]
    label_gate_ok = True
    if missing_labels:
        r = _enforce_labels(ticket_key, labels)
        operations.append(r)
        label_gate_ok = isinstance(r, dict) and r.get("ok") is True

    # --- Reconcile links ---
    if expected_links:
        for target in expected_links:
            if target not in actual_keys:
                ok = _link_tickets(ticket_key, target)
                operations.append(
                    {
                        "action": "link_create",
                        "from": ticket_key,
                        "to": target,
                        "ok": ok,
                    }
                )

    # --- Reconcile description (PSX/OCPEXCEPT only) ---
    description_filled = False
    if project in ("PSX", "OCPEXCEPT"):
        desc = fields.get("description", {})
        node_count = len(desc.get("content", [])) if isinstance(desc, dict) else 0
        if node_count < 15:
            desc_result = _fill_psx_template(
                ticket_key,
                rule,
                components,
                rhoai_version,
                effective_until,
                rhoaieng_url or "",
                exception_scope=exception_scope,
                exception_risk=exception_risk,
                exception_remediation=exception_remediation,
                exception_impact=exception_impact,
                authorized_party=authorized_party,
            )
            description_filled = desc_result.get("ok", False)
            operations.append(desc_result)
        else:
            description_filled = True

    # --- Reconcile Jira Components (RHAI only) ---
    expected_components: list[str] | None = None
    component_failed = False
    if project == "RHAI":
        existing_components_raw = fields.get("components", [])
        if not isinstance(existing_components_raw, list) or any(
            not isinstance(component, dict) or not isinstance(component.get("name"), str)
            for component in existing_components_raw
        ):
            return {
                "status": "failed",
                "ticket_key": ticket_key,
                "error": "Jira issue components are missing or malformed",
            }
        existing_components = [component["name"] for component in existing_components_raw]
        expected_components = existing_components
        target_components = jira_components
        if not target_components:
            try:
                target_components, _ = _resolve_jira_components_from_catalog(components)
            except Exception:
                target_components = []
        if not target_components:
            try:
                import component_catalog_ops

                extracted = component_catalog_ops.extract_components_from_ticket(
                    fields.get("labels", []),
                    fields.get("description"),
                )
                if extracted:
                    catalog = component_catalog_ops.load_catalog()
                    resolved_map = component_catalog_ops.resolve_jira_components(extracted, catalog)
                    target_components = sorted(set(v for v in resolved_map.values() if v))
            except Exception:
                pass
        if target_components:
            merged = sorted(set(existing_components) | set(target_components))
            expected_components = merged
            if set(merged) != set(existing_components):
                comp_result = _set_jira_components(ticket_key, merged)
                operations.append(comp_result)
                component_failed = not isinstance(comp_result, dict) or comp_result.get("ok") is not True

    # --- Reopen closed RHAI tickets ---
    expected_status: str | None = None
    reopen_blocked = False
    transition_failed = False
    if project == "RHAI":
        current_status = validation["status_name"]
        if current_status.strip().lower() in conforma_constants.CLOSED_STATUS_NAMES:
            if not label_gate_ok:
                reopen_blocked = True
                transition_ok = False
                transition_error = "conforma label could not be verified"
            else:
                transition_result = jira_ops.transition_issue(ticket_key, REFINEMENT_STATUS)
                transition_ok = isinstance(transition_result, dict) and transition_result.get("ok") is True
                transition_error = (
                    transition_result.get("error", "")
                    if isinstance(transition_result, dict)
                    else "transition result was malformed"
                )
                transition_failed = not transition_ok
            operations.append(
                {
                    "action": "reopen",
                    "ticket_key": ticket_key,
                    "target_status": REFINEMENT_STATUS,
                    "ok": transition_ok,
                    "error": transition_error,
                }
            )
            if transition_ok:
                expected_status = REFINEMENT_STATUS

    # --- Reconcile authorized party ---
    authorized_party_set = False
    if authorized_party:
        ap_val = fields.get("customfield_10938")
        if not ap_val:
            ap_result = _set_authorized_party_field(ticket_key, authorized_party)
            operations.append(ap_result)
            authorized_party_set = ap_result.get("ok", False)
        else:
            authorized_party_set = True

    # --- Final verification ---
    verification = _normalize_verification(
        _verify_ticket_state(
            ticket_key,
            expected_labels=labels,
            expected_links=expected_links if expected_links else None,
            expected_description_min_nodes=15 if project in ("PSX", "OCPEXCEPT") else None,
            expected_authorized_party=bool(authorized_party),
            expected_status=expected_status,
            expected_components=expected_components,
        )
    )

    return {
        "status": "reconciled"
        if verification["verified"] and not reopen_blocked and not transition_failed and not component_failed
        else "partial",
        "ticket_key": ticket_key,
        "ticket_url": f"https://redhat.atlassian.net/browse/{ticket_key}",
        "operations": operations,
        "verification": verification,
        "description_filled": description_filled,
        "authorized_party_set": authorized_party_set,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create Jira ticket for Conforma exception")
    parser.add_argument(
        "--project",
        required=True,
        choices=VALID_PROJECTS,
        help="Target Jira project",
    )
    parser.add_argument("--rule", required=True)
    parser.add_argument("--components", required=True, help="Comma-separated")
    parser.add_argument(
        "--justification", default=None, help="Justification template ID (e.g., dev_preview, code_frozen)"
    )
    parser.add_argument("--rhoai-version", required=True)
    parser.add_argument("--effective-until", required=True)
    parser.add_argument("--rhoaieng-url", default=None, help="Deprecated alias for --violation-jira-url")
    parser.add_argument(
        "--violation-jira-url",
        default=None,
        help="RHAI violation report ticket URL",
    )
    parser.add_argument(
        "--remediation-jira-url",
        default=None,
        help="RHAI remediation ticket URL",
    )
    parser.add_argument(
        "--remediation-plan-url",
        default=None,
        help="Deprecated alias for --violation-jira-url (backward compat)",
    )
    parser.add_argument(
        "--approval-jira-url",
        default=None,
        help="RHAI approval ticket URL",
    )
    parser.add_argument("--psx-url", default=None, help="PSX ticket URL (for RHAI back-reference)")
    parser.add_argument(
        "--link-to",
        default=None,
        help="Ticket key to link as Related (e.g. tracking Epic/Feature)",
    )
    parser.add_argument(
        "--summary-context",
        default=None,
        help="Brief context appended to ticket title",
    )
    parser.add_argument(
        "--vendor-tag",
        default=None,
        help="Vendor/distinguisher tag prepended to title, e.g. AMD, NVIDIA, FIPS",
    )
    parser.add_argument("--exception-scope", default=None, help="Exception scope (overrides template)")
    parser.add_argument("--exception-risk", default=None, help="Exception risk acceptance (overrides template)")
    parser.add_argument("--exception-remediation", default=None, help="Exception remediation plan (overrides template)")
    parser.add_argument("--exception-impact", default=None, help="Exception impact if denied (overrides template)")
    parser.add_argument(
        "--template",
        default=None,
        help="Template category ID from exception_templates.yaml (e.g., rpm_signature_thirdparty)",
    )
    parser.add_argument(
        "--authorized-party",
        default=None,
        help="Senior manager accepting risk (Authorized Party in PSX workflow)",
    )
    parser.add_argument(
        "--watchers",
        default=None,
        help=(
            "Comma-separated display names to add as watchers on the PSX ticket. "
            "These should come from the user-approved list suggested by "
            "preflight_check.py's discover_user_groups(). "
            "Example: --watchers 'Alex Fan,Chris Kodama,Jakub Stetina'"
        ),
    )
    parser.add_argument(
        "--purpose",
        default="approval",
        choices=["violation_report", "remediation", "approval"],
        help="RHAI ticket purpose: violation_report (Blocker Bug), remediation (Blocker Bug), approval (Blocker Task)",
    )
    parser.add_argument(
        "--fix-target-version",
        default=None,
        help="Target RHOAI version for the fix (sets fixVersion on violation_report/remediation tickets)",
    )
    parser.add_argument(
        "--assignee",
        default=None,
        help="Jira display name to assign the ticket to",
    )
    parser.add_argument(
        "--jira-components",
        default=None,
        help=(
            "Comma-separated Jira Component names to set on the ticket. "
            "Auto-resolved from the component-maturity catalog if not provided. "
            "Required for RHAI tickets."
        ),
    )
    parser.add_argument(
        "--reconcile",
        default=None,
        metavar="TICKET_KEY",
        help="Reconcile an existing ticket to expected state instead of creating new",
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    components = [c.strip() for c in args.components.split(",")]

    # Resolve deprecated aliases
    _violation_jira_url = args.violation_jira_url or args.rhoaieng_url or args.remediation_plan_url
    _remediation_jira_url = args.remediation_jira_url
    _approval_jira_url = args.approval_jira_url

    # --- Resolve template + justification if provided ---
    if args.template:
        versions_str = args.rhoai_version or ""
        versions_list = [v.strip() for v in versions_str.split(",") if v.strip()]
        rule_key = args.rule.split(":", 1)[1] if ":" in args.rule else args.rule
        template_vars = {
            "rule": args.rule,
            "rule_key": rule_key,
            "components": ", ".join(components),
            "component_count": str(len(components)),
            "versions": ", ".join(versions_list) if versions_list else versions_str,
            "version_count": str(len(versions_list)) if versions_list else "1",
            "vendor": args.vendor_tag or "",
            "rhoaieng_exception_approval_url": _approval_jira_url or "",
            "rhoaieng_jira_violation_url": _violation_jira_url or "",
            "remediation_jira_url": _remediation_jira_url or "",
            "remediation_plan_url": _violation_jira_url or "",
            "psx_url": args.psx_url or "",
            "prodsec_ticket_url": args.psx_url or "",
            "effective_until": args.effective_until or "",
        }
        resolved = resolve_template(
            args.template,
            template_vars,
            justification_id=args.justification,
        )
        if not args.summary_context:
            args.summary_context = resolved.get("summary_context")
        if not args.exception_scope:
            args.exception_scope = resolved.get("scope")
        if not args.exception_risk:
            args.exception_risk = resolved.get("risk")
        if not args.exception_remediation:
            args.exception_remediation = resolved.get("remediation")
        if not args.exception_impact:
            args.exception_impact = resolved.get("impact")

    if args.reconcile:
        reconcile_jira_comp_list: list[str] | None = None
        if args.jira_components:
            reconcile_jira_comp_list = [c.strip() for c in args.jira_components.split(",") if c.strip()]
        result = reconcile_ticket(
            ticket_key=args.reconcile,
            project=args.project,
            rule=args.rule,
            components=components,
            rhoai_version=args.rhoai_version,
            effective_until=args.effective_until,
            rhoaieng_url=args.rhoaieng_url,
            psx_url=args.psx_url,
            link_to=args.link_to,
            summary_context=args.summary_context,
            vendor_tag=args.vendor_tag,
            exception_scope=args.exception_scope,
            exception_risk=args.exception_risk,
            exception_remediation=args.exception_remediation,
            exception_impact=args.exception_impact,
            authorized_party=args.authorized_party,
            jira_components=reconcile_jira_comp_list,
        )
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "reconciled" else 1

    watcher_names: list[str] | None = None
    if args.watchers:
        watcher_names = [n.strip() for n in args.watchers.split(",") if n.strip()]

    jira_comp_list: list[str] | None = None
    if args.jira_components:
        jira_comp_list = [c.strip() for c in args.jira_components.split(",") if c.strip()]

    result = create_ticket(
        project=args.project,
        rule=args.rule,
        components=components,
        rhoai_version=args.rhoai_version,
        effective_until=args.effective_until,
        rhoaieng_url=_violation_jira_url,
        psx_url=args.psx_url,
        link_to=args.link_to,
        summary_context=args.summary_context,
        vendor_tag=args.vendor_tag,
        exception_scope=args.exception_scope,
        exception_risk=args.exception_risk,
        exception_remediation=args.exception_remediation,
        exception_impact=args.exception_impact,
        authorized_party=args.authorized_party,
        watcher_names=watcher_names,
        purpose=args.purpose,
        assignee=args.assignee,
        jira_components=jira_comp_list,
        fix_target_version=args.fix_target_version,
        violation_jira_url=_violation_jira_url,
        remediation_jira_url=_remediation_jira_url,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, indent=2))
    if result.get("verification") and not result["verification"]["verified"]:
        print(
            "\nWARNING: Verification failed. Unmet expectations:",
            file=sys.stderr,
        )
        for item in result["verification"]["unmet"]:
            print(f"  - {item}", file=sys.stderr)
        return 1
    return 0 if result["status"] in ("created", "dry_run") else 1


if __name__ == "__main__":
    sys.exit(main())
