"""conforma_jira_ops.py -- Conforma Jira ticket discovery primitives (dual-mode: CLI + importable)."""

from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher

import conforma_constants
import conforma_release_component_ops
import jira_ops

CONFORMA_JIRA_SECURITY_LEVEL = "Red Hat Employee"
CONFORMA_DEVOPS_PROJECTS = frozenset({"RHOAIENG", "RHAII", "RHAIENG"})
CONFORMA_DEVOPS_COMPONENT = "DevOps"

# Terminal/closed status names (case-insensitive). Anything else counts as open.
# Mirrors conforma_jira_ticket_ops.CLOSED_STATUS_NAMES (kept local because this
# module is the primitive layer and must not import the ticket-ops layer).
CLOSED_STATUS_NAMES = conforma_constants.CLOSED_STATUS_NAMES

_TICKET_SUMMARY_PREFIX = "Conforma violation: "

# Deterministic ticket description produced by create_jira_ticket.py.
_DESCRIPTION_COMPONENTS_HEADER = "Components:"
TARGET_VERSION_PROJECT = "RHOAIENG"

_RULE_FAMILY_KEYWORDS: dict[str, list[str]] = {
    "hermetic_task": ["hermetic", "prefetch-dependencies", "network isolation"],
    "rpm_signature": ["signing key", "rpm signature", "unsigned", "allowed keys"],
    "test.no_failed_tests": ["failed test", "test failure"],
}


def resolve_target_version(release: str, project: str = TARGET_VERSION_PROJECT) -> str | None:
    """Resolve one Conforma release to an advertised Jira Target Version."""
    if not release:
        return None
    available = jira_ops.get_client().project_versions(project)
    names = [str(getattr(version, "name", "")).strip() for version in available]
    names = [name for name in names if name and re.match(r"^\d", name)]
    if not names:
        raise RuntimeError(f"Jira project {project} has no numeric Target Version values")

    canonical_release = _canonical_target_version(release)
    exact = [name for name in names if _canonical_target_version(name) == canonical_release]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise RuntimeError(f"Multiple Jira Target Version values exactly match '{release}': {', '.join(sorted(exact))}")

    version_only = _canonical_target_version(release, include_product=False)
    product_candidates = [
        name
        for name in names
        if _canonical_target_version(name, include_product=False) == version_only
        and _target_version_product(name) in (None, _target_version_product(release))
    ]
    if len(product_candidates) == 1:
        return product_candidates[0]
    if len(product_candidates) > 1:
        raise RuntimeError(f"Multiple Jira Target Version values match '{release}': {', '.join(sorted(product_candidates))}")

    scored = sorted(
        ((SequenceMatcher(None, canonical_release, _canonical_target_version(name)).ratio(), name) for name in names),
        reverse=True,
    )
    if not scored or scored[0][0] < 0.9:
        raise RuntimeError(f"No Jira Target Version value matches '{release}'. Available values: {', '.join(sorted(names))}")
    best_score = scored[0][0]
    fuzzy = [name for score, name in scored if score >= 0.9 and best_score - score <= 0.02]
    if len(fuzzy) != 1:
        raise RuntimeError(f"Multiple Jira Target Version values fuzzy-match '{release}': {', '.join(sorted(fuzzy))}")
    return fuzzy[0]


def _target_version_product(value: str) -> str | None:
    text = re.sub(r"[^a-z0-9]+", " ", str(value).lower())
    for product in ("rhoai", "rhaii", "rhelai"):
        if re.search(rf"\b{product}\b", text):
            return product
    return None


def _canonical_target_version(value: str, *, include_product: bool = True) -> str:
    text = re.sub(r"[^a-z0-9.]+", " ", str(value).lower()).strip()
    match = re.search(r"(\d+)\s*\.\s*(\d+)(?:[\s.]*(ea|ga)[\s.]*(\d+))?", text)
    if not match:
        return text
    major, minor, stage, iteration = match.groups()
    stage = stage or "ga"
    version = f"{major}.{minor} {stage}{iteration or ''}"
    product = _target_version_product(value)
    return f"{product} {version}" if include_product and product else version


