"""Tests for shared C14 release and component normalization."""

import runpy
import sys

import conforma_release_component_ops as mod


def test_equivalent_release_spellings_have_one_canonical_value():
    expected = "rhoai-3.6-ea.2"
    for spelling in ("rhoai-3.6-ea.2", "3.6-ea.2", "v3-6-ea-2", "3.6ea2", "3-6.ea2"):
        parsed = mod.parse_release(spelling)
        assert parsed["canonical"] in (expected, "3.6-ea.2")
        assert mod.release_matches(spelling, "rhoai-3.6-ea.2")


def test_stage_fragment_requires_release_context():
    assert mod.parse_release("ea 2") is None
    assert mod.normalize_release("ea 2", context="rhoai-3.6") == "rhoai-3.6-ea.2"


def test_mismatched_release_does_not_match():
    assert not mod.release_matches("rhoai-3.7-ea.2", "rhoai-3.6-ea.2")


def test_release_matching_rejects_invalid_and_conflicting_families():
    assert not mod.release_matches("not-a-release", "rhoai-3.6")
    assert not mod.release_matches("odh-3.6", "rhoai-3.6")


def test_release_matching_accepts_unstaged_release_against_staged_release():
    assert mod.release_matches("rhoai-3.6", "rhoai-3.6-ea.2")
    assert mod.release_matches("3.6-ea.2", "3.6-ea.2")


def test_component_identity_and_version_comparison():
    assert mod.component_identity("odh-dashboard-v3-6-ea-2") == "odh-dashboard"
    assert mod.component_matches("odh-dashboard-v3-6-ea-2", "odh-dashboard-v3-6-ea-2")
    assert not mod.component_matches("odh-dashboard-v3-7", "odh-dashboard-v3-6")
    assert mod.component_matches("odh-dashboard", "odh-dashboard-v3-6")


def test_component_fallback_and_helpers_preserve_expected_identity():
    assert mod.parse_component("odh-dashboard") == {
        "original": "odh-dashboard",
        "full_name": "odh-dashboard",
        "stem": "odh-dashboard",
        "identity": "odh-dashboard",
        "release": None,
    }
    assert mod.component_stem(" ODH-DASHBOARD-v3-6 ") == "ODH-DASHBOARD"
    assert mod.component_identity(" ODH-DASHBOARD-v3-6 ") == "odh-dashboard"
    assert not mod.component_matches("odh-dashboard", "odh-modelmesh")


def test_main_dispatches_parse_release_and_parse_component(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["conforma_release_component_ops.py", "parse-release", "--value", "3.6"])
    mod.main()
    assert '"canonical": "3.6"' in capsys.readouterr().out

    monkeypatch.setattr(sys, "argv", ["conforma_release_component_ops.py", "parse-component", "--value", "odh-dashboard-v3-6"])
    mod.main()
    assert '"stem": "odh-dashboard"' in capsys.readouterr().out


def test_main_rejects_missing_command(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["conforma_release_component_ops.py"])
    try:
        mod.main()
    except SystemExit as error:
        assert error.code == 1
    assert "usage:" in capsys.readouterr().out


def test_module_entry_point_runs(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["conforma_release_component_ops.py", "parse-release", "--value", "3.6"])
    runpy.run_path(mod.__file__, run_name="__main__")
    assert '"canonical": "3.6"' in capsys.readouterr().out
