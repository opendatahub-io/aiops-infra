"""Unit tests for the dynamic Conforma coverage gate."""

from __future__ import annotations

import ast
import runpy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_script_coverage as gate


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _report(
    path: str, *, covered: int = 100, statements: int = 100, covered_branches: int = 100, branches: int = 100
) -> dict:
    return {
        "files": {
            path: {
                "summary": {
                    "covered_lines": covered,
                    "num_statements": statements,
                    "covered_branches": covered_branches,
                    "num_branches": branches,
                },
                "executed_lines": list(range(1, covered + 1)),
            }
        }
    }


def test_expected_owner_paths_cover_root_skill_setup_and_nested_files(tmp_path):
    assert gate.expected_test_file("scripts/example.py", tmp_path) == tmp_path / "tests/unit/test_example.py"
    assert (
        gate.expected_test_file("skills/conforma-demo/scripts/_setup_env.py", tmp_path)
        == tmp_path / "tests/unit/test_conforma_demo_setup_env.py"
    )
    assert (
        gate.expected_test_file("skills/conforma-demo/scripts/nested/tool.py", tmp_path)
        == tmp_path / "tests/unit/test_conforma_demo_nested_tool.py"
    )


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


def test_discovery_adds_module_literal_from_live_document_to_pending_targets(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run python3 -m helper_module\n")
    _write(tmp_path / "skills/conforma-demo/scripts/entry.py", "VALUE = 1\n")
    _write(tmp_path / "scripts/helper_module.py", "VALUE = 2\n")

    targets, errors = gate.discover_targets(tmp_path)

    assert errors == []
    assert "scripts/helper_module.py" in [path.relative_to(tmp_path).as_posix() for path in targets]


def test_call_name_returns_empty_when_ast_unparse_fails(monkeypatch):
    monkeypatch.setattr(gate.ast, "unparse", lambda _node: (_ for _ in ()).throw(AttributeError("unsupported")))

    assert gate._call_name(gate.ast.Call(func=gate.ast.Name(id="call"))) == ""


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


def test_discover_skill_scripts_skips_skill_without_directory_scripts(tmp_path):
    skill = tmp_path / "skills/conforma-demo"
    skill.mkdir(parents=True)
    (skill / "scripts").write_text("not a directory", encoding="utf-8")

    assert gate.discover_skill_scripts(tmp_path) == []


def test_live_documents_ignores_unclassified_markdown(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/example.py\n")
    _write(tmp_path / "skills/conforma-demo/notes.md", "not a live document\n")
    _write(tmp_path / "skills/conforma-demo/scripts/example.py", "VALUE = 1\n")

    documents = list(gate._live_documents(tmp_path))

    assert documents == [tmp_path / "skills/conforma-demo/SKILL.md"]


def test_module_index_handles_init_and_unrelated_python_files(tmp_path):
    _write(tmp_path / "scripts/__init__.py", "VALUE = 1\n")
    _write(tmp_path / "scripts/helper.py", "VALUE = 2\n")
    _write(tmp_path / "skills/conforma-demo/scripts/tool.py", "VALUE = 3\n")
    _write(tmp_path / "docs/example.py", "VALUE = 4\n")

    index = gate._module_index(tmp_path)

    assert "" in index
    assert index["helper"] == [tmp_path / "scripts/helper.py"]
    assert index["tool"] == [tmp_path / "skills/conforma-demo/scripts/tool.py"]


def test_literal_script_paths_and_call_name_cover_non_local_and_unparseable_values(tmp_path):
    tree = ast.parse("value = 'not-a-script.txt'\npath = 'scripts/helper.py'\n")

    found = gate._literal_script_paths(tree, tmp_path / "source.py", tmp_path)

    assert found == [(tmp_path / "scripts/helper.py", 2, "scripts/helper.py")]
    assert gate._call_name(ast.Call(func=ast.AST(), args=[], keywords=[])) == ""


def test_dynamic_dispatch_rejects_dynamic_exec_and_accepts_static_local_commands(tmp_path):
    source = tmp_path / "skills/conforma-demo/scripts/example.py"
    _write(
        source,
        "import subprocess\n"
        "import runpy\n"
        "exec(script)\n"
        "eval()\n"
        "runpy.run_path('scripts/helper.py')\n"
        "subprocess.run(['scripts/helper.py'])\n"
        "subprocess.run()\n"
        "other()\n",
    )
    tree = ast.parse(source.read_text(encoding="utf-8"))

    errors = gate._dynamic_dispatch_errors(tree, source, tmp_path)

    assert [(error.expression, error.message) for error in errors] == [
        ("exec", "dynamic local dispatch is not supported"),
        ("eval", "dynamic local dispatch is not supported"),
    ]


def test_python_dependencies_reports_source_and_literal_path_errors(tmp_path):
    missing = tmp_path / "skills/conforma-demo/scripts/missing.py"
    dependencies, errors = gate._python_dependencies(missing, tmp_path, {})
    assert dependencies == []
    assert errors[0].expression == "<source>"

    invalid = tmp_path / "skills/conforma-demo/scripts/invalid.py"
    _write(invalid, "def broken(:\n")
    dependencies, errors = gate._python_dependencies(invalid, tmp_path, {})
    assert dependencies == []
    assert errors[0].expression == "<source>"


def test_python_dependencies_handles_init_imports_nested_relative_imports_and_literals(tmp_path):
    package = tmp_path / "skills/conforma-demo/scripts/package"
    source = package / "__init__.py"
    helper = package / "helper.py"
    _write(helper, "value = 1\n")
    _write(
        source,
        "from json import loads\nfrom ..helper import value\nscript = 'scripts/does-not-exist.py'\n",
    )

    dependencies, errors = gate._python_dependencies(source, tmp_path, {"helper": [helper]})

    assert dependencies == [helper]
    assert [error.expression for error in errors] == ["scripts/does-not-exist.py"]


def test_python_dependencies_rejects_literal_path_resolved_outside_repository(tmp_path):
    outside = tmp_path.parent / "outside-script.py"
    outside.write_text("VALUE = 1\n", encoding="utf-8")
    linked = tmp_path / "skills/linked.py"
    linked.parent.mkdir(parents=True)
    try:
        linked.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are unavailable")
    source = tmp_path / "skills/conforma-demo/scripts/example.py"
    _write(source, "script = 'skills/linked.py'\n")

    _dependencies, errors = gate._python_dependencies(source, tmp_path, {})

    assert errors[0].message == "local path escapes repository"


def test_discover_targets_reports_document_read_error_and_adds_path_and_module_dependencies(tmp_path, monkeypatch):
    document = tmp_path / "skills/conforma-demo/SKILL.md"
    _write(document, "run scripts/helper.py\nrun python3 -m helper\n")
    _write(tmp_path / "skills/conforma-demo/scripts/example.py", "VALUE = 1\n")
    helper = tmp_path / "scripts/helper.py"
    _write(helper, "VALUE = 2\n")

    original_read_text = Path.read_text

    def read_text(path, *args, **kwargs):
        if path == document:
            raise OSError("cannot read document")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    targets, errors = gate.discover_targets(tmp_path)

    assert [path.relative_to(tmp_path).as_posix() for path in targets] == [
        "skills/conforma-demo/scripts/example.py",
    ]
    assert errors[0].message == "cannot read document"


def test_discover_targets_adds_document_path_and_module_candidates(tmp_path):
    _write(tmp_path / "skills/conforma-demo/SKILL.md", "run scripts/helper.py\nrun python3 -m helper\n")
    _write(tmp_path / "skills/conforma-demo/scripts/example.py", "VALUE = 1\n")
    _write(tmp_path / "scripts/helper.py", "VALUE = 2\n")

    targets, errors = gate.discover_targets(tmp_path)

    assert errors == []
    assert [path.relative_to(tmp_path).as_posix() for path in targets] == [
        "scripts/helper.py",
        "skills/conforma-demo/scripts/example.py",
    ]


def test_callable_records_exclude_docstrings_and_record_nested_callables(tmp_path):
    source = tmp_path / "skills/conforma-demo/scripts/example.py"
    _write(
        source,
        'class Worker:\n    """Docs."""\n    @property\n    def value(self):\n        return 1\n\ndef outer():\n    def inner():\n        return 2\n    return inner()\n',
    )

    records = gate.callable_records(source, tmp_path)

    assert [(record.qualified_name, record.kind) for record in records] == [
        ("Worker.value", "property"),
        ("outer", "function"),
        ("outer.inner", "function"),
    ]
    assert records[0].body_lines == (5,)
    assert records[2].body_lines == (9,)


def test_callable_records_remove_function_docstrings(tmp_path):
    source = tmp_path / "skills/conforma-demo/scripts/example.py"
    _write(source, 'def documented():\n    """Docs."""\n    return 1\n')

    records = gate.callable_records(source, tmp_path)

    assert records[0].body_lines == (3,)


def test_callable_records_mark_empty_and_stub_bodies(tmp_path):
    source = tmp_path / "example.py"
    _write(source, "def empty():\n    pass\n\ndef stub():\n    ...\n")

    records = gate.callable_records(source, tmp_path)

    assert [record.exclusion_reason for record in records] == [
        "structurally_empty_or_stub",
        "structurally_empty_or_stub",
    ]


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


def test_check_targets_reports_missing_owner_and_malformed_summary(tmp_path):
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")
    missing_owner = gate.check_targets(
        _report("scripts/example.py"),
        ["scripts/example.py"],
        99.0,
        tmp_path,
    )[0]
    assert missing_owner["error"] == "missing_test_owner"

    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    malformed = _report("scripts/example.py")
    malformed["files"]["scripts/example.py"]["summary"]["covered_lines"] = 101
    result = gate.check_targets(malformed, ["scripts/example.py"], 99.0, tmp_path)[0]
    assert result["error"] == "malformed_summary:coverage counts are outside valid bounds"


def test_check_targets_applies_exact_threshold_without_rounding(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")
    result = gate.check_targets(
        _report("scripts/example.py", covered=9899, statements=10000), ["scripts/example.py"], 99.0, tmp_path
    )[0]
    assert result["status"] == "FAIL"
    result = gate.check_targets(
        _report("scripts/example.py", covered=99, statements=100, branches=0, covered_branches=0),
        ["scripts/example.py"],
        99.0,
        tmp_path,
    )[0]
    assert result["status"] == "PASS"


def test_check_targets_strict_mode_requires_line_and_branch_ratios_above_threshold(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")

    exact = gate.check_targets(
        _report("scripts/example.py", covered=99, statements=100, covered_branches=99, branches=100),
        ["scripts/example.py"],
        99.0,
        tmp_path,
        strict=True,
    )[0]
    assert exact["status"] == "FAIL"

    above = gate.check_targets(
        _report("scripts/example.py", covered=100, statements=100, covered_branches=100, branches=100),
        ["scripts/example.py"],
        99.0,
        tmp_path,
        strict=True,
    )[0]
    assert above["status"] == "PASS"


def test_check_targets_strict_mode_requires_callable_ratio_above_threshold(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "def one():\n    return 1\n\ndef two():\n    return 2\n")
    report = _report("scripts/example.py", branches=0, covered_branches=0)
    report["files"]["scripts/example.py"]["executed_lines"] = [2]

    inclusive = gate.check_targets(report, ["scripts/example.py"], 50.0, tmp_path)[0]
    assert inclusive["status"] == "PASS"

    exact = gate.check_targets(report, ["scripts/example.py"], 50.0, tmp_path, strict=True)[0]
    assert exact["status"] == "FAIL"
    assert exact["callable_pct"] == 50.0

    report["files"]["scripts/example.py"]["executed_lines"] = [2, 5]
    above = gate.check_targets(report, ["scripts/example.py"], 50.0, tmp_path, strict=True)[0]
    assert above["status"] == "PASS"
    assert above["callable_pct"] == 100.0


def test_check_targets_strict_mode_keeps_zero_branches_not_applicable(tmp_path):
    _write(tmp_path / "tests/unit/test_example.py", "def test_example(): pass\n")
    _write(tmp_path / "scripts/example.py", "VALUE = 1\n")
    result = gate.check_targets(
        _report("scripts/example.py", branches=0, covered_branches=0),
        ["scripts/example.py"],
        99.0,
        tmp_path,
        strict=True,
    )[0]

    assert result["status"] == "PASS"
    assert result["branch_status"] == "not_applicable"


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
    text = gate.format_report(
        [
            {
                "target": "scripts/example.py",
                "line_pct": 99.0,
                "branch_pct": None,
                "branch_status": "not_applicable",
                "status": "PASS",
            }
        ],
        99.0,
    )
    assert "scripts/example.py: line=99.00% branch=not_applicable callable=not_applicable PASS" in text


def test_format_report_identifies_strict_threshold_and_callable_coverage():
    text = gate.format_report(
        [
            {
                "target": "scripts/example.py",
                "line_pct": 100.0,
                "branch_pct": None,
                "branch_status": "not_applicable",
                "callable_pct": 100.0,
                "status": "PASS",
            }
        ],
        99.0,
        strict=True,
    )

    assert text == (
        "Per-script coverage gate (line, branch, and callable threshold: > 99.0%)\n\n"
        "scripts/example.py: line=100.00% branch=not_applicable callable=100.00% PASS\n"
    )


def test_format_report_renders_missing_metrics_and_errors():
    text = gate.format_report(
        [
            {
                "target": "scripts/example.py",
                "line_pct": None,
                "branch_pct": None,
                "branch_status": "measured",
                "status": "FAIL",
                "error": "missing_coverage_entry",
            }
        ],
        99.0,
    )

    assert text.endswith(
        "scripts/example.py: line=missing branch=missing callable=not_applicable FAIL (missing_coverage_entry)\n"
    )


def test_run_coverage_returns_success_and_reports_subprocess_failure(monkeypatch, tmp_path, capsys):
    calls = []

    class Result:
        def __init__(self, returncode, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return Result(0)

    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    assert gate.run_coverage(tmp_path / ".coverage") == 0
    assert calls[0][0][-3:] == ["pytest", "tests/unit", "-q"]

    monkeypatch.setattr(
        gate.subprocess, "run", lambda *_args, **_kwargs: Result(1, "pytest output\n", "pytest error\n")
    )
    assert gate.run_coverage(tmp_path / ".coverage") == 1
    assert capsys.readouterr().err == "pytest output\npytest error\n"


def test_main_propagates_strict_mode_to_check_and_report(monkeypatch, capsys):
    captured = {}

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_subprocess_run(command, **_kwargs):
        report_path = Path(command[command.index("-o") + 1])
        report_path.write_text('{"files": {}}', encoding="utf-8")
        return Result()

    def fake_check_targets(_report, _targets, _minimum, repo_root=gate.REPO_ROOT, *, strict=False):
        captured["check_strict"] = strict
        captured["repo_root"] = repo_root
        return [{"status": "PASS"}]

    def fake_format_report(_results, _minimum, *, strict=False):
        captured["format_strict"] = strict
        return "deterministic report\n"

    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py", "--strict"])
    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], []))
    monkeypatch.setattr(gate, "run_coverage", lambda _data_file: 0)
    monkeypatch.setattr(gate.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(gate, "check_targets", fake_check_targets)
    monkeypatch.setattr(gate, "format_report", fake_format_report)

    assert gate.main() == 0
    assert captured == {"check_strict": True, "format_strict": True, "repo_root": gate.REPO_ROOT}
    assert capsys.readouterr().out == "deterministic report\n"


def test_main_creates_missing_temporary_root(monkeypatch, tmp_path, capsys):
    repo_root = tmp_path / "repository"
    repo_root.mkdir()
    assert not (repo_root / "tmp").exists()

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_subprocess_run(command, **_kwargs):
        report_path = Path(command[command.index("-o") + 1])
        report_path.write_text('{"files": {}}', encoding="utf-8")
        return Result()

    monkeypatch.setattr(gate, "REPO_ROOT", repo_root)
    monkeypatch.setattr(gate, "_relative", lambda path: path.relative_to(repo_root).as_posix())
    monkeypatch.setattr(gate, "discover_targets", lambda: ([repo_root / "scripts/example.py"], []))
    monkeypatch.setattr(gate, "run_coverage", lambda _data_file: 0)
    monkeypatch.setattr(gate.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(gate, "check_targets", lambda *_args, **_kwargs: [{"status": "PASS"}])
    monkeypatch.setattr(gate, "format_report", lambda *_args, **_kwargs: "coverage report\n")
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py"])

    assert gate.main() == 0
    assert capsys.readouterr().out == "coverage report\n"


def test_main_scope_prefix_and_discover_only(monkeypatch, capsys):
    targets = [gate.REPO_ROOT / "skills/conforma-demo/scripts/example.py"]
    monkeypatch.setattr(gate, "discover_targets", lambda: (targets, []))
    monkeypatch.setattr(
        sys, "argv", ["check_script_coverage.py", "--scope-prefix", "skills/conforma-demo", "--discover-only"]
    )

    assert gate.main() == 0
    assert capsys.readouterr().out == "skills/conforma-demo/scripts/example.py\n"


def test_main_returns_error_for_empty_scope(monkeypatch, capsys):
    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], []))
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py", "--scope-prefix", "skills/other"])

    assert gate.main() == 1
    assert capsys.readouterr().err == "ERROR: discovery scope selected no targets\n"


def test_main_reports_discovery_errors(monkeypatch, capsys):
    error = gate.DiscoveryError("skills/conforma-demo/SKILL.md", 3, "scripts/missing.py", "local script does not exist")
    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], [error]))
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py"])

    assert gate.main() == 1
    assert (
        capsys.readouterr().err
        == "DISCOVERY_ERROR skills/conforma-demo/SKILL.md:3: scripts/missing.py: local script does not exist\n"
    )


