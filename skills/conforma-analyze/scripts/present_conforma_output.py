#!/usr/bin/env python3
"""Validate and present deterministic Conforma workflow output verbatim.

The generated file is the source of truth. This script only validates its
required TODO/DONE/WARNINGS structure and wraps the unchanged file content in markers
so a caller can relay it without reconstructing or summarizing it. It also
emits the active run's interactive submission question or unattended action,
so the report presentation cannot omit its next deterministic transition.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import _setup_env  # noqa: F401
import conforma_jira_ticket_ops
import conforma_context_ops
import yaml
import conforma_context_confirmation_ops
from submit_resolution_guide import build_submission_prompt
from violation_section_ledger import SECTION_PRESENTATION_RULES

BEGIN_MARKER = "BEGIN_VERBATIM_TODO_AND_DONE"
END_MARKER = "END_VERBATIM_TODO_AND_DONE"
BEGIN_SUBMISSION_MARKER = "BEGIN_SUBMISSION_QUESTION"
END_SUBMISSION_MARKER = "END_SUBMISSION_QUESTION"
BEGIN_CONTEXT_STATUS_MARKER = "BEGIN_CONTEXT_CONFIRMATION_STATUS"
END_CONTEXT_STATUS_MARKER = "END_CONTEXT_CONFIRMATION_STATUS"
BEGIN_CONTEXT_MARKER = "BEGIN_VERBATIM_CONTEXT_CONFIRMATION"
END_CONTEXT_MARKER = "END_VERBATIM_CONTEXT_CONFIRMATION"
BEGIN_CONTEXT_QUESTION_MARKER = "BEGIN_CONTEXT_CONFIRMATION_QUESTION"
END_CONTEXT_QUESTION_MARKER = "END_CONTEXT_CONFIRMATION_QUESTION"
BEGIN_JIRA_STATUS_MARKER = "BEGIN_JIRA_CREATION_STATUS"
END_JIRA_STATUS_MARKER = "END_JIRA_CREATION_STATUS"
BEGIN_JIRA_QUESTION_MARKER = "BEGIN_JIRA_CREATION_QUESTION"
END_JIRA_QUESTION_MARKER = "END_JIRA_CREATION_QUESTION"
CONTEXT_CONFIRMATION_HEADING = "### Conforma Workflow — Context Confirmation"
CONTEXT_STATUSES = {"resolved", "ambiguous", "list", "not_found", "error"}
QUESTION_STATUSES = {"resolved", "ambiguous", "list"}
REQUIRED_WORKFLOW_STAGES = (
    "prerequisites",
    "resolve",
    "tooling_health",
    "fetch",
    "parse",
    "coverage",
    "resolution_guide",
)
WORKFLOW_WRITE_STAGES = ("jira_labelling", "jira_sync", "submit")
SECTION_MARKER_RE = re.compile(r"^<!-- conforma-section: ([a-z0-9-]+) -->$", re.MULTILINE)
SECTION_HEADING_RE = re.compile(r"^### (TODO|DONE) #(\d+) — (.+?)\s*$", re.MULTILINE)
WARNINGS_HEADING_RE = re.compile(r"^## WARNINGS$", re.MULTILINE)
TABLE_HEADER_RE = re.compile(r"^\|[^\n]*\|\s*$", re.MULTILINE)
TABLE_SEPARATOR_RE = re.compile(r"^\|\s*:?-{1,}:?\s*(?:\|\s*:?-{1,}:?\s*)+\|\s*$", re.MULTILINE)
VIOLATION_ACCOUNTING_RE = re.compile(
    r"^<!-- conforma-violation-accounting: source=(\d+); todo=(\d+); done=(\d+) -->$",
    re.MULTILINE,
)


def _section_groups(content: str) -> dict[str, list[tuple[int, str, str, str]]]:
    """Return marked TODO/DONE headings and bodies in their source order."""
    marker_matches = list(SECTION_MARKER_RE.finditer(content))
    heading_matches = list(SECTION_HEADING_RE.finditer(content))
    headings_by_start = {match.start(): match for match in heading_matches}
    groups: dict[str, list[tuple[int, str, str, str]]] = {"TODO": [], "DONE": []}
    for index, marker in enumerate(marker_matches):
        heading_start = marker.end()
        if content.startswith("\n", heading_start):  # pragma: no branch - marker regex consumes the newline
            heading_start += 1
        heading = headings_by_start.get(heading_start)
        if heading is None:
            continue
        end = marker_matches[index + 1].start() if index + 1 < len(marker_matches) else len(content)
        warnings_start = content.find("\n## WARNINGS", marker.end())
        if warnings_start != -1:
            end = min(end, warnings_start)
        status, number, title = heading.group(1), int(heading.group(2)), heading.group(3)
        groups.setdefault(status, []).append((number, title, content[heading.end() : end], marker.group(1)))
    return groups


EXPECTED_SECTION_KINDS = tuple(SECTION_PRESENTATION_RULES)


def validate_todo_content(content: str) -> list[str]:
    """Return deterministic validation errors for a complete TODO/DONE/WARNINGS preview.

    The marker inventory is the contract: every logical section must occur
    exactly once, including zero-count sections. Bodies cannot be abbreviated;
    non-tooling sections must retain their Markdown table.
    """
    errors: list[str] = []
    if not content.strip():
        return ["TODO preview is empty"]

    accounting = VIOLATION_ACCOUNTING_RE.findall(content)
    if len(accounting) != 1:
        errors.append("TODO/DONE preview must contain exactly one violation accounting marker")
    elif int(accounting[0][0]) != int(accounting[0][1]) + int(accounting[0][2]):
        errors.append("Violation accounting gate failed: source must equal TODO plus DONE owners")

    if BEGIN_MARKER in content or END_MARKER in content:
        errors.append("TODO preview contains presentation markers; markers belong only in script output")

    todo_heading = re.search(r"^## TODO\s*$", content, re.MULTILINE)
    done_heading = re.search(r"^## DONE\s*$", content, re.MULTILINE)
    todo_start = todo_heading.start() if todo_heading else -1
    done_start = done_heading.start() if done_heading else -1
    warning_headings = list(WARNINGS_HEADING_RE.finditer(content))
    if todo_start == -1:
        errors.append("TODO preview is missing the '## TODO' section")
    if done_start == -1:
        errors.append("TODO preview is missing the '## DONE' section")
    if todo_start != -1 and done_start != -1 and todo_start > done_start:
        errors.append("The TODO section must appear before the DONE section")
    if len(warning_headings) != 1:
        errors.append("TODO preview must contain exactly one '## WARNINGS' section")
    elif done_start == -1 or warning_headings[0].start() < done_start:
        errors.append("The WARNINGS section must appear after the DONE section")

    context_start = content.find(CONTEXT_CONFIRMATION_HEADING)
    if context_start == -1:
        errors.append("TODO preview is missing the context confirmation section")
    elif todo_start == -1 or context_start > todo_start:
        errors.append("Context confirmation section must appear before the TODO section")
    else:
        context_body = content[context_start + len(CONTEXT_CONFIRMATION_HEADING) : todo_start]
        if not TABLE_HEADER_RE.search(context_body):
            errors.append("Context confirmation section is missing its Markdown table")
        elif not TABLE_SEPARATOR_RE.search(context_body):
            errors.append("Context confirmation section is missing its Markdown table separator")

    groups = _section_groups(content)
    marked_ranges = {marker.start(): marker.end() for marker in SECTION_MARKER_RE.finditer(content)}
    for heading in SECTION_HEADING_RE.finditer(content):
        preceding_marker = content.rfind("<!-- conforma-section:", 0, heading.start())
        if preceding_marker not in marked_ranges or content[marked_ranges[preceding_marker] : heading.start()].strip():
            errors.append(f"{heading.group(1)} #{heading.group(2)} is missing its conforma-section marker")

    seen_kinds: set[str] = set()
    for status in ("TODO", "DONE"):
        sections = groups[status]
        numbers = [number for number, _, _, _ in sections]
        if numbers != list(range(len(numbers))):
            errors.append(f"{status} section numbers must be independent and contiguous from #0")
        if len(numbers) != len(set(numbers)):
            errors.append(f"{status} section numbers must not be duplicated")
        for number, title, body, kind in sections:
            rule = SECTION_PRESENTATION_RULES.get(kind)
            if rule is None:
                errors.append(f"{status} #{number} has an unknown section marker: {kind}")
            elif kind in seen_kinds:
                errors.append(f"Section inventory contains a duplicate: {kind}")
            else:
                seen_kinds.add(kind)
                if status not in rule["allowed_statuses"]:
                    errors.append(f"{status} #{number} has an invalid status for section marker: {kind}")
            if kind == "tooling" and number != 0:
                errors.append(f"Tooling must always be {status} #0")
            if not body.strip():
                errors.append(f"{status} #{number} has an empty body")
            elif rule is not None and rule["requires_table"]:
                if not TABLE_HEADER_RE.search(body):
                    errors.append(f"{status} #{number} is missing its Markdown table")
                elif not TABLE_SEPARATOR_RE.search(body):
                    errors.append(f"{status} #{number} is missing its Markdown table separator")
            elif rule is not None and rule.get("prose_only", False) and TABLE_HEADER_RE.search(body):
                errors.append(f"{status} #{number} must remain prose-only")

    missing = {kind for kind, rule in SECTION_PRESENTATION_RULES.items() if rule["required"] and kind not in seen_kinds}
    for kind in sorted(missing):
        errors.append(f"TODO/DONE section inventory is missing: {kind}")
    if "tooling" not in seen_kinds:
        errors.append("TODO/DONE section inventory is missing: tooling")

    return errors


def resolve_todo_path(run_dir: Path) -> Path:
    """Resolve the TODO file recorded in the active run context."""
    relative_path = conforma_context_ops.get(
        run_dir,
        "steps.resolution_guide.todo_file",
        "conforma-todo-and-done.md",
    )
    path = Path(str(relative_path)).expanduser()
    return path if path.is_absolute() else run_dir / path


def resolve_guide_path(run_dir: Path) -> Path:
    """Resolve the generated guide path recorded in the active run context."""
    relative_path = conforma_context_ops.get(
        run_dir,
        "steps.resolution_guide.guide_file",
        "conforma-resolution-guide.md",
    )
    path = Path(str(relative_path)).expanduser()
    return path if path.is_absolute() else run_dir / path


def build_workflow_result(run_dir: Path, failed_stage: str | None = None) -> dict:
    """Build an auditable final result from persisted run stages and artifacts."""
    context = conforma_context_ops.load(run_dir)
    if not isinstance(context, dict):
        raise ValueError("context.yaml root must be a mapping")
    steps = context.get("steps")
    if not isinstance(steps, dict):
        raise ValueError("context.yaml steps must be a mapping")

    mode = context.get("execution_mode", "interactive")
    failed_stages: list[str] = []
    completed_stages: list[str] = []

    def record_stage(name: str, status: str) -> None:
        if status == "completed":
            completed_stages.append(name)
        else:
            failed_stages.append(name)

    prerequisite_step = steps.get("prerequisites")
    record_stage(
        "prerequisites",
        prerequisite_step.get("status") if isinstance(prerequisite_step, dict) else "missing",
    )
    resolve_step = steps.get("resolve")
    resolve_result = resolve_step.get("result") if isinstance(resolve_step, dict) else None
    resolved = isinstance(resolve_result, dict) and resolve_result.get("status") == "resolved"
    if resolved and mode == "unattended_all_writes":
        resolved = (
            resolve_result.get("execution_mode", mode) == mode
            and resolve_result.get("accepted_by_policy") == "unattended_all_writes"
            and resolve_result.get("unattended_action") == "continue"
        )
    elif resolved:
        resolved = resolve_result.get("execution_mode", mode) == mode
    record_stage(
        "resolve",
        "completed" if resolved else "failed",
    )
    for stage in REQUIRED_WORKFLOW_STAGES[2:]:
        step = steps.get(stage)
        record_stage(stage, step.get("status") if isinstance(step, dict) else "missing")
    if mode not in ("interactive", "unattended_all_writes"):
        failed_stages.append("execution_mode")

    guide_step = steps.get("resolution_guide")
    guide_step = guide_step if isinstance(guide_step, dict) else {}
    analysis_file = guide_step.get("analysis_file")
    analysis_path = Path(str(analysis_file)).expanduser() if analysis_file else None
    if analysis_path is not None and not analysis_path.is_absolute():
        analysis_path = run_dir / analysis_path
    if analysis_path is not None and analysis_path.is_file():
        completed_stages.append("analyze")
    else:
        failed_stages.append("analyze")

    required_guide_artifacts = (guide_step.get("guide_file"), guide_step.get("todo_file"))
    guide_artifacts_exist = all(
        bool(artifact_path) and (run_dir / Path(str(artifact_path)).expanduser()).is_file()
        for artifact_path in required_guide_artifacts
    )
    if not guide_artifacts_exist:
        failed_stages.append("resolution_guide_artifacts")

    if failed_stage:
        if failed_stage not in failed_stages:
            failed_stages.append(failed_stage)

    warnings: list[str] = []
    if isinstance(prerequisite_step, dict) and prerequisite_step.get("slack_available") is False:
        warnings.append("Slack coverage is disabled for this run.")
    health_step = steps.get("tooling_health")
    if (
        isinstance(health_step, dict)
        and health_step.get("unattended_action") == "continue"
        and health_step.get("overall_health") == "no_runs"
    ):
        warnings.append("No tooling workflow runs were available for health comparison.")

    failed_writes: list[str] = []
    authorized_writes: list[dict] = []
    verified_write_results: dict[str, dict] = {}
    for stage in WORKFLOW_WRITE_STAGES:
        step = steps.get(stage)
        if not isinstance(step, dict) or step.get("status") != "completed":
            failed_writes.append(stage)
            warnings.append(f"The {stage} write stage did not complete.")
            continue
        authorization_step = steps.get("resolution_guide") if stage == "submit" else step
        authorization = authorization_step.get("write_authorization") if isinstance(authorization_step, dict) else None
        write_expected = stage == "submit" or bool(
            step.get("planned") or step.get("created") or step.get("applied") or step.get("updated_checklists")
        )
        if write_expected and (not isinstance(authorization, dict) or authorization.get("authorized") is not True):
            failed_writes.append(stage)
            warnings.append(f"The {stage} write completed without a persisted authorization record.")
            continue
        if isinstance(authorization, dict) and authorization.get("authorized") is True:
            authorized_writes.append(
                {
                    "action": "resolution_guide" if stage == "submit" else stage,
                    "source": authorization.get("source"),
                    "preview_fingerprint": authorization.get("preview_fingerprint"),
                }
            )
        if stage == "submit":
            verified_write_results["submit"] = {
                key: step[key]
                for key in ("url", "branch", "target_path", "repo", "sha", "cleaned_up", "jira_comments")
                if key in step
            }
        else:
            verified_write_results[stage] = {
                key: step[key]
                for key in ("applied", "created", "failed", "uncertain", "updated_checklists")
                if key in step
            }

    fetch_step = steps.get("fetch")
    fetch_step = fetch_step if isinstance(fetch_step, dict) else {}
    parse_step = steps.get("parse")
    parse_step = parse_step if isinstance(parse_step, dict) else {}
    coverage_step = steps.get("coverage")
    coverage_step = coverage_step if isinstance(coverage_step, dict) else {}
    artifacts = {
        "csv_files": fetch_step.get("csv_files", []),
        "violations_yaml": parse_step.get("violations_yaml"),
        "coverage_json": coverage_step.get("coverage_json"),
        "analysis_file": analysis_file,
        "guide_file": guide_step.get("guide_file"),
        "todo_file": guide_step.get("todo_file"),
    }
    failed_stages = list(dict.fromkeys(failed_stages))
    status = "failed" if failed_stages else "partial" if failed_writes else "completed"
    return {
        "status": status,
        "execution_mode": mode,
        "completed_stages": completed_stages,
        "failed_stages": failed_stages,
        "failed_writes": failed_writes,
        "warnings": warnings,
        "authorized_writes": authorized_writes,
        "verified_write_results": verified_write_results,
        "generated_artifacts": artifacts,
    }


def persist_workflow_result(run_dir: Path, failed_stage: str | None = None) -> dict:
    """Persist and return the deterministic final run result."""
    result = build_workflow_result(run_dir, failed_stage=failed_stage)
    conforma_context_ops.put(run_dir, "steps.workflow_result", result)
    return result


def submission_prompt(run_dir: Path) -> str:
    """Return the deterministic submission question or unattended action for the active run."""
    context = conforma_context_ops.load(run_dir)
    release = conforma_context_ops.get(run_dir, "application.release")
    environment = conforma_context_ops.get(run_dir, "environment", "prod")
    guide_path = resolve_guide_path(run_dir)
    metadata_path = run_dir / "fetch-metadata.json"
    prompt = build_submission_prompt(
        guide_file=str(guide_path),
        release=str(release),
        environment=str(environment),
        run_id=run_dir.name,
        metadata_file=str(metadata_path) if metadata_path.is_file() else None,
    )
    fingerprint = f"SUBMISSION_PREVIEW_FINGERPRINT: {prompt['preview_fingerprint']}\n"
    if context.get("execution_mode", "interactive") == "unattended_all_writes":
        return f"{BEGIN_SUBMISSION_MARKER}\nUNATTENDED_ACTION: continue\n{fingerprint}{END_SUBMISSION_MARKER}\n"
    options = "\n".join(f"- {option}" for option in prompt["question_options"])
    return f"{BEGIN_SUBMISSION_MARKER}\n{prompt['question_text']}\n\n{options}\n{fingerprint}{END_SUBMISSION_MARKER}\n"


def present_todo(todo_path: Path, run_dir: Path | None = None) -> str:
    """Validate and return marked output containing the TODO file unchanged."""
    content = todo_path.read_text(encoding="utf-8")
    errors = validate_todo_content(content)
    if errors:
        raise ValueError("Generated TODO preview failed validation:\n- " + "\n- ".join(errors))

    output = f"{BEGIN_MARKER}\n{content}"
    if not content.endswith("\n"):
        output += "\n"
    output += f"{END_MARKER}\n"
    if run_dir is not None:
        output += f"\n{submission_prompt(run_dir)}"
    return output


def validate_context_result(result: object) -> list[str]:
    """Return deterministic validation errors for a persisted resolver result."""
    if not isinstance(result, dict):
        return ["steps.resolve.result must be a mapping"]

    errors: list[str] = []
    execution_mode = result.get("execution_mode", "interactive")
    if execution_mode not in ("interactive", "unattended_all_writes"):
        errors.append("steps.resolve.result.execution_mode is unsupported")
    unattended = execution_mode == "unattended_all_writes"

    status = result.get("status")
    if not isinstance(status, str) or not status:
        errors.append("steps.resolve.result.status must be a non-empty string")
        status_kind = None
    elif status not in CONTEXT_STATUSES:
        errors.append(f"steps.resolve.result.status is unsupported: {status}")
        status_kind = None
    else:
        status_kind = status

    display = result.get("confirmation_display")
    if not isinstance(display, str) or not display:
        errors.append("steps.resolve.result.confirmation_display must be a non-empty string")
    elif any(
        marker in display
        for marker in (
            BEGIN_CONTEXT_STATUS_MARKER,
            END_CONTEXT_STATUS_MARKER,
            BEGIN_CONTEXT_MARKER,
            END_CONTEXT_MARKER,
            BEGIN_CONTEXT_QUESTION_MARKER,
            END_CONTEXT_QUESTION_MARKER,
        )
    ):
        errors.append("confirmation_display must not contain presentation markers")

    versions = result.get("versions")
    requires_question = not unattended and (
        status_kind in {"resolved", "ambiguous"}
        or (status_kind == "list" and isinstance(versions, list) and bool(versions))
    )
    has_question = "question_text" in result or "question_options" in result
    if unattended:
        if has_question:
            errors.append("unattended resolver result must not contain a question")
        if status_kind == "resolved":
            if result.get("accepted_by_policy") != "unattended_all_writes":
                errors.append("resolved unattended result requires accepted_by_policy: unattended_all_writes")
            if result.get("unattended_action") != "continue":
                errors.append("resolved unattended result requires unattended_action: continue")
        elif result.get("unattended_action") != "stop":
            errors.append("unresolved unattended result requires unattended_action: stop")
        if result.get("accepted_by_policy") not in (None, "unattended_all_writes"):
            errors.append("steps.resolve.result.accepted_by_policy is unsupported")
        if status_kind != "resolved" and result.get("accepted_by_policy") is not None:
            errors.append("only a resolved result may be accepted by unattended policy")
    elif "accepted_by_policy" in result or "unattended_action" in result:
        errors.append("interactive resolver result must not contain unattended policy fields")

    if requires_question:
        question = result.get("question_text")
        if not isinstance(question, str) or not question:
            errors.append(f"{status} result requires a non-empty question_text")
        options = result.get("question_options")
        if (
            not isinstance(options, list)
            or not options
            or any(not isinstance(option, str) or not option for option in options)
        ):
            errors.append(f"{status} result requires a non-empty question_options list of strings")
    elif not unattended and status_kind in {"not_found", "error"} and has_question:
        errors.append(f"{status} result must not contain a question")
    elif not unattended and status_kind == "list" and isinstance(versions, list) and not versions and has_question:
        errors.append("empty list result must not contain a question")
    if status_kind == "resolved":
        for field in ("release", "version_dir", "environment"):
            if not isinstance(result.get(field), str) or not result[field]:
                errors.append(f"resolved result requires a non-empty {field}")
        target_version = result.get("target_version")
        confirmation = result.get("confirmation")
        jira_url = confirmation.get("conforma_violation_jira_url") if isinstance(confirmation, dict) else None
        if not isinstance(target_version, str) or not target_version:
            errors.append("resolved result requires a non-empty target_version")
        if not isinstance(confirmation, dict) or not isinstance(jira_url, str) or not jira_url:
            errors.append("resolved result requires confirmation.conforma_violation_jira_url")
        elif f"**{conforma_context_confirmation_ops.JIRA_ROW_LABEL}**" not in display:
            errors.append("confirmation_display must contain the Conforma violation Jira row")
    if status_kind == "ambiguous":
        candidates = result.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            errors.append("ambiguous result requires a non-empty candidates list")
        else:
            for index, candidate in enumerate(candidates, start=1):
                if not isinstance(candidate, dict) or not candidate.get("release") or not candidate.get("version_dir"):
                    errors.append(f"ambiguous candidate {index} must contain release and version_dir")
    if status_kind == "list":
        if not isinstance(versions, list):
            errors.append("list result requires a versions list")
        else:
            for index, version in enumerate(versions, start=1):
                if not isinstance(version, dict) or not version.get("release") or not version.get("version_dir"):
                    errors.append(f"list version {index} must contain release and version_dir")
    validation_errors = result.get("validation_errors")
    if validation_errors is not None and (
        not isinstance(validation_errors, list)
        or any(not isinstance(error, str) or not error for error in validation_errors)
    ):
        errors.append("validation_errors must be a list of non-empty strings")
    return errors


def resolve_context_result(run_dir: Path) -> dict:
    """Read the complete resolver result from the active context."""
    context_path = run_dir / conforma_context_ops.CONTEXT_FILENAME
    with context_path.open(encoding="utf-8") as context_file:
        context = yaml.safe_load(context_file)
    if not isinstance(context, dict):
        raise ValueError("context.yaml root must be a mapping")
    steps = context.get("steps")
    if not isinstance(steps, dict):
        raise ValueError("context.yaml steps must be a mapping")
    resolve_step = steps.get("resolve")
    if not isinstance(resolve_step, dict):
        raise ValueError("context.yaml steps.resolve must be a mapping")
    result = resolve_step.get("result")
    if result is None:
        raise ValueError("context.yaml steps.resolve.result is required")
    errors = validate_context_result(result)
    if errors:
        raise ValueError("Persisted context confirmation failed validation:\n- " + "\n- ".join(errors))
    return result


def present_context_confirmation(run_dir: Path) -> str:
    """Present the persisted resolver result without reconstructing its content."""
    result = resolve_context_result(run_dir)
    status = result["status"]
    display = result["confirmation_display"]
    output = f"{BEGIN_CONTEXT_STATUS_MARKER}\n{status}\n{END_CONTEXT_STATUS_MARKER}\n{BEGIN_CONTEXT_MARKER}\n{display}"
    if not display.endswith("\n"):
        output += "\n"
    output += f"{END_CONTEXT_MARKER}\n"
    if result.get("execution_mode") == "unattended_all_writes":
        if "accepted_by_policy" in result:
            output += f"Accepted by unattended policy: {result['accepted_by_policy']}\n"
        output += f"UNATTENDED_ACTION: {result['unattended_action']}\n"
    elif "question_text" in result and "question_options" in result:
        question = result["question_text"]
        options = "\n".join(f"- {option}" for option in result["question_options"])
        output += f"{BEGIN_CONTEXT_QUESTION_MARKER}\n{question}\n\n{options}\n{END_CONTEXT_QUESTION_MARKER}\n"
    return output


def present_jira_creation(run_dir: Path) -> str:
    """Present the persisted Jira preview using its active run's interaction mode."""
    context = conforma_context_ops.load(run_dir)
    preview = conforma_jira_ticket_ops.validate_jira_creation_preview(
        run_dir,
        context,
        allow_in_progress=False,
    )
    proposals = preview.get("proposed_creations")
    if not isinstance(proposals, list):
        raise conforma_jira_ticket_ops.JiraCreationPreviewError(
            "Jira creation preview proposed_creations must be a list"
        )
    checklist_updates = preview.get("proposed_checklist_updates")
    if not isinstance(checklist_updates, list):
        raise conforma_jira_ticket_ops.JiraCreationPreviewError(
            "Jira creation preview proposed_checklist_updates must be a list"
        )
    if not proposals and not checklist_updates:
        conforma_context_ops.update_step(
            run_dir,
            "jira_sync",
            "completed",
            no_action_required=True,
            planned=0,
            created=[],
            updated_checklists=[],
        )
        return f"{BEGIN_JIRA_STATUS_MARKER}\nno_action_required\n{END_JIRA_STATUS_MARKER}\n"

    if context.get("execution_mode", "interactive") == "unattended_all_writes":
        return (
            f"{BEGIN_JIRA_STATUS_MARKER}\n{preview.get('status', 'unknown')}\n{END_JIRA_STATUS_MARKER}\n"
            "UNATTENDED_ACTION: continue\n"
        )

    question = preview.get("user_question")
    if not isinstance(question, dict):
        raise conforma_jira_ticket_ops.JiraCreationPreviewError(
            "Jira creation preview user_question is required when Jira changes are proposed"
        )
    question_text = question.get("question_text")
    options = question.get("question_options")
    if not isinstance(question_text, str) or not question_text:
        raise conforma_jira_ticket_ops.JiraCreationPreviewError(
            "Jira creation preview question_text must be a non-empty string"
        )
    if options != ["Yes, apply Jira changes", "No, do not change Jira"]:
        raise conforma_jira_ticket_ops.JiraCreationPreviewError(
            "Jira creation preview question_options must contain the exact Jira change choices"
        )
    rendered_options = "\n".join(f"- {option}" for option in options)
    return (
        f"{BEGIN_JIRA_STATUS_MARKER}\npending_confirmation\n{END_JIRA_STATUS_MARKER}\n"
        f"{BEGIN_JIRA_QUESTION_MARKER}\n{question_text}\n\n{rendered_options}\n"
        f"{END_JIRA_QUESTION_MARKER}\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and present deterministic Conforma workflow output verbatim")
    subparsers = parser.add_subparsers(dest="mode", required=True)
    context_parser = subparsers.add_parser(
        "context-confirmation",
        help="Present the persisted release-context result from context.yaml verbatim",
    )
    context_parser.add_argument(
        "--run-dir",
        default=None,
        help="Path to the run directory; auto-discovered from .conforma-active when omitted",
    )
    todo_parser = subparsers.add_parser(
        "todo-done",
        help="Validate and present the generated TODO/DONE preview verbatim",
    )
    todo_parser.add_argument(
        "--run-dir",
        default=None,
        help="Path to the run directory; auto-discovered from .conforma-active when omitted",
    )
    jira_parser = subparsers.add_parser(
        "jira-creation",
        help="Present the persisted Jira creation question from a dry-run preview",
    )
    jira_parser.add_argument(
        "--run-dir",
        default=None,
        help="Path to the run directory; auto-discovered from .conforma-active when omitted",
    )
    result_parser = subparsers.add_parser(
        "workflow-result",
        help="Persist the deterministic final status of the active Conforma run",
    )
    result_parser.add_argument(
        "--run-dir",
        default=None,
        help="Path to the run directory; auto-discovered from .conforma-active when omitted",
    )
    result_parser.add_argument(
        "--failed-stage",
        default=None,
        help="Required stage that stopped the run, when finalizing after a stage failure",
    )
    args = parser.parse_args()

    try:
        run_dir = conforma_context_ops.discover_run_dir(args.run_dir)
        if args.mode == "context-confirmation":
            output = present_context_confirmation(run_dir)
        elif args.mode == "jira-creation":
            output = present_jira_creation(run_dir)
        elif args.mode == "workflow-result":
            output = json.dumps(persist_workflow_result(run_dir, args.failed_stage), indent=2) + "\n"
        else:
            todo_path = resolve_todo_path(run_dir)
            output = present_todo(todo_path, run_dir)
    except (
        FileNotFoundError,
        KeyError,
        OSError,
        ValueError,
        TypeError,
        yaml.YAMLError,
        conforma_jira_ticket_ops.JiraCreationPreviewError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
