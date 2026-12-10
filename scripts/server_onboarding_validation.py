#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["jira>=3.0.0", "jsonschema>=4.23.0", "pyyaml>=6.0.0"]
# ///
"""Run the current onboarding preflight against freshly downloaded Jira inputs.

The server validation label is trusted only with an authorized changelog event
and a matching bot-authored receipt of the exact inputs and validator revision.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yaml
from jira import JIRA
from jsonschema import Draft202012Validator

import download_jira_attachment
import fetch_jira_details
import onboarding_jira_authorization as authorization
import validate_dockerfile_policy as docker_policy
from validate_yaml_schema import _is_unsupported_release_category, format_error

SERVER_LABEL = "server-validation-successful"
MISMATCH_LABEL = "onboarding-rhel-version-mismatch"
ATTACHMENT_NAME = "component_onboarding_details.yaml"
SCRIPT_DIR = Path(__file__).resolve().parent
IDENTITIES_FILE = SCRIPT_DIR.parent / "config/onboarding-jira-identities.yaml"
RECEIPT_PREFIX = "[server-onboarding-validation:v1] "


class ValidationError(Exception):
    """A preflight failure that must block the current onboarding run."""


class MismatchBlocked(ValidationError):
    """The detected mismatch requires an authorized label removal."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_schema(path: Path, schema_path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(data), key=lambda error: str(list(error.absolute_path)))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValidationError(f"Could not read the attachment or schema: {exc}") from exc
    if errors:
        raise ValidationError("YAML schema validation failed:\n" + "\n".join(format_error(error) for error in errors))
    inputs = data["inputs"]
    if _is_unsupported_release_category(inputs.get("release_category")):
        raise ValidationError("inputs.release_category: Beta is unsupported; use Generally Available or Tech Preview")
    return inputs


def check_branch(inputs: dict) -> None:
    if inputs["product_context"] != "RHOAI":
        return
    version = inputs["target_rhoai_version"]
    if not re.fullmatch(r"\d+\.\d+(?:-ea-\d+)?", version):
        raise ValidationError(f"Invalid target_rhoai_version: {version}")
    expected = "rhoai-" + version.replace("-ea-", "-ea.")
    if inputs["repo_branch"] != expected:
        raise ValidationError(
            f"repo_branch must match target_rhoai_version: expected {expected}, got {inputs['repo_branch']}"
        )


def dockerfile_url(inputs: dict) -> str:
    parsed = urlsplit(inputs["repo_url"])
    parts = parsed.path.strip("/").removesuffix(".git").split("/")
    if parsed.scheme != "https" or parsed.netloc != "github.com" or len(parts) != 2 or parsed.query or parsed.fragment:
        raise ValidationError("repo_url must be an HTTPS GitHub repository URL")
    paths = [inputs["context_path"], inputs["dockerfile_path"]]
    for path in paths:
        if path.startswith("/") or ".." in path.split("/") or "\\" in path:
            raise ValidationError("Dockerfile context and path must stay inside the repository")
    path = "/".join(p for item in paths for p in item.split("/") if p not in ("", "."))
    if not path:
        raise ValidationError("Dockerfile path is empty")
    return "https://raw.githubusercontent.com/{}/{}/{}/{}".format(
        quote(parts[0], safe=""), quote(parts[1], safe=""),
        quote(inputs["repo_branch"], safe=""), quote(path, safe="/"),
    )


