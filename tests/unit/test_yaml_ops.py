"""Tests for scripts/yaml_ops.py."""

from __future__ import annotations

import io
import json
import runpy

import pytest

import yaml_ops


class TestLoad:
    def test_valid_yaml(self, tmp_path):
        yaml_file = tmp_path / "config.yaml"
        yaml_file.write_text("name: test\nvalue: 42\n", encoding="utf-8")

        result = yaml_ops.load(yaml_file)

        assert result == {"name": "test", "value": 42}

    def test_missing_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            yaml_ops.load(tmp_path / "missing.yaml")

    def test_empty_document_returns_empty_mapping(self, tmp_path):
        yaml_file = tmp_path / "empty.yaml"
        yaml_file.write_text("", encoding="utf-8")

        assert yaml_ops.load(yaml_file) == {}

    @pytest.mark.parametrize("content, type_name", [("- item\n", "CommentedSeq"), ("value\n", "str")])
    def test_non_mapping_root_is_rejected(self, tmp_path, content, type_name):
        yaml_file = tmp_path / "invalid.yaml"
        yaml_file.write_text(content, encoding="utf-8")

        with pytest.raises(ValueError, match=f"got {type_name}"):
            yaml_ops.load(yaml_file)


class TestLoadMultiDoc:
    def test_multiple_docs(self, tmp_path):
        yaml_file = tmp_path / "multi.yaml"
        yaml_file.write_text(
            "---\nname: first\n---\nname: second\nvalue: 2\n",
            encoding="utf-8",
        )

        result = yaml_ops.load_multi_doc(yaml_file)

        assert result == [{"name": "first"}, {"name": "second", "value": 2}]

    def test_skips_empty_documents_and_converts_nested_lists(self, tmp_path):
        yaml_file = tmp_path / "multi.yaml"
        yaml_file.write_text("---\n---\nitems:\n  - name: one\n    values: [1, 2]\n", encoding="utf-8")

        assert yaml_ops.load_multi_doc(yaml_file) == [{"items": [{"name": "one", "values": [1, 2]}]}]

    def test_rejects_non_mapping_document(self, tmp_path):
        yaml_file = tmp_path / "multi.yaml"
        yaml_file.write_text("---\nname: valid\n---\n- invalid\n", encoding="utf-8")

        with pytest.raises(ValueError, match="got CommentedSeq"):
            yaml_ops.load_multi_doc(yaml_file)


class TestDump:
    def test_writes_correctly(self, tmp_path):
        out_file = tmp_path / "out.yaml"
        data = {"alpha": 1, "nested": {"beta": True}}

        result = yaml_ops.dump(data, out_file)

        assert result == {"path": str(out_file), "written": True}
        loaded = yaml_ops.load(out_file)
        assert loaded == data


class TestDumpPreservingComments:
    def test_merges_overlay_into_existing_file(self, tmp_path):
        yaml_file = tmp_path / "existing.yaml"
        yaml_file.write_text(
            "name: original\nsettings:\n  enabled: true\n",
            encoding="utf-8",
        )

        result = yaml_ops.dump_preserving_comments({"name": "updated", "extra": "new"}, yaml_file)

        assert result == {"path": str(yaml_file), "written": True}
        loaded = yaml_ops.load(yaml_file)
        assert loaded == {
            "name": "updated",
            "extra": "new",
            "settings": {"enabled": True},
        }

    def test_merges_nested_values_and_preserves_comments(self, tmp_path):
        yaml_file = tmp_path / "existing.yaml"
        yaml_file.write_text(
            "# retain this comment\nsettings:\n  # retain nested comment\n  enabled: true\n  retries: 1\n",
            encoding="utf-8",
        )

        yaml_ops.dump_preserving_comments(
            {"settings": {"enabled": False, "timeout": 30}},
            yaml_file,
        )

        output = yaml_file.read_text(encoding="utf-8")
        assert "retain this comment" in output
        assert "retain nested comment" in output
        assert yaml_ops.load(yaml_file) == {
            "settings": {"enabled": False, "retries": 1, "timeout": 30}
        }

    def test_empty_existing_file_is_treated_as_mapping(self, tmp_path):
        yaml_file = tmp_path / "empty.yaml"
        yaml_file.write_text("", encoding="utf-8")

        yaml_ops.dump_preserving_comments({"name": "created"}, yaml_file)

        assert yaml_ops.load(yaml_file) == {"name": "created"}

    def test_new_file_is_created(self, tmp_path):
        yaml_file = tmp_path / "nested" / "new.yaml"

        result = yaml_ops.dump_preserving_comments({"name": "created"}, yaml_file)

        assert result == {"path": str(yaml_file), "written": True}
        assert yaml_ops.load(yaml_file) == {"name": "created"}

    def test_non_mapping_existing_root_is_rejected(self, tmp_path):
        yaml_file = tmp_path / "scalar.yaml"
        yaml_file.write_text("- item\n", encoding="utf-8")

        with pytest.raises(ValueError, match="non-mapping root"):
            yaml_ops.dump_preserving_comments({"name": "value"}, yaml_file)


