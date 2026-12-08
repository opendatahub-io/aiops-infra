"""conforma_jira_ticket_ops.py -- Preview and create Jira tickets for Conforma violations.

Discovers conforma-related Jira tickets label-first (all statuses, 7 projects),
matches violations to tickets, and prepares conforma-violation tickets (project
RHAI, type Task, TargetVersion set, priority Blocker, Team set) for violations that
have no open ticket. The standard workflow persists a read-only preview in
context.yaml, then performs only confirmed ticket creation; independent label,
extension, and link operations use their own subcommands.

Subcommands:
  create-jiras-for-conforma-violations
               Workflow mode: discover -> match -> group -> preview/create
  find         Discovery only (read-only), prints the ticket table
  label-conforma-tickets
               Independently plan or apply Conforma labels to discovered tickets
  audit        Read-only validation of the conforma label index (self-healing labels applied)
  repair       audit + fill deterministically fillable fields
  repair-target-versions
               Apply explicitly approved RHAI Target Version repairs and verify them
  prefill-url  Print the pre-filled Jira CreateIssueDetails URL for one rule + component group

Reuses: jira_ops (create/update/link/comment/search), conforma_constants (discovery scope),
conforma_context_ops (context auto-discovery), conforma_jira_ops (rule/component/version helpers),
component_catalog_ops (konflux -> jira component mapping).
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import yaml

_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
_analyze_scripts_dir = str(Path(__file__).resolve().parents[1] / "skills" / "conforma-analyze" / "scripts")
if _analyze_scripts_dir not in sys.path:
    sys.path.insert(0, _analyze_scripts_dir)

import component_catalog_ops  # noqa: E402
import conforma_constants  # noqa: E402
import conforma_context_ops  # noqa: E402
import conforma_jira_ops  # noqa: E402
import conforma_jira_mapping_ops  # noqa: E402
import conforma_mr_ops  # noqa: E402
import conforma_release_component_ops  # noqa: E402
import conforma_jira_adjudication_ops  # noqa: E402
import jira_ops  # noqa: E402
import jira_checklist_ops  # noqa: E402
from conforma_violation_presentation import (  # noqa: E402
    format_semantic_source_details,
    build_semantic_detail_lookup,
    normalize_semantic_details,
    format_violation_source_details,
    format_violation_title,
)

# ---------------------------------------------------------------------------
# Ticket-creation constants (single create target; discovery scope from constants)
# ---------------------------------------------------------------------------
CREATE_PROJECT = "RHAI"
CREATE_PROJECT_ID = "14071"  # numeric project id for pre-filled CreateIssueDetails URLs (RHAI)
CREATE_ISSUE_TYPE = "Task"
# CreateIssueDetails expects the numeric Jira issue-type id, not its display
# name.  Task is 10001 in the RHOAIENG Jira project.
CREATE_ISSUE_TYPE_ID = "10014"
TARGET_VERSION_FIELD = "customfield_10855"  # Jira "Target Version" (array), verified live
TEAM_FIELD = "customfield_10001"  # Atlassian Team field, verified on RHAI-6499
TEAM_ID = "f83ff8e4-68bf-4ad3-8450-c0b1abcad7fb"  # RHAI Rakesh's Team+, verified live
TEAM_DISPLAY_NAME = "Rakesh's Team+"
CONFORMA_JIRA_SECURITY_LEVEL = conforma_jira_ops.CONFORMA_JIRA_SECURITY_LEVEL
CREATE_PRIORITY = "Blocker"
TICKET_LABELS = [conforma_constants.CONFORMA_LABEL, conforma_constants.VIOLATION_LABEL]
LEGACY_EXCEPTION_LABEL = conforma_constants.LEGACY_EXCEPTION_LABEL
CONFORMA_LABEL = conforma_constants.CONFORMA_LABEL
VIOLATION_LABEL = conforma_constants.VIOLATION_LABEL

DRY_RUN_STATUS = "jira_creation_pending_confirmation"
IN_PROGRESS_STATUS = "jira_creation_in_progress"
COMPLETED_STATUS = "jira_creation_completed"
LINK_WARNING_STATUS = "jira_creation_completed_with_link_warnings"
PARTIAL_FAILURE_STATUS = "jira_creation_partial_failure"
FAILED_STATUS = "jira_creation_failed"
MAX_CREATE_ATTEMPTS = 3
MAX_JIRA_SUMMARY_LENGTH = 255
RELATED_LINK_TYPE_PREFERENCE = ("Relates to", "Related", "Relates")


class JiraCreationPreviewError(RuntimeError):
    """Raised when a Jira creation preview is missing, stale, or malformed."""


class JiraSummaryError(RuntimeError):
    """Raised when a Conforma Jira summary cannot satisfy Jira's constraints."""


# Terminal/closed status names (case-insensitive). Anything else counts as open.
CLOSED_STATUS_NAMES = conforma_constants.CLOSED_STATUS_NAMES
DISCOVERY_FIELDS = [
    "key",
    "summary",
    "status",
    "issuetype",
    "labels",
    "components",
    "priority",
    "assignee",
    "fixVersions",
    "target_versions",
    "affected_versions",
    "description",
]


# ---------------------------------------------------------------------------
# Pure helpers (no Jira) -- all unit-tested
# ---------------------------------------------------------------------------
def is_open(status: str | None) -> bool:
    """True if a Jira status name is not a terminal/closed state.

    Unknown/empty status is treated as open (do not silently drop a ticket).
    """
    return conforma_constants.is_open_jira_status(status)


def build_ticket_summary(rule: str, konflux_components: list[str], semantic_details: list[str] | None = None) -> str:
    """Build a deterministic Jira summary that satisfies Jira's length limit."""
    return build_ticket_summary_metadata(rule, konflux_components, semantic_details)["summary"]


def build_ticket_summary_metadata(
    rule: str, konflux_components: list[str], semantic_details: list[str] | None = None
) -> dict:
    """Build a bounded Jira summary and persistable compaction metadata."""
    components = [str(component) for component in konflux_components if str(component)] or ["unknown component"]
    title = format_violation_title(rule, semantic_details or [])
    preferred = f"Conforma violation: {title} in {', '.join(components)}"
    if len(preferred) <= MAX_JIRA_SUMMARY_LENGTH:
        return {"summary": preferred, "compacted": False, "original_length": len(preferred)}

    normalized_details = normalize_semantic_details(semantic_details or [])
    component_suffix = f" in {', '.join(components)}"
    detail_count = len(normalized_details)
    for detail_count_to_keep in range(detail_count, -1, -1):
        omitted = detail_count - detail_count_to_keep
        detail_text = normalized_details[:detail_count_to_keep]
        if omitted:
            marker = f"; +{omitted} details"
            detail_text = detail_text + [marker]
        detail_suffix = f" ({', '.join(detail_text)})" if detail_text else ""
        title = f"{rule}{detail_suffix}"
        preferred_with_compaction = f"Conforma violation: {title}{component_suffix}"
        if len(preferred_with_compaction) <= MAX_JIRA_SUMMARY_LENGTH:
            return {
                "summary": preferred_with_compaction,
                "compacted": True,
                "original_length": len(preferred),
                "summary_compacted": bool(omitted),
                "omitted_semantic_details": omitted,
            }

    prefix = f"Conforma violation: {rule} in "
    component_count = len(components)
    count_suffix = f" (+{component_count - 1} components)" if component_count > 1 else ""
    available = MAX_JIRA_SUMMARY_LENGTH - len(prefix) - len(count_suffix)
    if available < 1:
        raise JiraSummaryError(f"Conforma rule cannot fit in a Jira summary: {rule}")
    first_component = components[0]
    if len(first_component) > available:
        first_component = first_component[: max(1, available - 1)].rstrip() + "…"
    return {
        "summary": f"{prefix}{first_component}{count_suffix}",
        "compacted": True,
        "original_length": len(preferred),
        "summary_compacted": False,
        "omitted_semantic_details": detail_count,
    }


def select_related_link_type(available_types: list[str]) -> str | None:
    """Select a supported related-ticket link type deterministically."""
    normalized = {str(name).strip().casefold(): str(name).strip() for name in available_types if str(name).strip()}
    for preferred in RELATED_LINK_TYPE_PREFERENCE:
        if preferred.casefold() in normalized:
            return normalized[preferred.casefold()]
    return None


def resolve_related_link_type() -> tuple[str | None, str | None]:
    """Discover a supported related-ticket link type or return an explicit warning."""
    try:
        available_types = jira_ops.get_issue_link_types()
    except Exception as exc:  # noqa: BLE001 - retain creation result and expose discovery failure
        return None, f"Could not discover Jira issue-link types: {exc}"
    selected = select_related_link_type(available_types)
    if selected is None:
        return None, f"No supported related-ticket link type found; available types: {available_types}"
    return selected, None


def _label_part(value: str) -> str:
    """Convert a value into a stable Jira-label-safe token."""
    token = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return token or "unknown"


def build_violation_label(release: str, component: str, rule: str) -> str:
    """Return the unique label for one release/component/violation tuple."""
    return "conforma-" + "-".join(
        [_label_part(release), _label_part(strip_version_suffix(component)), _label_part(rule)]
    )


def _unique_violation_labels(release: str, component: str, rule: str) -> set[str]:
    """Return current and legacy unique-label forms for one violation."""
    labels = {build_violation_label(release, component, rule)}
    base_rule = rule.split(":", 1)[0]
    if base_rule != rule:
        labels.add(build_violation_label(release, component, base_rule))
    return labels


def _description_text(description: object) -> str:
    """Return searchable visible text from a Jira legacy string or ADF description."""
    if isinstance(description, str):
        return description
    if isinstance(description, dict):
        return "\n".join(jira_checklist_ops._text_values(description))
    return ""


def is_managed_conforma_ticket(ticket: dict, violation: dict, release: str) -> bool:
    """Return whether a Jira ticket satisfies this workflow's ownership contract."""
    components = violation.get("uncovered_components") or violation.get("all_components") or []
    current_labels = set(ticket.get("labels") or [])
    if any("exception" in str(label).lower() for label in current_labels):
        return False
    required_labels = set(TICKET_LABELS)
    unique_label_options = [_unique_violation_labels(release, component, violation["rule"]) for component in components]
    description = _description_text(ticket.get("description"))
    required_description = (
        f"Conforma violation: {violation['rule']}",
        f"Release: {release}",
        "Konflux components:",
    )
    return (
        required_labels.issubset(current_labels)
        and (not unique_label_options or any(current_labels.intersection(options) for options in unique_label_options))
        and all(marker in description for marker in required_description)
    )


def build_related_search_url(label: str) -> str:
    """Build a Jira search URL for a unique Conforma violation label."""
    jql = f'project = {CREATE_PROJECT} AND labels = "{label}" ORDER BY updated DESC'
    return f"{_JIRA_BASE}/issues/?jql={quote(jql, safe='')}"


def strip_version_suffix(name: str) -> str:
    """Strip a Konflux version suffix (reuses conforma_jira_ops helper)."""
    return conforma_jira_ops._strip_version_suffix(name)


def _component_text_components(konflux_components: list[str]) -> list[str]:
    """Version-stripped konflux component stems for text matching."""
    return [strip_version_suffix(c) for c in konflux_components]


def components_overlap(ticket: dict, konflux_components: list[str], jira_components: list[str]) -> bool:
    """Deterministic component signal between a ticket and a violation.

    True if any of:
      (a) a ticket component stem appears in a (version-stripped) konflux component,
      (b) a (version-stripped) konflux component appears in the ticket summary text,
      (c) a ticket Jira component is in the violation's mapped Jira components.
    """
    ticket_stems = conforma_jira_ops._extract_component_stems(
        ticket.get("summary", ""), _description_text(ticket.get("description"))
    )
    stripped_konflux = [s for s in _component_text_components(konflux_components)]
    summary_lower = (ticket.get("summary", "") or "").lower()

    for stem in ticket_stems:
        stem_l = stem.lower()
        if not stem_l:
            continue
        for kc in stripped_konflux:
            kc_l = kc.lower()
            if kc_l and (stem_l in kc_l or kc_l in stem_l):
                return True
    for kc in stripped_konflux:
        kc_l = kc.lower()
        if kc_l and kc_l in summary_lower:
            return True
    ticket_jira = [c.lower() for c in (ticket.get("components") or [])]
    for jc in jira_components or []:
        if jc and jc.lower() in ticket_jira:
            return True
    return False


def rule_matches(ticket: dict, rule: str) -> bool:
    """True if the ticket's summary/description is about *rule* (reuses conforma_jira_ops)."""
    extracted = conforma_jira_ops._extract_rule_from_summary(ticket.get("summary", "") or "")
    if extracted == rule:
        return True
    comments = " ".join(str(comment.get("body", "")) for comment in ticket.get("comments") or [])
    history = " ".join(
        str(item.get("to", "")) for change in ticket.get("history") or [] for item in change.get("items", [])
    )
    text = " ".join([ticket.get("summary", "") or "", _description_text(ticket.get("description")), comments, history])
    if rule and rule.lower() in text.lower():
        return True
    return conforma_jira_ops._infer_rule_from_text(text, rule) == "confirmed"


def strict_rule_matches(ticket: dict, rule: str) -> bool:
    """Return true only when the exact Conforma rule code is present.

    Generic rule-family inference is useful for finding related Jira tickets,
    but phrases such as ``Failed test`` are not sufficient evidence to label a
    ticket as a current Conforma violation.  Label self-healing therefore uses
    this exact-code check instead of the broader related-ticket matcher.
    """
    if not rule:
        return False
    comments = " ".join(str(comment.get("body", "")) for comment in ticket.get("comments") or [])
    history = " ".join(
        str(item.get("to", "")) for change in ticket.get("history") or [] for item in change.get("items", [])
    )
    text = " ".join(
        [
            ticket.get("summary", "") or "",
            _description_text(ticket.get("description")),
            comments,
            history,
        ]
    )
    return re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(rule)}(?![A-Za-z0-9_.-])", text, re.IGNORECASE) is not None


def _version_values(ticket: dict) -> list[tuple[str, str]]:
    """Return structured Jira version fields while preserving their sources."""
    values: list[tuple[str, str]] = []
    for field in ("fix_versions", "target_versions", "affected_versions"):
        for value in ticket.get(field) or []:
            if isinstance(value, str) and value.strip():
                values.append((field, value))
    return values


def _version_evidence(ticket: dict, analyzed_release: str) -> list[dict]:
    """Extract matching release evidence from structured fields and components."""
    evidence: list[dict] = []
    if not analyzed_release:
        return evidence
    for field, value in _version_values(ticket):
        parsed = conforma_release_component_ops.parse_release(value)
        if parsed:
            evidence.append(
                {
                    "field": field,
                    "value": value,
                    "canonical": parsed["canonical"],
                    "matches": conforma_release_component_ops.release_matches(value, analyzed_release),
                }
            )
    comments = " ".join(str(comment.get("body", "")) for comment in ticket.get("comments") or [])
    history = " ".join(
        str(item.get("to", "")) for change in ticket.get("history") or [] for item in change.get("items", [])
    )
    text_fields = [
        ("summary", ticket.get("summary", "")),
        ("description", _description_text(ticket.get("description"))),
    ]
    if comments:
        text_fields.append(("comments", comments))
    if history:
        text_fields.append(("history", history))
    for field, text in text_fields:
        for token in re.findall(
            r"(?:rhoai[- .])?v?\d+[-.]\d+(?:[-. ](?:ea|ga|rc)[-. ]?\d+)?", text or "", re.IGNORECASE
        ):
            parsed = conforma_release_component_ops.parse_release(token)
            if parsed:
                evidence.append(
                    {
                        "field": field,
                        "value": token,
                        "canonical": parsed["canonical"],
                        "matches": conforma_release_component_ops.release_matches(token, analyzed_release),
                    }
                )
        for token in re.findall(
            r"[a-z0-9][a-z0-9_.-]*-v\d+[-.]\d+(?:[-.](?:ea|ga|rc)[-.]?\d+)?", text or "", re.IGNORECASE
        ):
            parsed_component = conforma_release_component_ops.parse_component(token)
            parsed = parsed_component.get("release")
            if parsed:
                evidence.append(
                    {
                        "field": field,
                        "value": token,
                        "canonical": parsed["canonical"],
                        "matches": conforma_release_component_ops.release_matches(
                            parsed["canonical"], analyzed_release
                        ),
                    }
                )
    for name in conforma_jira_ops._ticket_component_names(ticket):
        parsed = conforma_release_component_ops.parse_component(name).get("release")
        if parsed:
            evidence.append(
                {
                    "field": "component",
                    "value": name,
                    "canonical": parsed["canonical"],
                    "matches": conforma_release_component_ops.release_matches(parsed["canonical"], analyzed_release),
                }
            )
    return evidence