def create_conforma_issue(
    project: str,
    summary: str,
    description: str | dict | None = None,
    issue_type: str = "Task",
    components: list[str] | None = None,
    labels: list[str] | None = None,
    priority: str | None = None,
    extra_fields: dict | None = None,
) -> dict:
    """Create a Conforma Jira issue with mandatory security and no assignee.

    Conforma tickets remain unassigned for Engineering triage.  Callers that
    intentionally assign a ticket later must do so as a separate explicit
    operation.
    """
    conforma_fields = dict(extra_fields or {})
    conforma_fields["security"] = {"name": CONFORMA_JIRA_SECURITY_LEVEL}
    conforma_fields["assignee"] = None
    normalized_components = normalize_conforma_components(project, components)
    return jira_ops.create_issue(
        project=project,
        summary=summary,
        description=description,
        issue_type=issue_type,
        components=normalized_components,
        labels=labels,
        priority=priority,
        extra_fields=conforma_fields,
    )


def normalize_conforma_components(project: str, components: list[str] | None) -> list[str]:
    """Return deterministic creation components for a Conforma Jira project."""
    result: list[str] = []
    if project in CONFORMA_DEVOPS_PROJECTS:
        result.append(CONFORMA_DEVOPS_COMPONENT)
    for component in components or []:
        if component and component not in result:
            result.append(component)
    return result


def _extract_ticket_key(url: str) -> str | None:
    match = re.search(r"([A-Z]+-\d+)", url)
    return match.group(1) if match else None


def _extract_rule_from_summary(summary: str) -> str | None:
    """Extract conforma rule from ticket summary."""
    match = re.search(r"(rpm_signature\.allowed:[0-9a-fA-F]+)", summary)
    if match:
        return match.group(1)
    match = re.search(r"signed with ([0-9a-fA-F]{16})(?![0-9a-fA-F])", summary)
    if match:
        return f"rpm_signature.allowed:{match.group(1)}"
    match = re.search(r"signing key ([0-9a-fA-F]{16})(?![0-9a-fA-F])", summary)
    if match:
        return f"rpm_signature.allowed:{match.group(1)}"
    match = re.search(r"(hermetic_task\.\w+)", summary)
    if match:
        return match.group(1)
    match = re.search(r"(schedule\.\w+)", summary)
    if match:
        return match.group(1)
    match = re.search(r"(test\.\w+:\S+)", summary)
    if match:
        return match.group(1)
    return None


def _strip_version_suffix(name: str) -> str:
    """Strip Konflux version suffix: -v3-5, -v3-5-ea-1, -v2-25, etc."""
    return conforma_release_component_ops.component_stem(name)


_PLUS_N_MORE_RE = re.compile(r"\s*\(\+\d+\s+more\)\s*$")


def _extract_components_from_summary(summary: str) -> list[str]:
    """Extract component stems from a deterministic Jira summary.

    Expected format (with optional vendor tag and summary context):
        [vendor_tag] [purpose_tag] {rule} - {comp1}, {comp2} (+N more) - rhoai-X.Y
        [vendor_tag] [purpose_tag] {rule} - {comp1} - rhoai-X.Y - {context}
    """
    parts = summary.split(" - ")
    if len(parts) < 3:
        return []
    comp_segment = parts[-2] if len(parts) == 3 else parts[1]
    comp_segment = _PLUS_N_MORE_RE.sub("", comp_segment).strip()
    if not comp_segment:
        return []
    raw_names = [n.strip() for n in comp_segment.split(", ") if n.strip()]
    return [_strip_version_suffix(n) for n in raw_names if n]


def _extract_components_from_description(description: str) -> list[str]:
    """Extract the full component list from a Jira description.

    Looks for the deterministic ``Components: comp1, comp2, ...`` line
    produced by ``create_jira_ticket.py``.
    """
    if not description:
        return []
    for line in description.splitlines():
        line = line.strip()
        if line.startswith("Components:"):
            raw = line[len("Components:") :].strip()
            if not raw:
                return []
            return [_strip_version_suffix(n.strip()) for n in raw.split(", ") if n.strip()]
    return []


def _extract_component_stems(summary: str, description: str | None = None) -> list[str]:
    """Extract component stems from summary and/or description.

    Prefers description (full list, no truncation) over summary.
    """
    if description:
        stems = _extract_components_from_description(description)
        if stems:
            return stems
    return _extract_components_from_summary(summary)


