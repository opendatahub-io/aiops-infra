"""Tests for the ordinary Conforma Jira component checklist helpers."""

from __future__ import annotations

from copy import deepcopy

import pytest

import jira_checklist_ops as mod


def _table(description: dict) -> dict:
    heading_index = next(
        index
        for index, node in enumerate(description["content"])
        if "".join(mod._text_values(node)) == mod.CHECKLIST_HEADING
    )
    return description["content"][heading_index + 1]


def _row(description: dict, component: str) -> dict:
    return next(row for row in _table(description)["content"][1:] if mod._row_component(row) == component)


def _set_done(row: dict, done: bool) -> None:
    mod._task_item(row)["attrs"]["state"] = "DONE" if done else "TODO"


def _add_note(row: dict, note: str) -> None:
    row["content"][2]["content"].append(mod._paragraph(note))


class TestCreateDescription:
    def test_appends_sorted_native_checklist_and_preserves_existing_nodes(self):
        existing = {"type": "doc", "version": 1, "content": [mod._paragraph("Existing detail")], "attrs": {"x": 1}}

        result = mod.create_description(existing, ["component-b", "component-a", "component-a"])

        assert result["content"][0] == existing["content"][0]
        assert result["attrs"] == {"x": 1}
        assert "".join(mod._text_values(result["content"][-2])) == mod.CHECKLIST_HEADING
        table = result["content"][-1]
        assert tuple("".join(mod._text_values(cell)) for cell in table["content"][0]["content"]) == mod.COLUMN_HEADERS
        rows = table["content"][1:]
        assert [mod._row_component(row) for row in rows] == ["component-a", "component-b"]
        assert all(mod._task_item(row)["attrs"]["state"] == "TODO" for row in rows)
        assert all(not row["content"][2]["content"][0].get("content") for row in rows)
        local_ids = [mod._task_item(row)["attrs"]["localId"] for row in rows]
        assert len(set(local_ids)) == len(local_ids)

    def test_converts_legacy_string_and_preserves_lines(self):
        result = mod.create_description("First\n\nThird", ["component"])
        assert ["".join(mod._text_values(node)) for node in result["content"][:3]] == ["First", "", "Third"]

    @pytest.mark.parametrize("components", [[], [" ", "component"], [None]])
    def test_rejects_empty_or_invalid_components(self, components):
        with pytest.raises(mod.JiraChecklistError):
            mod.create_description(None, components)

    def test_rejects_components_argument_that_is_not_a_list(self):
        with pytest.raises(mod.JiraChecklistError, match="must be a list"):
            mod.create_description(None, "component")

    def test_rejects_a_description_that_already_has_a_checklist(self):
        description = mod.create_description("Existing", ["component"])
        with pytest.raises(mod.JiraChecklistError, match="already has one"):
            mod.create_description(description, ["component"])

    @pytest.mark.parametrize("description", [42, [], {"type": "paragraph", "content": []}, {"type": "doc"}])
    def test_rejects_malformed_description(self, description):
        with pytest.raises(mod.JiraChecklistError):
            mod.create_description(description, ["component"])