def classify_ticket_evidence(ticket: dict, violation: dict, analyzed_release: str) -> dict:
    """Classify one candidate with an auditable component/version evidence gate."""
    requested_components = violation.get("uncovered_components") or violation.get("all_components") or []
    ticket_names = conforma_jira_ops._ticket_component_names(ticket)
    version_evidence = _version_evidence(ticket, analyzed_release)
    version_match = any(item["matches"] for item in version_evidence)
    component_match = False
    component_evidence: list[dict] = []
    for requested in requested_components:
        for candidate in ticket_names:
            if conforma_release_component_ops.component_identity(
                candidate
            ) != conforma_release_component_ops.component_identity(requested):
                continue
            candidate_release = conforma_release_component_ops.parse_component(candidate).get("release")
            if candidate_release and not conforma_release_component_ops.component_matches(candidate, requested):
                continue
            if candidate_release or version_match:
                component_match = True
                component_evidence.append({"field": "summary_or_description", "value": candidate})
    if not component_match and requested_components and version_match:
        # A freeform unversioned component plus a separate structured product
        # version is an allowed C14 match.
        ticket_text = " ".join(
            [
                ticket.get("summary", "") or "",
                _description_text(ticket.get("description")),
                " ".join(str(comment.get("body", "")) for comment in ticket.get("comments") or []),
            ]
        ).lower()
        for requested in requested_components:
            if conforma_release_component_ops.component_identity(requested) in ticket_text:
                component_match = True
                component_evidence.append({"field": "freeform", "value": requested})
                break
    if not component_match and ticket.get("components") and version_match:
        jira_components = {str(value).lower() for value in ticket.get("components") or []}
        requested_jira = {str(value).lower() for value in violation.get("jira_components") or []}
        if jira_components & requested_jira:
            component_match = True
            component_evidence.append({"field": "jira_components", "value": sorted(jira_components & requested_jira)})
    rule_match = rule_matches(ticket, violation["rule"])
    strict_rule_match = strict_rule_matches(ticket, violation["rule"])
    labels = set(ticket.get("labels") or [])
    label_match = bool(labels & {CONFORMA_LABEL, VIOLATION_LABEL, LEGACY_EXCEPTION_LABEL})
    mapping_available = ticket.get("jira_field_mapping_status", "available") == "available"
    if strict_rule_match and component_match and version_match and mapping_available:
        classification = "confirmed_conforma_violation"
    elif rule_match or label_match or component_match:
        classification = "possible_conforma_related"
    else:
        classification = "unrelated"
    missing = []
    if not component_match:
        missing.append("component_match")
    if not version_match:
        missing.append("version_match")
    if not rule_match:
        missing.append("rule_match")
    if not mapping_available:
        missing.append("jira_field_mapping")
    missing.extend(ticket.get("field_errors") or [])
    return {
        "classification": classification,
        "component_match": component_match,
        "version_match": version_match,
        "rule_match": rule_match,
        "strict_rule_match": strict_rule_match,
        "label_match": label_match,
        "release_relevance": (
            "targets_current" if version_match else "targets_future" if version_evidence else "no_target_version"
        ),
        "component_evidence": component_evidence,
        "version_evidence": version_evidence,
        "missing_evidence": missing,
    }


def discover_conforma_evidence(
    violations: list[dict],
    analyzed_release: str,
    projects: list[str] | None = None,
    adjudicator=None,
) -> list[dict]:
    """Return normalized evidence for every candidate/violation pair."""
    tickets = discover_conforma_tickets(
        projects=projects, violations=violations, release=analyzed_release, independent=True
    )
    evidence: list[dict] = []
    for ticket in tickets:
        for violation in violations:
            classification = classify_ticket_evidence(ticket, violation, analyzed_release)
            sources = []
            if set(ticket.get("labels") or []) & set(conforma_constants.CONFORMA_DISCOVERY_LABELS):
                sources.append("label")
            text = f"{ticket.get('summary', '')} {ticket.get('description', '')}".lower()
            if violation.get("rule", "").lower() in text:
                sources.append("rule_text")
            if classification["component_evidence"]:
                sources.append("component_version")
            if ticket.get("merge_request_references"):
                sources.append("direct_reference")
            item = {
                "ticket": ticket,
                "violation": violation,
                "match_sources": sorted(set(sources)),
                **classification,
            }
            if adjudicator is not None and item["classification"] == "possible_conforma_related":
                decision = conforma_jira_adjudication_ops.adjudicate_candidate(item, adjudicator)
                item["adjudication"] = decision
                if decision["status"] == "adjudicated_violation":
                    item["classification"] = "confirmed_conforma_violation"
            evidence.append(item)
    return evidence


