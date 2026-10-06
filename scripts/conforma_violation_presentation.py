"""Shared deterministic presentation for Conforma violations."""

from __future__ import annotations


def format_violation_title(rule: str, semantic_details: list[str] | tuple[str, ...] = ()) -> str:
    """Return the canonical violation title used by reports and Jira."""
    unique_details = list(dict.fromkeys(detail for detail in semantic_details if detail))
    suffix = f" ({', '.join(unique_details)})" if unique_details else ""
    return f"{rule}{suffix}"


def format_violation_source_details(
    descriptions: list[str] | tuple[str, ...] = (),
    messages: list[str] | tuple[str, ...] = (),
    solution: str = "",
) -> str:
    """Return the canonical source-report detail block used by reports and Jira."""
    lines: list[str] = []
    if descriptions:
        lines.extend(["**Description** (from source report):", *(f"- {value}" for value in descriptions), ""])
    if messages:
        lines.extend(["**Message** (from source report):", *(f"- {value}" for value in messages), ""])
    if solution:
        lines.extend([f"**Solution** (from source report): {solution}", ""])
    return "\n".join(lines).rstrip()