class TestMerge:
    def test_basic(self):
        base = {"a": 1, "b": 2}
        overlay = {"b": 3, "c": 4}

        result = yaml_ops.merge(base, overlay)

        assert result == {"a": 1, "b": 3, "c": 4}
        assert base == {"a": 1, "b": 2}

    def test_nested(self):
        base = {"config": {"retries": 1, "timeout": 30}}
        overlay = {"config": {"timeout": 60, "backoff": 2}}

        result = yaml_ops.merge(base, overlay)

        assert result == {"config": {"retries": 1, "timeout": 60, "backoff": 2}}

    def test_list_handling(self):
        base = {"items": [1, 2], "meta": {"tags": ["a"]}}
        overlay = {"items": [9], "meta": {"tags": ["b", "c"]}}

        result = yaml_ops.merge(base, overlay)

        assert result == {"items": [9], "meta": {"tags": ["b", "c"]}}

    def test_empty_overlay_returns_independent_copy(self):
        base = {"nested": {"value": 1}}

        result = yaml_ops.merge(base, {})
        result["nested"]["value"] = 2

        assert base == {"nested": {"value": 1}}

    def test_ruamel_merge_replaces_non_mapping_existing_value(self):
        replacement = yaml_ops._merge_into_ruamel(["old"], {"new": "value"})

        assert replacement == {"new": "value"}


class TestMain:
    def test_load_command_prints_json(self, tmp_path, monkeypatch, capsys):
        yaml_file = tmp_path / "input.yaml"
        yaml_file.write_text("name: test\n", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["yaml_ops", "load", "--path", str(yaml_file)])

        yaml_ops.main()

        assert json.loads(capsys.readouterr().out) == {"name": "test"}

    def test_dump_command_writes_json_object(self, tmp_path, monkeypatch, capsys):
        yaml_file = tmp_path / "output.yaml"
        monkeypatch.setattr("sys.argv", ["yaml_ops", "dump", "--path", str(yaml_file)])
        monkeypatch.setattr("sys.stdin", io.StringIO('{"name": "test"}'))

        yaml_ops.main()

        assert json.loads(capsys.readouterr().out) == {"path": str(yaml_file), "written": True}
        assert yaml_ops.load(yaml_file) == {"name": "test"}

    @pytest.mark.parametrize("stdin, error", [("[1]", "stdin JSON must be an object"), ("{", "Invalid JSON on stdin")])
    def test_dump_command_reports_invalid_input(self, tmp_path, monkeypatch, capsys, stdin, error):
        yaml_file = tmp_path / "output.yaml"
        monkeypatch.setattr("sys.argv", ["yaml_ops", "dump", "--path", str(yaml_file)])
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))

        yaml_ops.main()

        result = json.loads(capsys.readouterr().out)
        assert result["path"] == str(yaml_file)
        assert result["written"] is False
        assert error in result["error"]

    def test_merge_command_prints_merged_json(self, tmp_path, monkeypatch, capsys):
        base = tmp_path / "base.yaml"
        overlay = tmp_path / "overlay.yaml"
        base.write_text("nested:\n  first: 1\n", encoding="utf-8")
        overlay.write_text("nested:\n  second: 2\n", encoding="utf-8")
        monkeypatch.setattr(
            "sys.argv", ["yaml_ops", "merge", "--base", str(base), "--overlay", str(overlay)]
        )

        yaml_ops.main()

        assert json.loads(capsys.readouterr().out) == {"nested": {"first": 1, "second": 2}}

    def test_missing_command_prints_help_and_exits(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["yaml_ops"])

        with pytest.raises(SystemExit, match="1"):
            yaml_ops.main()

        assert "usage:" in capsys.readouterr().out

    def test_module_entry_point_invokes_main(self, tmp_path, monkeypatch, capsys):
        yaml_file = tmp_path / "input.yaml"
        yaml_file.write_text("name: entrypoint\n", encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["yaml_ops.py", "load", "--path", str(yaml_file)])

        runpy.run_path(yaml_ops.__file__, run_name="__main__")

        assert json.loads(capsys.readouterr().out) == {"name": "entrypoint"}