def _jql_text(value: str) -> str:
    """Escape user-derived text before placing it in a Jira text clause."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def discover_conforma_candidates(
    violations: list[dict],
    analyzed_release: str,
    projects: list[str] | None = None,
    include_details: bool = False,
) -> dict:
    """Run independent C14 candidate passes and merge evidence by issue key."""
    project_names = projects or conforma_constants.CONFORMA_DISCOVERY_PROJECTS
    mapping = conforma_jira_mapping_ops.load_project_mapping()
    unknown = sorted(set(project_names) - set(mapping["projects"]))
    if unknown:
        raise ValueError(f"No Jira field mapping exists for project(s): {', '.join(unknown)}")
    mapped_fields = {"key", "summary", "status", "issuetype", "labels", "components", "description"}
    semantic_fields = {
        "target_version": "target_versions",
        "fix_versions": "fixVersions",
        "affected_versions": "affected_versions",
        "components": "components",
        "labels": "labels",
        "links": "issuelinks",
    }
    for project in project_names:
        for semantic, field_paths in mapping["projects"][project]["field_paths"].items():
            if semantic not in semantic_fields:
                raise ValueError(f"Unsupported Jira mapping field {semantic} for project {project}")
            if field_paths:
                mapped_fields.add(semantic_fields[semantic])
    mapped_fields.update({"priority", "assignee"})
    project_clause = f"project in ({', '.join(project_names)})"
    pass_specs: list[tuple[str, str]] = [
        (
            "label",
            f"{project_clause} AND labels in ({', '.join(conforma_constants.CONFORMA_DISCOVERY_LABELS)})",
        )
    ]
    rules = sorted({str(item.get("rule") or "") for item in violations if item.get("rule")})
    rule_labels = sorted({_label_part(rule) for rule in rules} | {f"conforma-{_label_part(rule)}" for rule in rules})
    if rule_labels:
        pass_specs.append(("rule_label", f"{project_clause} AND labels in ({', '.join(rule_labels)})"))
    rule_clauses = []
    component_clauses = []
    for violation in violations:
        rule = _jql_text(str(violation.get("rule") or ""))
        if rule:
            rule_family = _jql_text(rule.split(":", 1)[0])
            rule_clauses.append(f'(summary ~ "{rule_family}" OR description ~ "{rule_family}")')
        for component in violation.get("uncovered_components") or violation.get("all_components") or []:
            stem = _jql_text(conforma_release_component_ops.component_stem(component))
            if stem:
                component_clauses.append(f'(summary ~ "{stem}" OR description ~ "{stem}")')
    if rule_clauses:
        pass_specs.append(("rule_text", f"{project_clause} AND ({' OR '.join(sorted(set(rule_clauses)))})"))
    if component_clauses:
        release_text = _jql_text(analyzed_release)
        version_clause = f' AND (summary ~ "{release_text}" OR description ~ "{release_text}")' if release_text else ""
        pass_specs.append(
            (
                "component_version",
                f"{project_clause} AND ({' OR '.join(sorted(set(component_clauses)))}){version_clause}",
            )
        )

    candidates: dict[str, dict] = {}
    audit: list[dict] = []
    for pass_name, jql in pass_specs:
        result = jira_ops.search_issues_paginated(jql, max_results=100, fields=sorted(mapped_fields))
        audit.append(
            {
                "pass": pass_name,
                "query": jql,
                "result_count": result["total"],
                "pages": result["pages"],
                "complete": result["complete"],
            }
        )
        if not result["complete"]:
            raise RuntimeError(f"Jira candidate pass incomplete: {pass_name}")
        for ticket in result["issues"]:
            key = ticket.get("key")
            if not key:
                continue
            current = candidates.setdefault(key, {**ticket, "match_sources": []})
            if pass_name not in current["match_sources"]:
                current["match_sources"].append(pass_name)

    references = conforma_mr_ops.discover_jira_references()
    reference_keys = sorted({reference["key"] for reference in references if reference.get("key")})
    if reference_keys:
        direct_jql = f"key in ({', '.join(reference_keys)})"
        result = jira_ops.search_issues_paginated(direct_jql, max_results=100, fields=sorted(mapped_fields))
        audit.append(
            {
                "pass": "direct_reference",
                "query": direct_jql,
                "result_count": result["total"],
                "pages": result["pages"],
                "complete": result["complete"],
            }
        )
        if not result["complete"]:
            raise RuntimeError("Jira candidate pass incomplete: direct_reference")
        refs_by_key: dict[str, list[dict]] = {}
        for reference in references:
            refs_by_key.setdefault(reference["key"], []).append(reference)
        for ticket in result["issues"]:
            key = ticket.get("key")
            if not key:
                continue
            current = candidates.setdefault(key, {**ticket, "match_sources": []})
            current.setdefault("merge_request_references", refs_by_key.get(key, []))
            if "direct_reference" not in current["match_sources"]:
                current["match_sources"].append("direct_reference")
    for ticket in candidates.values():
        project = (ticket.get("key") or "").split("-", 1)[0]
        if project not in mapping["projects"]:
            mapping_error = f"No Jira field mapping exists for returned ticket project {project or '<unknown>'}"
            ticket.setdefault("field_errors", []).append(mapping_error)
            ticket["jira_field_mapping_status"] = "unavailable"
            ticket["jira_field_mapping_error"] = mapping_error
        else:
            ticket["jira_field_mapping_version"] = mapping["mapping_version"]
            ticket["jira_field_mapping_project"] = project
            ticket["jira_field_mapping_status"] = "available"
        ticket["match_sources"] = sorted(ticket["match_sources"])
        if include_details:
            comments = jira_ops.get_comments(ticket["key"])
            history = jira_ops.get_issue_history(ticket["key"])
            ticket["comments"] = comments.get("comments", [])
            ticket["comment_evidence_status"] = "available" if comments.get("ok") else "unavailable"
            if not comments.get("ok"):
                ticket["comment_evidence_error"] = comments.get("error", "unknown error")
            ticket["history"] = history.get("history", [])
            ticket["history_evidence_status"] = "available" if history.get("ok") else "unavailable"
            if not history.get("ok"):
                ticket["history_evidence_error"] = history.get("error", "unknown error")
    return {"tickets": list(candidates.values()), "audit": audit}


def match_violation_to_tickets(violation: dict, tickets: list[dict], analyzed_release: str = "") -> dict:
    """Match a violation to discovered tickets.

    Returns {"existing": ticket|None, "prior_issues": [ticket, ...]}.
    A match requires a rule match AND >=1 component signal. Open match -> existing;
    closed match -> prior issue.
    """
    konflux = violation.get("uncovered_components") or violation.get("all_components") or []
    jira_comps = violation.get("jira_components") or []
    existing = None
    prior_issues: list[dict] = []
    related_issues: list[dict] = []
    for ticket in tickets:
        if analyzed_release:
            evidence = classify_ticket_evidence(ticket, violation, analyzed_release)
            ticket["c14_evidence"] = evidence
            if evidence["classification"] != "confirmed_conforma_violation":
                continue
            if not is_managed_conforma_ticket(ticket, violation, analyzed_release):
                related_issues.append(ticket)
                continue
        if not rule_matches(ticket, violation["rule"]):
            continue
        if not components_overlap(ticket, konflux, jira_comps):
            continue
        if is_open(ticket.get("status")):
            if existing is None:
                existing = ticket
        else:
            prior_issues.append(ticket)
    result = {"existing": existing, "prior_issues": prior_issues}
    if related_issues:
        result["related_issues"] = related_issues
    return result


def _gitlab_run_reference() -> tuple[str, str] | None:
    """Return the first configured GitLab job or pipeline URL and its label."""
    for environment_name, label in (
        ("CI_JOB_URL", "GitLab job"),
        ("GITLAB_JOB_URL", "GitLab job"),
        ("CI_PIPELINE_URL", "GitLab pipeline"),
        ("GITLAB_RUN_URL", "GitLab run"),
    ):
        value = os.environ.get(environment_name, "").strip()
        if value:
            return label, value
    return None


def creation_footer() -> str:
    """Return the audit footer appended to every Conforma-created Jira description."""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - footer identity must never block Jira creation
        user = "unknown"
    try:
        host = socket.gethostname()
    except Exception:  # noqa: BLE001 - footer identity must never block Jira creation
        host = "unknown"
    lines = [f"Created by 'conforma_jira_ticket_ops.py' on {user}@{host}"]
    gitlab_reference = _gitlab_run_reference()
    if gitlab_reference:
        label, url = gitlab_reference
        lines.append(f"{label}: {url}")
    return "\n".join(lines)


def group_components_by_jira(konflux_components: list[str], catalog: list[dict]) -> list[dict]:
    """Group konflux components by their resolved Jira component (catalog mapping).

    Components that do not resolve map to an "Unmapped" group (reported, not dropped).
    Returns a list of {"jira_component": str|None, "team": str|None, "konflux_components": [..]}.
    """
    mapping = component_catalog_ops.resolve_jira_components(konflux_components, catalog)
    groups: dict[str | None, list[str]] = {}
    for kc in konflux_components:
        jc = mapping.get(kc)
        groups.setdefault(jc, []).append(kc)
    result = []
    for jc, members in groups.items():
        result.append(
            {
                "jira_component": jc,
                "team": _team_for_component(jc, catalog),
                "konflux_components": members,
            }
        )
    return result


def _team_for_component(jira_component: str | None, catalog: list[dict]) -> str | None:
    """Best-effort team/org for a Jira component from catalog entries (None if unknown)."""
    if not jira_component:
        return None
    target = jira_component.lower()
    for entry in catalog:
        for jc in entry.get("jira_components", []) or []:
            jc_name = jc.get("name") if isinstance(jc, dict) else jc
            if jc_name and jc_name.lower() == target:
                return entry.get("team") or entry.get("org") or None
    return None


def resolve_target_version(release: str) -> str | None:
    """Compatibility wrapper for the shared Target Version resolver."""
    return conforma_jira_ops.resolve_target_version(release, project=CREATE_PROJECT)


def build_ticket_description_sections(
    rule: str,
    release: str,
    environment: str,
    konflux_components: list[str],
    jira_component: str | None,
    team: str | None,
    violation_details: str,
    source_csv_url: str,
    prior_issues: list[dict],
    semantic_details: list[str] | None = None,
) -> tuple[str, str]:
    """Build deterministic header and body sections for a Jira description."""
    header_lines = [
        f"Conforma violation: {format_violation_title(rule, semantic_details or [])}",
        "",
        f"Release: {release}",
        f"Environment: {environment}",
        f"Konflux components: {', '.join(konflux_components)}",
    ]
    if jira_component:
        header_lines.append(f"Jira component: {jira_component}")
    if team:
        header_lines.append(f"Owning team/org: {team}")
    body_lines = ["Violation details:", violation_details]
    raw_semantic_details = format_semantic_source_details(semantic_details or [])
    if raw_semantic_details:
        body_lines.extend(["", f"Semantic details (source values): {raw_semantic_details}"])
    if source_csv_url:
        body_lines.extend(["", f"Source report: {source_csv_url}"])
    if prior_issues:
        body_lines.extend(["", "Relates to prior issue:"])
        for p in prior_issues:
            body_lines.append(f"  - {p.get('key')} ({p.get('status')})")
    body_lines.extend(["", creation_footer()])
    return "\n".join(header_lines), "\n".join(body_lines)


def build_ticket_description(
    rule: str,
    release: str,
    environment: str,
    konflux_components: list[str],
    jira_component: str | None,
    team: str | None,
    violation_details: str,
    source_csv_url: str,
    prior_issues: list[dict],
    semantic_details: list[str] | None = None,
) -> str:
    """Deterministic ticket description (plain text)."""
    header, body = build_ticket_description_sections(
        rule,
        release,
        environment,
        konflux_components,
        jira_component,
        team,
        violation_details,
        source_csv_url,
        prior_issues,
        semantic_details,
    )
    return f"{header}\n\n{body}"


def build_create_fields(
    rule: str,
    konflux_components: list[str],
    jira_components: list[str],
    target_version: str | None,
    description: str | dict,
    release: str = "",
    semantic_details: list[str] | None = None,
) -> dict:
    """Pure builder for the create-issue payload (shared source of truth for the
    actually-created ticket and the pre-filled URL).

    Uses TargetVersion (customfield_10855), NOT fixVersion.
    """
    fields: dict = {
        "project": {"key": CREATE_PROJECT},
        "summary": build_ticket_summary(rule, konflux_components, semantic_details),
        "issuetype": {"name": CREATE_ISSUE_TYPE},
        "labels": list(TICKET_LABELS)
        + ([build_violation_label(release, component, rule) for component in konflux_components] if release else []),
        "priority": {"name": CREATE_PRIORITY},
        "description": description,
        "security": {"name": CONFORMA_JIRA_SECURITY_LEVEL},
        "assignee": None,
        TEAM_FIELD: TEAM_ID,
    }
    normalized_components = conforma_jira_ops.normalize_conforma_components(CREATE_PROJECT, jira_components)
    if normalized_components:
        fields["components"] = [{"name": c} for c in normalized_components]
    if target_version:
        fields[TARGET_VERSION_FIELD] = [{"name": target_version}]
    return fields


def build_prefill_url(
    project_id: str,
    rule: str,
    konflux_components: list[str],
    jira_components: list[str],
    target_version: str | None,
    description: str,
    release: str = "",
    semantic_details: list[str] | None = None,
) -> str:
    """Pure builder for the Jira CreateIssueDetails pre-filled URL.

    All params URL-encoded. `issuetype`/`priority`/`labels`/`components` use Jira's
    CreateIssueDetails param conventions (comma/space-separated display names; labels
    comma-separated).
    """
    params = {
        "pid": project_id,
        "issuetype": CREATE_ISSUE_TYPE_ID,
        "summary": build_ticket_summary(rule, konflux_components, semantic_details),
        "labels": ",".join(
            list(TICKET_LABELS)
            + ([build_violation_label(release, component, rule) for component in konflux_components] if release else [])
        ),
        "priority": CREATE_PRIORITY,
        "description": description,
    }
    normalized_components = conforma_jira_ops.normalize_conforma_components(CREATE_PROJECT, jira_components)
    if normalized_components:
        params["components"] = ",".join(normalized_components)
    if target_version:
        params[TARGET_VERSION_FIELD] = target_version
    return f"{_JIRA_BASE}/secure/CreateIssueDetails!init.jspa?{urlencode(params)}"


def _jira_base() -> str:
    import os

    return os.environ.get("JIRA_URL", jira_ops.DEFAULT_JIRA_URL).rstrip("/")


_JIRA_BASE = _jira_base()


def plan_self_heal_labels(tickets: list[dict], confirmed_only: bool = False) -> list[dict]:
    """Pure plan: which labels each ticket needs added (no Jira calls).

    Rules:
      - every ticket lacking 'conforma' gets 'conforma'
      - a violation ticket (summary starts with 'Conforma violation:' or a rule is
        extractable) ALSO gets 'conforma-violation'
      - a legacy exception ticket (has 'conforma-exception-ai-skill') gets 'conforma'
        only, NEVER 'conforma-violation'
    Returns [{"key":..., "add": [..], "current": [..]}] for tickets needing changes.
    """
    plan = []
    for ticket in tickets:
        if confirmed_only and "c14_evidence" in ticket:
            evidence = ticket.get("c14_evidence") or []
            if not any(
                item.get("classification") == "confirmed_conforma_violation" and item.get("strict_rule_match") is True
                for item in evidence
            ):
                continue
        current = list(ticket.get("labels") or [])
        add: list[str] = []
        if CONFORMA_LABEL not in current:
            add.append(CONFORMA_LABEL)
        is_legacy_exception = LEGACY_EXCEPTION_LABEL in current
        summary = ticket.get("summary", "") or ""
        is_violation = summary.startswith(("Conforma violation:", "[conforma] Conforma violation:"))
        if not is_legacy_exception and is_violation and VIOLATION_LABEL not in current:
            add.append(VIOLATION_LABEL)
        if add:
            plan.append({"key": ticket.get("key"), "add": add, "current": current})
    return plan


# ---------------------------------------------------------------------------
# I/O operations (Jira) -- unit-tested with mocks
# ---------------------------------------------------------------------------
def discover_conforma_tickets(
    projects: list[str] | None = None,
    labels: list[str] | None = None,
    violations: list[dict] | None = None,
    release: str = "",
    independent: bool = False,
) -> list[dict]:
    """Discover Conforma tickets across all statuses.

    The generic label query remains the baseline.  When violation context is
    available, add exact unique-label and rule/component text candidates so a
    manually created ticket can be found before it has been self-healed.
    """
    if independent:
        candidate_result = discover_conforma_candidates(
            violations or [], release, projects=projects, include_details=True
        )
        for ticket in candidate_result["tickets"]:
            ticket["discovery_audit"] = candidate_result["audit"]
        return candidate_result["tickets"]
    project_names = projects or conforma_constants.CONFORMA_DISCOVERY_PROJECTS
    mapping = conforma_jira_mapping_ops.load_project_mapping()
    unknown_projects = sorted(set(project_names) - set(mapping["projects"]))
    if unknown_projects:
        raise ValueError(f"No Jira field mapping exists for project(s): {', '.join(unknown_projects)}")
    base_jql = conforma_constants.build_label_discovery_jql(
        projects=project_names,
        labels=labels or conforma_constants.CONFORMA_DISCOVERY_LABELS,
    )
    related_clauses: list[str] = []
    for violation in violations or []:
        rule = violation.get("rule") or ""
        rule_text = rule.split(":", 1)[0]
        components = violation.get("uncovered_components") or violation.get("all_components") or []
        for component in components:
            unique_label = build_violation_label(release, component, rule) if release else ""
            label_clause = f'labels = "{unique_label}" OR ' if unique_label else ""
            stem = strip_version_suffix(component)
            if rule_text and stem:
                related_clauses.append(
                    f'({label_clause}(summary ~ "{rule_text}" AND (summary ~ "{stem}" OR description ~ "{stem}")))'
                )
    if related_clauses:
        project_clause = f"project in ({', '.join(project_names)})"
        jql = f"{project_clause} AND ({base_jql.split(' AND ', 1)[1]} OR {' OR '.join(related_clauses)})"
    else:
        jql = base_jql
    result = jira_ops.search_issues(
        jql,
        max_results=500,
        # Every field here must be a field search_issues() extracts (see its
        # docstring): audit/_ticket_ref need
        # assignee/fix_versions/target_versions, so request those instead.
        fields=[
            "key",
            "summary",
            "status",
            "issuetype",
            "labels",
            "components",
            "priority",
            "assignee",
            "fixVersions",
            "target_versions",
            "description",
        ],
    )
    tickets = result.get("issues", [])

    def annotate_mapping(ticket: dict) -> None:
        project = (ticket.get("key") or "").split("-", 1)[0]
        if project not in mapping["projects"]:
            mapping_error = f"No Jira field mapping exists for returned ticket project {project or '<unknown>'}"
            ticket.setdefault("field_errors", []).append(mapping_error)
            ticket["jira_field_mapping_status"] = "unavailable"
            ticket["jira_field_mapping_error"] = mapping_error
        else:
            ticket["jira_field_mapping_version"] = mapping["mapping_version"]
            ticket["jira_field_mapping_project"] = project
            ticket["jira_field_mapping_status"] = "available"

    for ticket in tickets:
        annotate_mapping(ticket)
    if not violations:
        return tickets

    # Merge Request descriptions and commit messages are a second, independent
    # discovery source.  GitLab failures intentionally propagate from this
    # call; returning Jira-only results would make the report incomplete.
    mr_references = conforma_mr_ops.discover_jira_references()
    references_by_key: dict[str, list[dict]] = {}
    for reference in mr_references:
        references_by_key.setdefault(reference["key"], []).append(reference)
    missing_keys = [key for key in references_by_key if not any(t.get("key") == key for t in tickets)]
    if missing_keys:
        referenced = jira_ops.search_issues(
            f"key in ({', '.join(missing_keys)})",
            max_results=len(missing_keys),
            fields=[
                "key",
                "summary",
                "status",
                "issuetype",
                "labels",
                "components",
                "priority",
                "assignee",
                "fixVersions",
                "target_versions",
                "description",
            ],
        )
        referenced_tickets = referenced.get("issues", [])
        for ticket in referenced_tickets:
            annotate_mapping(ticket)
        tickets.extend(referenced_tickets)
    for ticket in tickets:
        if ticket.get("key") in references_by_key:
            ticket["merge_request_references"] = references_by_key[ticket["key"]]
    return tickets


def audit_ticket_evidence(ticket_key: str, violation: dict, analyzed_release: str) -> dict:
    """Retrieve and classify one ticket for a read-only C14 acceptance audit."""
    result = jira_ops.search_issues(
        f"key = {ticket_key}",
        max_results=1,
        fields=[
            "key",
            "summary",
            "status",
            "issuetype",
            "labels",
            "components",
            "fixVersions",
            "target_versions",
            "affected_versions",
            "description",
            "issuelinks",
        ],
    )
    tickets = result.get("issues", [])
    if not tickets:
        return {"key": ticket_key, "status": "not_found", "evidence": None}

    ticket = tickets[0]
    mapping = conforma_jira_mapping_ops.load_project_mapping()
    project = (ticket.get("key") or "").split("-", 1)[0]
    if project in mapping["projects"]:
        ticket["jira_field_mapping_version"] = mapping["mapping_version"]
        ticket["jira_field_mapping_project"] = project
        ticket["jira_field_mapping_status"] = "available"
    else:
        mapping_error = f"No Jira field mapping exists for returned ticket project {project or '<unknown>'}"
        ticket.setdefault("field_errors", []).append(mapping_error)
        ticket["jira_field_mapping_status"] = "unavailable"
        ticket["jira_field_mapping_error"] = mapping_error

    comments = jira_ops.get_comments(ticket_key)
    history = jira_ops.get_issue_history(ticket_key)
    ticket["comments"] = comments.get("comments", [])
    ticket["comment_evidence_status"] = "available" if comments.get("ok") else "unavailable"
    if not comments.get("ok"):
        ticket["comment_evidence_error"] = comments.get("error", "unknown error")
    ticket["history"] = history.get("history", [])
    ticket["history_evidence_status"] = "available" if history.get("ok") else "unavailable"
    if not history.get("ok"):
        ticket["history_evidence_error"] = history.get("error", "unknown error")
    return {
        "key": ticket_key,
        "status": "audited",
        "ticket": ticket,
        "evidence": classify_ticket_evidence(ticket, violation, analyzed_release),
    }


def self_heal_labels(tickets: list[dict], confirmed_only: bool = False) -> list[str]:
    """Apply the pure self-heal plan (set-then-verified). Returns an action log."""
    actions: list[str] = []
    plan = (
        plan_self_heal_labels(tickets, confirmed_only=confirmed_only)
        if confirmed_only
        else plan_self_heal_labels(tickets)
    )
    for item in plan:
        ticket = next((t for t in tickets if t.get("key") == item["key"]), None)
        if ticket is None:
            continue
        new_labels = item["current"] + item["add"]
        updated = jira_ops.update_issue(item["key"], labels=new_labels)
        if "error" in updated:
            actions.append(f"label-failed {item['key']} (add {','.join(item['add'])}): {updated['error']}")
            continue
        # set-then-verify
        verified = jira_ops.get_issue(item["key"], fields=["labels"])
        got_labels = set(verified.get("labels") or [])
        if all(lbl in got_labels for lbl in item["add"]):
            actions.append(f"labeled {item['key']} +{'+'.join(item['add'])}")
        else:
            actions.append(f"label-verify-failed {item['key']} (expected {item['add']}, got {sorted(got_labels)})")
    return actions


def label_conforma_tickets(apply: bool = False) -> dict:
    """Plan or apply labels independently of Jira ticket creation and sync.

    Discovery uses the current violation context when available, but never
    reads ``jira_sync.json`` or depends on a ticket-creation result.  The
    default is read-only; callers must explicitly pass ``apply=True`` before
    Jira labels are changed.
    """
    run_dir, context = _load_context()
    release = _release_from_context(context)
    violations_path = run_dir / "coverage.json"
    violations: list[dict] = []
    if violations_path.is_file():
        violations = _load_coverage_violations(run_dir)

    tickets = discover_conforma_tickets(violations=violations or None, release=release, independent=True)
    if violations:
        for ticket in tickets:
            ticket["c14_evidence"] = [classify_ticket_evidence(ticket, violation, release) for violation in violations]
    plan = plan_self_heal_labels(tickets, confirmed_only=bool(violations))
    discovery = [
        {
            "key": ticket.get("key"),
            "match_sources": ticket.get("match_sources") or [],
            "c14_evidence": ticket.get("c14_evidence") or [],
        }
        for ticket in tickets
    ]
    preview_identity = {
        "run_id": run_dir.name,
        "execution_mode": context.get("execution_mode", "interactive"),
        "release": release,
        "coverage_sha256": _file_digest(violations_path) if violations_path.is_file() else None,
        "discovery": discovery,
        "planned_updates": [{"key": item["key"], "current": item["current"], "add": item["add"]} for item in plan],
    }
    preview_fingerprint = _json_digest(preview_identity)
    authorization = None
    if apply and plan:
        action_state = (context.get("steps") or {}).get("jira_labelling") or {}
        if action_state.get("preview_fingerprint") != preview_fingerprint:
            raise RuntimeError("Jira label preview is missing or stale; rerun the read-only label preview")
        authorization = conforma_context_ops.resolve_write_authorization(
            run_dir,
            "jira_labelling",
            preview_fingerprint,
        )
        if not authorization.get("authorized"):
            raise RuntimeError(
                f"Jira label write authorization failed: {authorization.get('reason', 'unknown reason')}"
            )

    actions: list[dict] = []
    if apply:
        for item in plan:
            ticket = next((t for t in tickets if t.get("key") == item["key"]), None)
            if ticket is None:
                actions.append({"key": item["key"], "status": "skipped", "reason": "ticket not in discovery result"})
                break
            updated = jira_ops.update_issue(item["key"], labels=item["current"] + item["add"])
            if "error" in updated:
                actions.append({"key": item["key"], "status": "failed", "error": updated["error"]})
                break
            verified = jira_ops.get_issue(item["key"], fields=["labels"])
            got_labels = set(verified.get("labels") or [])
            if all(label in got_labels for label in item["add"]):
                actions.append({"key": item["key"], "status": "labeled", "added": item["add"]})
            else:
                actions.append(
                    {
                        "key": item["key"],
                        "status": "verification_failed",
                        "expected": item["add"],
                        "actual": sorted(got_labels),
                    }
                )
                break
    else:
        actions = [{"key": item["key"], "status": "planned", "add": item["add"]} for item in plan]

    output = {
        "discovered": len(tickets),
        "planned": len(plan),
        "actions": actions,
        "apply": apply,
        "release": release,
        "discovery": discovery,
        "preview_fingerprint": preview_fingerprint,
    }
    if authorization is not None:
        output["write_authorization"] = authorization
    unattended = context.get("execution_mode", "interactive") == "unattended_all_writes"
    if unattended:
        output["unattended_action"] = "continue"
    if not apply:
        proposed_lines = [
            f"- {item['key']}: add labels {', '.join(f'`{label}`' for label in item['add'])}" for item in actions
        ]
        output["display"] = (
            f"Discovered {len(tickets)} Conforma-related Jira tickets.\n"
            f"Proposed label updates: {len(plan)}.\n"
            + ("\n".join(proposed_lines) if proposed_lines else "No Jira tickets will be changed.")
        )
        if plan and unattended:
            output["unattended_action"] = "continue"
        elif plan:
            output["user_question"] = {
                "question_text": (f"Apply these {len(plan)} Jira label change(s) to the ticket(s) listed above?"),
                "question_options": ["Yes, apply labels", "No, skip labelling"],
            }
    write_failed = apply and any(action.get("status") != "labeled" for action in actions)
    step_status = "pending_confirmation" if plan and not apply else "failed" if write_failed else "completed"
    output["status"] = step_status
    report_path = run_dir / "jira_labelling.json"
    report_path.write_text(json.dumps(output, indent=2))
    conforma_context_ops.update_step(
        run_dir,
        "jira_labelling",
        step_status,
        jira_labelling_json="jira_labelling.json",
        discovered=len(tickets),
        planned=len(plan),
        applied=sum(action.get("status") == "labeled" for action in actions),
        preview_fingerprint=preview_fingerprint,
    )
    return output


def create_violation_ticket(
    rule: str,
    konflux_components: list[str],
    jira_components: list[str],
    target_version: str | None,
    description: str | dict,
    release: str = "",
    semantic_details: list[str] | None = None,
) -> dict:
    """Create the conforma-violation ticket (TargetVersion, Blocker). Set-then-verify."""
    fields = build_create_fields(
        rule, konflux_components, jira_components, target_version, description, release, semantic_details
    )
    labels = fields["labels"]
    extra_fields = {
        "security": {"name": CONFORMA_JIRA_SECURITY_LEVEL},
        "assignee": None,
        TEAM_FIELD: TEAM_ID,
    }
    if target_version:
        extra_fields[TARGET_VERSION_FIELD] = fields[TARGET_VERSION_FIELD]
    result = conforma_jira_ops.create_conforma_issue(
        project=CREATE_PROJECT,
        summary=fields["summary"],
        description=fields["description"],
        issue_type=CREATE_ISSUE_TYPE,
        components=[component["name"] for component in fields.get("components", [])] or None,
        labels=labels,
        priority=CREATE_PRIORITY,
        extra_fields=extra_fields,
    )
    if not isinstance(result, dict):
        return {
            "created": None,
            "error": "Jira create result was malformed",
            "retryable": False,
            "ambiguous": True,
            "fields": fields,
        }
    if result.get("error"):
        return {
            "created": None,
            "error": result["error"],
            "retryable": bool(result.get("retryable")),
            "ambiguous": bool(result.get("ambiguous")),
            "fields": fields,
        }
    key = result.get("key")
    if not isinstance(key, str) or not key.strip():
        return {
            "created": None,
            "error": "Jira create result did not contain a ticket key",
            "retryable": False,
            "ambiguous": True,
            "fields": fields,
        }
    transition_result = jira_ops.transition_issue(key, "Refinement")
    # set-then-verify
    verified = jira_ops.get_issue(
        key,
        fields=["labels", "priority", "components", "security", TEAM_FIELD, "description_adf"],
    )
    verification_error = (
        verified.get("error") if isinstance(verified, dict) else "Jira verification result was malformed"
    )
    transition_ok = isinstance(transition_result, dict) and transition_result.get("ok") is True
    if not transition_ok:
        transition_error = (
            transition_result.get("error", "transition result was malformed")
            if isinstance(transition_result, dict)
            else "transition result was malformed"
        )
        verification_error = f"Jira status transition to Refinement failed: {transition_error}"
    if not isinstance(verified, dict):
        verified = {}
    observed_labels = verified.get("labels")
    labels_are_valid = isinstance(observed_labels, list) and all(isinstance(label, str) for label in observed_labels)
    expected_component_names = {
        component.get("name")
        for component in fields.get("components", [])
        if isinstance(component, dict) and isinstance(component.get("name"), str)
    }
    observed_components = verified.get("components")
    components_are_valid = isinstance(observed_components, list) and all(
        isinstance(component, str) for component in observed_components
    )
    observed_team = verified.get(TEAM_FIELD)
    observed_team_id = observed_team.get("id") if isinstance(observed_team, dict) else observed_team
    expected_description = fields.get("description")
    description_verification = {"ok": False, "error": "Expected ADF description was not available"}
    if isinstance(expected_description, dict):
        heading_index = next(
            (
                index
                for index, node in enumerate(expected_description.get("content", []))
                if jira_checklist_ops._heading_matches(node)
            ),
            None,
        )
        header_lines = (
            ["".join(jira_checklist_ops._text_values(node)) for node in expected_description["content"][:heading_index]]
            if heading_index is not None
            else None
        )
        description_verification = jira_checklist_ops.validate_managed_checklist(
            verified.get("description_adf"),
            list(konflux_components),
            expected_header_lines=header_lines,
            placement="after_header",
            allow_historical_rows=False,
        )
        if description_verification.get("ok") and _json_digest(verified.get("description_adf")) != _json_digest(
            expected_description
        ):
            description_verification = {
                "ok": False,
                "error": "Persisted Jira description differs from the creation payload",
            }
    verify: dict = {
        "key": key,
        "url": result.get("url"),
        "labels_ok": labels_are_valid and set(labels).issubset(set(observed_labels)),
        "priority_ok": (verified.get("priority") or "") == CREATE_PRIORITY,
        "security_ok": (verified.get("security") or "") == CONFORMA_JIRA_SECURITY_LEVEL,
        "assignee_ok": verified.get("assignee") is None,
        "components": verified.get("components") or [],
        "components_ok": components_are_valid and expected_component_names <= set(observed_components),
        "description_ok": description_verification.get("ok") is True,
        "description_verification": description_verification,
        "team_ok": observed_team_id == TEAM_ID,
        "observed_team": observed_team,
        "status_ok": verified.get("status") == "Refinement",
        "observed_status": verified.get("status"),
    }
    if verification_error:
        return {
            "created": verify,
            "verification_error": verification_error,
            "fields": fields,
        }
    if (
        not verify["labels_ok"]
        or not verify["priority_ok"]
        or not verify["security_ok"]
        or not verify["assignee_ok"]
        or not verify["team_ok"]
        or not verify["status_ok"]
        or not verify["components_ok"]
        or not verify["description_ok"]
    ):
        return {
            "created": verify,
            "verification_error": (
                "Jira create verification did not confirm labels, priority, security level, unassigned state, Team, Refinement status, components, and description"
            ),
            "fields": fields,
        }
    return {"created": verify, "fields": fields}


def reconcile_created_ticket(group: dict) -> dict:
    """Find a possibly-created ticket by its exact deterministic identity."""
    labels = [str(label) for label in group.get("unique_labels") or [] if label]
    summary = str(group.get("summary") or "")
    clauses = []
    if labels:
        escaped = [label.replace("\\", "\\\\").replace('"', '\\"') for label in labels]
        clauses.append(f"labels in ({', '.join(json.dumps(label) for label in escaped)})")
    if summary:
        escaped_summary = _jql_text(summary)
        clauses.append(f'summary ~ "{escaped_summary}"')
    if not clauses:
        return {"status": "uncertain", "error": "No deterministic Jira identity available for reconciliation"}
    try:
        result = jira_ops.search_issues_paginated(
            f"project = {CREATE_PROJECT} AND ({' OR '.join(clauses)})",
            max_results=100,
            fields=["key", "summary", "status", "labels", "components", "priority"],
        )
    except Exception as exc:  # noqa: BLE001 -- reconciliation failure is explicit uncertainty
        error = str(exc)
        return {"status": "authentication_failed" if _is_authentication_failure(error) else "uncertain", "error": error}
    if result.get("error"):
        error = str(result["error"])
        return {"status": "authentication_failed" if _is_authentication_failure(error) else "uncertain", "error": error}
    expected = set(labels)
    for ticket in result.get("issues") or []:
        ticket_labels = set(ticket.get("labels") or [])
        if expected and not expected.issubset(ticket_labels):
            continue
        if summary and ticket.get("summary") != summary:
            continue
        return {"status": "found", "ticket": ticket}
    return {"status": "absent"}


def create_violation_ticket_with_retries(
    rule: str,
    konflux_components: list[str],
    jira_components: list[str],
    target_version: str | None,
    description: str | dict,
    release: str = "",
    *,
    max_attempts: int = MAX_CREATE_ATTEMPTS,
    sleep_fn=time.sleep,
    semantic_details: list[str] | None = None,
) -> dict:
    """Create one ticket with reconciliation and a bounded three-attempt policy."""
    summary = build_ticket_summary(rule, konflux_components, semantic_details)
    group = {
        "summary": summary,
        "unique_labels": [build_violation_label(release, component, rule) for component in konflux_components],
    }
    attempts = 0
    while attempts < max_attempts:
        reconciliation = reconcile_created_ticket(group)
        if reconciliation["status"] == "found":
            ticket = reconciliation["ticket"]
            return {"status": "created", "attempts": attempts, "created": _ticket_ref(ticket)}
        if reconciliation["status"] in ("uncertain", "authentication_failed"):
            if reconciliation["status"] == "authentication_failed":
                return {
                    "status": "terminal",
                    "attempts": attempts,
                    "error": reconciliation["error"],
                    "retryable": False,
                }
            return {"status": "uncertain", "attempts": attempts, "error": reconciliation["error"]}
        attempts += 1
        result = create_violation_ticket(
            rule,
            konflux_components,
            jira_components,
            target_version,
            description,
            release,
            semantic_details,
        )
        if result.get("created"):
            created = result["created"]
            output = {"status": "created", "attempts": attempts, "created": created}
            if result.get("verification_error"):
                output["status"] = "uncertain"
                output["created"] = created
                output["error"] = result["verification_error"]
            return output
        if not result.get("retryable"):
            return {
                "status": "terminal",
                "attempts": attempts,
                "error": result.get("error", "Jira ticket creation failed"),
                "retryable": False,
            }
        if attempts < max_attempts:
            sleep_fn(min(2 ** (attempts - 1), 4))
    return {
        "status": "failed",
        "attempts": attempts,
        "error": result.get("error", "Jira ticket creation failed"),
        "retryable": True,
    }


def extend_partial_match(ticket_key: str, missing_components: list[str]) -> dict:
    """Add missing Jira components to an existing open ticket (set-then-verify) + comment."""
    if not missing_components:
        return {"extended": None, "reason": "no missing components"}
    current = jira_ops.get_issue(ticket_key, fields=["components"])
    existing = list(current.get("components") or [])
    union = existing + [c for c in missing_components if c not in existing]
    updated = jira_ops.update_issue(ticket_key, components=union)
    if "error" in updated:
        return {"extended": None, "error": updated["error"]}
    jira_ops.add_comment(
        ticket_key,
        f"Conforma sync: added Jira component(s) {', '.join(missing_components)} for this violation.",
    )
    return {"extended": {"key": ticket_key, "components_added": missing_components}}


def link_ticket(from_key: str, to_key: str, link_type: str = "Relates") -> bool:
    """Link two tickets; returns True on success, False on error."""
    result = jira_ops.link_issues(from_key, to_key, link_type=link_type)
    return "error" not in result


def add_guide_url_comment(created_keys: list[str], guide_url: str) -> list[str]:
    """Non-blocking: comment the guide URL on each created ticket. Never raises."""
    actions: list[str] = []
    for key in created_keys:
        try:
            result = jira_ops.add_comment(key, f"Resolution guide: {guide_url}")
            if "error" in result:
                actions.append(f"guide-comment-failed {key}: {result['error']}")
            else:
                actions.append(f"guide-commented {key}")
        except Exception as exc:  # noqa: BLE001 -- non-blocking by design
            actions.append(f"guide-comment-failed {key}: {exc}")
    return actions


def audit_conforma_index(tickets: list[dict], release: str) -> dict:
    """Read-only tiered audit of the conforma label index (excluding closed-exempt checks).

    Returns {"checked": int, "gaps": [ {key, missing: [..], notes: [..]} ]}.
    """
    gaps: list[dict] = []
    for ticket in tickets:
        missing: list[str] = []
        notes: list[str] = []
        labels = set(ticket.get("labels") or [])
        if CONFORMA_LABEL not in labels:
            missing.append("conforma")
        summary = ticket.get("summary", "") or ""
        is_violation = summary.startswith(("Conforma violation:", "[conforma] Conforma violation:"))
        if is_violation and VIOLATION_LABEL not in labels and LEGACY_EXCEPTION_LABEL not in labels:
            missing.append("conforma-violation")
        if not (ticket.get("components") or []):
            missing.append("components")
        if (ticket.get("priority") or "") != CREATE_PRIORITY:
            missing.append("priority")
        if not (ticket.get("target_versions") or []):
            missing.append("target_versions")
        if not (ticket.get("assignee") or "") and ticket.get("assignee") is not None:
            notes.append("unassigned -- route to owning team")
        if not is_open(ticket.get("status")):
            notes.append(f"closed ({ticket.get('status')}); exempt from fills")
        if missing or notes:
            gaps.append({"key": ticket.get("key"), "missing": missing, "notes": notes})
    return {"checked": len(tickets), "gaps": gaps}


def repair_index(tickets: list[dict], release: str, catalog: list[dict]) -> list[str]:
    """Fill deterministically fillable gaps (labels self-heal, priority, components, target version).

    Never guesses an assignee (no lead data). Closed tickets are exempt from the
    target-version fill. Returns an action log.
    """
    actions: list[str] = self_heal_labels(tickets)
    target_version = resolve_target_version(release)
    for ticket in tickets:
        key = ticket.get("key")
        if not key:
            continue
        fields: dict = {}
        if (ticket.get("priority") or "") != CREATE_PRIORITY:
            fields["priority"] = CREATE_PRIORITY
        if not (ticket.get("components") or []):
            stems = conforma_jira_ops._extract_component_stems(
                ticket.get("summary", ""), _description_text(ticket.get("description"))
            )
            resolved = [j for j in (component_catalog_ops.resolve_jira_components(stems, catalog).values() or []) if j]
            if resolved:
                fields["components"] = resolved
        if target_version and not (ticket.get("target_versions") or []) and is_open(ticket.get("status")):
            fields[TARGET_VERSION_FIELD] = [{"name": target_version}]
        if fields:
            extra = {k: v for k, v in fields.items() if k not in ("priority", "components")}
            updated = jira_ops.update_issue(
                key,
                priority=fields.get("priority"),
                components=fields.get("components"),
                extra_fields=extra or None,
            )
            if "error" in updated:
                actions.append(f"repair-failed {key}: {updated['error']}")
            else:
                actions.append(f"repaired {key}: {updated['updated']}")
    return actions


def _target_version_names(value: object) -> list[str] | None:
    """Normalize Jira Target Version values, failing closed for malformed data."""
    if value is None:
        return []
    if not isinstance(value, list):
        return None
    names: list[str] = []
    for item in value:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
        else:
            return None
    return names


def apply_target_version_repairs(updates: dict[str, str]) -> dict:
    """Apply an explicit RHAI Target Version repair list with read-back checks."""
    results: list[dict] = []
    for ticket_key, target_version in updates.items():
        result = {"key": ticket_key, "target_version": target_version}
        if not re.fullmatch(r"RHAI-\d+", ticket_key):
            result.update({"status": "failed", "error": "Target Version repairs are restricted to RHAI tickets"})
            results.append(result)
            continue
        if not conforma_jira_ops._is_canonical_rhoai_target_version(target_version):
            result.update({"status": "failed", "error": "Target Version is not canonical RHOAI release notation"})
            results.append(result)
            continue

        current = jira_ops.get_issue(ticket_key, fields=[TARGET_VERSION_FIELD])
        if not isinstance(current, dict) or current.get("error") or current.get("field_errors"):
            result.update({"status": "failed", "error": "Could not read Jira Target Version field"})
            results.append(result)
            continue
        current_names = _target_version_names(current.get(TARGET_VERSION_FIELD))
        if current_names is None:
            result.update({"status": "failed", "error": "Jira Target Version field is malformed"})
            results.append(result)
            continue
        if not is_open(current.get("status")):
            result.update({"status": "failed", "error": "Ticket is not open; no Target Version write attempted"})
            results.append(result)
            continue
        if current_names:
            result.update(
                {
                    "status": "unchanged" if current_names == [target_version] else "failed",
                    "current": current_names,
                }
            )
            if result["status"] == "failed":
                result["error"] = "Ticket already has a different Target Version"
            results.append(result)
            continue

        update_result = jira_ops.update_issue(
            ticket_key,
            extra_fields={TARGET_VERSION_FIELD: [{"name": target_version}]},
        )
        if not isinstance(update_result, dict) or update_result.get("error"):
            result.update(
                {
                    "status": "failed",
                    "error": (
                        update_result.get("error", "Target Version update failed")
                        if isinstance(update_result, dict)
                        else "Target Version update result was malformed"
                    ),
                }
            )
            results.append(result)
            continue

        readback = jira_ops.get_issue(ticket_key, fields=[TARGET_VERSION_FIELD])
        observed = _target_version_names(readback.get(TARGET_VERSION_FIELD)) if isinstance(readback, dict) else None
        if observed != [target_version]:
            result.update(
                {"status": "failed", "error": "Target Version write could not be verified", "actual": observed}
            )
        else:
            result.update({"status": "updated", "actual": observed})
        results.append(result)
    return {
        "status": "completed" if all(item["status"] in {"updated", "unchanged"} for item in results) else "failed",
        "results": results,
    }


def repair_conforma_ticket_security(
    ticket_keys: list[str],
    apply: bool = False,
    desired_components: dict[str, list[str]] | None = None,
) -> dict:
    """Preview or apply mandatory Conforma Jira security, assignment, and components."""
    tickets: list[dict] = []
    failures: list[dict] = []
    for key in ticket_keys:
        detail = jira_ops.get_issue(key, fields=["security", "components"])
        if detail.get("error"):
            failure = {"key": key, "status": "failed", "error": detail["error"]}
            failures.append(failure)
            tickets.append(failure)
            continue
        current_components = list(detail.get("components") or [])
        desired = list((desired_components or {}).get(key) or [])
        target_components = list(desired)
        target_components.extend(component for component in current_components if component not in target_components)
        item = {
            "key": key,
            "url": detail.get("url") or f"{_jira_base()}/browse/{key}",
            "current_assignee": detail.get("assignee"),
            "current_security": detail.get("security"),
            "current_components": current_components,
            "target_assignee": None,
            "target_security": CONFORMA_JIRA_SECURITY_LEVEL,
            "target_components": target_components,
            "status": "planned",
        }
        item["components_to_add"] = [
            component for component in item["target_components"] if component not in item["current_components"]
        ]
        if apply:
            target_components = list(item["current_components"])
            target_components.extend(item["components_to_add"])
            updated = jira_ops.update_issue(
                key,
                components=target_components,
                extra_fields={
                    "assignee": None,
                    "security": {"name": CONFORMA_JIRA_SECURITY_LEVEL},
                },
            )
            if updated.get("error"):
                item.update(status="failed", error=updated["error"])
                failures.append(item)
                tickets.append(item)
                continue
            verified = jira_ops.get_issue(key, fields=["security", "components"])
            item.update(
                current_assignee=verified.get("assignee"),
                current_security=verified.get("security"),
                current_components=list(verified.get("components") or []),
                status=(
                    "updated"
                    if verified.get("assignee") is None
                    and verified.get("security") == CONFORMA_JIRA_SECURITY_LEVEL
                    and all(component in (verified.get("components") or []) for component in item["target_components"])
                    else "failed"
                ),
            )
            if item["status"] == "failed":
                item["error"] = (
                    "Verification did not confirm unassigned state, Red Hat Employee security, and required components"
                )
                failures.append(item)
        tickets.append(item)
    status = "preview" if not apply else ("completed" if not failures else "partial_failure")
    return {"status": status, "apply": apply, "tickets": tickets, "failed": failures}


def _print_security_repair_preview(output: dict) -> None:
    """Print the deterministic ticket-specific security repair preview."""
    print(f"Security repair targets {len(output.get('tickets') or [])} Jira ticket(s):")
    for ticket in output.get("tickets") or []:
        if ticket.get("status") == "failed":
            print(f"- {ticket.get('key')}: FAILED — {ticket.get('error')}")
            continue
        print(f"- {ticket.get('key')}")
        print(f"  - Assignee: `{ticket.get('current_assignee') or 'Unassigned'}` -> `Unassigned`")
        print(f"  - Security level: `{ticket.get('current_security') or 'None'}` -> `{CONFORMA_JIRA_SECURITY_LEVEL}`")
        print(
            f"  - Components: `{', '.join(ticket.get('current_components') or []) or 'None'}` -> "
            f"`{', '.join(ticket.get('target_components') or []) or 'None'}`"
        )


# ---------------------------------------------------------------------------
# Orchestrators + CLI
# ---------------------------------------------------------------------------
def _load_context():
    """Discover the active run dir + context.yaml. Hard stop if missing."""
    run_dir = conforma_context_ops.discover_run_dir()
    context = conforma_context_ops.load(run_dir)
    return run_dir, context


def _release_from_context(context: dict) -> str:
    application = context.get("application") or {}
    return application.get("release") or application.get("version") or context.get("user_query") or ""


def _load_coverage_violations(run_dir: Path) -> list[dict]:
    path = run_dir / "coverage.json"
    if not path.is_file():
        raise RuntimeError(f"coverage.json not found in run dir {run_dir}; run the coverage step first")
    data = json.loads(path.read_text())
    return data.get("violations", [])


def _load_semantic_detail_lookup(run_dir: Path) -> tuple[dict, dict, str]:
    """Load the authoritative parsed Conforma source data for Jira titles."""
    source_value = conforma_context_ops.get(run_dir, "steps.parse.violations_yaml", None)
    if not isinstance(source_value, str) or not source_value.strip():
        raise RuntimeError("steps.parse.violations_yaml is missing; rerun the Conforma parse step")
    source_path = Path(source_value).expanduser()
    if not source_path.is_absolute():
        source_path = run_dir / source_path
    try:
        source_path = source_path.resolve(strict=True)
        source_path.relative_to(run_dir.resolve())
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise RuntimeError(f"Conforma source YAML must be a readable file beneath {run_dir}: {source_value}") from exc
    try:
        data = yaml.safe_load(source_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RuntimeError(f"Could not load Conforma source YAML {source_path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("violation_data"), dict):
        raise RuntimeError(f"Conforma source YAML {source_path} is malformed: violation_data is missing")
    by_rule = data["violation_data"].get("violations_by_rule")
    if not isinstance(by_rule, dict):
        raise RuntimeError(f"Conforma source YAML {source_path} is malformed: violations_by_rule is missing")
    lookup, labels = build_semantic_detail_lookup(data)
    return lookup, labels, _file_digest(source_path)


def _load_catalog() -> list[dict]:
    """Load the software catalog; on failure return [] (groups fall back to Unmapped)."""
    try:
        return component_catalog_ops.load_catalog()
    except Exception:  # noqa: BLE001 -- catalog is best-effort for grouping
        return []


def _json_digest(value: object) -> str:
    """Return a stable digest for JSON-serializable workflow identity data."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _file_digest(path: Path) -> str:
    """Return a stable digest for a runtime input file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _group_id(rule: str, jira_component: str | None, konflux_components: list[str]) -> str:
    """Identify one violation/Jira-component group independent of ordering."""
    return _json_digest(
        {
            "rule": rule,
            "jira_component": jira_component or "Unmapped",
            "konflux_components": sorted(konflux_components),
        }
    )


def _preview_metadata(
    run_dir: Path,
    context: dict,
    release: str,
    environment: str,
    violations: list[dict],
    tickets: list[dict],
    groups: list[dict],
    source_yaml_sha256: str = "",
) -> dict:
    """Build the identity fields that bind confirmation to one dry-run."""
    coverage_path = run_dir / "coverage.json"
    discovery_identity = [
        {
            "key": ticket.get("key"),
            "status": ticket.get("status"),
            "match_sources": ticket.get("match_sources") or [],
            "c14_evidence": ticket.get("c14_evidence") or [],
        }
        for ticket in tickets
    ]
    identity = {
        "run_id": run_dir.name,
        "release": release,
        "environment": environment,
        "coverage_sha256": _file_digest(coverage_path),
        "source_yaml_sha256": source_yaml_sha256,
        "discovery": discovery_identity,
        "violations": [
            {
                "rule": violation.get("rule"),
                "coverage": violation.get("coverage"),
                "uncovered_components": sorted(violation.get("uncovered_components") or []),
            }
            for violation in violations
        ],
        "groups": [
            {
                "group_id": group["group_id"],
                "rule": group["rule"],
                "jira_component": group.get("jira_component"),
                "konflux_components": sorted(group.get("konflux_components") or []),
                "semantic_details": group.get("semantic_details") or [],
                "semantic_details_normalized": group.get("semantic_details_normalized") or [],
            }
            for group in groups
        ],
    }
    return {**identity, "preview_id": _json_digest(identity)}


def validate_jira_creation_preview(run_dir: Path, context: dict, *, allow_in_progress: bool = True) -> dict:
    """Load and validate the exact dry-run preview required before Jira writes or presentation."""
    if not isinstance(context, dict):
        raise JiraCreationPreviewError("Jira creation context must be a mapping")
    steps = context.get("steps")
    if not isinstance(steps, dict):
        raise JiraCreationPreviewError(
            "Jira creation context steps must be a mapping; current dry-run preview is unavailable"
        )
    step = steps.get("jira_sync")
    if not isinstance(step, dict):
        raise JiraCreationPreviewError(
            "Jira creation context steps.jira_sync must be a mapping; current dry-run preview is unavailable"
        )
    allowed_statuses = (DRY_RUN_STATUS, IN_PROGRESS_STATUS) if allow_in_progress else (DRY_RUN_STATUS,)
    if step.get("status") not in allowed_statuses:
        raise JiraCreationPreviewError(
            "Jira creation requires a current dry-run preview. "
            "Run create-jiras-for-conforma-violations first, then confirm the persisted preview."
        )
    preview = step.get("preview")
    metadata = (preview or {}).get("preview_metadata") if isinstance(preview, dict) else None
    if not isinstance(preview, dict) or not isinstance(metadata, dict):
        raise JiraCreationPreviewError("Jira creation preview is missing or malformed; rerun the Jira dry-run")
    if metadata.get("run_id") != run_dir.name:
        raise JiraCreationPreviewError("Jira creation preview belongs to a different Conforma run")
    metadata_identity = {key: value for key, value in metadata.items() if key != "preview_id"}
    if metadata.get("preview_id") != _json_digest(metadata_identity) or preview.get("preview_id") != metadata.get(
        "preview_id"
    ):
        raise JiraCreationPreviewError("Jira creation preview fingerprint is invalid; rerun the Jira dry-run")
    if preview.get("preview_fingerprint") != _preview_fingerprint(preview):
        raise JiraCreationPreviewError("Jira creation preview payload fingerprint is invalid; rerun the Jira dry-run")
    if step.get("preview_fingerprint") != preview.get("preview_fingerprint"):
        raise JiraCreationPreviewError("Jira creation preview fingerprint is stale; rerun the Jira dry-run")
    release = _release_from_context(context)
    environment = context.get("environment", "prod")
    if metadata.get("release") != release or metadata.get("environment") != environment:
        raise JiraCreationPreviewError("Jira creation preview does not match the current release or environment")
    execution_mode = context.get("execution_mode", "interactive")
    if execution_mode not in ("interactive", "unattended_all_writes"):
        raise JiraCreationPreviewError("Jira creation context has an unsupported execution mode")
    if preview.get("execution_mode", "interactive") != execution_mode:
        raise JiraCreationPreviewError("Jira creation preview does not match the current execution mode")
    if execution_mode == "unattended_all_writes":
        if "user_question" in preview or preview.get("unattended_action") != "continue":
            raise JiraCreationPreviewError("Unattended Jira preview must include continue action without a question")
    elif "unattended_action" in preview:
        raise JiraCreationPreviewError("Interactive Jira preview must not include an unattended action")
    coverage_path = run_dir / "coverage.json"
    if not coverage_path.is_file() or metadata.get("coverage_sha256") != _file_digest(coverage_path):
        raise JiraCreationPreviewError("Jira creation preview is stale; rerun the Jira dry-run")
    try:
        _lookup, _labels, source_digest = _load_semantic_detail_lookup(run_dir)
    except (RuntimeError, TypeError, OSError, ValueError) as exc:
        raise JiraCreationPreviewError("Jira source YAML is missing, malformed, or outside the active run") from exc
    if metadata.get("source_yaml_sha256") != source_digest:
        raise JiraCreationPreviewError("Jira source YAML changed; rerun the Jira dry-run")
    return preview


def _pending_preview(run_dir: Path, context: dict) -> dict:
    """Load and validate the exact dry-run preview required before writes."""
    return validate_jira_creation_preview(run_dir, context)


def _persist_preview(run_dir: Path, preview: dict) -> None:
    """Persist a read-only Jira creation preview in the active context."""
    metadata = preview["preview_metadata"]
    conforma_context_ops.update_step(
        run_dir,
        "jira_sync",
        DRY_RUN_STATUS,
        dry_run=True,
        preview_id=metadata["preview_id"],
        preview_fingerprint=preview["preview_fingerprint"],
        preview=preview,
        proposed=len(preview.get("proposed_creations") or []) + len(preview.get("proposed_checklist_updates") or []),
        skipped=len(preview.get("skipped") or []),
        created=0,
        failed=0,
        uncertain=[],
        attempts={},
        progress=[],
    )


def _persist_progress(run_dir: Path, output: dict, status: str) -> None:
    """Persist in-progress/final outcomes so interruption cannot lose group state."""
    fields = dict(
        dry_run=False,
        preview_id=output.get("preview_id"),
        created=output.get("created") or [],
        skipped=output.get("skipped") or [],
        failed=output.get("failed") or [],
        uncertain=output.get("uncertain") or [],
        attempts=output.get("attempts") or {},
        progress=output.get("progress") or [],
        updated_checklists=output.get("updated_checklists") or [],
        checklist_update_failures=output.get("checklist_update_failures") or [],
        checklist_progress=output.get("checklist_progress") or [],
        result=output,
    )
    if status != IN_PROGRESS_STATUS:
        fields["jira_sync_json"] = "jira_sync.json"
    conforma_context_ops.update_step(
        run_dir,
        "jira_sync",
        status,
        **fields,
    )


def prepare_violation_groups(
    violation: dict,
    tickets: list[dict],
    catalog: list[dict],
    release: str = "",
    semantic_detail_lookup: dict[tuple[str, str], list[str]] | None = None,
) -> dict:
    """Match full violation groups while keeping creation limited to uncovered components."""
    all_components = violation.get("all_components") or violation.get("uncovered_components") or []
    uncovered = violation["uncovered_components"] if "uncovered_components" in violation else all_components
    uncovered_set = set(uncovered)
    rule = violation["rule"]
    base_rule = rule.split(":", 1)[0]
    groups = []
    for group in group_components_by_jira(all_components, catalog):
        jc = group["jira_component"]
        active_components = list(group["konflux_components"])
        uncovered_group = [component for component in active_components if component in uncovered_set]
        group_violation = {
            **violation,
            "all_components": active_components,
            "uncovered_components": active_components,
            "jira_components": [jc] if jc else [],
        }
        semantic_details = list(violation.get("semantic_details") or [])
        if semantic_detail_lookup is not None:
            semantic_details = []
            for component in active_components:
                for detail in semantic_detail_lookup.get((base_rule, component), []):
                    if detail not in semantic_details:
                        semantic_details.append(detail)
        match = match_violation_to_tickets(group_violation, tickets, analyzed_release=release)
        groups.append(
            {
                "group_id": _group_id(rule, jc, group["konflux_components"]),
                "jira_component": jc or "Unmapped",
                "team": group["team"],
                "konflux_components": active_components,
                "uncovered_components": uncovered_group,
                "existing": _ticket_ref(match["existing"]) if match["existing"] else None,
                "prior_issues": [_ticket_ref(p) for p in match["prior_issues"]],
                "related_issues": [_ticket_ref(r) for r in match.get("related_issues") or []],
                "unique_labels": [build_violation_label(release, component, rule) for component in active_components],
                "semantic_details": semantic_details,
                "semantic_details_normalized": normalize_semantic_details(semantic_details),
            }
        )
    return {
        "rule": rule,
        "coverage": violation.get("coverage") or "not_covered",
        "uncovered_components": uncovered,
        "groups": groups,
    }


def _ticket_ref(ticket: dict) -> dict:
    return {
        "key": ticket.get("key"),
        "status": ticket.get("status"),
        "url": ticket.get("url"),
        "components": list(ticket.get("components") or []),
        "release_relevance": conforma_jira_ops.classify_ticket_version_relevance(
            ticket, ticket.get("_analyzed_release", "")
        )
        if ticket.get("_analyzed_release")
        else "unknown",
    }


def _prepare_creation_group(
    prepared: dict,
    group: dict,
    violation: dict,
    release: str,
    environment: str,
    target_version: str | None,
) -> dict:
    """Attach deterministic create fields and URLs to one proposed group."""
    jc = _jira_component_for_group(group)
    semantic_details = group.get("semantic_details", violation.get("semantic_details", []))
    description_header, description_body = build_ticket_description_sections(
        rule=prepared["rule"],
        release=release,
        environment=environment,
        konflux_components=group["konflux_components"],
        jira_component=jc,
        team=group.get("team"),
        violation_details=format_violation_source_details(
            descriptions=violation.get("descriptions", []),
            messages=violation.get("messages", []),
            solution=violation.get("solution", ""),
        ),
        source_csv_url=conforma_constants.build_report_url(release, environment),
        prior_issues=group.get("prior_issues") or [],
        semantic_details=semantic_details,
    )
    description_text = f"{description_header}\n\n{description_body}"
    description = jira_checklist_ops.create_description(description_header, group["konflux_components"])
    description = jira_checklist_ops.append_description_text(description, description_body)
    summary_metadata = build_ticket_summary_metadata(prepared["rule"], group["konflux_components"], semantic_details)
    group["summary"] = summary_metadata["summary"]
    group["description"] = description_text
    group["target_version"] = target_version
    group["jira_components"] = conforma_jira_ops.normalize_conforma_components(CREATE_PROJECT, [jc] if jc else [])
    group["create_url"] = build_prefill_url(
        CREATE_PROJECT_ID,
        prepared["rule"],
        group["konflux_components"],
        group["jira_components"],
        target_version,
        description_text,
        release,
        semantic_details,
    )
    group["related_search_url"] = build_related_search_url(group["unique_labels"][0])
    group["creation"] = {
        "group_id": group["group_id"],
        "rule": prepared["rule"],
        "jira_component": jc,
        "konflux_components": list(group["konflux_components"]),
        "summary": group["summary"],
        "summary_compacted": summary_metadata["compacted"],
        "summary_original_length": summary_metadata["original_length"],
        "semantic_details": list(semantic_details),
        "semantic_details_normalized": normalize_semantic_details(semantic_details),
        "description": description_text,
        "description_adf": description,
        "description_header_lines": description_header.split("\n"),
        "description_text": description_text,
        "jira_components": list(group["jira_components"]),
        "related_issues": list(group.get("related_issues") or []),
        "labels": list(TICKET_LABELS) + list(group["unique_labels"]),
        "target_version": target_version,
        "project": CREATE_PROJECT,
        "issue_type": CREATE_ISSUE_TYPE,
        "team_field": TEAM_FIELD,
        "team": TEAM_DISPLAY_NAME,
        "intended_status": "Refinement",
        "create_url": group["create_url"],
        "unique_labels": list(group["unique_labels"]),
    }
    return group


def _proposal_labels(proposal: dict) -> list[str]:
    """Return the exact labels that will be applied to a proposed ticket."""
    labels = proposal.get("labels")
    if labels is not None:
        return [str(label) for label in labels]
    return list(TICKET_LABELS) + [str(label) for label in proposal.get("unique_labels") or []]


def _proposal_display_lines(proposal: dict) -> list[str]:
    """Render one proposed ticket and its complete creation details."""
    component = proposal.get("jira_component") or "Unmapped"
    components = ", ".join(proposal.get("jira_components") or []) or component
    konflux = ", ".join(proposal.get("konflux_components") or []) or "None"
    labels = ", ".join(f"`{label}`" for label in _proposal_labels(proposal)) or "None"
    lines = [
        f"- {proposal.get('summary', 'Jira ticket')}",
        f"  - Project: {proposal.get('project', CREATE_PROJECT)}",
        f"  - Issue type: {proposal.get('issue_type', CREATE_ISSUE_TYPE)}",
        f"  - Jira components: {components}",
        f"  - Konflux components: {konflux}",
        f"  - Labels: {labels}",
        f"  - Team: {proposal.get('team', TEAM_DISPLAY_NAME)}",
        f"  - Intended status: {proposal.get('intended_status', 'Refinement')}",
    ]
    if proposal.get("create_url"):
        lines.append(f"  - Create URL: {proposal['create_url']}")
    related = proposal.get("related_issues") or []
    if related:
        lines.append("  - Related existing Jira tickets: " + ", ".join(item.get("key", "?") for item in related))
    return lines


def _append_semantic_details_to_summary(summary: str, rule: str, details: list[str]) -> str:
    """Add missing normalized semantic details while preserving existing wording."""
    normalized = normalize_semantic_details(details)
    if not normalized or any(detail in summary for detail in normalized):
        return summary
    suffix = f" ({', '.join(normalized)})"
    rule_position = summary.find(rule)
    if rule_position >= 0:
        insertion = rule_position + len(rule)
        return summary[:insertion] + suffix + summary[insertion:]
    return summary.rstrip() + suffix


def plan_semantic_title_repairs(
    violations: list[dict], tickets: list[dict], catalog: list[dict], release: str, semantic_detail_lookup: dict
) -> dict:
    """Plan title-only repairs for unique-label matches that are still open."""
    repairs: list[dict] = []
    skipped: list[dict] = []
    for violation in violations:
        prepared = prepare_violation_groups(
            violation, [], catalog, release, semantic_detail_lookup=semantic_detail_lookup
        )
        for group in prepared["groups"]:
            labels = set(group.get("unique_labels") or [])
            for component in group.get("konflux_components") or []:
                labels.update(_unique_violation_labels(release, component, prepared["rule"]))
            candidates = [
                ticket
                for ticket in tickets
                if is_open(ticket.get("status")) and labels.intersection(ticket.get("labels") or [])
            ]
            closed_matches = [
                ticket
                for ticket in tickets
                if not is_open(ticket.get("status")) and labels.intersection(ticket.get("labels") or [])
            ]
            if closed_matches:
                skipped.extend(
                    {
                        "key": ticket.get("key"),
                        "current_summary": ticket.get("summary", ""),
                        "reason": "closed_ticket",
                    }
                    for ticket in closed_matches
                )
            if len(candidates) != 1:
                if len(candidates) > 1:
                    skipped.append(
                        {
                            "keys": [ticket.get("key") for ticket in candidates],
                            "reason": "ambiguous_open_tickets",
                            "unique_labels": sorted(labels),
                        }
                    )
                continue
            ticket = candidates[0]
            desired = _append_semantic_details_to_summary(
                ticket.get("summary", ""), prepared["rule"], group.get("semantic_details") or []
            )
            if desired == ticket.get("summary", ""):
                skipped.append({"key": ticket.get("key"), "reason": "already_contains_semantic_detail"})
                continue
            repairs.append(
                {
                    "key": ticket.get("key"),
                    "current_summary": ticket.get("summary", ""),
                    "desired_summary": desired,
                    "rule": prepared["rule"],
                    "unique_labels": sorted(labels),
                    "semantic_details": list(group.get("semantic_details") or []),
                    "semantic_details_normalized": list(group.get("semantic_details_normalized") or []),
                    "reason": "missing_semantic_detail",
                }
            )
    return {"repairs": repairs, "skipped": skipped}


def apply_semantic_title_repairs(repairs: list[dict]) -> dict:
    """Apply and verify title-only repairs; unavailable Jira responses fail closed."""
    updated: list[dict] = []
    failed: list[dict] = []
    for repair in repairs:
        key = repair.get("key")
        try:
            result = jira_ops.update_issue(key, summary=repair["desired_summary"])
            if result.get("error"):
                raise RuntimeError(result["error"])
            verified = jira_ops.get_issue(key, fields=["summary"])
            if verified.get("summary") != repair["desired_summary"]:
                raise RuntimeError("Jira verification returned a different summary")
            updated.append({**repair, "status": "updated"})
        except Exception as exc:  # noqa: BLE001 - report each repair failure and continue deterministically
            failed.append({**repair, "status": "failed", "error": str(exc)})
    return {"updated": updated, "failed": failed}


def _title_repair_fingerprint(preview: dict) -> str:
    return _json_digest({key: preview.get(key) for key in ("source_yaml_sha256", "repairs", "skipped")})


def _build_title_repair_preview() -> dict:
    run_dir, context = _load_context()
    release = _release_from_context(context)
    violations = _load_coverage_violations(run_dir)
    catalog = _load_catalog()
    lookup, _labels, source_digest = _load_semantic_detail_lookup(run_dir)
    tickets = discover_conforma_tickets(violations=violations, release=release, independent=True)
    result = plan_semantic_title_repairs(violations, tickets, catalog, release, lookup)
    preview = {
        "status": "jira_title_repair_pending_confirmation",
        "run_id": run_dir.name,
        "release": release,
        "source_yaml_sha256": source_digest,
        "discovery": "unique_conforma_violation_labels",
        "open_tickets_only": True,
        **result,
    }
    preview["preview_id"] = _json_digest({key: value for key, value in preview.items() if key != "preview_id"})
    preview["preview_fingerprint"] = _title_repair_fingerprint(preview)
    return preview


def _apply_title_repair_preview(run_dir: Path, context: dict, preview: dict) -> dict:
    try:
        _lookup, _labels, source_digest = _load_semantic_detail_lookup(run_dir)
    except (RuntimeError, OSError, TypeError, ValueError) as exc:
        raise JiraCreationPreviewError(f"Jira title-repair source YAML is unavailable: {exc}") from exc
    if source_digest != preview.get("source_yaml_sha256"):
        raise JiraCreationPreviewError("Jira title-repair source YAML changed; rerun the repair dry-run")
    identity = {key: value for key, value in preview.items() if key not in {"preview_id", "preview_fingerprint"}}
    if preview.get("preview_id") != _json_digest(identity) or preview.get(
        "preview_fingerprint"
    ) != _title_repair_fingerprint(preview):
        raise JiraCreationPreviewError("Jira title-repair preview fingerprint is invalid; rerun the repair dry-run")
    result = apply_semantic_title_repairs(preview.get("repairs") or [])
    result.update({"preview_id": preview["preview_id"], "skipped": preview.get("skipped") or []})
    conforma_context_ops.update_step(
        run_dir, "jira_title_repair", "completed", result=result, preview_id=preview["preview_id"]
    )
    return result


def _canonical_jira_components(components: object) -> list[str]:
    """Return sorted unique Jira component names or raise on malformed data."""
    if not isinstance(components, list) or any(not isinstance(component, str) for component in components):
        raise JiraCreationPreviewError("Jira component field must be a list of strings")
    names = [component.strip() for component in components]
    if any(not name for name in names):
        raise JiraCreationPreviewError("Jira component field contains an empty name")
    return sorted(set(names))


def _prepare_checklist_update(
    ticket: dict,
    active_components: list[str],
    timestamp: str,
    desired_jira_components: list[str] | None = None,
) -> dict:
    """Read and prepare one description and Jira-component update."""
    key = ticket.get("key")
    if not isinstance(key, str) or not key.strip():
        raise JiraCreationPreviewError("Existing Conforma Jira ticket has no key for checklist reconciliation")
    current = jira_ops.get_issue(key, fields=["description_adf", "components"])
    if not isinstance(current, dict):
        raise JiraCreationPreviewError(f"Jira checklist read-back for {key} returned a malformed response")
    if current.get("error"):
        raise JiraCreationPreviewError(f"Unable to read Jira description for {key}: {current['error']}")
    if "description_adf" not in current:
        raise JiraCreationPreviewError(f"Jira description for {key} is missing from the REST v3 response")
    if "components" not in current:
        raise JiraCreationPreviewError(f"Jira component field for {key} is missing from the response")
    original = current["description_adf"]
    original_components = _canonical_jira_components(current["components"])
    desired_components = conforma_jira_ops.normalize_conforma_components(CREATE_PROJECT, desired_jira_components or [])
    desired_components = _canonical_jira_components(desired_components)
    target_components = sorted(set(original_components) | set(desired_components))
    try:
        reconciliation = jira_checklist_ops.reconcile_description(original, active_components, timestamp)
    except jira_checklist_ops.JiraChecklistError as exc:
        raise JiraCreationPreviewError(f"Jira checklist for {key} is malformed: {exc}") from exc
    return {
        "key": key,
        "url": ticket.get("url"),
        "summary": ticket.get("summary", ""),
        "original_description": original,
        "original_description_sha256": _json_digest(original),
        "description": reconciliation["description"],
        "description_sha256": _json_digest(reconciliation["description"]),
        "active_components": list(active_components),
        "added": reconciliation["added"],
        "marked_done": reconciliation["marked_done"],
        "reappeared": reconciliation["reappeared"],
        "changed": reconciliation["changed"],
        "original_jira_components": original_components,
        "desired_jira_components": desired_components,
        "target_jira_components": target_components,
        "components_to_add": sorted(set(desired_components) - set(original_components)),
        "timestamp": timestamp,
    }


def _is_stale_checklist_ticket(ticket: dict, release: str, environment: str) -> bool:
    """Identify open ordinary violation tickets with a checklist but no active match."""
    labels = {str(label).lower() for label in ticket.get("labels") or []}
    if not is_open(ticket.get("status")) or VIOLATION_LABEL.lower() not in labels:
        return False
    if any("exception" in label for label in labels):
        return False
    release_prefix = f"conforma-{_label_part(release)}-"
    if not release or not any(label.startswith(release_prefix) for label in labels):
        return False
    text = _description_text(ticket.get("description"))
    required = (
        "Conforma violation:",
        f"Release: {release}",
        f"Environment: {environment}",
        jira_checklist_ops.CHECKLIST_HEADING,
    )
    return all(marker in text for marker in required)


def _ticket_has_active_violation(ticket: dict, violations: list[dict]) -> bool:
    """Return whether a ticket overlaps a currently reported violation identity."""
    for violation in violations:
        if not rule_matches(ticket, str(violation.get("rule") or "")):
            continue
        components = violation.get("all_components") or violation.get("uncovered_components") or []
        if components_overlap(ticket, components, violation.get("jira_components") or []):
            return True
    return False


def _build_preview() -> dict:
    """Discover and build a complete, read-only Jira creation preview."""
    run_dir, context = _load_context()
    release = _release_from_context(context)
    environment = context.get("environment", "prod")
    violations = _load_coverage_violations(run_dir)
    semantic_detail_lookup, _detail_labels, source_yaml_sha256 = _load_semantic_detail_lookup(run_dir)
    catalog = _load_catalog()

    tickets = discover_conforma_tickets(violations=violations, release=release, independent=True)
    for ticket in tickets:
        ticket["c14_evidence"] = [classify_ticket_evidence(ticket, violation, release) for violation in violations]
    for t in tickets:
        t["_analyzed_release"] = release

    target_version = resolve_target_version(release)
    violations_out: list[dict] = []
    proposed: list[dict] = []
    checklist_candidates: dict[str, dict] = {}
    skipped: list[dict] = []
    group_records: list[dict] = []
    generated_at = _now_iso()
    checklist_timestamp = generated_at.replace("+00:00", "Z")

    for violation in violations:
        prepared = prepare_violation_groups(
            violation, tickets, catalog, release, semantic_detail_lookup=semantic_detail_lookup
        )
        if not prepared["uncovered_components"] and not prepared["groups"]:
            prepared["status"] = "fully_covered"
            prepared["groups"] = []
            violations_out.append(prepared)
            continue
        groups = prepared["groups"]
        if not groups:
            prepared["status"] = "unmapped_uncovered"
            violations_out.append(prepared)
            continue
        for group in groups:
            group_records.append({"rule": prepared["rule"], "group": group})
            if group.get("existing"):
                existing_key = group["existing"].get("key")
                if existing_key:
                    candidate = checklist_candidates.setdefault(
                        existing_key,
                        {
                            "ticket": group["existing"],
                            "active_components": set(),
                            "jira_components": set(),
                            "group_ids": [],
                        },
                    )
                    candidate["active_components"].update(group["konflux_components"])
                    if group.get("jira_component") and group["jira_component"] != "Unmapped":
                        candidate["jira_components"].add(group["jira_component"])
                    candidate["group_ids"].append(group["group_id"])
                    group["status"] = "checklist_update_pending"
                else:
                    group["status"] = "failed"
                    group["error"] = "Existing Jira ticket reference has no key"
                    skipped.append({"group_id": group["group_id"], "reason": "missing_existing_ticket_key"})
                continue
            if not group.get("uncovered_components"):
                group["status"] = "fully_covered"
                continue
            creation_group = {
                **group,
                "konflux_components": list(group["uncovered_components"]),
                "unique_labels": [
                    build_violation_label(release, component, prepared["rule"])
                    for component in group["uncovered_components"]
                ],
            }
            _prepare_creation_group(prepared, creation_group, violation, release, environment, target_version)
            group["creation"] = creation_group["creation"]
            group["summary"] = creation_group["summary"]
            group["create_url"] = creation_group["create_url"]
            group["status"] = "proposed"
            proposed.append(dict(creation_group["creation"]))
        prepared["status"] = (
            "covered_or_pending"
            if any(
                group.get("status") in {"proposed", "checklist_update_pending", "checklist_update_proposed"}
                for group in groups
            )
            else "fully_covered"
        )
        violations_out.append(prepared)

    for ticket in tickets:
        key = ticket.get("key")
        if (
            key
            and key not in checklist_candidates
            and _is_stale_checklist_ticket(ticket, release, environment)
            and not _ticket_has_active_violation(ticket, violations)
        ):
            checklist_candidates[key] = {
                "ticket": ticket,
                "active_components": set(),
                "jira_components": set(),
                "group_ids": [],
            }

    proposed_checklist_updates: list[dict] = []
    for key in sorted(checklist_candidates):
        candidate = checklist_candidates[key]
        update = _prepare_checklist_update(
            candidate["ticket"],
            sorted(candidate["active_components"]),
            checklist_timestamp,
            sorted(candidate["jira_components"]),
        )
        update["group_ids"] = sorted(set(candidate["group_ids"]))
        if update["changed"] or update["components_to_add"]:
            proposed_checklist_updates.append(update)
            for group in (group for violation in violations_out for group in violation.get("groups", [])):
                if group.get("group_id") in update["group_ids"]:
                    group["status"] = "checklist_update_proposed"
        else:
            skipped.append(
                {
                    "ticket": candidate["ticket"],
                    "reason": "checklist_and_components_unchanged",
                    "group_ids": update["group_ids"],
                }
            )
            for group in (group for violation in violations_out for group in violation.get("groups", [])):
                if group.get("group_id") in update["group_ids"]:
                    group["status"] = "checklist_and_components_unchanged"

    metadata = _preview_metadata(
        run_dir,
        context,
        release,
        environment,
        violations,
        tickets,
        [{**record["group"], "rule": record["rule"]} for record in group_records],
        source_yaml_sha256,
    )
    sync_output = {
        "status": DRY_RUN_STATUS,
        "execution_mode": context.get("execution_mode", "interactive"),
        "release": release,
        "environment": environment,
        "generated_at": generated_at,
        "projects_searched": conforma_constants.CONFORMA_DISCOVERY_PROJECTS,
        "discovered": [_ticket_ref(t) for t in tickets],
        "violations": violations_out,
        "actions": [f"[dry-run] would create {item['summary']}" for item in proposed]
        + [f"[dry-run] would update checklist on {item['key']}" for item in proposed_checklist_updates],
        "dry_run": True,
        "preview_metadata": metadata,
        "preview_id": metadata["preview_id"],
        "proposed_creations": proposed,
        "proposed_checklist_updates": proposed_checklist_updates,
        "created": [],
        "skipped": skipped,
        "failed": [],
        "uncertain": [],
        "attempts": {},
        "progress": [],
    }
    if context.get("execution_mode", "interactive") == "unattended_all_writes":
        sync_output["unattended_action"] = "continue"
    elif proposed or proposed_checklist_updates:
        listing_parts = ["Proposed ticket creations:"] if proposed else []
        listing_parts.extend(line for item in proposed for line in _proposal_display_lines(item))
        if proposed_checklist_updates:
            listing_parts.append("Proposed existing-ticket checklist updates:")
            for item in proposed_checklist_updates:
                listing_parts.append(
                    f"- {item['key']} — {', '.join(item['active_components']) or 'no active components'}"
                )
                if item["added"]:
                    listing_parts.append("  - Add: " + ", ".join(item["added"]))
                if item["marked_done"]:
                    listing_parts.append("  - Mark violation resolved: " + ", ".join(item["marked_done"]))
                if item["reappeared"]:
                    listing_parts.append("  - Reopen checklist items: " + ", ".join(item["reappeared"]))
                if item["components_to_add"]:
                    listing_parts.append("  - Add Jira components: " + ", ".join(item["components_to_add"]))
        listing = "\n".join(listing_parts)
        sync_output["user_question"] = {
            "question_text": f"Apply the proposed Jira ticket changes?\n{listing}",
            "question_options": ["Yes, apply Jira changes", "No, do not change Jira"],
        }
    sync_output["preview_fingerprint"] = _preview_fingerprint(sync_output)
    return sync_output


def _preview_fingerprint(preview: dict) -> str:
    """Fingerprint the complete persisted payload that the confirmed run consumes."""
    payload = {
        key: preview.get(key)
        for key in (
            "preview_id",
            "preview_metadata",
            "discovered",
            "violations",
            "proposed_creations",
            "proposed_checklist_updates",
            "execution_mode",
            "unattended_action",
            "user_question",
        )
        if key in preview
    }
    return _json_digest(payload)


def _is_authentication_failure(error: str) -> bool:
    """Identify errors that must abort rather than continue with later groups."""
    text = (error or "").lower()
    return any(
        marker in text
        for marker in (
            "401",
            "403",
            "authentication",
            "permission",
            "credential",
            "api token",
            "jira_email",
            "jira_api_token",
            "not set",
        )
    )


def _apply_one_checklist_update(update: dict) -> dict:
    """Apply stale-safe description/component updates and verify both fields."""
    key = update["key"]
    current = jira_ops.get_issue(key, fields=["description_adf", "components"])
    if (
        not isinstance(current, dict)
        or current.get("error")
        or "description_adf" not in current
        or "components" not in current
    ):
        error = (
            current.get("error", "Jira description response was malformed")
            if isinstance(current, dict)
            else "Jira description response was malformed"
        )
        raise RuntimeError(f"Unable to verify current Jira state for {key}: {error}")
    current_description_digest = _json_digest(current["description_adf"])
    original_description_digest = update["original_description_sha256"]
    desired_description_digest = update["description_sha256"]
    if current_description_digest not in {original_description_digest, desired_description_digest}:
        raise RuntimeError(f"Jira description for {key} changed after preview; rerun the checklist dry-run")
    current_components = _canonical_jira_components(current["components"])
    original_components = _canonical_jira_components(update["original_jira_components"])
    target_components = _canonical_jira_components(update["target_jira_components"])
    if current_components != original_components and current_components != target_components:
        raise RuntimeError(f"Jira components for {key} changed after preview; rerun the checklist dry-run")
    description_to_write = (
        update["description"]
        if current_description_digest == original_description_digest
        and desired_description_digest != original_description_digest
        else None
    )
    components_to_add = sorted(set(target_components) - set(current_components))
    if description_to_write is None and not components_to_add:
        write_result = {"key": key, "updated": []}
    else:
        write_result = jira_ops.update_issue(
            key,
            description=description_to_write,
            component_additions=components_to_add or None,
        )
    if not isinstance(write_result, dict) or write_result.get("error"):
        error = (
            write_result.get("error", "Jira description or component update returned a malformed response")
            if isinstance(write_result, dict)
            else "Jira description or component update returned a malformed response"
        )
        raise RuntimeError(error)
    verified = jira_ops.get_issue(key, fields=["description_adf", "components"])
    if (
        not isinstance(verified, dict)
        or verified.get("error")
        or "description_adf" not in verified
        or "components" not in verified
    ):
        error = (
            verified.get("error", "Jira verification response was malformed")
            if isinstance(verified, dict)
            else "Jira verification response was malformed"
        )
        raise RuntimeError(f"Unable to verify Jira description and components for {key}: {error}")
    verification = jira_checklist_ops.validate_managed_checklist(
        verified["description_adf"],
        update["active_components"],
        placement="any",
        allow_historical_rows=True,
    )
    if not verification["ok"]:
        raise RuntimeError(f"Jira checklist verification failed for {key}: {verification['error']}")
    if _json_digest(verified["description_adf"]) != update["description_sha256"]:
        raise RuntimeError(
            f"Jira description verification failed for {key}: persisted description differs from preview"
        )
    observed_components = _canonical_jira_components(verified["components"])
    if observed_components != target_components:
        raise RuntimeError(f"Jira component verification failed for {key}: persisted components differ from preview")
    result = {key_name: value for key_name, value in update.items() if key_name != "original_description"}
    result["components_added"] = components_to_add
    result["components_ok"] = True
    result["observed_components"] = observed_components
    result["status"] = "updated"
    return result


def _apply_preview(run_dir: Path, context: dict, preview: dict) -> dict:
    """Create tickets from the exact persisted preview and persist each outcome."""
    persisted_preview = validate_jira_creation_preview(run_dir, context)
    if persisted_preview.get("preview_fingerprint") != preview.get("preview_fingerprint"):
        raise JiraCreationPreviewError("Jira creation preview changed before apply; rerun the Jira dry-run")
    if preview.get("proposed_creations") or preview.get("proposed_checklist_updates"):
        authorization = conforma_context_ops.resolve_write_authorization(
            run_dir,
            "jira_sync",
            preview["preview_fingerprint"],
        )
        if not authorization.get("authorized"):
            raise JiraCreationPreviewError(
                f"Jira ticket write authorization failed: {authorization.get('reason', 'unknown reason')}"
            )
    else:
        authorization = None

    output = json.loads(json.dumps(preview))
    output.update(
        {
            "status": IN_PROGRESS_STATUS,
            "dry_run": False,
            "created": [],
            "failed": [],
            "uncertain": [],
            "attempts": {},
            "progress": [],
            "updated_checklists": [],
            "checklist_update_failures": [],
            "checklist_progress": [],
        }
    )
    if authorization is not None:
        output["write_authorization"] = authorization
    _persist_progress(run_dir, output, IN_PROGRESS_STATUS)
    related_link_type, related_link_warning = resolve_related_link_type()
    output["related_link_type"] = related_link_type
    if related_link_warning:
        output["related_link_warnings"] = [related_link_warning]
    prior_progress = ((context.get("steps") or {}).get("jira_sync") or {}).get("progress") or []
    prior_checklist_progress = ((context.get("steps") or {}).get("jira_sync") or {}).get("checklist_progress") or []
    for progress in prior_progress:
        if progress.get("status") == "created":
            output["created"].append(progress["result"])
        elif progress.get("status") == "failed":
            output["failed"].append(progress["result"])
        elif progress.get("status") == "uncertain":
            output["uncertain"].append(progress["result"])
        output["attempts"][progress["group_id"]] = progress.get("attempts", 0)
        output["progress"].append(progress)

    for progress in prior_checklist_progress:
        if progress.get("status") == "updated":
            output["updated_checklists"].append(progress["result"])
        elif progress.get("status") == "failed":
            output["checklist_update_failures"].append(progress["result"])
        output["checklist_progress"].append(progress)

    completed_checklist_keys = {
        item.get("key") for item in output["checklist_progress"] if item.get("status") == "updated"
    }
    for update in output.get("proposed_checklist_updates") or []:
        key = update["key"]
        if key in completed_checklist_keys:
            continue
        try:
            result = _apply_one_checklist_update(update)
            output["checklist_update_failures"] = [
                failure for failure in output["checklist_update_failures"] if failure.get("key") != key
            ]
            output["updated_checklists"].append(result)
            progress = {"key": key, "status": "updated", "result": result}
        except Exception as exc:  # noqa: BLE001 - report each failed update and stop on authentication errors
            failure = {"key": key, "status": "failed", "error": str(exc)}
            output["checklist_update_failures"].append(failure)
            progress = {"key": key, "status": "failed", "result": failure}
            if _is_authentication_failure(str(exc)):
                output["checklist_progress"].append(progress)
                output["status"] = FAILED_STATUS
                _persist_progress(run_dir, output, FAILED_STATUS)
                raise RuntimeError(f"Jira authentication or permission failure: {exc}") from exc
        output["checklist_progress"].append(progress)
        _persist_progress(run_dir, output, IN_PROGRESS_STATUS)

    completed = {item.get("group_id") for item in output["progress"]}
    for item in output.get("proposed_creations") or []:
        group_id = item["group_id"]
        if group_id in completed:
            continue
        result = create_violation_ticket_with_retries(
            item["rule"],
            item["konflux_components"],
            item["jira_components"],
            item.get("target_version"),
            item.get("description_adf", item["description"]),
            output["release"],
            semantic_details=item.get("semantic_details") or [],
        )
        output["attempts"][group_id] = result.get("attempts", 0)
        if result["status"] == "created":
            created = dict(result["created"])
            created.update(
                {
                    "group_id": group_id,
                    "target_version": item.get("target_version"),
                    "attempts": result.get("attempts", 0),
                }
            )
            related_links = []
            for related in item.get("related_issues") or []:
                related_key = related.get("key")
                if not related_key:
                    continue
                if not related_link_type:
                    related_links.append(
                        {
                            "key": related_key,
                            "status": "warning",
                            "error": related_link_warning or "No related-ticket link type is available",
                        }
                    )
                    continue
                link_result = jira_ops.link_issues(created["key"], related_key, link_type=related_link_type)
                related_links.append(
                    {
                        "key": related_key,
                        "status": "linked" if link_result.get("ok") or link_result.get("linked") else "warning",
                        "link_type": related_link_type,
                        **({"error": link_result["error"]} if "error" in link_result else {}),
                    }
                )
            created["related_links"] = related_links
            created["link_warnings"] = [link for link in related_links if link["status"] == "warning"]
            output["created"].append(created)
            progress = {
                "group_id": group_id,
                "status": "created",
                "attempts": result.get("attempts", 0),
                "result": created,
            }
            _mark_preview_group(output, group_id, "created", created)
        elif result["status"] == "uncertain":
            uncertain = {"group_id": group_id, "reason": "creation_uncertain", "error": result.get("error", "")}
            if result.get("created"):
                uncertain["ticket"] = result["created"]
            output["uncertain"].append(uncertain)
            progress = {
                "group_id": group_id,
                "status": "uncertain",
                "attempts": result.get("attempts", 0),
                "result": uncertain,
            }
            _mark_preview_group(output, group_id, "uncertain", uncertain)
        else:
            failed = {
                "group_id": group_id,
                "reason": result["status"],
                "attempts": result.get("attempts", 0),
                "retryable": bool(result.get("retryable")),
                "error": result.get("error", "Jira ticket creation failed"),
            }
            if result["status"] == "terminal" and _is_authentication_failure(failed["error"]):
                output["failed"].append(failed)
                progress = {"group_id": group_id, "status": "failed", "attempts": failed["attempts"], "result": failed}
                output["progress"].append(progress)
                output["status"] = FAILED_STATUS
                _persist_progress(run_dir, output, FAILED_STATUS)
                raise RuntimeError(f"Jira authentication or permission failure: {failed['error']}")
            output["failed"].append(failed)
            progress = {"group_id": group_id, "status": "failed", "attempts": failed["attempts"], "result": failed}
            _mark_preview_group(output, group_id, "failed", failed)
        output["progress"].append(progress)
        _persist_progress(run_dir, output, IN_PROGRESS_STATUS)

    has_link_warnings = any(item.get("link_warnings") for item in output["created"])
    if output["failed"] or output["uncertain"] or output["checklist_update_failures"]:
        output["status"] = PARTIAL_FAILURE_STATUS if output["created"] or output["skipped"] else FAILED_STATUS
    elif has_link_warnings:
        output["status"] = LINK_WARNING_STATUS
    else:
        output["status"] = COMPLETED_STATUS
    output["actions"] = [f"created {item['key']}" for item in output["created"]]
    output["actions"].extend(
        f"skipped {item['ticket'].get('key')} ({item['reason']})" for item in output["skipped"] if item.get("ticket")
    )
    output["actions"].extend(f"failed {item['group_id']}: {item['error']}" for item in output["failed"])
    output["actions"].extend(f"uncertain {item['group_id']}: {item['error']}" for item in output["uncertain"])
    output["actions"].extend(f"updated checklist on {item['key']}" for item in output["updated_checklists"])
    output["actions"].extend(
        f"failed checklist update on {item['key']}: {item['error']}" for item in output["checklist_update_failures"]
    )
    run_dir.joinpath("jira_sync.json").write_text(json.dumps(output, indent=2))
    _persist_progress(run_dir, output, output["status"])
    return output


def _mark_preview_group(output: dict, group_id: str, status: str, result: dict) -> None:
    """Attach one final outcome to its violation group in the guide-shaped result."""
    for violation in output.get("violations") or []:
        for group in violation.get("groups") or []:
            if group.get("group_id") != group_id:
                continue
            group["status"] = status
            if status == "created":
                group["created"] = result
            else:
                group[status] = result
            return


def sync(apply: bool = False) -> dict:
    """Preview or create Jira tickets for the active Conforma run."""
    run_dir, context = _load_context()
    if not apply:
        preview = _build_preview()
        _persist_preview(run_dir, preview)
        return preview
    preview = _pending_preview(run_dir, context)
    return _apply_preview(run_dir, context, preview)


def _jira_component_for_group(group: dict) -> str | None:
    """The group's mapped Jira component name, or None if the group is unmapped."""
    jc = group.get("jira_component")
    return None if jc in (None, "Unmapped") else jc


