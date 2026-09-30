"""Tests for the deterministic C14 Jira project-field mapping."""

import json
import runpy

import pytest

import conforma_jira_mapping_ops as mod


def _valid_project_config(**overrides):
    config = {
        "issue_types": [],
        "discovery_only": False,
        "target_version_fields": [],
        "fix_version_fields": [],
        "affected_version_fields": [],
        "component_fields": [],
        "closed_prior_context": {},
        "field_paths": {"summary": []},
        "jql": {"open": "project = X"},
    }
    config.update(overrides)
    return config


def _valid_mapping(**overrides):
    mapping = {"mapping_version": 1, "projects": {"X": _valid_project_config()}}
    mapping.update(overrides)
    return mapping


def test_repository_mapping_is_valid_and_contains_all_discovery_projects():
    mapping = mod.load_project_mapping()
    assert set(mapping["projects"]) == {"RHOAIENG", "RHAIENG", "RHAI", "AIPCC", "OCPEXCEPT", "PSX", "PRODSECRM"}
    assert mapping["projects"]["RHOAIENG"]["target_version_fields"] == ["customfield_10855"]
    assert mapping["projects"]["OCPEXCEPT"]["target_version_fields"] == []


def test_unknown_project_is_not_assumed_to_have_a_version_field():
    with pytest.raises(ValueError, match="No Jira field mapping"):
        mod.project_config("UNKNOWN")


def test_invalid_mapping_field_is_rejected(tmp_path):
    path = tmp_path / "mapping.yaml"
    path.write_text("mapping_version: 1\nprojects:\n  X:\n    issue_types: []\n")
    with pytest.raises(ValueError, match="missing fields"):
        mod.load_project_mapping(path)


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        ({"mapping_version": "1", "projects": {}}, "integer mapping_version"),
        ({"mapping_version": 1, "projects": []}, "non-empty projects mapping"),
        ({"mapping_version": 1, "projects": {}}, "non-empty projects mapping"),
        ({"mapping_version": 1, "projects": {"X": []}}, "must be a mapping"),
        (
            {"mapping_version": 1, "projects": {"X": _valid_project_config(field_paths=[]) }},
            "field_paths and jql must be mappings",
        ),
        (
            {"mapping_version": 1, "projects": {"X": _valid_project_config(jql=[]) }},
            "field_paths and jql must be mappings",
        ),
        (
            {"mapping_version": 1, "projects": {"X": _valid_project_config(field_paths={"summary": "not-a-list"})}},
            "field_paths values must be lists",
        ),
    ],
)
def test_mapping_contract_rejects_invalid_values(monkeypatch, mapping, message):
    monkeypatch.setattr(mod.yaml_ops, "load", lambda path: mapping)
    with pytest.raises(ValueError, match=message):
        mod.load_project_mapping("ignored.yaml")


def test_mapping_loader_returns_a_valid_custom_mapping(monkeypatch):
    mapping = _valid_mapping()
    monkeypatch.setattr(mod.yaml_ops, "load", lambda path: mapping)
    assert mod.load_project_mapping("custom.yaml") is mapping


def test_project_config_returns_a_known_custom_project(monkeypatch):
    mapping = _valid_mapping()
    monkeypatch.setattr(mod, "load_project_mapping", lambda path: mapping)
    assert mod.project_config("X", "custom.yaml") == mapping["projects"]["X"]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["mapping", "validate", "--path", "custom.yaml"], {"mapping_version": 1}),
        (["mapping", "project", "--project", "X", "--path", "custom.yaml"], {"name": "X"}),
    ],
)
def test_main_prints_requested_mapping(monkeypatch, capsys, arguments, expected):
    monkeypatch.setattr(mod, "load_project_mapping", lambda path: {"mapping_version": 1})
    monkeypatch.setattr(mod, "project_config", lambda project, path: {"name": project})
    monkeypatch.setattr("sys.argv", arguments)

    mod.main()

    assert json.loads(capsys.readouterr().out) == expected


def test_script_entrypoint_runs_main(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["conforma_jira_mapping_ops.py", "validate"])

    runpy.run_path(mod.__file__, run_name="__main__")

    assert json.loads(capsys.readouterr().out)["mapping_version"] == 1
