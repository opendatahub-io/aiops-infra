"""Regression tests for the small-model Conforma workflow contract."""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "conforma-analyze" / "SKILL.md"
WORKFLOW = REPO_ROOT / "skills" / "conforma-analyze" / "workflows" / "full-analysis.md"


def _workflow_text() -> str:
    return f"{SKILL.read_text(encoding='utf-8')}\n{WORKFLOW.read_text(encoding='utf-8')}"


def test_workflow_requires_one_sequential_tool_call_per_stage():
    text = _workflow_text()

    assert "one workflow command per tool call" in text
    assert "Never batch commands with `Promise.all`" in text
    assert "wait for it to finish successfully" in text
    assert "do not start downstream stages" in text


def test_workflow_documents_dependency_order_from_parse_to_guide():
    text = WORKFLOW.read_text(encoding="utf-8")
    stages = [
        "Fetch reports",
        "Parse violations",
        "Analyze report",
        "Coverage cross-reference",
        "Jira labelling and sync",
        "Guide generation",
        "Presentation",
    ]

    positions = [text.index(stage) for stage in stages]
    assert positions == sorted(positions)
    assert "fetched CSVs and metadata" in text
    assert "`violations.yaml`" in text
    assert "`coverage.json`" in text


def test_workflow_requires_verbatim_long_task_wait_commands():
    text = _workflow_text()

    assert text.count("exact `next_command`") >= 1
    assert "MUST be copied verbatim" in text
    assert "never editing it" in text


def test_workflow_stops_on_path_errors_and_preserves_canonical_wrapper():
    text = _workflow_text()

    assert "Every command in this workflow MUST use the exact `~/.conforma/bin/conforma_run.sh <script-path> [args...]` form" in text
    assert "If the shell reports `script not found`" in text
    assert "report the exact command and error" in text
    assert "Do not use a direct `python3` invocation" in text


def test_workflow_distinguishes_script_owned_parallelism():
    text = _workflow_text()

    assert "Internal parallel work performed by a deterministic script is allowed" in text
    assert "does not change this agent-level ordering contract" in text
    assert "Internal parallelism implemented by a deterministic workflow script" in text
