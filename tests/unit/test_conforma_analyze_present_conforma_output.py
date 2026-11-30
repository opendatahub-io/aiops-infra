"""Tests for deterministic Conforma TODO/DONE preview presentation."""

from __future__ import annotations

from pathlib import Path
import json
import runpy
import subprocess
import sys
from unittest.mock import patch

import pytest

import analyze_csv_report as analysis
import conforma_context_ops
import conforma_jira_ticket_ops as jira_ops
import guide_renderers
import present_conforma_output as mod


SECTION_KINDS = (
    "tooling",
    "violations-without-exception-or-merge-request",
    "expiring-exceptions-without-merge-request",
    "expiring-exceptions-merge-request-before-release",
    "expiring-exceptions-merge-request-after-release",
    "merge-request-expiring-before-release",
    "open-merge-requests-not-merged",
    "warnings-before-release",
    "warnings-after-release",
    "covered-violations",
    "policy-changed-resolutions",
)


def _table() -> str:
    return "| # | Value |\n|---|---|\n| 1 | ok |"


def _preview(
    *,
    todo_kinds: tuple[str, ...] = SECTION_KINDS[:1],
    done_kinds: tuple[str, ...] = SECTION_KINDS[1:],
    todo_numbers: tuple[int, ...] | None = None,
    done_numbers: tuple[int, ...] | None = None,
    body: str | None = None,
) -> str:
    context = (
        "### Conforma Workflow — Context Confirmation\n\n| Field | Value |\n|---|---|\n| Release | rhoai-3.6 |\n\n"
    )
    todo_numbers = todo_numbers or tuple(range(len(todo_kinds)))
    done_numbers = done_numbers or tuple(range(len(done_kinds)))
    sections = ["## TODO", ""]
    for number, kind in zip(todo_numbers, todo_kinds):
        section_body = body or (
            "These violations were resolved by a recent policy change."
            if kind == "policy-changed-resolutions"
            else _table()
        )
        sections.extend(
            [
                f"<!-- conforma-section: {kind} -->",
                f"### TODO #{number} — {kind}",
                "",
                section_body,
                "",
            ]
        )
    sections.extend(["## DONE", ""])
    for number, kind in zip(done_numbers, done_kinds):
        section_body = body or (
            "These violations were resolved by a recent policy change."
            if kind == "policy-changed-resolutions"
            else _table()
        )
        sections.extend(
            [
                f"<!-- conforma-section: {kind} -->",
                f"### DONE #{number} — {kind}",
                "",
                section_body,
                "",
            ]
        )
    sections.extend(
        [
            "## WARNINGS",
            "",
            "| # | Warning |",
            "|---|---|",
            "| | No generic exception-expiry records |",
        ]
    )
    source_count = len(todo_kinds) + len(done_kinds)
    return (
        context
        + (
            f"<!-- conforma-violation-accounting: source={source_count}; "
            f"todo={len(todo_kinds)}; done={len(done_kinds)} -->\n\n"
        )
        + "\n".join(sections)
    )


def test_validate_accepts_complete_mixed_inventory():
    assert mod.validate_todo_content(_preview()) == []


def test_validate_accepts_all_sections_in_done_group():
    assert mod.validate_todo_content(_preview(todo_kinds=(), done_kinds=SECTION_KINDS)) == []


def test_validate_accepts_policy_changed_done_section_without_table():
    content = _preview()
    assert mod.validate_todo_content(content) == []


def test_validate_rejects_table_in_prose_only_policy_changed_section():
    content = _preview().replace("These violations were resolved by a recent policy change.", _table(), 1)
    assert "must remain prose-only" in "\n".join(mod.validate_todo_content(content))


def test_validate_accepts_latest_build_missing_section_with_renderer_table():
    content = _preview(
        todo_kinds=("tooling", "latest-build-missing-violations"),
        done_kinds=tuple(kind for kind in SECTION_KINDS if kind not in {"tooling", "latest-build-missing-violations"}),
    )

    assert mod.validate_todo_content(content) == []


def test_rendered_latest_build_missing_section_validates_end_to_end():
    coverage_data = {
        "violations": [
            {
                "rule": "rule-a",
                "coverage": "not_covered",
                "all_components": ["component-a"],
                "uncovered_components": ["component-a"],
                "total_components": 1,
            }
        ]
    }
    rendered = guide_renderers.render_key_takeaways(
        coverage_data,
        analysis.AnalysisResult(total_violations=1, total_csv_rows=1, unique_codes=1, unique_components=1),
        {("rule-a", "component-a"): 1},
        source_records=[
            {"type": "violation", "code": "rule-a", "full_violation_code": "rule-a", "component_name": "component-a"}
        ],
        latest_build_records=[],
    )
    content = (
        "### Conforma Workflow — Context Confirmation\n\n"
        "| Field | Value |\n|---|---|\n| Release | rhoai-3.6 |\n\n" + rendered
    )

    assert "<!-- conforma-section: latest-build-missing-violations -->" in content
    assert mod.validate_todo_content(content) == []


def test_validate_rejects_missing_section_marker():
    content = _preview().replace("<!-- conforma-section: warnings-after-release -->\n", "", 1)

    assert "missing its conforma-section marker" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_missing_inventory_section():
    content = _preview(done_kinds=SECTION_KINDS[1:-2])

    assert "covered-violations" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_duplicate_inventory_section():
    content = _preview(done_kinds=("covered-violations",) + SECTION_KINDS[1:])

    assert "duplicate: covered-violations" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_non_contiguous_independent_numbering():
    content = _preview(todo_kinds=("tooling", "warnings-before-release"), todo_numbers=(0, 2))

    assert "TODO section numbers must be independent and contiguous from #0" in mod.validate_todo_content(content)


