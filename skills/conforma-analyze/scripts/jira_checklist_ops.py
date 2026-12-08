"""Build and reconcile the managed component checklist in Jira ADF descriptions."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import re
from uuid import NAMESPACE_URL, uuid5

CHECKLIST_HEADING = "Conforma component checklist"
COLUMN_HEADERS = ("Component", "violation resolved", "Notes")
LEGACY_COLUMN_HEADERS = ("Component", "Done", "Notes")
_TIMESTAMP_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class JiraChecklistError(ValueError):
    """Raised when a Jira description checklist is malformed or ambiguous."""


def _paragraph(text: str = "") -> dict:
    """Build an ADF paragraph while preserving line breaks as hardBreak nodes."""
    content: list[dict] = []
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line:
            content.append({"type": "text", "text": line})
        if index < len(lines) - 1:
            content.append({"type": "hardBreak"})
    return {"type": "paragraph", "content": content}


def _text_document(text: str) -> dict:
    """Convert a legacy string description to a structurally valid ADF document."""
    return {
        "type": "doc",
        "version": 1,
        "content": [_paragraph(line) for line in text.split("\n")],
    }


def _component_nodes(component: str, inactive: bool = False) -> list[dict]:
    """Return the visible component text, optionally struck through."""
    node: dict = {"type": "text", "text": component}
    if inactive:
        node["marks"] = [{"type": "strikeThrough"}]
    return [node]


def _cell(content: list[dict], header: bool = False) -> dict:
    """Wrap content in an ADF table cell or table header."""
    return {"type": "tableHeader" if header else "tableCell", "attrs": {}, "content": content}


def _paragraph_cell(text: str, header: bool = False) -> dict:
    """Build a one-paragraph table cell."""
    return _cell([_paragraph(text)], header=header)


def _local_id(component: str, kind: str) -> str:
    """Create a stable UUID for Jira task-list node identifiers."""
    return str(uuid5(NAMESPACE_URL, f"conforma-checklist:{kind}:{component}"))


def _task_cell(component: str, done: bool = False) -> dict:
    """Build the native Jira task-list control for one component row."""
    task_item = {
        "type": "taskItem",
        "content": [{"type": "text", "text": "Done"}],
        "attrs": {
            "localId": _local_id(component, "item"),
            "state": "DONE" if done else "TODO",
        },
    }
    task_list = {
        "type": "taskList",
        "content": [task_item],
        "attrs": {"localId": _local_id(component, "list")},
    }
    return _cell([task_list])


def _table_header() -> dict:
    """Build the fixed three-column checklist header."""
    return {
        "type": "tableRow",
        "content": [_paragraph_cell(label, header=True) for label in COLUMN_HEADERS],
    }


def _component_row(component: str, done: bool = False, inactive: bool = False) -> dict:
    """Build one component checklist row with a task control and blank notes."""
    return {
        "type": "tableRow",
        "content": [
            _cell([_paragraph() | {"content": _component_nodes(component, inactive)}]),
            _task_cell(component, done),
            _paragraph_cell(""),
        ],
    }


def _table(components: list[str]) -> dict:
    """Build a deterministic checklist table for a new Jira description."""
    rows = [_table_header()]
    rows.extend(_component_row(component) for component in components)
    return {"type": "table", "content": rows}


def _text_values(node: object) -> list[str]:
    """Collect text leaves from an ADF node recursively."""
    if isinstance(node, dict):
        values = [node["text"]] if node.get("type") == "text" and isinstance(node.get("text"), str) else []
        for child in node.get("content", []) if isinstance(node.get("content", []), list) else []:
            values.extend(_text_values(child))
        return values
    if isinstance(node, list):
        return [text for child in node for text in _text_values(child)]
    return []


def _has_strikethrough(node: object) -> bool:
    """Return whether an ADF subtree contains a strike-through mark."""
    if isinstance(node, dict):
        marks = node.get("marks") or []
        if any(isinstance(mark, dict) and mark.get("type") == "strikeThrough" for mark in marks):
            return True
        return any(_has_strikethrough(child) for child in node.get("content", []))
    if isinstance(node, list):
        return any(_has_strikethrough(child) for child in node)
    return False


def _set_strikethrough(node: object, inactive: bool) -> object:
    """Copy an ADF subtree and set or remove strike-through on text nodes."""
    if isinstance(node, list):
        return [_set_strikethrough(child, inactive) for child in node]
    if not isinstance(node, dict):
        return deepcopy(node)
    result = deepcopy(node)
    if result.get("type") == "text":
        marks = [mark for mark in result.get("marks", []) if mark.get("type") != "strikeThrough"]
        if inactive:
            marks.append({"type": "strikeThrough"})
        if marks:
            result["marks"] = marks
        else:
            result.pop("marks", None)
    if isinstance(result.get("content"), list):
        result["content"] = [_set_strikethrough(child, inactive) for child in result["content"]]
    return result


def _validate_timestamp(timestamp: str) -> str:
    """Validate and return an ISO UTC timestamp with second precision."""
    if not isinstance(timestamp, str) or _TIMESTAMP_PATTERN.fullmatch(timestamp) is None:
        raise JiraChecklistError("Checklist history timestamp must use YYYY-MM-DDTHH:mm:ssZ")
    try:
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise JiraChecklistError("Checklist history timestamp is not a valid UTC datetime") from exc
    return timestamp


def _normalize_components(components: list[str]) -> list[str]:
    """Validate, de-duplicate, and sort component names deterministically."""
    if not isinstance(components, list):
        raise JiraChecklistError("Checklist components must be a list of strings")
    if any(not isinstance(component, str) or not component.strip() for component in components):
        raise JiraChecklistError("Checklist component names must be non-empty strings")
    return sorted(set(component.strip() for component in components))


def _description_document(description: object) -> dict:
    """Validate ADF input or convert a legacy string description to ADF."""
    if description is None:
        return {"type": "doc", "version": 1, "content": []}
    if isinstance(description, str):
        return _text_document(description)
    if not isinstance(description, dict):
        raise JiraChecklistError("Jira description must be an ADF document, a legacy string, or null")
    if description.get("type") != "doc" or not isinstance(description.get("content"), list):
        raise JiraChecklistError("Jira description is malformed: expected an ADF document with content")
    return deepcopy(description)


def _heading_matches(node: object) -> bool:
    """Return whether a top-level ADF paragraph is the managed checklist heading."""
    return (
        isinstance(node, dict) and node.get("type") == "paragraph" and "".join(_text_values(node)) == CHECKLIST_HEADING
    )


def _header_labels(table: dict) -> tuple[str, ...]:
    """Read and validate current or legacy checklist header labels."""
    rows = table.get("content")
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict) or rows[0].get("type") != "tableRow":
        raise JiraChecklistError("Managed checklist is malformed: table has no header row")
    cells = rows[0].get("content")
    if not isinstance(cells, list) or len(cells) != 3:
        raise JiraChecklistError("Managed checklist is malformed: header must have three columns")
    labels = tuple("".join(_text_values(cell)) for cell in cells)
    if labels not in {COLUMN_HEADERS, LEGACY_COLUMN_HEADERS}:
        raise JiraChecklistError(
            "Managed checklist is malformed: expected Component, violation resolved, and Notes columns"
        )
    return labels


def _row_component(row: object) -> str:
    """Read and validate one checklist data row's component name."""
    if not isinstance(row, dict) or row.get("type") != "tableRow":
        raise JiraChecklistError("Managed checklist is malformed: expected a table row")
    cells = row.get("content")
    if not isinstance(cells, list) or len(cells) != 3:
        raise JiraChecklistError("Managed checklist is malformed: data rows must have three cells")
    name = "".join(_text_values(cells[0])).strip()
    if not name:
        raise JiraChecklistError("Managed checklist is malformed: component row has no name")
    return name


