"""Unit tests for the dynamic Conforma coverage gate."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_script_coverage as gate


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _report(path: str, *, covered: int = 100, statements: int = 100, covered_branches: int = 100, branches: int = 100) -> dict:
    return {"files": {path: {"summary": {"covered_lines": covered, "num_statements": statements, "covered_branches": covered_branches, "num_branches": branches}, "executed_lines": list(range(1, covered + 1))}}}


def test_expected_owner_paths_cover_root_skill_setup_and_nested_files(tmp_path):
    assert gate.expected_test_file("scripts/example.py", tmp_path) == tmp_path / "tests/unit/test_example.py"
    assert gate.expected_test_file("skills/conforma-demo/scripts/_setup_env.py", tmp_path) == tmp_path / "tests/unit/test_conforma_demo_setup_env.py"
    assert gate.expected_test_file("skills/conforma-demo/scripts/nested/tool.py", tmp_path) == tmp_path / "tests/unit/test_conforma_demo_nested_tool.py"


def test_discover_targets_finds_skill_scripts_and_transitive_root_imports(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run `scripts/entry.py`\n")
    _write(tmp_path / "skills/conforma-demo/scripts/entry.py", "import helper\n")
    _write(tmp_path / "scripts/helper.py", "VALUE = 1\n")
    _write(tmp_path / "skills/conforma-demo/scripts/_setup_env.py", "VALUE = 2\n")

    targets, errors = gate.discover_targets(tmp_path)

    assert errors == []
    assert [path.relative_to(tmp_path).as_posix() for path in targets] == [
        "scripts/helper.py",
        "skills/conforma-demo/scripts/_setup_env.py",
        "skills/conforma-demo/scripts/entry.py",
    ]


def test_discovery_ignores_historical_documents_and_reports_missing_literal_scripts(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/missing.py\n")
    _write(tmp_path / "skills/conforma-demo/todo/old.md", "run scripts/ignored.py\n")
    _write(tmp_path / "skills/conforma-demo/scripts/entry.py", "VALUE = 1\n")

    targets, errors = gate.discover_targets(tmp_path)

    assert [path.relative_to(tmp_path).as_posix() for path in targets] == ["skills/conforma-demo/scripts/entry.py"]
    assert errors[0].expression == "scripts/missing.py"


def test_discovery_rejects_unresolved_relative_import_and_dynamic_local_dispatch(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/entry.py\n")
    _write(
        tmp_path / "skills/conforma-demo/scripts/entry.py",
        "from .missing import value\nimport subprocess\nsubprocess.run(['scripts/helper.py', script_path])\n",
    )
    _write(tmp_path / "scripts/helper.py", "VALUE = 1\n")

    _targets, errors = gate.discover_targets(tmp_path)

    messages = "\n".join(error.message for error in errors)
    assert "local import could not be resolved" in messages
    assert "dynamic local dispatch is not supported" in messages


def test_discovery_accepts_resolved_relative_import(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/entry.py\n")
    _write(
        tmp_path / "skills/conforma-demo/scripts/entry.py",
        "from .helper import value\nRESULT = value\n",
    )
    _write(tmp_path / "skills/conforma-demo/scripts/helper.py", "value = 1\n")

    _targets, errors = gate.discover_targets(tmp_path)

    assert errors == []


def test_discovery_rejects_dynamic_dispatch_through_local_path_variable(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/entry.py\n")
    _write(
        tmp_path / "skills/conforma-demo/scripts/entry.py",
        "import subprocess\nscript_path = 'scripts/helper.py'\nsubprocess.run([script_path])\n",
    )
    _write(tmp_path / "scripts/helper.py", "VALUE = 1\n")

    _targets, errors = gate.discover_targets(tmp_path)

    assert any("dynamic local dispatch is not supported" in error.message for error in errors)


def test_discovery_rejects_repository_escaping_symlink(tmp_path):
    outside = tmp_path.parent / "outside-script.py"
    outside.write_text("VALUE = 1\n", encoding="utf-8")
    link = tmp_path / "skills/conforma-demo/scripts/linked.py"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are unavailable")
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/linked.py\n")

    _targets, errors = gate.discover_targets(tmp_path)

    assert any("escapes repository" in error.message for error in errors)


def test_callable_records_exclude_docstrings_and_record_nested_callables(tmp_path):
    source = tmp_path / "skills/conforma-demo/scripts/example.py"
    _write(source, 'class Worker:\n    """Docs."""\n    @property\n    def value(self):\n        return 1\n\ndef outer():\n    def inner():\n        return 2\n    return inner()\n')

    records = gate.callable_records(source, tmp_path)

    assert [(record.qualified_name, record.kind) for record in records] == [
        ("Worker.value", "property"),
        ("outer", "function"),
        ("outer.inner", "function"),
    ]
    assert records[0].body_lines == (5,)
    assert records[2].body_lines == (9,)


def test_callable_records_mark_empty_and_stub_bodies(tmp_path):
    source = tmp_path / "example.py"
    _write(source, "def empty():\n    pass\n\ndef stub():\n    ...\n")

    records = gate.callable_records(source, tmp_path)

    assert [record.exclusion_reason for record in records] == ["structurally_empty_or_stub", "structurally_empty_or_stub"]


def test_check_targets_uses_exact_paths_and_zero_branch_not_applicable(tmp_path):
    owner = tmp_path / "tests/unit/test_example.py"
    _write(owner, "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")
    report = _report("/different/repository/scripts/example.py", branches=0, covered_branches=0)

    result = gate.check_targets(report, ["scripts/example.py"], 99.0, tmp_path)[0]

    assert result["status"] == "FAIL"
    assert result["error"] == "missing_coverage_entry"
    report = _report("scripts/example.py", branches=0, covered_branches=0)
    result = gate.check_targets(report, ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["status"] == "PASS"
    assert result["branch_status"] == "not_applicable"


def test_check_targets_applies_exact_threshold_without_rounding(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")
    result = gate.check_targets(_report("scripts/example.py", covered=9899, statements=10000), ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["status"] == "FAIL"
    result = gate.check_targets(_report("scripts/example.py", covered=99, statements=100, branches=0, covered_branches=0), ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["status"] == "PASS"


def test_check_targets_requires_well_formed_callable_data_and_99_percent_callable_ratio(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "def one():\n    return 1\n\ndef two():\n    return 2\n")
    report = _report("scripts/example.py", branches=0, covered_branches=0)
    report["files"]["scripts/example.py"]["executed_lines"] = [1, 2]
    result = gate.check_targets(report, ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["status"] == "FAIL"
    assert result["callable_pct"] == 50.0

    report["files"]["scripts/example.py"]["executed_lines"] = None
    result = gate.check_targets(report, ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["error"] == "callable_analysis_failed:executed_lines must be a list of integers"


def test_format_report_is_deterministic():
    text = gate.format_report([{"target": "scripts/example.py", "line_pct": 99.0, "branch_pct": None, "branch_status": "not_applicable", "status": "PASS"}], 99.0)
    assert "scripts/example.py: line=99.00% branch=not_applicable PASS" in text
