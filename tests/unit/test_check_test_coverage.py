"""Tests for the repository test-owner hook."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_test_coverage as hook


def test_expected_test_file_uses_canonical_names():
    assert hook._expected_test_file("scripts/example.py") == "test_example.py"
    assert hook._expected_test_file("skills/conforma-demo/scripts/_setup_env.py") == "test_conforma_demo_setup_env.py"
    assert hook._expected_test_file("skills/conforma-demo/scripts/nested/tool.py") == "test_conforma_demo_nested_tool.py"


def test_setup_env_is_checkable():
    assert hook._is_checkable("skills/conforma-demo/scripts/_setup_env.py") is True
    assert hook._is_checkable("skills/conforma-demo/scripts/__init__.py") is False


def test_non_python_and_unrelated_paths_are_not_checkable():
    assert hook._is_checkable("skills/conforma-demo/SKILL.md") is False
    assert hook._is_checkable("docs/example.py") is False


def test_collected_test_files_extracts_owner_paths(monkeypatch):
    class Result:
        returncode = 0
        stdout = "tests/unit/test_example.py::test_one\n2 tests collected\n"
        stderr = ""

    monkeypatch.setattr(hook.subprocess, "run", lambda *args, **kwargs: Result())

    collected, error = hook._collected_test_files()

    assert error is None
    assert collected == {"tests/unit/test_example.py"}


def test_collected_test_files_reports_collection_failure(monkeypatch):
    class Result:
        returncode = 2
        stdout = ""
        stderr = "collection failed"

    monkeypatch.setattr(hook.subprocess, "run", lambda *args, **kwargs: Result())

    collected, error = hook._collected_test_files()

    assert collected == set()
    assert error == "collection failed"