def test_validate_requires_tooling_number_zero_in_done_group():
    content = _preview(todo_kinds=(), done_kinds=SECTION_KINDS, done_numbers=tuple(range(1, 11)))

    assert "Tooling must always be DONE #0" in mod.validate_todo_content(content)


def test_validate_rejects_missing_warnings_section():
    content = _preview().split("## WARNINGS", 1)[0]

    assert "exactly one '## WARNINGS' section" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_warnings_before_done():
    content = _preview()
    warnings = content[content.index("## WARNINGS") :]
    content = content[: content.index("## WARNINGS")]
    done_start = content.index("## DONE")
    content = content[:done_start] + warnings + content[done_start:]

    assert "WARNINGS section must appear after the DONE section" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_empty_done_body():
    heading = "### DONE #0 — violations-without-exception-or-merge-request\n\n"
    before, after = _preview().split(heading, 1)
    content = before + heading + after.split(_table(), 1)[1]

    assert "DONE #0 has an empty body" in mod.validate_todo_content(content)


def test_validate_rejects_missing_table_in_non_tooling_section():
    content = _preview().replace(
        "### DONE #0 — violations-without-exception-or-merge-request\n\n" + _table(),
        "### DONE #0 — violations-without-exception-or-merge-request\n\nNo details.",
    )

    assert "DONE #0 is missing its Markdown table" in mod.validate_todo_content(content)


def test_validate_rejects_existing_presentation_markers():
    content = _preview() + "\nBEGIN_VERBATIM_TODO_AND_DONE\n"

    assert "presentation markers" in mod.validate_todo_content(content)[0]


def test_present_todo_preserves_content_inside_markers(tmp_path: Path):
    content = _preview() + "\n"
    path = tmp_path / "conforma-todo-and-done.md"
    path.write_text(content, encoding="utf-8")

    assert mod.present_todo(path) == f"{mod.BEGIN_MARKER}\n{content}{mod.END_MARKER}\n"