def _map_jira_components(groups: list[dict]) -> list[str]:
    """Unique mapped Jira component names across groups, in first-appearance order."""
    seen: set[str] = set()
    result: list[str] = []
    for group in groups:
        jc = _jira_component_for_group(group)
        if jc and jc not in seen:
            seen.add(jc)
            result.append(jc)
    return result


def _existing_component_names(ticket_key: str) -> list[str]:
    """Fetch a ticket's current Jira component names (empty list on any failure)."""
    detail = jira_ops.get_issue(ticket_key, fields=["components"])
    return list(detail.get("components") or [])


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compact_summary(sync_output: dict) -> str:
    """Compact chat summary of the sync run (over-communication encouraged)."""
    created = sync_output.get("created") or []
    skipped = sync_output.get("skipped") or []
    failed = sync_output.get("failed") or []
    uncertain = sync_output.get("uncertain") or []
    proposed = sync_output.get("proposed_creations") or []
    proposed_checklist_updates = sync_output.get("proposed_checklist_updates") or []
    lines = [
        "## Jira sync summary",
        f"- Status: {sync_output.get('status', 'unknown')}",
        f"- Discovered: {len(sync_output.get('discovered', []))} tickets",
        f"- Proposed: {len(proposed) + len(proposed_checklist_updates)}",
        f"- Created: {len(created)}" + (f" ({', '.join(item.get('key', '?') for item in created)})" if created else ""),
        f"- Skipped: {len(skipped)}",
        f"- Failed: {len(failed)}",
        f"- Uncertain: {len(uncertain)}",
    ]
    if sync_output.get("status") == DRY_RUN_STATUS:
        lines.append("- Proposed Jira tickets and labels:")
        lines.extend(line for item in proposed for line in _proposal_display_lines(item))
        if proposed_checklist_updates:
            lines.append("- Proposed component checklist updates:")
            lines.extend(
                f"  - {item.get('key')}: {len(item.get('active_components') or [])} active component(s)"
                for item in proposed_checklist_updates
            )
    return "\n".join(lines)