def check_dockerfile(inputs: dict, head: str | None = None) -> tuple[list[str], list[str]]:
    if inputs["product_context"] != "RHOAI":
        return [], []
    if os.environ.get("AIOPS_TEST_REPO_MODE", "false").lower() == "true":
        repo_check = subprocess.run(
            ["bash", str(SCRIPT_DIR / "check_test_repo_overrides.sh"), "--component-repo-url", inputs["repo_url"]],
            capture_output=True, text=True, check=False,
        )
        if repo_check.returncode:
            raise ValidationError("Repository safety check failed: " + (repo_check.stderr or repo_check.stdout).strip())
    pinned_inputs = dict(inputs)
    if head:
        pinned_inputs["repo_branch"] = head
    source = dockerfile_url(pinned_inputs)
    try:
        content = docker_policy.fetch(source)
    except ValueError as exc:
        raise ValidationError(f"Cannot read Dockerfile: {exc}") from exc
    # Validate the Dockerfile against the RHEL major the ticket declares. Schema
    # validation already constrained the enum, so a mismatch here means the
    # Dockerfile and the declared target disagree; those stay approvable only
    # through an authorized mismatch-label removal.
    declared_major = re.fullmatch(r"rhel([1-9][0-9]*)", inputs.get("base_rhel_version") or "rhel9")
    if declared_major is None:
        raise ValidationError("inputs.base_rhel_version is not a supported rhel<major> value")
    expected_major = int(declared_major.group(1))
    errors = docker_policy.validate(content, Path(inputs["dockerfile_path"]).name,
                                    expected_major=expected_major, target=os.environ.get("BUILD_TARGET") or None)
    mismatch_re = re.compile(r"^(?:Final runtime stage|Stage) \d+ \(.*\) uses RHEL/UBI \d+, but RHEL_VERSION is \d+\.$")
    mismatch = [error for error in errors if mismatch_re.fullmatch(error)]
    other_errors = [error for error in errors if not mismatch_re.fullmatch(error)]
    command = [sys.executable, str(SCRIPT_DIR / "check_dockerfile_digests.py"),
               "--dockerfile-url", source, "--require-pqc"]
    if os.environ.get("BUILD_TARGET"):
        command.extend(["--target", os.environ["BUILD_TARGET"]])
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        other_errors.append("Dockerfile digest/PQC validation failed:\n" + (result.stderr or result.stdout).strip())
    print(result.stdout.strip())
    return mismatch, other_errors


def repository_snapshot(inputs: dict) -> str | None:
    """Capture the branch head before and after validation to detect moving inputs."""
    if inputs["product_context"] != "RHOAI":
        return None
    parsed = urlsplit(inputs["repo_url"])
    parts = parsed.path.strip("/").removesuffix(".git").split("/")
    dockerfile_url(inputs)  # Validate the repository and paths before constructing a request.
    url = "https://api.github.com/repos/{}/{}/commits/{}".format(
        quote(parts[0], safe=""), quote(parts[1], safe=""), quote(inputs["repo_branch"], safe=""),
    )
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with build_opener(_NoRedirect()).open(Request(url, headers=headers), timeout=30) as response:
            payload = json.load(response)
    except (HTTPError, URLError, OSError, ValueError) as exc:
        raise ValidationError(f"Could not resolve the component branch head ({type(exc).__name__})") from None
    sha = payload.get("sha") if isinstance(payload, dict) else None
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise ValidationError("GitHub returned an invalid component branch commit")
    return sha.lower()


def set_label(jira: JIRA, issue_key: str, present: bool, label: str = SERVER_LABEL) -> None:
    issue = jira.issue(issue_key)
    labels = list(issue.fields.labels or [])
    if (label in labels) == present:
        return
    # Atomic label operations avoid overwriting unrelated concurrent edits.
    issue.update(update={"labels": [{"add" if present else "remove": label}]})


def check_mismatch_history(jira: JIRA, issue_key: str, labels: set[str],
                           events: list[dict], allowed: frozenset[str],
                           fingerprint: dict | None = None, records: list[dict] | None = None) -> None:
    """Restore an improperly removed mismatch marker and always block that run."""
    if MISMATCH_LABEL in labels:
        raise MismatchBlocked(f"{MISMATCH_LABEL} is present. An allowlisted user must review and remove it.")
    if not events:
        return
    last = events[-1]
    if last["action"] == "remove" and last["account_id"] not in allowed:
        receipt_error = None
        if (fingerprint is not None and records is not None and len(events) >= 2
                and events[-2]["action"] == "add"
                and _matching_receipt(records, fingerprint, events[-2],
                                      events[-3] if len(events) >= 3 else None)):
            try:
                jira.add_comment(issue_key, RECEIPT_PREFIX + json.dumps(fingerprint, sort_keys=True))
            except Exception as exc:
                receipt_error = exc
        try:
            set_label(jira, issue_key, True, MISMATCH_LABEL)
        except Exception as exc:
            raise MismatchBlocked(
                f"Mismatch label removal was unauthorized and restoring {MISMATCH_LABEL} failed; "
                "onboarding remains blocked."
            ) from exc
        if receipt_error is not None:
            raise MismatchBlocked(
                f"Mismatch label removal was unauthorized; {MISMATCH_LABEL} was restored, "
                "but the validation receipt could not be refreshed."
            ) from receipt_error
        raise MismatchBlocked(f"Mismatch label removal was unauthorized; {MISMATCH_LABEL} was restored.")
    if last["action"] != "remove":
        raise MismatchBlocked("Latest mismatch label removal is missing or unauthorized.")
    if len(events) < 2 or events[-2]["action"] != "add":
        raise MismatchBlocked("Mismatch label has no verifiable preceding addition.")