def test_main_returns_error_when_coverage_run_fails(monkeypatch, capsys):
    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], []))
    monkeypatch.setattr(gate, "run_coverage", lambda _data_file: 1)
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py"])

    assert gate.main() == 1
    assert capsys.readouterr() == ("", "")


def test_main_returns_error_when_coverage_json_conversion_fails(monkeypatch, capsys):
    class Result:
        returncode = 1
        stderr = "json conversion failed\n"
        stdout = ""

    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], []))
    monkeypatch.setattr(gate, "run_coverage", lambda _data_file: 0)
    monkeypatch.setattr(gate.subprocess, "run", lambda *_args, **_kwargs: Result())
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py"])

    assert gate.main() == 1
    assert capsys.readouterr().err == "json conversion failed\n"


def test_main_returns_failure_when_a_target_fails(monkeypatch, capsys):
    class Result:
        returncode = 0
        stderr = ""
        stdout = ""

    def fake_run(command, **_kwargs):
        report_path = Path(command[command.index("-o") + 1])
        report_path.write_text('{"files": {}}', encoding="utf-8")
        return Result()

    monkeypatch.setattr(gate, "discover_targets", lambda: ([gate.REPO_ROOT / "scripts/example.py"], []))
    monkeypatch.setattr(gate, "run_coverage", lambda _data_file: 0)
    monkeypatch.setattr(gate.subprocess, "run", fake_run)
    monkeypatch.setattr(gate, "check_targets", lambda *_args, **_kwargs: [{"status": "FAIL"}])
    monkeypatch.setattr(gate, "format_report", lambda *_args, **_kwargs: "failure report\n")
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py"])

    assert gate.main() == 1
    assert capsys.readouterr().out == "failure report\n"


def test_module_entrypoint_exits_for_empty_scope(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["check_script_coverage.py", "--scope-prefix", "does-not-exist"])

    with pytest.raises(SystemExit, match="1"):
        runpy.run_path(str(gate.__file__), run_name="__main__")