def cmd_find() -> int:
    """Discovery only: print the ticket table. Always read-only —
    label self-healing is the job of the audit/repair/sync commands."""
    tickets = discover_conforma_tickets()
    print(f"Discovered {len(tickets)} conforma tickets:")
    for t in tickets:
        status = t.get("status", "?")
        role = "existing" if is_open(status) else "prior-issue"
        print(f"  {t.get('key')}  [{role}]  {status}  {t.get('summary', '')}")
    return 0


def cmd_audit_ticket(ticket_key: str, rule: str, components_csv: str, release: str) -> int:
    """Print deterministic evidence for one ticket without performing Jira writes."""
    components = [component.strip() for component in components_csv.split(",") if component.strip()]
    result = audit_ticket_evidence(
        ticket_key,
        {
            "rule": rule,
            "uncovered_components": components,
            "all_components": components,
            "jira_components": [],
        },
        release,
    )
    print(json.dumps(result, indent=2))
    return 0


def cmd_label(apply: bool = False) -> int:
    """Plan or apply independent Conforma labels and print JSON output."""
    output = label_conforma_tickets(apply=apply)
    print(json.dumps(output, indent=2))
    return 1 if apply and output.get("status") != "completed" else 0


def cmd_audit() -> int:
    """Audit the conforma index (self-heal labels applied)."""
    tickets = discover_conforma_tickets()
    actions = self_heal_labels(tickets)
    report = audit_conforma_index(tickets, "")
    for a in actions:
        print(f"  {a}")
    print(f"Audited {report['checked']} tickets; {len(report['gaps'])} with gaps:")
    for gap in report["gaps"]:
        print(f"  {gap['key']}: missing={gap['missing']} notes={gap['notes']}")
    return 0