def _timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone missing")
        return parsed
    except (ValueError, AttributeError) as exc:
        raise ValidationError("Jira history timestamp is invalid") from exc


def _validator_fingerprint(schema: Path) -> str:
    paths = [schema, IDENTITIES_FILE, Path(__file__), SCRIPT_DIR / "onboarding_jira_authorization.py",
             SCRIPT_DIR / "validate_dockerfile_policy.py", SCRIPT_DIR / "check_dockerfile_digests.py",
             SCRIPT_DIR / "validate_yaml_schema.py", SCRIPT_DIR / "check_test_repo_overrides.sh",
             SCRIPT_DIR / "download_jira_attachment.py", SCRIPT_DIR / "fetch_jira_details.py"]
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    digest.update(os.environ.get("BUILD_TARGET", "").encode())
    digest.update(os.environ.get("AIOPS_TEST_REPO_MODE", "false").encode())
    return digest.hexdigest()


def _identity(jira, allowed: frozenset[str]) -> str:
    info = jira.myself()
    account = info.get("accountId") if isinstance(info, dict) else None
    if not account or account not in allowed:
        raise ValidationError("Current Jira account is not in the onboarding identity allowlist")
    return account


def _receipts(jira, issue_key: str, allowed: frozenset[str]) -> list[dict]:
    start = 0
    records = []
    expected_total = None
    while True:
        try:
            page = jira._get_json(f"issue/{quote(issue_key, safe='')}/comment",
                                  params={"startAt": start, "maxResults": 100})
            comments, total = page["comments"], page["total"]
            if not isinstance(comments, list) or not isinstance(total, int) or page.get("startAt", start) != start:
                raise ValueError("invalid comment page")
            if expected_total is not None and total != expected_total:
                raise ValueError("comments changed during pagination")
            expected_total = total
            for comment in comments:
                author = (comment.get("author") or {}).get("accountId")
                body = comment.get("body")
                if author not in allowed or not isinstance(body, str) or not body.startswith(RECEIPT_PREFIX):
                    continue
                if comment.get("updated") != comment.get("created"):
                    continue
                try:
                    receipt = json.loads(body[len(RECEIPT_PREFIX):])
                    records.append({"receipt": receipt, "created": comment["created"], "author": author})
                except (ValueError, KeyError, TypeError):
                    continue
            start += len(comments)
            if start == total:
                return records
            if start > total:
                raise ValueError("comments exceed advertised total")
            if not comments or start > 10000:
                raise ValueError("incomplete comment pagination")
        except Exception as exc:
            raise ValidationError(f"Cannot read validation receipt history: {type(exc).__name__}") from exc


def _matching_receipt(records: list[dict], fingerprint: dict, event: dict | None = None,
                      after: dict | None = None) -> bool:
    return any(record["receipt"] == fingerprint and
               (event is None or _timestamp(record["created"]) <= _timestamp(event["created"])) and
               (after is None or _timestamp(record["created"]) > _timestamp(after["created"]))
               for record in records)