class TestReconcileDescription:
    def test_adds_checklist_to_legacy_description(self):
        result = mod.reconcile_description(
            "Existing detail\nOther detail", ["component-b", "component-a"], "2026-10-15T10:11:12Z"
        )
        assert result["changed"] is True
        assert result["added"] == ["component-a", "component-b"]
        assert result["marked_done"] == []
        assert result["reappeared"] == []
        assert [mod._row_component(row) for row in _table(result["description"])["content"][1:]] == [
            "component-a",
            "component-b",
        ]
        assert all(
            "".join(mod._text_values(row["content"][2])) == "" for row in _table(result["description"])["content"][1:]
        )

    def test_preserves_done_and_owner_notes_for_unchanged_component(self):
        description = mod.create_description("Existing", ["component"])
        row = _row(description, "component")
        _set_done(row, True)
        _add_note(row, "Owner note")

        result = mod.reconcile_description(description, ["component"], "2026-10-15T10:11:12Z")

        assert result["changed"] is False
        assert result["description"] == description
        assert mod._task_item(_row(result["description"], "component"))["attrs"]["state"] == "DONE"
        assert "Owner note" in "".join(mod._text_values(_row(result["description"], "component")["content"][2]))

    def test_adds_new_component_with_date_note(self):
        description = mod.create_description("Existing", ["component-a"])

        result = mod.reconcile_description(description, ["component-a", "component-b"], "2026-10-15T10:11:12Z")

        new_row = _row(result["description"], "component-b")
        assert result["added"] == ["component-b"]
        assert "added by AI skill on 2026-10-15" in "".join(mod._text_values(new_row["content"][2]))
        assert mod._task_item(new_row)["attrs"]["state"] == "TODO"

    def test_marks_missing_component_done_and_strikes_through_once(self):
        description = mod.create_description("Existing", ["active", "removed"])

        first = mod.reconcile_description(description, ["active"], "2026-10-15T10:11:12Z")
        removed_row = _row(first["description"], "removed")
        assert first["marked_done"] == ["removed"]
        assert mod._task_item(removed_row)["attrs"]["state"] == "DONE"
        assert mod._has_strikethrough(removed_row["content"][0])
        assert "No longer in violation" in "".join(mod._text_values(removed_row["content"][2]))

        second = mod.reconcile_description(first["description"], ["active"], "2026-10-15T10:11:12Z")
        assert second["changed"] is False
        assert second["marked_done"] == []

    def test_reappearance_resets_done_and_appends_timestamp(self):
        description = mod.create_description("Existing", ["component"])
        inactive = mod.reconcile_description(description, [], "2026-10-15T10:11:12Z")["description"]
        _set_done(_row(inactive, "component"), True)

        result = mod.reconcile_description(inactive, ["component"], "2026-10-16T11:12:13Z")

        row = _row(result["description"], "component")
        assert result["reappeared"] == ["component"]
        assert not mod._has_strikethrough(row["content"][0])
        assert mod._task_item(row)["attrs"]["state"] == "TODO"
        note_text = "".join(mod._text_values(row["content"][2]))
        assert "No longer in violation" in note_text
        assert "Reappeared in violation on 2026-10-16T11:12:13Z" in note_text

    def test_empty_active_set_marks_all_rows_done_but_keeps_history(self):
        description = mod.create_description("Existing", ["component-a", "component-b"])
        result = mod.reconcile_description(description, [], "2026-10-15T10:11:12Z")
        rows = _table(result["description"])["content"][1:]
        assert result["marked_done"] == ["component-a", "component-b"]
        assert [mod._row_component(row) for row in rows] == ["component-a", "component-b"]
        assert all(mod._task_item(row)["attrs"]["state"] == "DONE" for row in rows)

    def test_empty_active_set_without_managed_table_is_a_noop(self):
        result = mod.reconcile_description("Existing", [], "2026-10-15T10:11:12Z")
        assert result["changed"] is False
        assert result["description"]["content"] == [mod._paragraph("Existing")]

    def test_preserves_nodes_after_managed_section(self):
        description = mod.create_description("Existing", ["component"])
        description["content"].append(mod._paragraph("Unmanaged trailing note"))
        result = mod.reconcile_description(description, ["component", "new"], "2026-10-15T10:11:12Z")
        assert result["description"]["content"][-1] == description["content"][-1]

    @pytest.mark.parametrize(
        "description,components,timestamp,match",
        [
            (None, ["x"], "bad", "timestamp must use"),
            (None, ["x"], "2026-02-30T10:11:12Z", "not a valid UTC"),
            (None, [None], "2026-10-15T10:11:12Z", "non-empty strings"),
            ({"type": "doc", "content": "bad"}, ["x"], "2026-10-15T10:11:12Z", "malformed"),
        ],
    )
    def test_rejects_invalid_inputs(self, description, components, timestamp, match):
        with pytest.raises(mod.JiraChecklistError, match=match):
            mod.reconcile_description(description, components, timestamp)

    def test_rejects_duplicate_headings_and_unmarked_checklist_table(self):
        duplicate = mod.create_description("Existing", ["component"])
        duplicate["content"].insert(0, mod._paragraph(mod.CHECKLIST_HEADING))
        with pytest.raises(mod.JiraChecklistError, match="multiple managed"):
            mod.reconcile_description(duplicate, ["component"], "2026-10-15T10:11:12Z")

        unmarked = mod.create_description("Existing", ["component"])
        unmarked["content"] = [unmarked["content"][0], unmarked["content"][-1]]
        with pytest.raises(mod.JiraChecklistError, match="unmarked checklist"):
            mod.reconcile_description(unmarked, ["component"], "2026-10-15T10:11:12Z")

    @pytest.mark.parametrize(
        "corruption,match",
        [
            ("missing-table", "no following table"),
            ("wrong-node", "not followed by a table"),
            ("wrong-header", "expected Component"),
        ],
    )
    def test_rejects_malformed_managed_section(self, corruption, match):
        description = mod.create_description("Existing", ["component"])
        if corruption == "missing-table":
            description["content"].pop()
        elif corruption == "wrong-node":
            description["content"][-1] = mod._paragraph("not a table")
        else:
            description["content"][-1]["content"][0]["content"][0] = mod._paragraph_cell("Wrong", header=True)
        with pytest.raises(mod.JiraChecklistError, match=match):
            mod.reconcile_description(description, ["component"], "2026-10-15T10:11:12Z")

    @pytest.mark.parametrize(
        "corruption,match",
        [
            ("duplicate-row", "duplicate component"),
            ("bad-row", "three cells"),
            ("bad-task-list", "one native task list"),
            ("bad-task-state", "state must be"),
        ],
    )
    def test_rejects_malformed_rows(self, corruption, match):
        description = mod.create_description("Existing", ["component"])
        table = _table(description)
        if corruption == "duplicate-row":
            table["content"].append(deepcopy(table["content"][1]))
        elif corruption == "bad-row":
            table["content"][1]["content"].pop()
        elif corruption == "bad-task-list":
            table["content"][1]["content"][1]["content"] = []
        else:
            mod._task_item(table["content"][1])["attrs"]["state"] = "UNKNOWN"
        with pytest.raises(mod.JiraChecklistError, match=match):
            mod.reconcile_description(description, ["component"], "2026-10-15T10:11:12Z")