def _infer_rule_from_text(text: str, rule: str) -> str:
    """Infer whether *text* (summary + description) is about *rule*.

    Returns "confirmed" if the rule code or rule-family keywords are found,
    "unconfirmed" otherwise.
    """
    if not text:
        return "unconfirmed"

    extracted = _extract_rule_from_summary(text)
    if extracted and extracted == rule:
        return "confirmed"
    if extracted and (
        extracted.startswith(rule + ":") or (":" in rule and extracted.startswith(rule.split(":", 1)[0] + ":"))
    ):
        return "confirmed"

    text_lower = text.lower()

    rule_family = rule.split(".")[0] if "." in rule else rule
    if ":" in rule_family:
        rule_family = rule_family.split(":")[0]

    for family_prefix, keywords in _RULE_FAMILY_KEYWORDS.items():
        if rule.startswith(family_prefix):
            for kw in keywords:
                if kw in text_lower:
                    return "confirmed"
            break

    if ":" in rule:
        suffix = rule.split(":", 1)[1].lower()
        if suffix in text_lower:
            return "confirmed"

    return "unconfirmed"


def is_open(status: str | None) -> bool:
    """True if a Jira status name is not a terminal/closed state.

    Unknown/empty status is treated as open (do not silently drop a ticket).
    Mirrors conforma_jira_ticket_ops.is_open.
    """
    return conforma_constants.is_open_jira_status(status)


def _summary_component_names(summary: str) -> list[str]:
    """Parse component names out of a deterministic ticket summary.

    Expected format (component version suffixes optional):
        Conform a violation: {rule} in {comp1}, {comp2} - rhoai-X.Y
    Returns [] for non-conforma (manually created) tickets.
    """
    if not summary.startswith(_TICKET_SUMMARY_PREFIX):
        return []
    body = summary[len(_TICKET_SUMMARY_PREFIX) :]
    body = body.split(" - ", 1)[0]
    in_part = body.split(" in ", 1)
    if len(in_part) < 2:
        return []
    return [n.strip() for n in in_part[1].split(",") if n.strip()]


def _description_component_names(description: str) -> list[str]:
    """Extract the full component list from a deterministic ticket description.

    Looks for the ``Components: comp1, comp2, ...`` line produced by
    ``create_jira_ticket.py``.
    """
    if not description:
        return []
    for line in description.splitlines():
        line = line.strip()
        if line.startswith(_DESCRIPTION_COMPONENTS_HEADER):
            raw = line[len(_DESCRIPTION_COMPONENTS_HEADER) :].strip()
            if not raw:
                return []
            return [n.strip() for n in raw.split(",") if n.strip()]
    return []


def _normalize_component_name(name: str) -> str:
    """Version-suffix-stripped component name, lowercased, for cross-ticket matching."""
    return _strip_version_suffix(name).lower()


def _ticket_component_names(ticket: dict) -> list[str]:
    """Ticket component names (version-suffixed) from the deterministic fields.

    Prefers the description ``Components:`` line (full list, no truncation), then
    the deterministic summary (``Conforma violation: rule in comps``), and finally
    the legacy summary (``[Conforma Violation] rule - comps``) for tickets created
    before the deterministic format.
    """
    names = _description_component_names(ticket.get("description") or "")
    if not names:
        names = _summary_component_names(ticket.get("summary") or "")
    if not names:
        names = _extract_components_from_summary(ticket.get("summary") or "")
    return names


def _matched_component_stems(ticket: dict) -> list[str]:
    """Version-stripped component stems the ticket names (summary/description)."""
    names = _ticket_component_names(ticket)
    return sorted({_strip_version_suffix(n).lower() for n in names if n})


def _normalize_ticket(
    ticket: dict,
    *,
    components: list[str] | None = None,
    match_source: str | None = None,
    inference_confidence: str | None = None,
) -> dict:
    """Build the coverage-table ticket entry consumed by violations_coverage.

    The base fields (``key``, ``summary``, ``status``, ``url``, ``fix_versions``,
    ``components``, ``matched_component_stems``) are always present. ``components``
    defaults to the ticket's konflux components (summary/description-derived).
    ``match_source`` and ``inference_confidence`` are set only for weak
    component-inference matches (alias-only); strong matches (exact rule, direct
    component) carry no tag.
    """
    if components is None:
        components = _ticket_component_names(ticket)
    normalized = {
        "key": ticket.get("key", ""),
        "type": ticket.get("type", "") or "",
        "status": ticket.get("status", "") or "",
        "summary": ticket.get("summary", "") or "",
        "url": ticket.get("url", ""),
        "fix_versions": ticket.get("fix_versions", []) or [],
        "components": components,
        "matched_component_stems": _matched_component_stems(ticket),
    }
    if "description" in ticket:
        normalized["description"] = ticket.get("description") or ""
    if "merge_request_references" in ticket:
        normalized["merge_request_references"] = ticket["merge_request_references"]
    if match_source is not None:
        normalized["match_source"] = match_source
        normalized["inference_confidence"] = inference_confidence
    return normalized