def test_submission_prompt_is_deterministic_from_context(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n", encoding="utf-8")
    (run_dir / "context.yaml").write_text(
        "application:\n  release: rhoai-3.6-ea.2\nenvironment: prod\n"
        "steps:\n  resolution_guide:\n    guide_file: conforma-resolution-guide.md\n",
        encoding="utf-8",
    )

    prompt = mod.submission_prompt(run_dir)
    assert prompt.startswith(
        "BEGIN_SUBMISSION_QUESTION\n"
        "Submit prod/conforma-resolution-guide.md to GitHub "
        "(red-hat-data-services/conforma-reporter, branch rhoai-3.6-ea.2)?\n\n"
        "- Yes, submit\n"
        "- No, skip\n"
        "SUBMISSION_PREVIEW_FINGERPRINT: "
    )
    assert prompt.endswith("END_SUBMISSION_QUESTION\n")
    fingerprint = prompt.split("SUBMISSION_PREVIEW_FINGERPRINT: ", maxsplit=1)[1].splitlines()[0]
    assert len(fingerprint) == 64
    assert mod.submission_prompt(run_dir) == prompt


def test_unattended_submission_prompt_has_no_confirmation_question(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n", encoding="utf-8")
    (run_dir / "context.yaml").write_text(
        "execution_mode: unattended_all_writes\n"
        "application:\n  release: rhoai-3.6-ea.2\n"
        "environment: prod\n"
        "steps:\n  resolution_guide:\n    guide_file: conforma-resolution-guide.md\n",
        encoding="utf-8",
    )

    prompt = mod.submission_prompt(run_dir)

    assert prompt.startswith("BEGIN_SUBMISSION_QUESTION\nUNATTENDED_ACTION: continue\n")
    assert "SUBMISSION_PREVIEW_FINGERPRINT: " in prompt
    assert "Submit prod/conforma-resolution-guide.md" not in prompt
    assert "Yes, submit" not in prompt
    assert prompt.endswith("END_SUBMISSION_QUESTION\n")


def _complete_workflow_run(tmp_path: Path, execution_mode: str = "unattended_all_writes") -> Path:
    run_dir = tmp_path / "workflow-run"
    run_dir.mkdir()
    for filename in (
        "violations.csv",
        "violations.yaml",
        "coverage.json",
        "conforma-analysis.md",
        "conforma-resolution-guide.md",
        "conforma-todo-and-done.md",
    ):
        (run_dir / filename).write_text("artifact\n", encoding="utf-8")
    steps = {
        "prerequisites": {"status": "completed", "slack_available": False},
        "resolve": {
            "result": {
                "status": "resolved",
                "execution_mode": execution_mode,
                **(
                    {
                        "accepted_by_policy": "unattended_all_writes",
                        "unattended_action": "continue",
                    }
                    if execution_mode == "unattended_all_writes"
                    else {}
                ),
            }
        },
        "tooling_health": {"status": "completed"},
        "fetch": {"status": "completed", "csv_files": ["violations.csv"]},
        "parse": {"status": "completed", "violations_yaml": "violations.yaml"},
        "coverage": {"status": "completed", "coverage_json": "coverage.json"},
        "jira_labelling": {
            "status": "completed",
            "planned": 1,
            "applied": 1,
            "write_authorization": {"authorized": True, "source": "unattended_policy"},
        },
        "jira_sync": {
            "status": "completed",
            "created": [{"key": "RHAIENG-1"}],
            "write_authorization": {"authorized": True, "source": "unattended_policy"},
        },
        "resolution_guide": {
            "status": "completed",
            "guide_file": "conforma-resolution-guide.md",
            "todo_file": "conforma-todo-and-done.md",
            "analysis_file": "conforma-analysis.md",
            "write_authorization": {"authorized": True, "source": "unattended_policy"},
        },
        "submit": {
            "status": "completed",
            "url": "https://github.com/example/guide",
            "sha": "published-sha",
            "cleaned_up": [],
            "jira_comments": [],
        },
    }
    conforma_context_ops.create(
        run_dir,
        {
            "execution_mode": execution_mode,
            "steps": steps,
        },
    )
    return run_dir


def test_workflow_result_is_completed_with_slack_warning_and_verified_writes(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "completed"
    assert result["execution_mode"] == "unattended_all_writes"
    assert "slack coverage is disabled" in " ".join(result["warnings"]).lower()
    assert {write["action"] for write in result["authorized_writes"]} == {
        "jira_labelling",
        "jira_sync",
        "resolution_guide",
    }
    assert result["verified_write_results"]["submit"]["sha"] == "published-sha"
    assert result["generated_artifacts"]["guide_file"] == "conforma-resolution-guide.md"


def test_workflow_result_is_partial_when_external_write_does_not_complete(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    conforma_context_ops.update_step(run_dir, "submit", "failed", error="GitHub unavailable")
    conforma_context_ops.update_step(run_dir, "jira_sync", "failed", failed=[{"error": "Jira unavailable"}])

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "partial"
    assert "submit" in result["failed_writes"]
    assert "jira_sync" in result["failed_writes"]
    assert result["failed_stages"] == []


def test_workflow_result_is_failed_when_required_stage_is_missing(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    del context["steps"]["parse"]
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "failed"
    assert "parse" in result["failed_stages"]


def test_workflow_result_fails_when_unattended_release_is_not_policy_accepted(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["resolve"]["result"].pop("accepted_by_policy")
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "failed"
    assert "resolve" in result["failed_stages"]


def test_workflow_result_fails_when_a_required_guide_artifact_is_missing(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    (run_dir / "conforma-todo-and-done.md").unlink()

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "failed"
    assert "resolution_guide_artifacts" in result["failed_stages"]


def test_workflow_result_is_partial_when_a_completed_write_has_no_authorization(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["jira_sync"].pop("write_authorization")
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "partial"
    assert "jira_sync" in result["failed_writes"]


def test_workflow_result_rejects_a_non_mapping_context_root(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(conforma_context_ops, "load", lambda run_dir: [])

    with pytest.raises(ValueError, match="context.yaml root must be a mapping"):
        mod.build_workflow_result(tmp_path)


def test_workflow_result_rejects_non_mapping_steps(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(conforma_context_ops, "load", lambda run_dir: {"steps": []})

    with pytest.raises(ValueError, match="context.yaml steps must be a mapping"):
        mod.build_workflow_result(tmp_path)


def test_workflow_result_marks_an_unsupported_execution_mode_failed(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path, execution_mode="unexpected")

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "failed"
    assert "execution_mode" in result["failed_stages"]


def test_workflow_result_accepts_an_absolute_analysis_artifact_path(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["resolution_guide"]["analysis_file"] = str(run_dir / "conforma-analysis.md")
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert "analyze" in result["completed_stages"]


def test_workflow_result_records_no_tooling_runs_as_a_warning(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    conforma_context_ops.update_step(
        run_dir,
        "tooling_health",
        "completed",
        unattended_action="continue",
        overall_health="no_runs",
    )

    result = mod.build_workflow_result(run_dir)

    assert "No tooling workflow runs were available for health comparison." in result["warnings"]


def test_workflow_result_adds_a_failed_stage_from_the_caller(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)

    result = mod.build_workflow_result(run_dir, failed_stage="fetch")

    assert result["status"] == "failed"
    assert "fetch" in result["failed_stages"]


def test_workflow_result_rejects_explicitly_unauthorized_write(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["jira_sync"]["write_authorization"] = {"authorized": False}
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "partial"
    assert "jira_sync" in result["failed_writes"]


def test_workflow_result_rejects_an_unresolved_release(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["resolve"]["result"]["status"] = "ambiguous"
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "failed"
    assert "resolve" in result["failed_stages"]


def test_workflow_result_reports_missing_analysis_and_deduplicates_failed_stage(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["resolution_guide"]["analysis_file"] = None
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir, failed_stage="analyze")

    assert result["status"] == "failed"
    assert result["failed_stages"].count("analyze") == 1


def test_workflow_result_accepts_authorized_noop_stages_without_slack_warning(tmp_path: Path):
    run_dir = _complete_workflow_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["prerequisites"]["slack_available"] = True
    context["steps"]["jira_sync"].pop("write_authorization")
    context["steps"]["jira_sync"]["created"] = []
    conforma_context_ops.create(run_dir, context)

    result = mod.build_workflow_result(run_dir)

    assert result["status"] == "completed"
    assert "Slack coverage is disabled for this run." not in result["warnings"]
    assert "jira_sync" not in result["failed_writes"]


def test_workflow_result_command_persists_and_prints_result(tmp_path: Path, monkeypatch, capsys):
    run_dir = _complete_workflow_run(tmp_path, execution_mode="interactive")
    monkeypatch.setattr(
        "sys.argv",
        ["present_conforma_output.py", "workflow-result", "--run-dir", str(run_dir)],
    )

    assert mod.main() == 0

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "completed"
    assert conforma_context_ops.get(run_dir, "steps.workflow_result.status") == "completed"


def test_resolve_todo_path_uses_new_default(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "context.yaml").write_text("steps: {}\n", encoding="utf-8")

    assert mod.resolve_todo_path(run_dir) == run_dir / "conforma-todo-and-done.md"


def test_present_todo_includes_submission_prompt(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n", encoding="utf-8")
    (run_dir / "context.yaml").write_text(
        "application:\n  release: rhoai-3.6-ea.2\nenvironment: prod\n"
        "steps:\n  resolution_guide:\n    guide_file: conforma-resolution-guide.md\n",
        encoding="utf-8",
    )
    content = _preview() + "\n"
    path = run_dir / "conforma-todo-and-done.md"
    path.write_text(content, encoding="utf-8")

    output = mod.present_todo(path, run_dir)

    assert output.endswith(mod.submission_prompt(run_dir))
    assert "Submit prod/conforma-resolution-guide.md to GitHub" in output


def test_present_todo_fails_before_output_for_invalid_content(tmp_path: Path):
    path = tmp_path / "conforma-todo-and-done.md"
    content = _preview().replace(
        "### DONE #0 — violations-without-exception-or-merge-request\n\n" + _table(),
        "### DONE #0 — violations-without-exception-or-merge-request\n\nmissing table",
    )
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match="DONE #0 is missing its Markdown table"):
        mod.present_todo(path)


def test_present_todo_adds_terminal_newline(tmp_path: Path):
    path = tmp_path / "conforma-todo-and-done.md"
    path.write_text(_preview().rstrip("\n"), encoding="utf-8")
    output = mod.present_todo(path)
    assert output.endswith(f"{mod.END_MARKER}\n")


def test_script_help_runs_main_guard():
    script = Path(mod.__file__)
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=script.parents[3],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "Validate and present" in result.stdout


def test_validate_rejects_missing_context_confirmation():
    content = _preview().split("## TODO", 1)[1]

    errors = mod.validate_todo_content("## TODO" + content)
    assert "TODO preview is missing the context confirmation section" in errors


def test_validate_rejects_missing_todo_and_done_sections():
    content = _preview()
    assert "missing the '## TODO' section" in "\n".join(
        mod.validate_todo_content(content.replace("## TODO\n", "## WORK\n", 1))
    )
    assert "missing the '## DONE' section" in "\n".join(
        mod.validate_todo_content(content.replace("## DONE\n", "## WORK\n", 1))
    )


def test_section_groups_ignores_marker_without_immediate_heading():
    groups = mod._section_groups("<!-- conforma-section: tooling -->\nnot a heading\n")
    assert groups == {"TODO": [], "DONE": []}


def test_section_groups_accepts_marker_with_immediate_heading():
    groups = mod._section_groups("<!-- conforma-section: tooling -->\n### TODO #0 — tooling\nbody")
    assert groups["TODO"] == [(0, "tooling", "\nbody", "tooling")]


def test_section_groups_handles_marker_not_followed_by_newline():
    groups = mod._section_groups("<!-- conforma-section: tooling -->### TODO #0 — tooling\nbody")
    assert groups == {"TODO": [], "DONE": []}


def test_validate_rejects_unknown_marker():
    content = _preview().replace("conforma-section: tooling", "conforma-section: unknown", 1)
    assert "unknown section marker: unknown" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_table_without_separator():
    content = _preview()
    done_start = content.index("### DONE #0")
    table_start = content.index(_table(), done_start)
    content = content[:table_start] + "| # | Value |\n| 1 | ok |" + content[table_start + len(_table()) :]
    assert "missing its Markdown table separator" in "\n".join(mod.validate_todo_content(content))


def test_validate_rejects_marker_with_blank_line_before_heading():
    content = _preview().replace(
        "<!-- conforma-section: tooling -->\n### TODO #0", "<!-- conforma-section: tooling -->\n\n### TODO #0", 1
    )
    assert "inventory is missing: tooling" in "\n".join(mod.validate_todo_content(content))


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("", "TODO preview is empty"),
        (
            _preview().replace("<!-- conforma-violation-accounting:", "<!-- wrong-accounting:"),
            "exactly one violation accounting marker",
        ),
        (
            _preview().replace("source=11; todo=1; done=10", "source=12; todo=1; done=10"),
            "Violation accounting gate failed",
        ),
        (_preview().replace("## TODO", "BEGIN_VERBATIM_TODO_AND_DONE\n## TODO", 1), "presentation markers"),
    ],
)
def test_validate_rejects_global_structure_errors(content, expected):
    assert any(expected in error for error in mod.validate_todo_content(content))


def test_validate_rejects_order_and_context_position_errors():
    content = _preview()
    todo_start = content.index("## TODO\n")
    done_start = content.index("## DONE\n")
    todo = content[todo_start:done_start]
    done = content[done_start:]
    reordered = content[:todo_start] + done + "\n" + todo
    errors = mod.validate_todo_content(reordered)
    assert "TODO section must appear before the DONE section" in "\n".join(errors)

    context = content[: content.index("## TODO")]
    without_context = content.replace(context, "") + context
    assert "Context confirmation section must appear before" in "\n".join(mod.validate_todo_content(without_context))


def test_validate_rejects_duplicate_numbers_and_invalid_optional_status():
    duplicate = _preview(todo_kinds=("tooling", "warnings-before-release"), todo_numbers=(0, 0))
    assert "must not be duplicated" in "\n".join(mod.validate_todo_content(duplicate))

    latest_done = _preview(
        todo_kinds=(),
        done_kinds=("latest-build-missing-violations",) + SECTION_KINDS,
    )
    assert "invalid status" in "\n".join(mod.validate_todo_content(latest_done))


def test_validate_rejects_context_table_without_separator():
    content = _preview().replace("|---|---|", "| value | value |", 1)
    assert "context confirmation section is missing its markdown table separator" in "\n".join(
        error.lower() for error in mod.validate_todo_content(content)
    )


def test_validate_rejects_context_confirmation_without_table():
    content = _preview().replace("| Field | Value |\n|---|---|\n| Release | rhoai-3.6 |", "Context is present.")

    assert mod.validate_todo_content(content) == ["Context confirmation section is missing its Markdown table"]


@pytest.mark.parametrize(
    "result",
    [
        [],
        {"status": "unknown", "confirmation_display": "display"},
        {"status": "resolved", "confirmation_display": "display"},
        {"status": "ambiguous", "confirmation_display": "display", "question_text": "q", "question_options": ["yes"]},
        {"status": "list", "confirmation_display": "display"},
        {"status": "list", "versions": [], "confirmation_display": "display", "question_text": "q"},
        {"status": "error", "confirmation_display": "display", "question_text": "q"},
        {
            "status": "resolved",
            "confirmation_display": "display",
            "release": "r",
            "version_dir": "v",
            "environment": "e",
            "question_text": "q",
            "question_options": [],
        },
        {
            "status": "ambiguous",
            "confirmation_display": "display",
            "candidates": [{}],
            "question_text": "q",
            "question_options": ["yes"],
        },
        {
            "status": "list",
            "confirmation_display": "display",
            "versions": [{}],
            "question_text": "q",
            "question_options": ["yes"],
        },
        {"status": "error", "confirmation_display": "display", "validation_errors": [""]},
        {"status": "error", "confirmation_display": "BEGIN_CONTEXT_CONFIRMATION_STATUS"},
    ],
)
def test_validate_context_result_rejects_malformed_variants(result):
    assert mod.validate_context_result(result)


def test_resolve_context_result_rejects_malformed_context_files(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    context = run_dir / "context.yaml"
    for value, expected in (
        ("[]\n", "root"),
        ("steps: []\n", "steps"),
        ("steps:\n  resolve: []\n", "steps.resolve"),
        ("steps:\n  resolve: {}\n", "result"),
    ):
        context.write_text(value, encoding="utf-8")
        with pytest.raises(ValueError, match=expected):
            mod.resolve_context_result(run_dir)


def test_present_context_confirmation_preserves_trailing_display_newline(tmp_path: Path):
    result = _context_result("not_found")
    result["confirmation_display"] += "\n"
    output = mod.present_context_confirmation(_context_run(tmp_path, result))
    assert f"{result['confirmation_display']}{mod.END_CONTEXT_MARKER}" in output


def test_main_presents_context_confirmation_and_todo_modes(tmp_path: Path, monkeypatch, capsys):
    result = _context_result("not_found")
    run_dir = _context_run(tmp_path, result)
    conforma_context_ops.put(run_dir, "application.release", "rhoai-3.6")
    monkeypatch.setattr("sys.argv", ["present_conforma_output.py", "context-confirmation", "--run-dir", str(run_dir)])
    assert mod.main() == 0
    assert mod.BEGIN_CONTEXT_STATUS_MARKER in capsys.readouterr().out

    (run_dir / "conforma-todo-and-done.md").write_text(_preview() + "\n", encoding="utf-8")
    (run_dir / "conforma-resolution-guide.md").write_text("# Guide\n", encoding="utf-8")
    conforma_context_ops.update_step(
        run_dir,
        "resolution_guide",
        "completed",
        todo_file="conforma-todo-and-done.md",
        guide_file="conforma-resolution-guide.md",
    )
    monkeypatch.setattr("sys.argv", ["present_conforma_output.py", "todo-done", "--run-dir", str(run_dir)])
    assert mod.main() == 0
    assert mod.BEGIN_MARKER in capsys.readouterr().out


def test_main_reports_presentation_errors_without_stdout(tmp_path: Path, monkeypatch, capsys):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr("sys.argv", ["present_conforma_output.py", "context-confirmation", "--run-dir", str(run_dir)])
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert captured.err
    assert captured.out == ""


def _context_result(status: str = "resolved") -> dict:
    result = {
        "status": status,
        "confirmation_display": "### Context\n\n| Field | Value |\n|---|---|\n| Release | rhoai-3.6 |",
    }
    if status == "resolved":
        result.update(
            {
                "target_version": "3.6 GA RHOAI RELEASE",
                "confirmation": {
                    "conforma_violation_jira_url": "https://jira.example/search",
                },
            }
        )
        result["confirmation_display"] += (
            "\n| **conforma-violation JIRAs for this release** | [search](https://jira.example/search) |"
        )
        result.update({"release": "rhoai-3.6", "version_dir": "v3.6", "environment": "prod"})
    if status in {"resolved", "ambiguous", "list"}:
        result["question_text"] = "Select or confirm this context."
        result["question_options"] = ["Yes, continue", "No, change"]
    if status == "ambiguous":
        result["candidates"] = [{"release": "rhoai-3.6", "version_dir": "v3.6"}]
    if status == "list":
        result["versions"] = [{"release": "rhoai-3.6", "version_dir": "v3.6"}]
    return result


def _context_run(tmp_path: Path, result: dict) -> Path:
    run_dir = tmp_path / "run"
    conforma_context_ops.create(run_dir, {"steps": {"resolve": {"result": result}}})
    return run_dir


@pytest.mark.parametrize("status", ("resolved", "ambiguous", "list"))
def test_present_context_confirmation_emits_exact_marked_fields(tmp_path: Path, status: str):
    result = _context_result(status)
    output = mod.present_context_confirmation(_context_run(tmp_path, result))

    assert f"{mod.BEGIN_CONTEXT_STATUS_MARKER}\n{status}\n{mod.END_CONTEXT_STATUS_MARKER}" in output
    assert result["confirmation_display"] in output
    assert result["question_text"] in output
    assert "- Yes, continue\n- No, change" in output


def test_present_context_confirmation_emits_failure_display_without_question(tmp_path: Path):
    result = _context_result("error")
    output = mod.present_context_confirmation(_context_run(tmp_path, result))

    assert f"{mod.BEGIN_CONTEXT_MARKER}\n{result['confirmation_display']}" in output
    assert mod.BEGIN_CONTEXT_QUESTION_MARKER not in output


def test_present_unattended_resolved_context_includes_acceptance_without_question(tmp_path: Path):
    result = _context_result("resolved")
    result.pop("question_text")
    result.pop("question_options")
    result.update(
        {
            "execution_mode": "unattended_all_writes",
            "accepted_by_policy": "unattended_all_writes",
            "unattended_action": "continue",
        }
    )

    output = mod.present_context_confirmation(_context_run(tmp_path, result))

    assert "Accepted by unattended policy: unattended_all_writes" in output
    assert "UNATTENDED_ACTION: continue" in output
    assert mod.BEGIN_CONTEXT_QUESTION_MARKER not in output


def test_present_unattended_ambiguous_context_stops_without_question(tmp_path: Path):
    result = _context_result("ambiguous")
    result.pop("question_text")
    result.pop("question_options")
    result.update({"execution_mode": "unattended_all_writes", "unattended_action": "stop"})

    output = mod.present_context_confirmation(_context_run(tmp_path, result))

    assert "UNATTENDED_ACTION: stop" in output
    assert mod.BEGIN_CONTEXT_QUESTION_MARKER not in output


def test_present_unattended_resolved_context_requires_policy_acceptance(tmp_path: Path):
    result = _context_result("resolved")
    result.pop("question_text")
    result.pop("question_options")
    result["execution_mode"] = "unattended_all_writes"

    with pytest.raises(ValueError, match="accepted_by_policy"):
        mod.present_context_confirmation(_context_run(tmp_path, result))


def test_validate_unattended_unresolved_context_rejects_policy_acceptance():
    result = _context_result("ambiguous")
    result.pop("question_text")
    result.pop("question_options")
    result.update(
        {
            "execution_mode": "unattended_all_writes",
            "accepted_by_policy": "unattended_all_writes",
            "unattended_action": "stop",
        }
    )

    assert "only a resolved result may be accepted by unattended policy" in mod.validate_context_result(result)


@pytest.mark.parametrize(
    ("result", "expected_error"),
    [
        (
            {"status": "error", "confirmation_display": "display", "execution_mode": "automatic"},
            "execution_mode is unsupported",
        ),
        (
            {
                **_context_result("ambiguous"),
                "execution_mode": "unattended_all_writes",
                "unattended_action": "stop",
            },
            "must not contain a question",
        ),
        (
            {
                "status": "ambiguous",
                "confirmation_display": "display",
                "execution_mode": "unattended_all_writes",
                "unattended_action": "continue",
            },
            "unresolved unattended result requires unattended_action: stop",
        ),
        (
            {
                "status": "ambiguous",
                "confirmation_display": "display",
                "execution_mode": "unattended_all_writes",
                "accepted_by_policy": "human_confirmation",
                "unattended_action": "stop",
            },
            "accepted_by_policy is unsupported",
        ),
        (
            {
                "status": "error",
                "confirmation_display": "display",
                "execution_mode": "interactive",
                "unattended_action": "stop",
            },
            "interactive resolver result must not contain unattended policy fields",
        ),
    ],
)
def test_validate_context_result_rejects_unattended_contract_errors(result, expected_error):
    assert expected_error in "\n".join(mod.validate_context_result(result))


def test_present_context_confirmation_accepts_empty_version_list_without_question(tmp_path: Path):
    result = {
        "status": "list",
        "versions": [],
        "available_versions": [],
        "confirmation_display": "No versions available.",
    }

    output = mod.present_context_confirmation(_context_run(tmp_path, result))

    assert "No versions available." in output
    assert mod.BEGIN_CONTEXT_QUESTION_MARKER not in output


def test_present_context_confirmation_rejects_stale_empty_list_question(tmp_path: Path):
    result = {
        "status": "list",
        "versions": [],
        "confirmation_display": "No versions available.",
        "question_text": "Choose a version.",
        "question_options": ["1. stale"],
    }

    with pytest.raises(ValueError, match="empty list result must not contain a question"):
        mod.present_context_confirmation(_context_run(tmp_path, result))


def test_present_context_confirmation_rejects_missing_jira_row(tmp_path: Path):
    result = _context_result()
    result["confirmation_display"] = result["confirmation_display"].split(
        "\n| **conforma-violation JIRAs for this release**", 1
    )[0]
    with pytest.raises(ValueError, match="Conforma violation Jira row"):
        mod.present_context_confirmation(_context_run(tmp_path, result))


def test_module_entry_point(tmp_path: Path, monkeypatch, capsys):
    run_dir = _context_run(tmp_path, _context_result("list"))
    monkeypatch.setattr("sys.argv", ["present_conforma_output.py", "context-confirmation", "--run-dir", str(run_dir)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("present_conforma_output", run_name="__main__")
    assert exit_info.value.code == 0
    assert mod.BEGIN_CONTEXT_MARKER in capsys.readouterr().out


@pytest.mark.parametrize(
    ("result", "message"),
    [
        ({"status": "unknown", "confirmation_display": "display"}, "unsupported"),
        ({"status": "resolved", "confirmation_display": "display"}, "question_text"),
        ({"status": "error"}, "confirmation_display"),
        ([], "must be a mapping"),
        ({"status": [], "confirmation_display": "display"}, "status must be a non-empty string"),
        (
            {"status": "error", "confirmation_display": "display", "question_text": "unexpected"},
            "must not contain a question",
        ),
    ],
)
def test_present_context_confirmation_rejects_invalid_result(tmp_path: Path, result: object, message: str):
    with pytest.raises(ValueError, match=message):
        mod.present_context_confirmation(_context_run(tmp_path, result))


def test_main_context_confirmation_writes_no_stdout_for_invalid_context(tmp_path: Path, monkeypatch, capsys):
    run_dir = _context_run(tmp_path, {"status": "error"})
    monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
    conforma_context_ops.set_active(run_dir)
    monkeypatch.setattr(sys, "argv", ["present_conforma_output.py", "context-confirmation"])

    assert mod.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "confirmation_display" in captured.err


def test_help_exposes_both_presentation_modes(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["present_conforma_output.py", "--help"])

    with pytest.raises(SystemExit, match="0"):
        mod.main()

    output = capsys.readouterr().out
    assert "context-confirmation" in output
    assert "todo-done" in output


def _jira_creation_run(
    tmp_path: Path,
    *,
    proposals: list[dict] | None = None,
    status: str = jira_ops.DRY_RUN_STATUS,
    include_question: bool = True,
    jira_step: dict | None = None,
    execution_mode: str = "interactive",
) -> Path:
    run_dir = tmp_path / "jira-run"
    run_dir.mkdir()
    (run_dir / "coverage.json").write_text("{}\n", encoding="utf-8")
    source_yaml = run_dir / "violations.yaml"
    source_yaml.write_text("violation_data:\n  violations_by_rule: {}\n", encoding="utf-8")
    context = {
        "run": {"id": run_dir.name},
        "execution_mode": execution_mode,
        "application": {"release": "rhoai-3.6"},
        "environment": "prod",
        "steps": {"parse": {"violations_yaml": "violations.yaml"}},
    }
    preview = {
        "status": jira_ops.DRY_RUN_STATUS,
        "execution_mode": execution_mode,
        "release": "rhoai-3.6",
        "environment": "prod",
        "generated_at": "2026-10-07T00:00:00Z",
        "projects_searched": [],
        "discovered": [],
        "violations": [],
        "actions": [],
        "dry_run": True,
        "proposed_creations": proposals if proposals is not None else [{"summary": "ticket"}],
        "proposed_checklist_updates": [],
        "created": [],
        "skipped": [],
        "failed": [],
        "uncertain": [],
        "attempts": {},
        "progress": [],
    }
    metadata = jira_ops._preview_metadata(
        run_dir,
        context,
        "rhoai-3.6",
        "prod",
        [],
        [],
        [],
        source_yaml_sha256=jira_ops._file_digest(source_yaml),
    )
    preview["preview_metadata"] = metadata
    preview["preview_id"] = metadata["preview_id"]
    if include_question:
        preview["user_question"] = {
            "question_text": (
                "Apply the proposed Jira ticket changes?\n"
                "| Ticket | labels |\n"
                "|---|---|\n"
                "| one | conforma |\n"
                "Second line stays unchanged."
            ),
            "question_options": ["Yes, apply Jira changes", "No, do not change Jira"],
        }
    elif execution_mode == "unattended_all_writes":
        preview["unattended_action"] = "continue"
    preview["preview_fingerprint"] = jira_ops._preview_fingerprint(preview)
    context.setdefault("steps", {})["jira_sync"] = jira_step or {
        "status": status,
        "preview": preview,
        "preview_fingerprint": preview["preview_fingerprint"],
    }
    conforma_context_ops.create(run_dir, context)
    return run_dir


def test_present_jira_creation_relays_persisted_question_verbatim(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path)

    output = mod.present_jira_creation(run_dir)

    assert output == (
        "BEGIN_JIRA_CREATION_STATUS\n"
        "pending_confirmation\n"
        "END_JIRA_CREATION_STATUS\n"
        "BEGIN_JIRA_CREATION_QUESTION\n"
        "Apply the proposed Jira ticket changes?\n"
        "| Ticket | labels |\n"
        "|---|---|\n"
        "| one | conforma |\n"
        "Second line stays unchanged.\n\n"
        "- Yes, apply Jira changes\n"
        "- No, do not change Jira\n"
        "END_JIRA_CREATION_QUESTION\n"
    )


def test_present_jira_creation_uses_unattended_action_without_question(tmp_path: Path):
    run_dir = _jira_creation_run(
        tmp_path,
        include_question=False,
        execution_mode="unattended_all_writes",
    )

    output = mod.present_jira_creation(run_dir)

    assert "BEGIN_JIRA_CREATION_QUESTION" not in output
    assert "UNATTENDED_ACTION: continue" in output


def test_present_jira_creation_rejects_malformed_checklist_updates(tmp_path: Path):
    run_dir = tmp_path / "run"
    conforma_context_ops.create(run_dir, {})
    malformed_preview = {"proposed_creations": [], "proposed_checklist_updates": "invalid"}

    with patch.object(jira_ops, "validate_jira_creation_preview", return_value=malformed_preview):
        with pytest.raises(jira_ops.JiraCreationPreviewError, match="proposed_checklist_updates must be a list"):
            mod.present_jira_creation(run_dir)


def test_present_jira_creation_reports_no_action_when_no_proposals(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path, proposals=[], include_question=False)

    output = mod.present_jira_creation(run_dir)

    assert output == ("BEGIN_JIRA_CREATION_STATUS\nno_action_required\nEND_JIRA_CREATION_STATUS\n")
    assert "BEGIN_JIRA_CREATION_QUESTION" not in output
    step = conforma_context_ops.get(run_dir, "steps.jira_sync")
    assert step["status"] == "completed"
    assert step["no_action_required"] is True


def test_present_jira_creation_requires_confirmation_for_checklist_updates(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path, proposals=[], include_question=True)
    context = conforma_context_ops.load(run_dir)
    preview = context["steps"]["jira_sync"]["preview"]
    preview["proposed_checklist_updates"] = [{"key": "RHAI-1"}]
    preview["preview_fingerprint"] = jira_ops._preview_fingerprint(preview)
    context["steps"]["jira_sync"]["preview_fingerprint"] = preview["preview_fingerprint"]
    conforma_context_ops.create(run_dir, context)

    output = mod.present_jira_creation(run_dir)

    assert "pending_confirmation" in output
    assert "Yes, apply Jira changes" in output


def test_present_jira_creation_fails_when_preview_has_no_question(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path, include_question=False)

    with pytest.raises(jira_ops.JiraCreationPreviewError, match="user_question"):
        mod.present_jira_creation(run_dir)


@pytest.mark.parametrize(
    "question_update",
    [
        {"question_text": ""},
        {"question_options": ["Yes, create Jira tickets"]},
        {"question_options": ["Create", "Skip"]},
    ],
)
def test_present_jira_creation_rejects_invalid_question_fields(tmp_path: Path, question_update: dict):
    run_dir = _jira_creation_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context["steps"]["jira_sync"]["preview"]["user_question"].update(question_update)
    preview = context["steps"]["jira_sync"]["preview"]
    preview["preview_fingerprint"] = jira_ops._preview_fingerprint(preview)
    context["steps"]["jira_sync"]["preview_fingerprint"] = preview["preview_fingerprint"]
    conforma_context_ops.create(run_dir, context)

    with pytest.raises(jira_ops.JiraCreationPreviewError, match="question"):
        mod.present_jira_creation(run_dir)


def test_present_jira_creation_fails_when_preview_status_is_not_pending(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path, status="jira_creation_completed")

    with pytest.raises(jira_ops.JiraCreationPreviewError, match="current dry-run preview"):
        mod.present_jira_creation(run_dir)


@pytest.mark.parametrize(
    ("context_mutation", "message"),
    [
        (lambda context: context.update(steps=[]), "steps must be a mapping"),
        (lambda context: context["steps"].update(jira_sync=[]), "steps.jira_sync must be a mapping"),
        (lambda context: context.pop("steps"), "current dry-run preview"),
        (lambda context: context["steps"].pop("jira_sync"), "current dry-run preview"),
        (lambda context: context["steps"]["jira_sync"].update(preview=[]), "malformed"),
        (
            lambda context: (
                context["steps"]["jira_sync"]["preview"].update(proposed_creations={}),
                context["steps"]["jira_sync"]["preview"].update(
                    preview_fingerprint=jira_ops._preview_fingerprint(context["steps"]["jira_sync"]["preview"])
                ),
                context["steps"]["jira_sync"].update(
                    preview_fingerprint=context["steps"]["jira_sync"]["preview"]["preview_fingerprint"]
                ),
            ),
            "proposed_creations",
        ),
    ],
)
def test_present_jira_creation_rejects_malformed_context(tmp_path: Path, context_mutation, message: str):
    run_dir = _jira_creation_run(tmp_path)
    context = conforma_context_ops.load(run_dir)
    context_mutation(context)
    conforma_context_ops.create(run_dir, context)

    with pytest.raises(jira_ops.JiraCreationPreviewError, match=message):
        mod.present_jira_creation(run_dir)


def test_validate_jira_creation_preview_rejects_non_mapping_context(tmp_path: Path):
    run_dir = _jira_creation_run(tmp_path)

    with pytest.raises(jira_ops.JiraCreationPreviewError, match="context must be a mapping"):
        jira_ops.validate_jira_creation_preview(run_dir, [])


def test_main_dispatches_jira_creation_mode(tmp_path: Path, monkeypatch, capsys):
    run_dir = _jira_creation_run(tmp_path)
    expected = "presented jira output\n"
    calls = []

    def present_jira_creation(path):
        calls.append(path)
        return expected

    monkeypatch.setattr(mod, "present_jira_creation", present_jira_creation)
    monkeypatch.setattr(
        sys,
        "argv",
        ["present_conforma_output.py", "jira-creation", "--run-dir", str(run_dir)],
    )

    assert mod.main() == 0
    assert calls == [run_dir]
    assert capsys.readouterr().out == expected


def test_jira_creation_mode_help_and_failure_are_deterministic(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["present_conforma_output.py", "--help"])
    with pytest.raises(SystemExit, match="0"):
        mod.main()
    assert "jira-creation" in capsys.readouterr().out

    run_dir = tmp_path / "invalid-run"
    run_dir.mkdir()
    monkeypatch.setattr(
        sys,
        "argv",
        ["present_conforma_output.py", "jira-creation", "--run-dir", str(run_dir)],
    )
    assert mod.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err


def test_script_entrypoint_dispatches_main(tmp_path: Path, monkeypatch, capsys):
    run_dir = _jira_creation_run(tmp_path, proposals=[], include_question=False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["present_conforma_output.py", "jira-creation", "--run-dir", str(run_dir)],
    )

    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(mod.__file__, run_name="__main__")

    assert "no_action_required" in capsys.readouterr().out
