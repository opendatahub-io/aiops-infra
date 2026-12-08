"""Pin the platform-neutral unattended workflow contract."""

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "conforma-analyze" / "SKILL.md"
FULL_WORKFLOW = REPO_ROOT / "skills" / "conforma-analyze" / "workflows" / "full-analysis.md"
REGENERATE_WORKFLOW = REPO_ROOT / "skills" / "conforma-analyze" / "workflows" / "regenerate-guide.md"
OUTPUT_RULES = REPO_ROOT / "skills" / "references" / "script-output-presentation.md"
AGENT_RULES = REPO_ROOT / "AGENTS.md"
JIRA_CREATION_DRY_RUN_COMMAND = (
    "scripts/run_long_task.py launch jira-creation-preview "
    "scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations"
)
JIRA_CREATION_COMMAND = (
    "scripts/run_long_task.py launch jira-creation-apply "
    "scripts/conforma_jira_ticket_ops.py -- create-jiras-for-conforma-violations --apply"
)


def test_skill_defines_explicit_run_scoped_mode_and_default():
    skill = SKILL.read_text(encoding="utf-8")
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert "Interactive mode is the default" in skill
    assert "--execution-mode unattended-all-writes" in skill
    assert "does not require user authorization" in skill
    assert "Never infer this selection from an ordinary analysis request or a previous run" in workflow
    assert "does not require user authorization" in workflow
    assert "execution_mode" in workflow


def test_workflow_preserves_sequential_commands_and_long_task_waits():
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert "exactly one workflow command per tool call" in workflow
    assert "Never batch commands with `Promise.all`" in workflow
    assert "exact `next_command` string from the JSON output" in workflow
    assert "Repeat the returned `next_command` verbatim" in workflow


def test_unattended_release_and_health_failures_stop_without_guessing():
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert "Unattended mode stops without selecting a candidate" in workflow
    assert "stops without selecting a release" in workflow
    assert "unattended mode stops" in workflow
    assert "Stop on timeout, monitor failure, or an unsafe health result" in workflow


def test_unattended_script_failures_stop_without_requesting_user_input():
    skill = SKILL.read_text(encoding="utf-8")
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")
    agent_rules = AGENT_RULES.read_text(encoding="utf-8")

    assert "In unattended mode, stop without asking a question" in skill
    assert "Unattended mode must not request elevated execution" in skill
    assert "In unattended mode, report the script's exact remediation and error without asking a question" in workflow
    assert "unattended mode reports the exact marker and stops without requesting elevated execution" in workflow
    assert (
        "For a `conforma-analyze` run that explicitly persists `unattended_all_writes`, do not ask a question after failure"
        in agent_rules
    )
    assert "A failed or uncertain label write stops later mutations and guide publication" in workflow
    assert "Label planning and application errors must be reported independently and must not prevent" not in workflow


def test_workflow_documents_the_one_time_pre_wrapper_bootstrap():
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert "python3 scripts/bootstrap_conforma_runtime.py" in workflow
    assert "one-time bootstrap" in workflow
    assert "Every command after the one-time bootstrap" in workflow


def test_jira_preview_precedes_script_authorized_apply():
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")
    preview = workflow.index("create-jiras-for-conforma-violations\n```")
    presenter = workflow.index("present_conforma_output.py jira-creation", preview)
    apply = workflow.index("create-jiras-for-conforma-violations --apply", presenter)

    assert preview < presenter < apply
    assert "UNATTENDED_ACTION: continue" in workflow[presenter:apply]
    assert "interactive mode" in workflow[presenter:apply]
    assert "stale, or changed preview" in workflow


def test_guide_preview_precedes_explicit_submit_and_final_result():
    workflow = FULL_WORKFLOW.read_text(encoding="utf-8")
    preview = workflow.index("submit_resolution_guide.py\n```")
    submit = workflow.index("submit_resolution_guide.py --submit", preview)
    final_result = workflow.index("present_conforma_output.py workflow-result", submit)

    assert preview < submit < final_result
    assert "Do not ask a question in unattended mode" in workflow
    assert "Relay the returned JSON verbatim" in workflow
    assert "partial" in workflow and "failed" in workflow


def test_regeneration_uses_the_active_runs_mode_and_final_result():
    workflow = REGENERATE_WORKFLOW.read_text(encoding="utf-8")

    assert "execution mode" in workflow
    assert "explicitly marked `unattended_all_writes`" in workflow
    assert "without user authorization" in workflow
    assert "submit_resolution_guide.py --submit" in workflow
    assert "present_conforma_output.py workflow-result" in workflow
    assert "does not fetch data or repeat analysis" in workflow


def test_shared_instructions_have_no_platform_specific_interaction_contract():
    text = "\n".join(
        path.read_text(encoding="utf-8") for path in (SKILL, FULL_WORKFLOW, REGENERATE_WORKFLOW, OUTPUT_RULES)
    )

    assert "AskQuestion" not in text
    assert "Claude Code" not in text
    assert "Bash description" not in text
    assert "permission dialog" not in text


def test_workflow_declares_confirmed_jira_checklist_update_scope():
    text = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert "component-checklist and Jira-component updates for matched open ordinary Conforma violation tickets" in text
    assert "Tickets created by `conforma-exception` are excluded" in text
    assert "preserve unrelated Jira components, add only missing mapped components" in text
    assert "both description and component fields read back for verification" in text


def test_workflow_dry_run_does_not_claim_to_write_jira_sync_json():
    text = FULL_WORKFLOW.read_text(encoding="utf-8")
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
    text = FULL_WORKFLOW.read_text(encoding="utf-8")

    assert JIRA_CREATION_DRY_RUN_COMMAND in text
    assert JIRA_CREATION_COMMAND in text
    assert "Do not use a direct `python3` invocation" in text


def test_shared_output_rules_require_verbatim_final_result():
    rules = OUTPUT_RULES.read_text(encoding="utf-8")

    assert "present_conforma_output.py workflow-result" in rules
    assert "relay its JSON output verbatim" in rules
    assert "Do not invent a status from intermediate output" in rules
