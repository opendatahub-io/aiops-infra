"""Regression tests for the small-model Conforma workflow contract."""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "conforma-analyze" / "SKILL.md"
WORKFLOW = REPO_ROOT / "skills" / "conforma-analyze" / "workflows" / "full-analysis.md"
JIRA_CREATION_COMMAND = (
    "~/.conforma/bin/conforma_run.sh scripts/conforma_jira_ticket_ops.py create-jiras-for-conforma-violations"
)
JIRA_CREATION_LONG_TASK_COMMAND = (
    "~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch jira-creation-preview "
    "scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations --dry-run"
)
JIRA_CREATION_DRY_RUN_COMMAND = JIRA_CREATION_LONG_TASK_COMMAND
JIRA_CREATION_PRESENTER_COMMAND = (
    "~/.conforma/bin/conforma_run.sh skills/conforma-analyze/scripts/present_conforma_output.py jira-creation"
)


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
    presenter_position = text.index(JIRA_CREATION_PRESENTER_COMMAND, dry_run_position)
    confirmation_boundary_position = text.index(
        "Only a positive response permits the second invocation", presenter_position
    )
    default_command_position = text.index(JIRA_CREATION_COMMAND, confirmation_boundary_position)

    assert dry_run_position < presenter_position
    assert presenter_position < confirmation_boundary_position < default_command_position


def test_workflow_runs_jira_dry_run_to_completion_before_presenting_it():
    text = WORKFLOW.read_text(encoding="utf-8")

    launch_position = text.index(JIRA_CREATION_LONG_TASK_COMMAND)
    wait_position = text.index("wait jira-creation-preview --seq 1 --timeout 25", launch_position)
    presenter_position = text.index(JIRA_CREATION_PRESENTER_COMMAND, wait_position)

    assert launch_position < wait_position < presenter_position
    assert "until the status is `done` or `failed`" in text
    assert "if the status is `running`, continue with the newly emitted wait command" in text
    assert "Do not run the presenter until the Jira dry-run has completed successfully" in text


def test_workflow_relays_jira_question_fields_verbatim_from_presenter():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "Relay the presenter output completely and verbatim" in text
    assert "exact `user_question.question_text` and `user_question.question_options` from the tool output" in text
    assert "Do not compose or paraphrase the Jira question" in text
    assert "The emitted positive option is exactly `Yes, apply Jira changes`" in text
    assert "Pass the emitted `question_text` and `question_options` verbatim to AskQuestion" in text
    assert "If the user selects any option other than `Yes, apply Jira changes`, do not run the write command" in text


def test_workflow_treats_jira_presenter_errors_as_terminal():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "If the presenter exits non-zero or emits an error, stop the workflow" in text
    assert "do not run the write command" in text


def test_workflow_documents_no_action_required_jira_outcome():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "When the presenter emits `no_action_required`" in text
    assert "there are no proposed ticket or checklist changes and the workflow continues without a question" in text


def test_workflow_removes_contradictory_jira_exclusion_wording():
    text = _workflow_text()

    assert "not exceptions, policy files, Jira, or GitLab Merge Requests" not in text
    assert (
        "This skill knows about **violations** only. It has no knowledge of exceptions, policy files, Jira tickets, or GitLab Merge Requests."
        not in text
    )


def test_workflow_declares_confirmed_jira_checklist_update_scope():
    text = WORKFLOW.read_text(encoding="utf-8")

    assert "description-only component-checklist updates for matched open ordinary Conforma violation tickets" in text
    assert "Tickets created by `conforma-exception` are excluded" in text
    assert "No existing Jira field other than description is changed" in text
    assert "label updates, component extensions, and links are otherwise separate operations" in text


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