def _task_item(row: dict) -> dict:
    """Find and validate the single native task item in a row's Done cell."""
    task_lists = [
        node
        for node in row["content"][1].get("content", [])
        if isinstance(node, dict) and node.get("type") == "taskList"
    ]
    if len(task_lists) != 1:
        raise JiraChecklistError("Managed checklist is malformed: Done cell must contain one native task list")
    items = task_lists[0].get("content")
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise JiraChecklistError("Managed checklist is malformed: task list must contain one task item")
    item = items[0]
    attrs = item.get("attrs")
    if item.get("type") != "taskItem" or not isinstance(attrs, dict) or attrs.get("state") not in {"TODO", "DONE"}:
        raise JiraChecklistError("Managed checklist is malformed: task item state must be TODO or DONE")
    return item


def _append_note(cell: dict, note: str) -> dict:
    """Copy a Notes cell and append one history paragraph unless already present."""
    result = deepcopy(cell)
    content = result.get("content")
    if not isinstance(content, list):
        raise JiraChecklistError("Managed checklist is malformed: Notes cell has no content list")
    if any("".join(_text_values(paragraph)) == note for paragraph in content):
        return result
    content.append(_paragraph(note))
    return result


def _update_row(row: dict, active: bool, timestamp: str, newly_added: bool = False) -> tuple[dict, str | None]:
    """Apply one active/inactive transition while retaining component and Notes data."""
    result = deepcopy(row)
    _row_component(result)
    item = _task_item(result)
    was_inactive = _has_strikethrough(result["content"][0])
    history_note = None
    if newly_added:
        history_note = f"added by AI skill on {timestamp[:10]}"
        result["content"][2] = _append_note(result["content"][2], history_note)
    elif active and was_inactive:
        history_note = f"Reappeared in violation on {timestamp}"
        result["content"][0]["content"] = _set_strikethrough(result["content"][0].get("content", []), False)
        item["attrs"]["state"] = "TODO"
        result["content"][2] = _append_note(result["content"][2], history_note)
    elif not active and not was_inactive:
        history_note = "No longer in violation"
        result["content"][0]["content"] = _set_strikethrough(result["content"][0].get("content", []), True)
        item["attrs"]["state"] = "DONE"
        result["content"][2] = _append_note(result["content"][2], history_note)
    return result, history_note


