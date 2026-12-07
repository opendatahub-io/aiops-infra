#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["jira>=3.0.0", "jsonschema>=4.23.0", "pyyaml>=6.0.0"]
# ///
"""Run the current onboarding preflight against freshly downloaded Jira inputs.

The server-validation-successful label is informational: callers must invoke
this preflight on every run and must never use the label to skip validation.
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
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import yaml
from jira import JIRA
from jsonschema import Draft202012Validator

import download_jira_attachment
import fetch_jira_details
from validate_yaml_schema import _is_unsupported_release_category, format_error

SERVER_LABEL = "server-validation-successful"
ATTACHMENT_NAME = "component_onboarding_details.yaml"
SCRIPT_DIR = Path(__file__).resolve().parent


class ValidationError(Exception):
    """A preflight failure that must block the current onboarding run."""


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


def check_dockerfile(inputs: dict, head: str | None = None) -> None:
    if inputs["product_context"] != "RHOAI":
        return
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
    command = [sys.executable, str(SCRIPT_DIR / "check_dockerfile_digests.py"),
               "--dockerfile-url", dockerfile_url(pinned_inputs), "--require-pqc"]
    if os.environ.get("BUILD_TARGET"):
        command.extend(["--target", os.environ["BUILD_TARGET"]])
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise ValidationError("Dockerfile digest/PQC validation failed:\n" + (result.stderr or result.stdout).strip())
    print(result.stdout.strip())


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


def set_label(jira: JIRA, issue_key: str, present: bool) -> None:
    issue = jira.issue(issue_key)
    labels = list(issue.fields.labels or [])
    if (SERVER_LABEL in labels) == present:
        return
    # Atomic label operations avoid overwriting unrelated concurrent edits.
    issue.update(update={"labels": [{"add" if present else "remove": SERVER_LABEL}]})


def run(jira: JIRA, issue_key: str, workdir: Path, schema: Path) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "server_validation_receipt.json").unlink(missing_ok=True)
    try:
        # Remove old success before validation. Failure to clear it blocks the run.
        set_label(jira, issue_key, False)
        details = fetch_jira_details.fetch_issue_as_dict(jira, issue_key)
        (workdir / "component_onboarding_details.json").write_text(json.dumps(details, indent=2), encoding="utf-8")
        attachment = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        # Existing helper writes to its output argument and uses the authenticated session.
        target = workdir / ATTACHMENT_NAME
        download_jira_attachment.download_attachment(jira, attachment, str(target))
        attachment_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        inputs = check_schema(target, schema)
        check_branch(inputs)
        head = repository_snapshot(inputs)
        check_dockerfile(inputs, head)
        if head != repository_snapshot(inputs):
            raise ValidationError("Component branch changed during validation; rerun the onboarding workflow")
        # Prevent a replacement attachment from being accepted as the one validated.
        latest = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        if str(latest.id) != str(attachment.id):
            raise ValidationError("Jira attachment changed during validation; rerun the onboarding workflow")
        set_label(jira, issue_key, True)
        receipt = {"issue": issue_key, "attachment_id": str(attachment.id),
                   "attachment_sha256": attachment_hash, "component_head": head}
        (workdir / "server_validation_receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
        print(f"Server validation passed for {issue_key}; attachment id={attachment.id}, "
              f"sha256={attachment_hash}, component head={head or 'not checked (ODH)'}")
    except (Exception, SystemExit) as exc:
        with contextlib.suppress(Exception):
            set_label(jira, issue_key, False)
        detail = str(exc) if not isinstance(exc, SystemExit) else "A Jira fetch/download step failed; see job logs"
        with contextlib.suppress(Exception):
            jira.add_comment(issue_key, "Server-side onboarding validation failed. Onboarding is blocked.\n\n"
                             + detail[:3000] + "\n\nCorrect the inputs and rerun onboarding.")
        raise ValidationError(detail) from exc


def verify_current(jira: JIRA, issue_key: str, workdir: Path) -> None:
    """Recheck the validated attachment and branch immediately before write steps."""
    try:
        receipt = json.loads((workdir / "server_validation_receipt.json").read_text(encoding="utf-8"))
        target = workdir / ATTACHMENT_NAME
        inputs = yaml.safe_load(target.read_text(encoding="utf-8"))["inputs"]
        latest = download_jira_attachment.find_attachment(jira, issue_key, ATTACHMENT_NAME)
        if (receipt.get("issue") != issue_key or str(latest.id) != receipt.get("attachment_id")
                or hashlib.sha256(target.read_bytes()).hexdigest() != receipt.get("attachment_sha256")
                or repository_snapshot(inputs) != receipt.get("component_head")):
            raise ValidationError("Validated Jira attachment or component branch changed; rerun onboarding")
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
            verify_current(jira, issue_key, args.workdir)
        else:
            run(jira, issue_key, args.workdir, args.schema)
        return 0
    except (Exception, SystemExit) as exc:
        print(f"ERROR: Server-side validation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