class TestPrivateHelpers:
    def test_text_and_mark_helpers(self):
        paragraph = mod._paragraph("one\ntwo")
        assert [node["type"] for node in paragraph["content"]] == ["text", "hardBreak", "text"]
        assert mod._text_values([paragraph, "ignored"]) == ["one", "two"]
        assert mod._has_strikethrough(mod._component_nodes("component", True)) is True
        assert mod._has_strikethrough({"type": "paragraph", "content": []}) is False
        assert mod._has_strikethrough("not an ADF node") is False
        preserved = {"type": "text", "text": "value", "marks": [{"type": "strong"}]}
        assert mod._set_strikethrough(preserved, True)["marks"] == [
            {"type": "strong"},
            {"type": "strikeThrough"},
        ]
        assert mod._set_strikethrough(mod._set_strikethrough(preserved, True), False) == preserved
        assert mod._set_strikethrough(None, False) is None

    def test_append_note_preserves_cell_and_avoids_duplicate(self):
        cell = mod._paragraph_cell("prior")
        appended = mod._append_note(cell, "history")
        assert "prior" in "".join(mod._text_values(appended))
        assert "history" in "".join(mod._text_values(appended))
        assert mod._append_note(appended, "history") == appended
        assert mod._append_note({"type": "tableCell", "content": []}, "first") == {
            "type": "tableCell",
            "content": [mod._paragraph("first")],
        }

    def test_locate_returns_none_without_managed_section(self):
        assert mod._locate_managed_table({"content": [mod._paragraph("Other")]}) == (None, None)
        assert mod._locate_managed_table({"content": [{"type": "table", "content": []}]}) == (None, None)

    @pytest.mark.parametrize(
        "table,match",
        [
            ({"type": "table", "content": []}, "no header row"),
            ({"type": "table", "content": [{"type": "tableRow", "content": []}]}, "three columns"),
        ],
    )
    def test_rejects_malformed_table_headers(self, table, match):
        description = {"type": "doc", "version": 1, "content": [mod._paragraph(mod.CHECKLIST_HEADING), table]}
        with pytest.raises(mod.JiraChecklistError, match=match):
            mod.reconcile_description(description, ["component"], "2026-10-15T10:11:12Z")

    def test_task_and_component_readers_reject_bad_content(self):
        with pytest.raises(mod.JiraChecklistError, match="expected a table row"):
            mod._row_component({"type": "paragraph"})
        with pytest.raises(mod.JiraChecklistError, match="no name"):
            mod._row_component(
                {"type": "tableRow", "content": [mod._paragraph_cell(""), mod._task_cell("x"), mod._paragraph_cell("")]}
            )
        with pytest.raises(mod.JiraChecklistError, match="one task item"):
            mod._task_item(
                {"content": [mod._paragraph_cell("x"), {"content": [{"type": "taskList", "content": []}]}, {}]}
            )
        with pytest.raises(mod.JiraChecklistError, match="one native task list"):
            mod._task_item({"content": [mod._paragraph_cell("x"), {"content": []}, {}]})
        with pytest.raises(mod.JiraChecklistError, match="state must be"):
            mod._task_item(
                {
                    "content": [
                        mod._paragraph_cell("x"),
                        {"content": [{"type": "taskList", "content": [{"type": "taskItem", "attrs": None}]}]},
                        {},
                    ]
                }
            )
        with pytest.raises(mod.JiraChecklistError, match="Notes cell has no content list"):
            mod._append_note({"type": "tableCell", "content": None}, "history")