def _append_initial_section(document: dict, components: list[str]) -> dict:
    """Append a new managed heading and checklist table to a description."""
    if not components:
        raise JiraChecklistError("Cannot create a Conforma checklist without active components")
    document["content"].extend([_paragraph(CHECKLIST_HEADING), _table(components)])
    return document


def create_description(description: object, components: list[str]) -> dict:
    """Build a new ticket's ADF description with an unchecked component checklist."""
    normalized = _normalize_components(components)
    document = _description_document(description)
    _section_index, existing_table = _locate_managed_table(document)
    if existing_table is not None:
        raise JiraChecklistError("Cannot create a new checklist in a description that already has one")
    return _append_initial_section(document, normalized)


def append_description_text(document: dict, text: str) -> dict:
    """Append plain-text description paragraphs after the managed checklist."""
    result = _description_document(document)
    if text:
        result["content"].extend(_text_document(text)["content"])
    return result


def _locate_managed_table(document: dict) -> tuple[int | None, dict | None]:
    """Locate exactly one managed section and reject ambiguous checklist-like tables."""
    headings = [index for index, node in enumerate(document["content"]) if _heading_matches(node)]
    if len(headings) > 1:
        raise JiraChecklistError("Jira description contains multiple managed checklist headings")
    if not headings:
        checklist_tables = []
        for node in document["content"]:
            if isinstance(node, dict) and node.get("type") == "table":
                rows = node.get("content") or []
                first = rows[0] if rows and isinstance(rows[0], dict) else {}
                labels = tuple("".join(_text_values(cell)) for cell in first.get("content", []))
                if labels in {COLUMN_HEADERS, LEGACY_COLUMN_HEADERS}:
                    checklist_tables.append(node)
        if checklist_tables:
            raise JiraChecklistError("Jira description contains an unmarked checklist-like table")
        return None, None
    index = headings[0]
    if index + 1 >= len(document["content"]):
        raise JiraChecklistError("Managed checklist heading has no following table")
    table = document["content"][index + 1]
    if not isinstance(table, dict) or table.get("type") != "table":
        raise JiraChecklistError("Managed checklist heading is not followed by a table")
    _header_labels(table)
    return index, table