def cmd_repair() -> int:
    """Audit + repair."""
    tickets = discover_conforma_tickets()
    catalog = _load_catalog()
    run_dir, context = _load_context()
    release = _release_from_context(context)
    actions = repair_index(tickets, release, catalog)
    for a in actions:
        print(f"  {a}")
    return 0


def cmd_repair_target_versions(updates_csv: str) -> int:
    """Apply explicit Target Version repairs and print structured results."""
    updates: dict[str, str] = {}
    for item in updates_csv.split(","):
        key, separator, target_version = item.partition("=")
        if not separator or not key.strip() or not target_version.strip():
            raise RuntimeError("Target Version updates must use KEY=VERSION entries")
        if key.strip() in updates:
            raise RuntimeError(f"Duplicate Target Version repair key: {key.strip()}")
        updates[key.strip()] = target_version.strip()
    output = apply_target_version_repairs(updates)
    print(json.dumps(output, indent=2))
    return 0 if output["status"] == "completed" else 1


def cmd_repair_security(keys_csv: str, apply: bool) -> int:
    """Preview or apply mandatory security and unassigned state for listed tickets."""
    keys = [key.strip() for key in keys_csv.split(",") if key.strip()]
    run_dir, _context = _load_context()
    sync_path = run_dir / "jira_sync.json"
    if not sync_path.is_file():
        raise RuntimeError(f"No Jira sync result found at {sync_path}; run the Conforma Jira workflow first")
    sync_output = json.loads(sync_path.read_text())
    by_group = {
        item.get("group_id"): item for item in sync_output.get("proposed_creations") or [] if item.get("group_id")
    }
    desired_components = {}
    for created in sync_output.get("created") or []:
        key = created.get("key")
        proposal = by_group.get(created.get("group_id"))
        if key and proposal:
            desired_components[key] = conforma_jira_ops.normalize_conforma_components(
                CREATE_PROJECT, proposal.get("jira_components") or []
            )
    missing = [key for key in keys if key not in desired_components]
    if missing:
        raise RuntimeError(
            "Requested repair keys are not all present in this run's created Jira results: " + ", ".join(missing)
        )
    output = repair_conforma_ticket_security(keys, apply=apply, desired_components=desired_components)
    print(json.dumps(output, indent=2))
    _print_security_repair_preview(output)
    if not apply:
        print("Apply these exact security and assignment changes? Options: Yes, apply changes, No, skip changes")
    return 0 if not output.get("failed") else 1


