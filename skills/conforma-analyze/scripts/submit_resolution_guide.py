#!/usr/bin/env python3
"""submit_resolution_guide — Submit a Conforma Resolution Guide to the conforma-reporter repo.

PUBLIC API:
    submit_resolution_guide(guide_file, release, environment, repo, message, submit, metadata_file, run_dir) -> dict  [line 195]
    main() -> int  [line 249]

INTERNAL SECTIONS:
    Main: _get_github_token, _gh_headers, _get_existing_file_sha, _check_branch_exists, _resolve_old_path, ... (+1 more)

DEPENDENCIES: argparse, base64, conforma_constants, conforma_context_ops, json, os, pathlib, requests, subprocess, sys

"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

import requests

import _setup_env  # noqa: F401 -- loads ~/.conforma/.env and adds scripts/ to sys.path

import conforma_context_ops  # noqa: E402
from conforma_constants import CONFORMA_REPORTER_REPO, GITHUB_API, RESOLUTION_GUIDE_FILENAME  # noqa: E402
from github_ops import get_token as _get_github_token  # noqa: F401

DEFAULT_FILENAME = RESOLUTION_GUIDE_FILENAME


def build_submission_prompt(
    guide_file: str,
    release: str,
    environment: str,
    repo: str = CONFORMA_REPORTER_REPO,
    message: str | None = None,
    run_id: str | None = None,
    metadata_file: str | None = None,
) -> dict:
    """Build the deterministic, user-facing submission prompt without network access."""
    guide_path = Path(guide_file)
    target_path = f"{environment}/{DEFAULT_FILENAME}"
    commit_message = message or f"Update conforma resolution guide for {release}"
    return {
        "url": f"https://github.com/{repo}/blob/{release}/{target_path}",
        "target_path": target_path,
        "branch": release,
        "repo": repo,
        "message": commit_message,
        "local_guide_file": str(guide_path),
        "preview_fingerprint": submission_fingerprint(
            guide_path,
            release,
            environment,
            repo,
            commit_message,
            run_id,
            metadata_file,
        ),
        "committed": False,
        "dry_run": True,
        "question_text": f"Submit {target_path} to GitHub ({repo}, branch {release})?",
        "question_options": ["Yes, submit", "No, skip"],
        "skip_display": f"Skipping submission. The resolution guide is saved locally at [{guide_path.name}]({guide_path}).",
    }


def _gh_headers() -> dict[str, str]:
    token = _get_github_token()
    return {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _get_existing_file_sha(repo: str, path: str, branch: str) -> str | None:
    """Check if file already exists on the branch. Returns SHA if it does."""
    url = f"{GITHUB_API}/repos/{repo}/contents/{path}?ref={branch}"
    try:
        resp = requests.get(url, headers=_gh_headers(), timeout=30)
        if resp.status_code != 200:
            return None
        return resp.json().get("sha")
    except (requests.RequestException, json.JSONDecodeError, KeyError):
        return None


def _check_branch_exists(repo: str, branch: str) -> bool:
    """Verify the branch exists."""
    url = f"{GITHUB_API}/repos/{repo}/branches/{branch}"
    try:
        resp = requests.get(url, headers=_gh_headers(), timeout=15)
        return resp.status_code == 200
    except requests.RequestException:
        return False


def _resolve_old_path(metadata_file: str | None, release: str) -> str | None:
    """Derive the legacy target path from metadata for cleanup.

    Returns the old path (e.g. prod/future/build_type_latest/conforma-violations-resolution-guide.md)
    or None if metadata is unavailable.
    """
    if not metadata_file:
        return None

    meta_path = Path(metadata_file)
    if not meta_path.exists():
        return None

    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        source_path = meta["releases"][release]["source_path"]
        old_dir = str(Path(source_path).parent)
        return f"{old_dir.rstrip('/')}/conforma-violations-resolution-guide.md"
    except (json.JSONDecodeError, KeyError, TypeError):
        return None


def submission_fingerprint(
    guide_path: Path,
    release: str,
    environment: str,
    repo: str,
    message: str,
    run_id: str | None,
    metadata_file: str | None,
) -> str:
    """Fingerprint the exact guide artifact and destination selected for publication."""
    guide_sha256 = hashlib.sha256(guide_path.read_bytes()).hexdigest()
    metadata_path = Path(metadata_file) if metadata_file else None
    metadata_sha256 = (
        hashlib.sha256(metadata_path.read_bytes()).hexdigest()
        if metadata_path is not None and metadata_path.is_file()
        else None
    )
    identity = {
        "run_id": run_id,
        "guide_sha256": guide_sha256,
        "release": release,
        "environment": environment,
        "repo": repo,
        "message": message,
        "target_path": f"{environment}/{DEFAULT_FILENAME}",
        "legacy_path": _resolve_old_path(metadata_file, release),
        "metadata_sha256": metadata_sha256,
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def _validate_submission_metadata(metadata_file: str | None, release: str) -> None:
    """Require supplied cleanup metadata to be readable and current for this release."""
    if metadata_file is None:
        return

    metadata_path = Path(metadata_file)
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Current fetch metadata could not be read: {metadata_path}") from exc

    releases = metadata.get("releases") if isinstance(metadata, dict) else None
    release_metadata = releases.get(release) if isinstance(releases, dict) else None
    if not isinstance(release_metadata, dict):
        raise ValueError(f"Current fetch metadata has no entry for release '{release}'")
    if not isinstance(release_metadata.get("source_path"), str) or not release_metadata["source_path"]:
        raise ValueError(f"Current fetch metadata has no source path for release '{release}'")


def _validate_generated_guide(
    run_dir: Path,
    guide_path: Path,
) -> dict:
    """Require the artifact to match the completed guide generated in this run."""
    context = conforma_context_ops.load(run_dir)
    if not isinstance(context, dict):
        raise ValueError("Active Conforma context is malformed")
    steps = context.get("steps")
    if not isinstance(steps, dict):
        raise ValueError("Active Conforma context has no resolution guide step")
    step = steps.get("resolution_guide")
    if not isinstance(step, dict) or step.get("status") != "completed":
        raise ValueError("A completed resolution guide is required before submission")
    recorded_path = step.get("guide_file")
    if not isinstance(recorded_path, str) or not recorded_path:
        raise ValueError("The active run does not identify its generated resolution guide")
    expected_path = Path(recorded_path).expanduser()
    if not expected_path.is_absolute():
        expected_path = run_dir / expected_path
    if expected_path.resolve() != guide_path.resolve():
        raise ValueError("The guide file does not match the completed artifact in the active run")
    return context


def _validate_publication_context(
    context: dict,
    release: str,
    environment: str,
    metadata_file: str | None,
) -> None:
    """Require the publication target and metadata to match the active run."""
    application = context.get("application")
    if not isinstance(application, dict) or application.get("release") != release:
        raise ValueError("The requested release does not match the active run")
    if context.get("environment", "prod") != environment:
        raise ValueError("The requested environment does not match the active run")
    _validate_submission_metadata(metadata_file, release)


def _delete_file_if_exists(repo: str, path: str, branch: str, message: str) -> dict | None:
    """Delete a file from the repo if it exists. Returns result dict or None."""
    sha = _get_existing_file_sha(repo, path, branch)
    if not sha:
        return None
    url = f"{GITHUB_API}/repos/{repo}/contents/{path}"
    payload = {"message": message, "sha": sha, "branch": branch}
    try:
        resp = requests.delete(url, headers=_gh_headers(), json=payload, timeout=60)
        if resp.status_code == 200:
            return {"deleted": path, "branch": branch}
    except requests.RequestException:
        pass
    return None


def submit_resolution_guide(
    guide_file: str,
    release: str,
    environment: str,
    repo: str = CONFORMA_REPORTER_REPO,
    message: str | None = None,
    submit: bool = False,
    metadata_file: str | None = None,
    run_dir: str | Path | None = None,
) -> dict:
    """Submit the resolution guide to the environment-specific directory on GitHub.

    The guide is placed at ``{environment}/conforma-resolution-guide.md``
    (e.g. ``stage/conforma-resolution-guide.md``).

    Without ``submit=True``, returns a read-only preview. Publication requires
    an active run, the exact generated guide, and shared write authorization.
    """
    guide_path = Path(guide_file)
    if not guide_path.exists():
        return {"error": f"Guide file not found: {guide_file}", "committed": False}

    target_path = f"{environment}/{DEFAULT_FILENAME}"
    commit_message = message or f"Update conforma resolution guide for {release}"

    active_run = None
    context = None
    try:
        active_run = conforma_context_ops.discover_run_dir(run_dir)
        context = _validate_generated_guide(active_run, guide_path)
    except FileNotFoundError:
        if submit or run_dir is not None:
            return {"error": "No active Conforma run is available for guide submission", "committed": False}
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return {"error": str(exc), "committed": False}

    execution_mode = context.get("execution_mode", "interactive") if context else "interactive"
    if execution_mode not in ("interactive", "unattended_all_writes"):
        return {"error": "The active run has an unsupported execution mode", "committed": False}

    preview = build_submission_prompt(
        guide_file=guide_file,
        release=release,
        environment=environment,
        repo=repo,
        message=message,
        run_id=active_run.name if active_run else None,
        metadata_file=metadata_file,
    )
    preview_fingerprint = preview["preview_fingerprint"]
    if active_run is not None and not submit:
        conforma_context_ops.put(active_run, "steps.resolution_guide.preview_fingerprint", preview_fingerprint)

    if execution_mode == "unattended_all_writes":
        preview.pop("question_text", None)
        preview.pop("question_options", None)
        preview["unattended_action"] = "continue"

    if not submit:
        return preview

    if active_run is None:
        return {"error": "Guide publication requires an active Conforma run", "committed": False}

    try:
        _validate_publication_context(context, release, environment, metadata_file)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return {"error": str(exc), "committed": False, "preview_fingerprint": preview_fingerprint}

    authorization = conforma_context_ops.resolve_write_authorization(
        active_run,
        "resolution_guide",
        preview_fingerprint,
    )
    if not authorization.get("authorized"):
        return {
            "error": f"Guide publication authorization failed: {authorization.get('reason', 'unknown reason')}",
            "committed": False,
            "preview_fingerprint": preview_fingerprint,
        }

    if not _check_branch_exists(repo, release):
        return {
            "error": f"Branch '{release}' not found in {repo}",
            "committed": False,
        }

    existing_sha = _get_existing_file_sha(repo, target_path, release)

    content_bytes = guide_path.read_bytes()
    content_b64 = base64.b64encode(content_bytes).decode("ascii")

    payload: dict = {
        "message": commit_message,
        "content": content_b64,
        "branch": release,
    }
    if existing_sha:
        payload["sha"] = existing_sha

    url = f"{GITHUB_API}/repos/{repo}/contents/{target_path}"
    try:
        resp = requests.put(url, headers=_gh_headers(), json=payload, timeout=60)
    except requests.RequestException as exc:
        return {"error": f"GitHub API request failed: {exc}", "committed": False}

    if resp.status_code not in (200, 201):
        error_detail = ""
        try:
            err_data = resp.json()
            error_detail = err_data.get("message", resp.text[:200])
        except (json.JSONDecodeError, ValueError):
            error_detail = resp.text[:200] if resp.text else "Unknown error"

        if "protected branch" in error_detail.lower():
            return {
                "error": f"Cannot commit to {release}: {error_detail}. "
                "Branch may be protected — consider using PR mode.",
                "committed": False,
            }
        return {"error": f"GitHub API error {resp.status_code}: {error_detail}", "committed": False}

    try:
        result = resp.json()
        file_url = result.get("content", {}).get("html_url", "")
        file_sha = result.get("content", {}).get("sha", "")
    except (json.JSONDecodeError, KeyError):
        file_url = f"https://github.com/{repo}/blob/{release}/{target_path}"
        file_sha = ""

    result_dict: dict = {
        "url": file_url,
        "sha": file_sha,
        "target_path": target_path,
        "branch": release,
        "repo": repo,
        "committed": True,
        "overwritten": existing_sha is not None,
        "preview_fingerprint": preview_fingerprint,
        "write_authorization": authorization,
    }

    cleaned = []
    old_path = _resolve_old_path(metadata_file, release)
    if old_path:
        cleanup = _delete_file_if_exists(
            repo,
            old_path,
            release,
            f"Remove legacy resolution guide from {old_path}",
        )
        if cleanup:
            cleaned.append(cleanup["deleted"])

    root_legacy = DEFAULT_FILENAME
    if root_legacy != target_path:
        cleanup = _delete_file_if_exists(
            repo,
            root_legacy,
            release,
            "Remove legacy resolution guide from repo root",
        )
        if cleanup:
            cleaned.append(cleanup["deleted"])

    if cleaned:
        result_dict["cleaned_up"] = cleaned

    return result_dict


def _load_created_jira_keys(run_dir: str | Path | None) -> list[str]:
    """Collect the Jira ticket keys created by the jira_sync step.

    Reads ``jira_sync.json`` from the run directory and returns the unique
    ``groups[].created.key`` values. Defensive: returns an empty list when the
    file is absent, unreadable, or malformed — the guide-URL comment step is
    simply a no-op in that case.
    """
    if not run_dir:
        return []
    sync_path = Path(run_dir) / "jira_sync.json"
    if not sync_path.exists():
        return []
    try:
        data = json.loads(sync_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(data, dict):
        return []

    keys: list[str] = []
    for violation in data.get("violations") or []:
        for group in violation.get("groups") or []:
            created = group.get("created")
            if isinstance(created, dict):
                key = created.get("key")
                if key and key not in keys:
                    keys.append(key)
    return keys


def _post_guide_url_comments(run_dir: str | Path | None, guide_url: str) -> list[str]:
    """Comment the submitted guide URL on the created Jira tickets.

    Non-blocking by design: any failure (missing module, no keys, Jira error)
    is reported to stderr and never fails the submit workflow. Returns the
    action log produced by ``conforma_jira_ticket_ops.add_guide_url_comment``.
    """
    created_keys = _load_created_jira_keys(run_dir)
    if not created_keys:
        return []
    try:
        import conforma_jira_ticket_ops
    except Exception as exc:  # noqa: BLE001 -- non-blocking by design
        print(f"WARNING: Could not import conforma_jira_ticket_ops for guide-URL comments: {exc}", file=sys.stderr)
        return []
    try:
        return conforma_jira_ticket_ops.add_guide_url_comment(created_keys, guide_url)
    except Exception as exc:  # noqa: BLE001 -- non-blocking by design
        print(f"WARNING: Guide-URL comments failed: {exc}", file=sys.stderr)
        return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Submit a Conforma Resolution Guide to GitHub")
    parser.add_argument(
        "--run-dir",
        default=None,
        help="Conforma run directory (auto-discovered from ~/.conforma/.conforma-active if omitted)",
    )
    parser.add_argument("--guide-file", default=None, help="Path to the generated resolution guide markdown")
    parser.add_argument("--release", default=None, help="Branch name (e.g. rhoai-3.5-ea.2)")
    parser.add_argument(
        "--environment",
        default=None,
        choices=["prod", "stage"],
        help="Target environment — determines the directory in the repo",
    )
    parser.add_argument(
        "--metadata-file",
        default=None,
        help="Path to fetch-metadata.json — used to clean up legacy guide from old location",
    )
    parser.add_argument(
        "--repo", default=CONFORMA_REPORTER_REPO, help=f"GitHub repo (default: {CONFORMA_REPORTER_REPO})"
    )
    parser.add_argument("--message", default=None, help="Commit message")
    parser.add_argument("--submit", action="store_true", help="Publish the current authorized guide preview")
    args = parser.parse_args()

    context = None
    run_dir = None
    try:
        run_dir = conforma_context_ops.discover_run_dir(args.run_dir)
        context = conforma_context_ops.load(run_dir)
    except FileNotFoundError:
        if args.run_dir:
            raise

    environment = conforma_context_ops.resolve_arg(args, "environment", context, "environment")
    release = conforma_context_ops.resolve_arg(args, "release", context, "application.release")

    guide_file = args.guide_file
    if guide_file is None and run_dir:
        canonical = Path(run_dir) / RESOLUTION_GUIDE_FILENAME
        if canonical.exists():
            guide_file = str(canonical)
        elif context:
            ctx_guide = conforma_context_ops.get(run_dir, "steps.resolution_guide.guide_file", None)
            if ctx_guide:
                guide_file = str(Path(run_dir) / ctx_guide)
    if guide_file is None:
        print("Error: --guide-file is required when no run context is available", file=sys.stderr)
        return 1

    metadata_file = args.metadata_file
    if metadata_file is None and run_dir:
        candidate = Path(run_dir) / "fetch-metadata.json"
        if candidate.exists():
            metadata_file = str(candidate)

    result = submit_resolution_guide(
        guide_file=guide_file,
        release=release,
        environment=environment,
        repo=args.repo,
        message=args.message,
        submit=args.submit,
        metadata_file=metadata_file,
        run_dir=run_dir,
    )

    if "error" in result:
        if run_dir and args.submit:
            conforma_context_ops.update_step(run_dir, "submit", "failed", result=result)
        print(json.dumps(result, indent=2))
        print(f"ERROR: {result['error']}", file=sys.stderr)
        return 1

    if result.get("dry_run"):
        print(f"DRY RUN: Would commit to {result['url']}", file=sys.stderr)
    else:
        action = "Updated" if result.get("overwritten") else "Created"
        print(f"{action}: {result['url']}", file=sys.stderr)

    if run_dir and args.submit and result.get("committed"):
        jira_comments = _post_guide_url_comments(run_dir, result.get("url", ""))
        result["jira_comments"] = jira_comments
        for action in jira_comments:
            print(action, file=sys.stderr)
        conforma_context_ops.update_step(
            run_dir,
            "submit",
            "completed",
            result=result,
            target_path=result.get("target_path"),
            branch=result.get("branch"),
            repo=result.get("repo"),
            sha=result.get("sha"),
            url=result.get("url"),
            cleaned_up=result.get("cleaned_up", []),
            jira_comments=jira_comments,
        )

    print(json.dumps(result, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