def rule_matches(ticket: dict, rule: str) -> bool:
    """True if the ticket's summary/description is about *rule*."""
    extracted = _extract_rule_from_summary(ticket.get("summary", "") or "")
    if extracted == rule:
        return True
    text = (ticket.get("summary", "") or "") + " " + (ticket.get("description", "") or "")
    return _infer_rule_from_text(text, rule) == "confirmed"


def _konflux_stems_in_text(
    ticket: dict,
    konflux_components: list[str],
    aliases: dict[str, set[str]] | None,
) -> list[str]:
    """Version-aware Konflux/alias components present in the ticket text.

    An explicitly scoped ticket component must match the requested component,
    including its RHOAI version suffix. An unversioned component therefore does
    not match every version of that component. Tickets without an explicit
    component list remain eligible for rule-level matching elsewhere.
    """
    if not konflux_components:
        return []
    requested_set = {c.lower() for c in konflux_components}
    candidate_set = set(requested_set)
    if aliases:
        import component_alias_ops

        candidate_set = {
            alias.lower()
            for component in konflux_components
            for alias in component_alias_ops.expand_component_set({component}, aliases)
        }
    ticket_components = _ticket_component_names(ticket)
    if ticket_components:
        matched = {component.lower() for component in ticket_components} & candidate_set
    else:
        text_lower = ((ticket.get("summary") or "") + " " + (ticket.get("description") or "")).lower()
        matched = {component for component in candidate_set if component in text_lower}
    return sorted({_normalize_component_name(component) for component in matched})


def _ticket_has_component_overlap(
    ticket: dict,
    requested_components: list[str],
    aliases: dict[str, set[str]] | None,
) -> bool:
    """Whether an explicitly scoped ticket names a requested versioned component.

    An empty ticket component list means the ticket has no component scope. Such
    a ticket may still be retained as rule-level evidence, but a ticket that
    explicitly names components must overlap the requested version exactly.
    """
    ticket_components = _ticket_component_names(ticket)
    if ticket_components:
        return bool(_konflux_stems_in_text(ticket, requested_components, aliases))

    text_lower = ((ticket.get("summary") or "") + " " + (ticket.get("description") or "")).lower()
    component_candidates = {component.lower() for component in requested_components}
    if aliases:
        import component_alias_ops

        component_candidates |= {
            alias.lower()
            for component in requested_components
            for alias in component_alias_ops.expand_component_set({component}, aliases)
        }
    # If the ticket mentions a requested component family but only without the
    # requested version suffix, it is explicitly scoped to the wrong/unknown
    # version and must not be treated as covering this violation.
    family_mentions = {
        _normalize_component_name(component)
        for component in component_candidates
        if _normalize_component_name(component) in text_lower
    }
    if not family_mentions:
        return True
    return bool(_konflux_stems_in_text(ticket, requested_components, aliases))


def _build_release_version_patterns(releases: list[str]) -> list[str]:
    """Build a list of version patterns to match against Jira ticket text.

    From "rhoai-3.5-ea.1" generates patterns like:
    - "rhoai-3.5-ea.1" (full branch name)
    - "3.5-ea.1" (version without prefix)
    - "v3-5-ea-1" (component suffix form, dots→dashes)
    - "3.5-ea" (without patch for broader match)
    - "v3.5" (short version form)
    """
    patterns: list[str] = []
    for release in releases:
        patterns.append(release.lower())
        version = release.lower().removeprefix("rhoai-")
        patterns.append(version)
        patterns.append("v" + version.replace(".", "-"))
        base_version = re.sub(r"\.\d+$", "", version) if version.count(".") > 1 else version
        if base_version != version:
            patterns.append(base_version)
        short_ver = version.split("-")[0]
        if short_ver != version:
            patterns.append(f"v{short_ver}")
    return list(dict.fromkeys(patterns))


def _normalize_version(version: str) -> str:
    """Normalize a release through the shared canonical parser."""
    return conforma_release_component_ops.normalize_release(version) or version.strip().lower()