def validate_managed_checklist(
    description: object,
    expected_components: list[str],
    *,
    expected_header_lines: list[str] | None = None,
    placement: str = "any",
    allow_historical_rows: bool = False,
) -> dict:
    """Validate a managed checklist without mutating the supplied description."""
    try:
        if placement not in {"any", "after_header"}:
            raise JiraChecklistError(f"Unsupported checklist placement: {placement}")
        normalized = _normalize_components(expected_components)
        document = _description_document(description)
        section_index, table = _locate_managed_table(document)
        if table is None or section_index is None:
            raise JiraChecklistError("Managed checklist is missing")
        labels = _header_labels(table)
        if labels != COLUMN_HEADERS:
            raise JiraChecklistError("Managed checklist still uses the legacy Done column header")
        if placement == "after_header":
            if not expected_header_lines:
                raise JiraChecklistError("Expected header lines are required for after_header validation")
            expected_heading_index = len(_text_document("\n".join(expected_header_lines))["content"])
            if section_index != expected_heading_index:
                raise JiraChecklistError("Managed checklist is not immediately after the ticket header")
        rows = table["content"][1:]
        row_components = [_row_component(row) for row in rows]
        if len(row_components) != len(set(row_components)):
            raise JiraChecklistError("Managed checklist contains duplicate component rows")
        active_rows = {
            name for row, name in zip(rows, row_components, strict=True) if not _has_strikethrough(row["content"][0])
        }
        expected = set(normalized)
        if not expected.issubset(active_rows):
            missing = sorted(expected - active_rows)
            raise JiraChecklistError(f"Managed checklist is missing active component rows: {', '.join(missing)}")
        if not allow_historical_rows and active_rows != expected:
            unexpected = sorted(active_rows - expected)
            raise JiraChecklistError(f"Managed checklist has unexpected active component rows: {', '.join(unexpected)}")
        if not allow_historical_rows and set(row_components) != expected:
            unexpected = sorted(set(row_components) - expected)
            raise JiraChecklistError(f"Managed checklist has unexpected component rows: {', '.join(unexpected)}")
        return {
            "ok": True,
            "heading_index": section_index,
            "table_index": section_index + 1,
            "header": list(labels),
            "row_components": row_components,
        }
    except JiraChecklistError as exc:
        return {"ok": False, "error": str(exc)}


def reconcile_description(description: object, active_components: list[str], timestamp: str) -> dict:
    """Reconcile the managed checklist and return the ADF document plus transition details."""
    normalized = _normalize_components(active_components)
    _validate_timestamp(timestamp)
    document = _description_document(description)
    section_index, table = _locate_managed_table(document)
    if table is None:
        if not normalized:
            return {
                "description": document,
                "changed": False,
                "added": [],
                "marked_done": [],
                "reappeared": [],
            }
        return {
            "description": _append_initial_section(document, normalized),
            "changed": True,
            "added": list(normalized),
            "marked_done": [],
            "reappeared": [],
        }

    if _header_labels(table) == LEGACY_COLUMN_HEADERS:
        migrated = deepcopy(table)
        header_cells = migrated["content"][0]["content"]
        header_cells[1] = {**header_cells[1], "content": [_paragraph(COLUMN_HEADERS[1])]}
        document["content"][section_index + 1] = migrated
        table = migrated

    rows = table["content"][1:]
    existing_names = [_row_component(row) for row in rows]
    if len(existing_names) != len(set(existing_names)):
        raise JiraChecklistError("Managed checklist contains duplicate component rows")
    active = set(normalized)
    updated_rows: list[dict] = []
    marked_done: list[str] = []
    reappeared: list[str] = []
    existing_set = set(existing_names)
    for row, name in zip(rows, existing_names, strict=True):
        updated_row, history_note = _update_row(row, name in active, timestamp)
        updated_rows.append(updated_row)
        if history_note == "No longer in violation":
            marked_done.append(name)
        elif history_note and history_note.startswith("Reappeared in violation on "):
            reappeared.append(name)
    added = sorted(active - existing_set)
    for name in added:
        row, _note = _update_row(_component_row(name), True, timestamp, newly_added=True)
        updated_rows.append(row)
    document["content"][section_index + 1] = {
        **deepcopy(table),
        "content": [deepcopy(table["content"][0]), *updated_rows],
    }
    return {
        "description": document,
        "changed": document != _description_document(description),
        "added": added,
        "marked_done": marked_done,
        "reappeared": reappeared,
    }