def cmd_repair_conforma_titles(apply: bool) -> int:
    """Preview or apply open-ticket semantic-title repairs."""
    run_dir, context = _load_context()
    if not apply:
        preview = _build_title_repair_preview()
        conforma_context_ops.update_step(
            run_dir,
            "jira_title_repair",
            preview["status"],
            dry_run=True,
            preview_id=preview["preview_id"],
            preview=preview,
            proposed=len(preview.get("repairs") or []),
            skipped=len(preview.get("skipped") or []),
        )
        print(json.dumps(preview, indent=2))
        print("Apply these open-ticket semantic-title repairs? Options: Yes, apply changes, No, skip changes")
        return 0
    step = (context.get("steps") or {}).get("jira_title_repair") or {}
    preview = step.get("preview")
    if not isinstance(preview, dict):
        raise JiraCreationPreviewError("No title-repair preview found; run repair-conforma-titles --dry-run first")
    result = _apply_title_repair_preview(run_dir, context, preview)
    print(json.dumps(result, indent=2))
    return 0 if not result.get("failed") else 1


def cmd_prefill_url(rule: str, components_csv: str, project_id: str) -> int:
    """Print the pre-filled CreateIssueDetails URL for one rule + component group."""
    konflux = [c.strip() for c in components_csv.split(",") if c.strip()]
    catalog = _load_catalog()
    groups = group_components_by_jira(konflux, catalog)
    group = groups[0] if groups else {"jira_component": None, "team": None, "konflux_components": konflux}
    jc = group["jira_component"]
    run_dir, context = _load_context()
    release = _release_from_context(context)
    environment = context.get("environment", "prod")
    semantic_lookup, _labels, _source_digest = _load_semantic_detail_lookup(run_dir)
    semantic_details: list[str] = []
    for component in group["konflux_components"]:
        for detail in semantic_lookup.get((rule.split(":", 1)[0], component), []):
            if detail not in semantic_details:
                semantic_details.append(detail)
    description = build_ticket_description(
        rule=rule,
        release=release,
        environment=environment,
        konflux_components=group["konflux_components"],
        jira_component=jc,
        team=group["team"],
        violation_details="",
        source_csv_url=conforma_constants.build_report_url(release, environment),
        prior_issues=[],
        semantic_details=semantic_details,
    )
    url = build_prefill_url(
        project_id,
        rule,
        group["konflux_components"],
        [jc] if jc else [],
        resolve_target_version(release),
        description,
        release,
        semantic_details,
    )
    print(url)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview or create Jira tickets for Conforma violations (dual-mode)")
    sub = parser.add_subparsers(dest="command", required=True)

    sync_p = sub.add_parser(
        "create-jiras-for-conforma-violations",
        help="Preview or create Jira tickets for the analyzed Conforma violations",
    )
    sync_p.add_argument("--apply", action="store_true", help="Apply the current authorized Jira ticket preview")

    sub.add_parser("find", help="Discovery only (read-only, no label self-heal)")

    audit_ticket_p = sub.add_parser(
        "audit-ticket",
        help="Audit one Jira ticket against a rule, component, and release without writes",
    )
    audit_ticket_p.add_argument("--key", required=True)
    audit_ticket_p.add_argument("--rule", required=True)
    audit_ticket_p.add_argument("--components", required=True, help="Comma-separated versioned component names")
    audit_ticket_p.add_argument("--release", required=True)

    label_p = sub.add_parser(
        "label-conforma-tickets",
        help="Plan or apply Conforma labels independently of Jira ticket sync",
    )
    label_p.add_argument("--apply", action="store_true", help="Apply the planned labels after explicit confirmation")

    sub.add_parser("audit", help="Audit the conforma index")
    sub.add_parser("repair", help="Audit + repair")

    target_version_repair_p = sub.add_parser(
        "repair-target-versions",
        help="Apply explicitly approved RHAI Target Version repairs and verify them",
    )
    target_version_repair_p.add_argument("--updates", required=True, help="Comma-separated KEY=VERSION entries")

    title_repair_p = sub.add_parser(
        "repair-conforma-titles",
        help="Preview or apply semantic-title repairs for open tickets found by unique Conforma violation labels",
    )
    title_repair_p.add_argument("--dry-run", action="store_true", help="Read-only preview (default)")
    title_repair_p.add_argument("--apply", action="store_true", help="Apply the confirmed open-ticket repair preview")

    security_repair_p = sub.add_parser(
        "repair-conforma-ticket-security",
        help="Preview or apply Red Hat Employee security and an unassigned state to listed Conforma tickets",
    )
    security_repair_p.add_argument("--keys", required=True, help="Comma-separated Jira ticket keys")
    security_repair_p.add_argument("--apply", action="store_true", help="Apply the confirmed repair")

    prefill_p = sub.add_parser("prefill-url", help="Pre-filled create URL")
    prefill_p.add_argument("--rule", required=True)
    prefill_p.add_argument("--components", required=True, help="Comma-separated Konflux component names")
    prefill_p.add_argument("--project-id", default=CREATE_PROJECT_ID, help="RHAI project id (default 14071)")

    args = parser.parse_args()
    try:
        if args.command == "create-jiras-for-conforma-violations":
            out = sync(apply=args.apply)
            print(json.dumps(out, indent=2))
            print(compact_summary(out))
            question = out.get("user_question")
            if question:
                print(question.get("question_text", ""))
                print("Options: " + ", ".join(question.get("question_options") or []))
        elif args.command == "find":
            return cmd_find()
        elif args.command == "audit-ticket":
            return cmd_audit_ticket(args.key, args.rule, args.components, args.release)
        elif args.command == "label-conforma-tickets":
            return cmd_label(apply=args.apply)
        elif args.command == "audit":
            return cmd_audit()
        elif args.command == "repair":
            return cmd_repair()
        elif args.command == "repair-target-versions":
            return cmd_repair_target_versions(args.updates)
        elif args.command == "repair-conforma-titles":
            return cmd_repair_conforma_titles(apply=args.apply)
        elif args.command == "repair-conforma-ticket-security":
            return cmd_repair_security(args.keys, args.apply)
        elif args.command == "prefill-url":
            return cmd_prefill_url(args.rule, args.components, args.project_id)
    except jira_ops.JiraSearchError as exc:
        print(json.dumps(exc.to_dict()), file=sys.stderr)
        return 1
    except JiraSummaryError as exc:
        print(json.dumps({"error": "jira_summary_invalid", "message": str(exc)}), file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