def run(jira: JIRA, issue_key: str, workdir: Path, schema: Path) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "server_validation_receipt.json").unlink(missing_ok=True)
    authorized_caller = False
    try:
        allowed = authorization.allowed_accounts(IDENTITIES_FILE)
        _identity(jira, allowed)
        authorized_caller = True
        bot_config = yaml.safe_load(IDENTITIES_FILE.read_text(encoding="utf-8"))
        bot_accounts = frozenset(entry["account_id"] for entry in bot_config["bots"])
        # An allowlisted human may run the preflight, but only bot-authored
        # receipts can authorize a later run to skip the Dockerfile checks.
        details = fetch_jira_details.fetch_issue_as_dict(jira, issue_key)
        (workdir / "component_onboarding_details.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
        attachment = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        target = workdir / ATTACHMENT_NAME
        download_jira_attachment.download_attachment(jira, attachment, str(target))
        attachment_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        inputs = check_schema(target, schema)
        check_branch(inputs)
        head = repository_snapshot(inputs)
        fingerprint = {"issue": issue_key, "attachment_id": str(attachment.id),
                       "attachment_sha256": attachment_hash, "component_head": head,
                       "validator_sha256": _validator_fingerprint(schema)}
        labels = set(jira.issue(issue_key).fields.labels or [])
        server_events = authorization.label_events(jira, issue_key, SERVER_LABEL)
        mismatch_events = authorization.label_events(jira, issue_key, MISMATCH_LABEL)
        # Mismatch reports may be authored by allowlisted humans, while
        # reusable server-validation receipts must still come from a bot.
        records = _receipts(jira, issue_key, allowed)
        bot_records = [record for record in records if record["author"] in bot_accounts]

        check_mismatch_history(jira, issue_key, labels, mismatch_events, allowed, fingerprint, records)

        current_add = server_events[-1] if server_events else None
        if SERVER_LABEL in labels and (current_add is None or current_add["action"] != "add"):
            raise ValidationError("Current server-validation label has no verifiable addition in Jira history")
        valid_marker = (SERVER_LABEL in labels and current_add is not None and
                        current_add["action"] == "add" and current_add["account_id"] in allowed)
        can_skip = valid_marker and _matching_receipt(bot_records, fingerprint, current_add)
        if can_skip and mismatch_events:
            can_skip = _timestamp(current_add["created"]) >= _timestamp(mismatch_events[-1]["created"])
        if can_skip and mismatch_events:
            can_skip = _matching_receipt(records, fingerprint, mismatch_events[-2],
                                         mismatch_events[-3] if len(mismatch_events) >= 3 else None)
        if SERVER_LABEL in labels and not can_skip:
            set_label(jira, issue_key, False)

        if not can_skip:
            mismatch, other_errors = check_dockerfile(inputs, head)
            if head != repository_snapshot(inputs):
                raise ValidationError("Component branch changed during validation; rerun the onboarding workflow")
            latest = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
            if str(latest.id) != str(attachment.id):
                raise ValidationError("Jira attachment changed during validation; rerun the onboarding workflow")
            if other_errors:
                raise ValidationError("Dockerfile policy validation failed:\n" + "\n".join(other_errors))
            if mismatch:
                approved = bool(mismatch_events and mismatch_events[-1]["action"] == "remove" and
                                mismatch_events[-1]["account_id"] in allowed and
                                _matching_receipt(records, fingerprint, mismatch_events[-2],
                                                  mismatch_events[-3] if len(mismatch_events) >= 3 else None))
                if not approved:
                    jira.add_comment(issue_key, RECEIPT_PREFIX + json.dumps(fingerprint, sort_keys=True))
                    set_label(jira, issue_key, True, MISMATCH_LABEL)
                    jira.add_comment(issue_key, "RHEL/UBI version mismatch detected:\n\n" + "\n".join(mismatch)
                                     + "\n\nOnboarding is blocked. An allowlisted DevOps member may review and remove "
                                     f"{MISMATCH_LABEL} to approve this exact input revision.")
                    raise MismatchBlocked("RHEL/UBI mismatch detected; onboarding is blocked pending review.")
        if head != repository_snapshot(inputs):
            raise ValidationError("Component branch changed during validation; rerun the onboarding workflow")
        latest = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        if str(latest.id) != str(attachment.id):
            raise ValidationError("Jira attachment changed during validation; rerun the onboarding workflow")
        if not can_skip:
            jira.add_comment(issue_key, RECEIPT_PREFIX + json.dumps(fingerprint, sort_keys=True))
            set_label(jira, issue_key, True)
        receipt = fingerprint
        verified_details = fetch_jira_details.fetch_issue_as_dict(jira, issue_key)
        (workdir / "component_onboarding_details.json").write_text(json.dumps(verified_details, indent=2), encoding="utf-8")
        # Match the standalone validator's Jira success lifecycle without
        # transitioning resumed Review issues backwards to In Progress.
        set_label(jira, issue_key, True, "validation-successful")
        set_label(jira, issue_key, False, "validation-failed")
        issue = jira.issue(issue_key)
        status = getattr(getattr(issue.fields, "status", None), "name", "")
        if status.lower() in {"open", "new", "to do", "todo"}:
            transitions = jira.transitions(issue)
            target_transition = next((t for t in transitions if t.get("to", {}).get("name", "").lower() == "in progress"), None)
            if target_transition is None:
                raise ValidationError("Jira cannot transition this issue to In Progress")
            jira.transition_issue(issue, target_transition["id"])
        (workdir / "server_validation_receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        print(f"Server validation {'reused' if can_skip else 'passed'} for {issue_key}; "
              f"attachment id={attachment.id}, component head={head or 'not checked (ODH)'}")
    except MismatchBlocked:
        with contextlib.suppress(Exception):
            set_label(jira, issue_key, False)
            set_label(jira, issue_key, False, "validation-successful")
            set_label(jira, issue_key, True, "validation-failed")
        raise
    except (Exception, SystemExit) as exc:
        if authorized_caller:
            with contextlib.suppress(Exception):
                set_label(jira, issue_key, False)
                set_label(jira, issue_key, False, "validation-successful")
                set_label(jira, issue_key, True, "validation-failed")
        detail = str(exc) if not isinstance(exc, SystemExit) else "A Jira fetch/download step failed; see job logs"
        if authorized_caller:
            with contextlib.suppress(Exception):
                jira.add_comment(issue_key, "Server-side onboarding validation failed. Onboarding is blocked.\n\n"
                                 + detail[:3000] + "\n\nCorrect the inputs and rerun onboarding.")
        raise ValidationError(detail) from exc


def verify_current(jira: JIRA, issue_key: str, workdir: Path, schema: Path) -> None:
    """Recheck the validated attachment and branch immediately before write steps."""
    try:
        receipt = json.loads((workdir / "server_validation_receipt.json").read_text(encoding="utf-8"))
        target = workdir / ATTACHMENT_NAME
        inputs = yaml.safe_load(target.read_text(encoding="utf-8"))["inputs"]
        latest = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        allowed = authorization.allowed_accounts(IDENTITIES_FILE)
        labels = set(jira.issue(issue_key).fields.labels or [])
        server_events = authorization.label_events(jira, issue_key, SERVER_LABEL)
        mismatch_events = authorization.label_events(jira, issue_key, MISMATCH_LABEL)
        bot_accounts = frozenset(
            entry["account_id"] for entry in yaml.safe_load(IDENTITIES_FILE.read_text(encoding="utf-8"))["bots"]
        )
        # A human's freshly validated receipt is valid for the immediately
        # following check in the same local run, not for caching across runs.
        account = jira.myself().get("accountId")
        records = _receipts(jira, issue_key, allowed)
        current_records = [record for record in records
                           if record["author"] in bot_accounts or record["author"] == account]
        check_mismatch_history(jira, issue_key, labels, mismatch_events, allowed, receipt, records)
        if (receipt.get("issue") != issue_key or str(latest.id) != receipt.get("attachment_id")
                or hashlib.sha256(target.read_bytes()).hexdigest() != receipt.get("attachment_sha256")
                or repository_snapshot(inputs) != receipt.get("component_head")
                or _validator_fingerprint(schema) != receipt.get("validator_sha256")
                or MISMATCH_LABEL in labels or SERVER_LABEL not in labels
                or not server_events or server_events[-1]["action"] != "add"
                or server_events[-1]["account_id"] not in allowed
                or (mismatch_events and (mismatch_events[-1]["action"] != "remove"
                                         or mismatch_events[-1]["account_id"] not in allowed))):
            raise ValidationError("Validated Jira attachment or component branch changed; rerun onboarding")
        if not _matching_receipt(current_records, receipt, server_events[-1]):
            raise ValidationError("Server validation receipt is missing or untrusted")
        if mismatch_events and (
            len(mismatch_events) < 2 or mismatch_events[-2]["action"] != "add"
            or not _matching_receipt(records, receipt, mismatch_events[-2],
                                     mismatch_events[-3] if len(mismatch_events) >= 3 else None)
        ):
            raise ValidationError("Mismatch approval does not match the validated inputs")
        print(f"Validated inputs remain current for {issue_key}.")
    except (Exception, SystemExit) as exc:
        with contextlib.suppress(Exception):
            set_label(jira, issue_key, False)
        raise ValidationError(f"Could not verify fresh server validation: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jira-url", required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--verify-current", action="store_true", help="Recheck the current run's inputs before writes")
    args = parser.parse_args()
    try:
        email, token = os.environ.get("JIRA_USER_EMAIL"), os.environ.get("JIRA_API_TOKEN")
        if not email or not token:
            raise ValidationError("JIRA_USER_EMAIL and JIRA_API_TOKEN are required")
        issue_key = fetch_jira_details.extract_issue_id(args.jira_url)
        if not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", issue_key):
            raise ValidationError("Invalid Jira issue key")
        jira = JIRA(server=os.environ.get("JIRA_SERVER", "https://redhat.atlassian.net"), basic_auth=(email, token))
        if args.verify_current:
            verify_current(jira, issue_key, args.workdir, args.schema)
        else:
            run(jira, issue_key, args.workdir, args.schema)
        return 0
    except (Exception, SystemExit) as exc:
        print(f"ERROR: Server-side validation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
