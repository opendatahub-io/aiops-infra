"""Regression tests for the small-model Conforma workflow contract."""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "conforma-analyze" / "SKILL.md"
WORKFLOW = REPO_ROOT / "skills" / "conforma-analyze" / "workflows" / "full-analysis.md"
JIRA_CREATION_COMMAND = (
    "~/.conforma/bin/conforma_run.sh scripts/conforma_jira_ticket_ops.py create-jiras-for-conforma-violations"
)
JIRA_CREATION_DRY_RUN_COMMAND = f"{JIRA_CREATION_COMMAND} --dry-run"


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

    assert (
        "Every command in this workflow MUST use the exact `~/.conforma/bin/conforma_run.sh <script-path> [args...]` form"
        in text
    )
    assert "If the shell reports `script not found`" in text
    assert "report the exact command and error" in text
    assert "Do not use a direct `python3` invocation" in text


def test_workflow_distinguishes_script_owned_parallelism():
    text = _workflow_text()

    assert "Internal parallel work performed by a deterministic script is allowed" in text
    assert "does not change this agent-level ordering contract" in text
    assert "Internal parallelism implemented by a deterministic workflow script" in text


def test_workflow_previews_jira_creation_before_confirmation_and_default_creation():
    text = WORKFLOW.read_text(encoding="utf-8")

    dry_run_position = text.index(JIRA_CREATION_DRY_RUN_COMMAND)
    proposed_output_position = text.index("complete list of Jira tickets that would be created", dry_run_position)
    question_position = text.index("generated confirmation question", proposed_output_position)
    confirmation_boundary_position = text.index(
        "Only a positive response permits the second invocation", question_position
    )
    default_command_position = text.index(JIRA_CREATION_COMMAND, confirmation_boundary_position)

    assert dry_run_position < proposed_output_position < question_position
    assert question_position < confirmation_boundary_position < default_command_position


def test_workflow_declares_creation_only_jira_scope():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "the standard sync performs ticket creation only" in text
    assert "label updates, extensions, and links are separate operations" in text
    assert "initial labels on new tickets are part of ticket creation" in text


def test_workflow_dry_run_does_not_claim_to_write_jira_sync_json():
    text = WORKFLOW.read_text(encoding="utf-8")
    dry_run_position = text.index(JIRA_CREATION_DRY_RUN_COMMAND)
    default_position = text.index(
        JIRA_CREATION_COMMAND,
        dry_run_position + len(JIRA_CREATION_DRY_RUN_COMMAND),
    )

    dry_run_contract = text[dry_run_position:default_position]
    assert "persisted in `context.yaml`" in dry_run_contract
    assert "`jira_sync.json` is not written" in dry_run_contract
    assert "`jira_sync.json` is authoritative only after the confirmed write run" in text


def test_workflow_uses_canonical_wrapper_for_jira_preview_and_creation():
    text = _workflow_text()

    assert JIRA_CREATION_DRY_RUN_COMMAND in text
    assert JIRA_CREATION_COMMAND in text
    assert "Do not use a direct `python3` invocation" in text


def test_workflow_requires_jira_stages_to_run_in_separate_successive_calls():
    text = _workflow_text()

    assert "Run each command in a separate tool call" in text
    assert "waiting for successful completion before starting the next" in text
    assert "Never batch commands with `Promise.all`" in text
    assert "only then start the next stage" in text
