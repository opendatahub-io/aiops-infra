"""Tests for component_alias_ops.py."""

from __future__ import annotations

import component_alias_ops as mod
import argparse
import json
import pytest
import runpy
import sys


class TestLoadAliases:
    def test_loads_groups_from_yaml(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text("alias_groups:\n  - names:\n      - comp-a\n      - comp-b\n    note: test\n")
        aliases = mod.load_aliases(f)
        assert "comp-a" in aliases
        assert "comp-b" in aliases
        assert aliases["comp-a"] == {"comp-a", "comp-b"}
        assert aliases["comp-b"] == {"comp-a", "comp-b"}

    def test_empty_file_returns_empty_dict(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text("")
        assert mod.load_aliases(f) == {}

    def test_missing_file_returns_empty_dict(self, tmp_path):
        assert mod.load_aliases(tmp_path / "nonexistent.yaml") == {}

    def test_single_name_group_ignored(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text("alias_groups:\n  - names:\n      - only-one\n    note: too few\n")
        assert mod.load_aliases(f) == {}

    def test_multiple_groups(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text("alias_groups:\n  - names: [a, b]\n    note: first\n  - names: [x, y, z]\n    note: second\n")
        aliases = mod.load_aliases(f)
        assert aliases["a"] == {"a", "b"}
        assert aliases["x"] == {"x", "y", "z"}
        assert aliases["z"] == {"x", "y", "z"}

    def test_invalid_top_level_shape_returns_empty_dict(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text("alias_groups: {}\n")
        assert mod.load_aliases(f) == {}

    def test_groups_without_names_or_with_one_name_are_ignored(self, tmp_path):
        f = tmp_path / "aliases.yaml"
        f.write_text(
            "alias_groups:\n"
            "  - {}\n"
            "  - names: null\n"
            "  - names: [only-one]\n"
            "  - names: [a, b]\n"
        )
        assert mod.load_aliases(f) == {"a": {"a", "b"}, "b": {"a", "b"}}


class TestExpandComponentSet:
    def test_expands_with_aliases(self):
        aliases = {"comp-a": {"comp-a", "comp-b"}, "comp-b": {"comp-a", "comp-b"}}
        result = mod.expand_component_set({"comp-a"}, aliases)
        assert result == {"comp-a", "comp-b"}

    def test_unknown_names_pass_through(self):
        aliases = {"comp-a": {"comp-a", "comp-b"}, "comp-b": {"comp-a", "comp-b"}}
        result = mod.expand_component_set({"unknown-comp"}, aliases)
        assert result == {"unknown-comp"}

    def test_empty_aliases_returns_original(self):
        result = mod.expand_component_set({"comp-a", "comp-b"}, {})
        assert result == {"comp-a", "comp-b"}

    def test_mixed_known_and_unknown(self):
        aliases = {"comp-a": {"comp-a", "comp-b"}, "comp-b": {"comp-a", "comp-b"}}
        result = mod.expand_component_set({"comp-a", "other"}, aliases)
        assert result == {"comp-a", "comp-b", "other"}

    def test_accepts_list_input(self):
        aliases = {"comp-a": {"comp-a", "comp-b"}, "comp-b": {"comp-a", "comp-b"}}
        result = mod.expand_component_set(["comp-a"], aliases)
        assert result == {"comp-a", "comp-b"}


class TestFindAliasMatch:
    def test_returns_none_for_direct_match(self):
        aliases = {"a": {"a", "b"}, "b": {"a", "b"}}
        assert mod.find_alias_match({"a", "b"}, "a", aliases) is None

    def test_returns_alias_when_candidate_not_in_requested(self):
        aliases = {"a": {"a", "b"}, "b": {"a", "b"}}
        result = mod.find_alias_match({"a"}, "b", aliases)
        assert result == "a"

    def test_returns_none_for_unknown_candidate(self):
        aliases = {"a": {"a", "b"}, "b": {"a", "b"}}
        assert mod.find_alias_match({"a"}, "unknown", aliases) is None

    def test_returns_none_with_empty_aliases(self):
        assert mod.find_alias_match({"a"}, "b", {}) is None

    def test_returns_none_when_alias_group_has_no_requested_overlap(self):
        aliases = {"a": {"a", "b"}, "b": {"a", "b"}}
        assert mod.find_alias_match({"unrelated"}, "b", aliases) is None


class TestMain:
    def test_expand_command_prints_expanded_json(self, tmp_path, capsys, monkeypatch):
        aliases_file = tmp_path / "aliases.yaml"
        aliases_file.write_text("alias_groups:\n  - names: [old, new]\n")
        monkeypatch.setattr(
            sys,
            "argv",
            ["component_alias_ops.py", "expand", "--components", " old,other ", "--aliases-file", str(aliases_file)],
        )

        assert mod.main() == 0
        output = json.loads(capsys.readouterr().out)
        assert output == {
            "original": ["old", "other"],
            "expanded": ["new", "old", "other"],
            "added": ["new"],
        }

    def test_list_command_deduplicates_alias_groups(self, tmp_path, capsys, monkeypatch):
        aliases_file = tmp_path / "aliases.yaml"
        aliases_file.write_text("alias_groups:\n  - names: [old, new]\n")
        monkeypatch.setattr(
            sys,
            "argv",
            ["component_alias_ops.py", "list", "--aliases-file", str(aliases_file)],
        )

        assert mod.main() == 0
        assert json.loads(capsys.readouterr().out) == {"alias_groups": [["new", "old"]]}

    def test_unrecognized_command_prints_help(self, capsys, monkeypatch):
        monkeypatch.setattr(
            mod.argparse.ArgumentParser,
            "parse_args",
            lambda _parser: argparse.Namespace(command="unknown"),
        )

        assert mod.main() == 1
        assert "usage:" in capsys.readouterr().out

    def test_module_entry_point_runs_main(self, tmp_path, capsys, monkeypatch):
        aliases_file = tmp_path / "aliases.yaml"
        aliases_file.write_text("alias_groups:\n  - names: [old, new]\n")
        monkeypatch.setattr(
            sys,
            "argv",
            ["component_alias_ops.py", "list", "--aliases-file", str(aliases_file)],
        )

        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(mod.__file__, run_name="__main__")
        assert exc_info.value.code == 0
        assert json.loads(capsys.readouterr().out) == {"alias_groups": [["new", "old"]]}
