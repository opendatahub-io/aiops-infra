"""jira_ops.py -- Jira primitives (dual-mode: CLI + importable)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_scripts_dir = str(Path(__file__).resolve().parent)
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

from jira import JIRA  # noqa: E402
from jira.exceptions import JIRAError  # noqa: E402

import konflux_environment  # noqa: E402

konflux_environment.load()

DEFAULT_JIRA_URL = "https://redhat.atlassian.net"
JIRA_REQUEST_TIMEOUT_SECONDS = 30


class JiraSearchError(RuntimeError):
    """Raised when a Jira JQL search fails.

    A search failure must NEVER be reported as an empty result — an empty list
    is indistinguishable from a failed query, which is exactly how the
    `label in (...)` silent-empty tenant bug hid conforma tickets. Callers must
    be able to distinguish "no matches" (returned) from "query failed" (raised).
    """

    def __init__(self, message: str, jql: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.jql = jql
        self.status = status

    def to_dict(self) -> dict:
        result: dict = {"error": self.message, "jql": self.jql}
        if self.status is not None:
            result["status"] = self.status
        return result


def get_client(url: str | None = None, email: str | None = None, token: str | None = None) -> JIRA:
    """Get authenticated Jira client. Auto-discovers credentials from environment."""
    resolved_url = url or os.environ.get("JIRA_URL", DEFAULT_JIRA_URL)
    resolved_email = email or os.environ.get("JIRA_EMAIL")
    resolved_token = token or os.environ.get("JIRA_API_TOKEN")

    if not resolved_email:
        raise ValueError("JIRA_EMAIL is not set. Add to ~/.conforma/.env: JIRA_EMAIL=you@redhat.com")
    if not resolved_token:
        raise ValueError(
            "JIRA_API_TOKEN is not set. "
            "Create a token at: https://id.atlassian.com/manage-profile/security/api-tokens — "
            "then add to ~/.conforma/.env: JIRA_API_TOKEN=ATATT3x..."
        )

    return JIRA(
        server=resolved_url,
        basic_auth=(resolved_email, resolved_token),
        timeout=JIRA_REQUEST_TIMEOUT_SECONDS,
    )


get_jira_client = get_client


def _issue_url(client: JIRA, issue_key: str) -> str:
    server = client._options.get("server", DEFAULT_JIRA_URL).rstrip("/")
    return f"{server}/browse/{issue_key}"


def verify_auth(url: str | None = None) -> dict:
    """Check auth works. Returns {"ok": bool, "user": str|None, "error": str|None}."""
    try:
        client = get_client(url=url)
        myself = client.myself()
        user = myself.get("displayName") or myself.get("emailAddress") or myself.get("accountId")
        return {"ok": True, "user": user, "error": None}
    except Exception as exc:
        return {"ok": False, "user": None, "error": str(exc)}


def _serialize_custom_field(value):
    """Serialize Jira custom-field values into JSON-safe id/name mappings."""
    if value is None:
        return None
    if isinstance(value, list):
        return [_serialize_custom_field(item) for item in value]
    result = {}
    for attribute in ("id", "name", "value", "key"):
        if hasattr(value, attribute):
            attribute_value = getattr(value, attribute)
            if attribute_value is not None:
                result[attribute] = str(attribute_value)
    return result or value


def get_issue(issue_key: str, fields: list[str] | None = None) -> dict:
    """Get issue details.

    Args:
        issue_key: Jira issue key (e.g. "RHOAIENG-123").
        fields: Optional list of fields to return. Supported values:
            key, summary, status, issue_type, assignee (always included),
            description, labels, created, creator, reporter, components,
            fix_versions, priority, resolution, security, url, and arbitrary
            Jira custom field IDs such as ``customfield_10001``.
            If None, returns the base set (key/summary/status/issue_type/assignee).
    """
    extra = set(fields or [])
    try:
        client = get_client()
        issue = client.issue(issue_key)
        assignee = None
        if issue.fields.assignee is not None:
            assignee = getattr(issue.fields.assignee, "displayName", None)
        result: dict = {
            "key": issue.key,
            "summary": issue.fields.summary,
            "status": issue.fields.status.name,
            "issue_type": issue.fields.issuetype.name,
            "assignee": assignee,
        }
        if extra:
            if "description" in extra:
                result["description"] = issue.fields.description
            if "labels" in extra:
                result["labels"] = issue.fields.labels
            if "created" in extra:
                result["created"] = str(issue.fields.created)
            if "creator" in extra:
                result["creator"] = getattr(issue.fields.creator, "displayName", None) if issue.fields.creator else None
            if "reporter" in extra:
                result["reporter"] = (
                    getattr(issue.fields.reporter, "displayName", None) if issue.fields.reporter else None
                )
            if "components" in extra:
                result["components"] = [c.name for c in issue.fields.components] if issue.fields.components else []
            if "fix_versions" in extra:
                result["fix_versions"] = [v.name for v in issue.fields.fixVersions] if issue.fields.fixVersions else []
            if "priority" in extra:
                result["priority"] = issue.fields.priority.name if issue.fields.priority else None
            if "resolution" in extra:
                result["resolution"] = issue.fields.resolution.name if issue.fields.resolution else None
            if "security" in extra:
                security = getattr(issue.fields, "security", None)
                result["security"] = getattr(security, "name", None) if security else None
            if "url" in extra:
                result["url"] = _issue_url(client, issue.key)
            for field_name in sorted(extra):
                if field_name.startswith("customfield_"):
                    missing = object()
                    value = getattr(issue.fields, field_name, missing)
                    if value is missing:
                        result.setdefault("field_errors", []).append(f"{field_name} unavailable")
                    else:
                        result[field_name] = _serialize_custom_field(value)
        return result
    except JIRAError as exc:
        return {"key": issue_key, "error": str(exc)}
    except Exception as exc:
        return {"key": issue_key, "error": str(exc)}


def get_comments(issue_key: str) -> dict:
    """Get all comments for an issue.

    Returns {"ok": True, "comments": [{"id": str, "author": str, "body": str, "created": str}]}
    """
    try:
        client = get_client()
        issue = client.issue(issue_key, fields="comment")
        comments = []
        for c in issue.fields.comment.comments:
            author = getattr(c.author, "displayName", "") if c.author else ""
            comments.append(
                {
                    "id": c.id,
                    "author": author,
                    "body": c.body or "",
                    "created": str(c.created),
                }
            )
        return {"ok": True, "comments": comments}
    except JIRAError as exc:
        return {"ok": False, "comments": [], "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "comments": [], "error": str(exc)}


def get_issue_history(issue_key: str) -> dict:
    """Get available Jira changelog evidence without treating access failure as empty."""
    try:
        client = get_client()
        issue = client.issue(issue_key, expand="changelog")
        histories = []
        for history in getattr(getattr(issue, "changelog", None), "histories", []) or []:
            histories.append(
                {
                    "id": str(getattr(history, "id", "")),
                    "author": getattr(getattr(history, "author", None), "displayName", ""),
                    "created": str(getattr(history, "created", "")),
                    "items": [
                        {
                            "field": getattr(item, "field", ""),
                            "from": getattr(item, "fromString", None),
                            "to": getattr(item, "toString", None),
                        }
                        for item in getattr(history, "items", []) or []
                    ],
                }
            )
        return {"ok": True, "history": histories}
    except JIRAError as exc:
        return {"ok": False, "history": [], "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "history": [], "error": str(exc)}


def add_comment(issue_key: str, body: str) -> dict:
    """Add a comment to an issue.

    Returns {"key": str, "comment_id": str, "ok": True} on success.
    """
    try:
        client = get_client()
        comment = client.add_comment(issue_key, body)
        return {"key": issue_key, "comment_id": comment.id, "ok": True}
    except JIRAError as exc:
        return {"key": issue_key, "ok": False, "error": str(exc)}
    except Exception as exc:
        return {"key": issue_key, "ok": False, "error": str(exc)}


def create_issue(
    project: str,
    summary: str,
    description: str | dict | None = None,
    issue_type: str = "Task",
    components: list[str] | None = None,
    labels: list[str] | None = None,
    priority: str | None = None,
    extra_fields: dict | None = None,
) -> dict:
    """Create issue. Returns a key/url or structured failure metadata.

    Args:
        description: Plain text string or ADF dict (Atlassian Document Format).
        extra_fields: Additional fields dict merged directly into the create payload.
    """
    try:
        client = get_client()
        fields: dict = {
            "project": {"key": project},
            "summary": summary,
            "issuetype": {"name": issue_type},
        }
        if description is not None:
            fields["description"] = description
        if components:
            fields["components"] = [{"name": c} for c in components]
        if labels:
            fields["labels"] = labels
        if priority:
            fields["priority"] = {"name": priority}
        if extra_fields:
            fields.update(extra_fields)
        issue = client.create_issue(fields=fields)
        return {"key": issue.key, "url": _issue_url(client, issue.key)}
    except Exception as exc:
        retryable, ambiguous = _classify_create_failure(exc)
        return {
            "key": None,
            "url": None,
            "error": _sanitize_error(str(exc)),
            "retryable": retryable,
            "ambiguous": ambiguous,
        }


def _sanitize_error(message: str) -> str:
    """Remove configured Jira credentials from user-facing error text."""
    sanitized = message
    for secret_name in ("JIRA_API_TOKEN", "JIRA_EMAIL"):
        secret = os.environ.get(secret_name)
        if secret:
            sanitized = sanitized.replace(secret, "[redacted]")
    return sanitized


def _exception_status(exc: Exception) -> int | None:
    """Extract an HTTP status from Jira errors and compatible response objects."""
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _classify_create_failure(exc: Exception) -> tuple[bool, bool]:
    """Return ``(retryable, ambiguous)`` for a Jira create failure."""
    status = _exception_status(exc)
    if status in (400, 401, 403) or isinstance(exc, (ValueError, KeyError)):
        return False, False
    if status in (408, 429) or (status is not None and status >= 500):
        return True, True
    name = type(exc).__name__.lower()
    module = type(exc).__module__.lower()
    transport = isinstance(exc, (TimeoutError, ConnectionError)) or any(
        marker in name or marker in module for marker in ("timeout", "connection", "transport", "request")
    )
    return transport, transport


def update_issue(
    issue_key: str,
    summary: str | None = None,
    description: str | None = None,
    labels: list[str] | None = None,
    components: list[str] | None = None,
    priority: str | None = None,
    extra_fields: dict | None = None,
) -> dict:
    """Update issue fields. Returns {"key": str, "updated": list[str], "error": str|None}.

    Only fields whose value is not None are updated. ``components`` replaces the
    full component list (callers that want a union must pass the union explicitly).
    ``extra_fields`` merges arbitrary fields (e.g. customfields) into the update payload.
    """
    fields: dict = {}
    updated: list[str] = []

    if summary is not None:
        fields["summary"] = summary
        updated.append("summary")
    if description is not None:
        fields["description"] = description
        updated.append("description")
    if labels is not None:
        fields["labels"] = labels
        updated.append("labels")
    if components is not None:
        fields["components"] = [{"name": c} for c in components]
        updated.append("components")
    if priority is not None:
        fields["priority"] = {"name": priority}
        updated.append("priority")
    if extra_fields:
        fields.update(extra_fields)
        updated.extend(sorted(extra_fields))

    if not fields:
        return {"key": issue_key, "updated": [], "error": "No fields to update"}

    try:
        client = get_client()
        issue = client.issue(issue_key)
        issue.update(fields=fields)
        return {"key": issue_key, "updated": updated}
    except JIRAError as exc:
        return {"key": issue_key, "updated": [], "error": str(exc)}
    except Exception as exc:
        return {"key": issue_key, "updated": [], "error": str(exc)}


def add_watchers(issue_key: str, account_ids: list[str]) -> dict:
    """Add watchers. Returns {"added": list, "failed": list}."""
    added: list[str] = []
    failed: list[str] = []

    try:
        client = get_client()
        for account_id in account_ids:
            try:
                client.add_watcher(issue_key, account_id)
                added.append(account_id)
            except Exception:
                failed.append(account_id)
        return {"added": added, "failed": failed}
    except Exception as exc:
        remaining = [account_id for account_id in account_ids if account_id not in added]
        return {"added": added, "failed": remaining, "error": str(exc)}


def search_user(display_name: str) -> dict:
    """Find user by display name. Returns {"account_id": str|None, "display_name": str, "found": bool}."""
    try:
        client = get_client()
        users = client.search_users(query=display_name, maxResults=10)
        for user in users:
            if user.displayName.lower() == display_name.lower():
                return {
                    "account_id": user.accountId,
                    "display_name": user.displayName,
                    "found": True,
                }
        return {
            "account_id": None,
            "display_name": display_name,
            "found": False,
        }
    except Exception as exc:
        return {
            "account_id": None,
            "display_name": display_name,
            "found": False,
            "error": str(exc),
        }


def search_issues(jql: str, max_results: int = 50, fields: list[str] | None = None, start_at: int = 0) -> dict:
    """Search issues via JQL. Returns {"issues": list[dict], "total": int}.

    A genuine zero-match result is returned as {"issues": [], "total": 0} with NO
    error. A Jira API failure (bad JQL, unknown field, auth) is surfaced by
    raising JiraSearchError - never masked as an empty result.

    Supported ``fields`` (any subset; default = key/summary/status/issuetype/assignee):
        key, summary, status, issuetype, assignee, created, description, labels,
        fixVersions, priority, components, target_versions, affected_versions.
    """
    default_fields = ["key", "summary", "status", "issuetype", "assignee"]
    requested = fields if fields else default_fields
    field_str = ",".join(requested)

    client = get_client()
    try:
        issues = client.search_issues(jql, maxResults=max_results, startAt=start_at, fields=field_str)
    except JIRAError as exc:
        raise JiraSearchError(message=str(exc), jql=jql, status=getattr(exc, "status_code", None)) from exc
    except Exception as exc:
        raise JiraSearchError(message=str(exc), jql=jql, status=None) from exc

    results = []
    for issue in issues:
        entry: dict = {"key": issue.key, "url": _issue_url(client, issue.key)}
        if "summary" in requested:
            entry["summary"] = issue.fields.summary
        if "status" in requested:
            entry["status"] = str(issue.fields.status)
        if "issuetype" in requested:
            entry["type"] = str(issue.fields.issuetype)
        if "assignee" in requested:
            assignee = issue.fields.assignee
            entry["assignee"] = str(assignee) if assignee else "Unassigned"
        if "created" in requested:
            entry["created"] = str(issue.fields.created)
        if "description" in requested:
            entry["description"] = issue.fields.description
        if "labels" in requested:
            entry["labels"] = issue.fields.labels
        if "fixVersions" in requested:
            entry["fix_versions"] = [v.name for v in issue.fields.fixVersions] if issue.fields.fixVersions else []
        if "priority" in requested:
            priority = issue.fields.priority
            entry["priority"] = str(priority) if priority else None
        if "components" in requested:
            components = issue.fields.components
            entry["components"] = [c.name for c in components] if components else []
        if "target_versions" in requested:
            missing = object()
            target_versions = getattr(issue.fields, "customfield_10855", missing)
            if target_versions is missing:
                entry.setdefault("field_errors", []).append("customfield_10855 unavailable")
                entry["target_versions"] = []
            else:
                entry["target_versions"] = [v.name for v in target_versions] if target_versions else []
        if "affected_versions" in requested:
            missing = object()
            affected_versions = getattr(issue.fields, "versions", missing)
            if affected_versions is missing:
                entry.setdefault("field_errors", []).append("versions unavailable")
                entry["affected_versions"] = []
            else:
                entry["affected_versions"] = [v.name for v in affected_versions] if affected_versions else []
        if "issuelinks" in requested:
            entry["links"] = [
                {
                    "type": getattr(getattr(link, "type", None), "name", ""),
                    "direction": "outward" if hasattr(link, "outwardIssue") else "inward",
                    "key": getattr(
                        getattr(link, "outwardIssue", None) or getattr(link, "inwardIssue", None),
                        "key",
                        "",
                    ),
                }
                for link in getattr(issue.fields, "issuelinks", []) or []
            ]
        results.append(entry)

    return {"issues": results, "total": issues.total, "start_at": start_at, "max_results": max_results}


def search_issues_paginated(jql: str, max_results: int = 100, fields: list[str] | None = None) -> dict:
    """Fetch every Jira result and retain auditable pagination metadata."""
    if max_results <= 0:
        raise ValueError("max_results must be positive")
    all_issues: list[dict] = []
    total: int | None = None
    pages: list[dict] = []
    start_at = 0
    while total is None or start_at < total:
        page = search_issues(jql, max_results=max_results, fields=fields, start_at=start_at)
        page_total = int(page.get("total", 0))
        if total is None:
            total = page_total
        page_issues = page.get("issues", [])
        all_issues.extend(page_issues)
        pages.append({"start_at": start_at, "count": len(page_issues), "total": page_total})
        if not page_issues or len(page_issues) < max_results:
            break
        start_at += len(page_issues)
    complete = total is not None and len(all_issues) >= total
    return {
        "issues": all_issues,
        "total": total or 0,
        "complete": complete,
        "pages": pages,
    }


def link_issues(from_key: str, to_key: str, link_type: str = "Related") -> dict:
    """Link two issues."""
    try:
        client = get_client()
        client.create_issue_link(link_type, from_key, to_key)
        return {
            "from_key": from_key,
            "to_key": to_key,
            "link_type": link_type,
            "ok": True,
        }
    except JIRAError as exc:
        return {
            "from_key": from_key,
            "to_key": to_key,
            "link_type": link_type,
            "ok": False,
            "error": str(exc),
        }
    except Exception as exc:
        return {
            "from_key": from_key,
            "to_key": to_key,
            "link_type": link_type,
            "ok": False,
            "error": str(exc),
        }


def get_issue_link_types() -> list[str]:
    """Return the available Jira issue-link type names in API order."""
    client = get_client()
    link_types = client.issue_link_types()
    names = [
        str(getattr(link_type, "name", "")).strip() for link_type in link_types if getattr(link_type, "name", None)
    ]
    return [name for name in names if name]


def delete_issue_link(link_id: str) -> dict:
    """Delete an issue link by ID.

    Returns {"ok": True, "link_id": str} on success.
    """
    try:
        client = get_client()
        client._session.delete(f"{client._options['server']}/rest/api/2/issueLink/{link_id}")
        return {"ok": True, "link_id": link_id}
    except JIRAError as exc:
        return {"ok": False, "link_id": link_id, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "link_id": link_id, "error": str(exc)}


def transition_issue(issue_key: str, transition_name: str, resolution: str | None = None) -> dict:
    """Transition issue status.

    Args:
        issue_key: Jira issue key.
        transition_name: Name of the transition or target status.
        resolution: Optional resolution name (e.g. "Duplicate", "Done", "Won't Do").
            Required by some transitions like "Closed".
    """
    try:
        client = get_client()
        issue = client.issue(issue_key)
        current_status = issue.fields.status.name
        transitions = client.transitions(issue)
        match = next(
            (
                transition
                for transition in transitions
                if transition["name"].lower() == transition_name.lower()
                or transition["to"]["name"].lower() == transition_name.lower()
            ),
            None,
        )
        if match is None:
            return {
                "key": issue_key,
                "ok": False,
                "current_status": current_status,
                "error": f"Transition '{transition_name}' not found",
                "available_transitions": [transition["name"] for transition in transitions],
            }

        fields: dict = {}
        if resolution:
            fields["resolution"] = {"name": resolution}

        client.transition_issue(issue, match["id"], fields=fields if fields else None)
        return {
            "key": issue_key,
            "ok": True,
            "from_status": current_status,
            "to_status": match["to"]["name"],
            "resolution": resolution,
        }
    except JIRAError as exc:
        return {"key": issue_key, "ok": False, "error": str(exc)}
    except Exception as exc:
        return {"key": issue_key, "ok": False, "error": str(exc)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Jira primitives")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("verify-auth")

    get_issue_parser = sub.add_parser("get-issue")
    get_issue_parser.add_argument("--key", required=True)
    get_issue_parser.add_argument(
        "--fields",
        default=None,
        help="Comma-separated extra fields: description,labels,created,creator,reporter,components,fix_versions,priority,resolution,url",
    )

    add_comment_parser = sub.add_parser("add-comment")
    add_comment_parser.add_argument("--key", required=True)
    add_comment_parser.add_argument("--body", required=True)

    create_issue_parser = sub.add_parser("create-issue")
    create_issue_parser.add_argument("--project", required=True)
    create_issue_parser.add_argument("--summary", required=True)
    create_issue_parser.add_argument("--description", required=True)
    create_issue_parser.add_argument("--issue-type", default="Task")
    create_issue_parser.add_argument("--components", default=None, help="Comma-separated Jira Component names")

    update_issue_parser = sub.add_parser("update-issue")
    update_issue_parser.add_argument("--key", required=True)
    update_issue_parser.add_argument("--summary")
    update_issue_parser.add_argument("--description")
    update_issue_parser.add_argument("--labels", nargs="*", default=None)

    search_parser = sub.add_parser("search")
    search_parser.add_argument("--jql", required=True, help="JQL query string")
    search_parser.add_argument("--max-results", type=int, default=50)
    search_parser.add_argument(
        "--fields",
        default=None,
        help="Comma-separated fields: key,summary,status,issuetype,assignee,created,labels,"
        "fixVersions,priority,components,target_versions,description",
    )

    search_user_parser = sub.add_parser("search-user")
    search_user_parser.add_argument("--name", required=True)

    link_issues_parser = sub.add_parser("link-issues")
    link_issues_parser.add_argument("--from", dest="from_key", required=True)
    link_issues_parser.add_argument("--to", dest="to_key", required=True)
    link_issues_parser.add_argument("--link-type", default="Related")

    transition_parser = sub.add_parser("transition")
    transition_parser.add_argument("--key", required=True)
    transition_parser.add_argument("--transition", required=True)
    transition_parser.add_argument(
        "--resolution", default=None, help="Resolution name (e.g. Duplicate, Done, Won't Do)"
    )

    args = parser.parse_args()

    if args.command == "verify-auth":
        result = verify_auth()
    elif args.command == "get-issue":
        field_list = [f.strip() for f in args.fields.split(",")] if args.fields else None
        result = get_issue(args.key, fields=field_list)
    elif args.command == "add-comment":
        result = add_comment(args.key, args.body)
    elif args.command == "create-issue":
        comp_list = [c.strip() for c in args.components.split(",")] if args.components else None
        result = create_issue(args.project, args.summary, args.description, args.issue_type, components=comp_list)
    elif args.command == "update-issue":
        result = update_issue(args.key, summary=args.summary, description=args.description, labels=args.labels)
    elif args.command == "search":
        field_list = [f.strip() for f in args.fields.split(",")] if args.fields else None
        try:
            result = search_issues(args.jql, max_results=args.max_results, fields=field_list)
        except JiraSearchError as exc:
            print(json.dumps(exc.to_dict()), file=sys.stderr)
            raise SystemExit(1)
    elif args.command == "search-user":
        result = search_user(args.name)
    elif args.command == "link-issues":
        result = link_issues(args.from_key, args.to_key, args.link_type)
    elif args.command == "transition":
        result = transition_issue(args.key, args.transition, resolution=args.resolution)
    else:
        parser.print_help()
        raise SystemExit(1)

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