def classify_ticket_version_relevance(ticket: dict, analyzed_release: str) -> str:
    """Classify whether a ticket's fixVersion targets the analyzed release.

    Returns one of:
    - "targets_current" — fixVersion matches the analyzed release
    - "targets_future" — fixVersion is set but doesn't match the analyzed release
    - "no_target_version" — no fixVersion set
    """
    fix_versions = ticket.get("fix_versions", [])
    if not fix_versions:
        return "no_target_version"

    for fv in fix_versions:
        if conforma_release_component_ops.release_matches(fv, analyzed_release):
            return "targets_current"
    return "targets_future"


def prefetch_open_jira_tickets(
    rules: list[str],
    rule_to_components: dict[str, list[str]] | None = None,
    aliases: dict[str, set[str]] | None = None,
    analyzed_release: str = "",
) -> dict[str, list[dict]]:
    """Discover open conforma-violation tickets and match them to the given rules.

    Runs one label-first discovery across the conforma projects
    (``conforma_jira_ticket_ops.discover_conforma_tickets``, all statuses), drops
    closed tickets, and matches each open ticket to a rule in two passes:

      1. **Exact rule code** -- the rule appears verbatim in the ticket summary
         (the deterministic ``Conforma violation: {rule} in ...`` format always
         carries the rule code). Strong deterministic signal, no inference tag.
      2. **Component overlap** for rules still unmatched -- a ticket that names one
         of the rule's konflux components (or an alias) in its text. These are
         weaker, inferred matches: they are tagged ``match_source =
         "component_inference"`` with an ``inference_confidence`` (``confirmed``
         when the ticket text also references the rule, else ``unconfirmed``).

    Release relevance is not filtered here; the coverage workflow annotates each
    ticket with ``classify_ticket_version_relevance`` downstream. Returns a
    mapping of ``rule -> list[ticket]`` in the coverage-table ticket shape.
    """
    import conforma_jira_ticket_ops

    discovery_violations = [
        {
            "rule": rule,
            "uncovered_components": (rule_to_components or {}).get(rule) or [],
        }
        for rule in rules
    ]
    discovered = conforma_jira_ticket_ops.discover_conforma_tickets(
        violations=discovery_violations,
        release=analyzed_release,
        independent=bool(analyzed_release),
    )
    open_tickets = [t for t in discovered if is_open(t.get("status"))]
    rule_to_tickets: dict[str, list[dict]] = {r: [] for r in rules}
    exact_keys: set[str] = set()
    assigned: set[tuple[str, str]] = set()

    for ticket in open_tickets:
        key = ticket.get("key", "")
        for rule in rules:
            requested_components = (rule_to_components or {}).get(rule) or []
            exact = _extract_rule_from_summary(ticket.get("summary", "") or "") == rule
            component = bool(requested_components) and _konflux_stems_in_text(ticket, requested_components, aliases)
            if not exact and not component:
                continue
            if (
                exact
                and requested_components
                and not _ticket_has_component_overlap(ticket, requested_components, aliases)
            ):
                continue
            if analyzed_release:
                evidence = conforma_jira_ticket_ops.classify_ticket_evidence(
                    ticket,
                    {"rule": rule, "uncovered_components": requested_components},
                    analyzed_release,
                )
                if evidence["classification"] != "confirmed_conforma_violation":
                    continue
            normalized = _normalize_ticket(
                ticket,
                match_source=None if exact else "component_inference",
                inference_confidence=None if exact else ("confirmed" if rule_matches(ticket, rule) else "unconfirmed"),
            )
            if exact:
                exact_keys.add(key)
            if (rule, key) not in assigned:
                rule_to_tickets[rule].append(normalized)
                assigned.add((rule, key))

    for rule in rules:
        rule_to_tickets[rule] = [
            ticket
            for ticket in rule_to_tickets[rule]
            if ticket.get("key") not in exact_keys or _extract_rule_from_summary(ticket.get("summary", "")) == rule
        ]

    return rule_to_tickets


def main() -> None:
    parser = argparse.ArgumentParser(description="Conforma Jira ticket discovery primitives")
    sub = parser.add_subparsers(dest="command")

    search_parser = sub.add_parser("search-tickets")
    search_parser.add_argument("--rules", required=True, help="Comma-separated conforma rules")

    args = parser.parse_args()

    if args.command == "search-tickets":
        rules = [r.strip() for r in args.rules.split(",")]
        result = prefetch_open_jira_tickets(rules)
        print(json.dumps(result, indent=2))
    else:
        parser.print_help()
        raise SystemExit(1)


if __name__ == "__main__":
    main()
