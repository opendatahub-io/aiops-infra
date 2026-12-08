"""jira_ops.py -- Jira primitives (dual-mode: CLI + importable)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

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
        get_server_info=True,
    )


get_jira_client = get_client


def _issue_url(client: JIRA, issue_key: str) -> str:
    server = client._options.get("server", DEFAULT_JIRA_URL).rstrip("/")
    return f"{server}/browse/{issue_key}"


def _request_issue_v3(
    client: JIRA,
    method: str,
    issue_key: str | None = None,
    fields: dict | None = None,
    params: dict | None = None,
    updates: dict | None = None,
):
    """Send an authenticated Jira Cloud REST v3 issue request."""
    server = client._options.get("server", DEFAULT_JIRA_URL).rstrip("/")
    path = "/rest/api/3/issue"
    if issue_key is not None:
        path = f"{path}/{quote(issue_key, safe='')}"
    request_options = {}
    if fields is not None:
        request_options["json"] = {"fields": fields}
        if updates is not None:
            request_options["json"]["update"] = updates
    elif updates is not None:
        request_options["json"] = {"update": updates}
    if params is not None:
        request_options["params"] = params
    response = client._session.request(method, f"{server}{path}", **request_options)
    response.raise_for_status()
    return response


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
            description, description_adf, labels, created, creator, reporter, components,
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
            if "description_adf" in extra:
                response = _request_issue_v3(
                    client,
                    "GET",
                    issue_key,
                    params={"fields": "description"},
                )
                issue_data = response.json()
                issue_fields = issue_data.get("fields") if isinstance(issue_data, dict) else None
                if not isinstance(issue_fields, dict) or "description" not in issue_fields:
                    raise ValueError("Jira v3 issue response did not include the description field")
                result["description_adf"] = issue_fields["description"]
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
        if isinstance(fields.get("description"), dict):
            response = _request_issue_v3(client, "POST", fields=fields)
            response_data = response.json()
            issue_key = response_data.get("key") if isinstance(response_data, dict) else None
            if not isinstance(issue_key, str) or not issue_key.strip():
                raise ValueError("Jira v3 create response did not contain an issue key")
            return {"key": issue_key, "url": _issue_url(client, issue_key)}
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
    description: str | dict | None = None,
    labels: list[str] | None = None,
    components: list[str] | None = None,
    component_additions: list[str] | None = None,
    priority: str | None = None,
    extra_fields: dict | None = None,
) -> dict:
    """Update issue fields. Returns {"key": str, "updated": list[str], "error": str|None}.

    Only fields whose value is not None are updated. ``components`` replaces the
    full component list (callers that want a union must pass the union explicitly).
    ``component_additions`` uses Jira's additive component operation and preserves
    unrelated existing components. ``extra_fields`` merges arbitrary fields (e.g.
    customfields) into the update payload.
    """
    fields: dict = {}
    updated: list[str] = []
    updates: dict = {}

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
    if component_additions is not None:
        if any(not isinstance(component, str) or not component.strip() for component in component_additions):
            return {"key": issue_key, "updated": [], "error": "Component additions must be non-empty strings"}
        if component_additions:
            updates["components"] = [{"add": {"name": component}} for component in component_additions]
            updated.append("components")
    if priority is not None:
        fields["priority"] = {"name": priority}
        updated.append("priority")
    if extra_fields:
        fields.update(extra_fields)
        updated.extend(sorted(extra_fields))

    if not fields and not updates:
        return {"key": issue_key, "updated": [], "error": "No fields to update"}

    try:
        client = get_client()
        if isinstance(fields.get("description"), dict):
            _request_issue_v3(client, "PUT", issue_key, fields=fields, updates=updates or None)
            return {"key": issue_key, "updated": updated}
        issue = client.issue(issue_key)
        if updates:
            issue.update(fields=fields, update=updates)
        else:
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


_DEFAULT_SEARCH_FIELDS = ["key", "summary", "status", "issuetype", "assignee"]
_SEARCH_FIELD_ALIASES = {
    "fix_versions": "fixVersions",
    "target_versions": "customfield_10855",
    "affected_versions": "versions",
    "versions": "versions",
    "links": "issuelinks",
}


def _validate_max_results(max_results: int) -> None:
    if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results <= 0:
        raise ValueError("max_results must be a positive integer")


def _search_field_name(field: str) -> str:
    return _SEARCH_FIELD_ALIASES.get(field, field)


def _validate_search_page(page: object, jql: str) -> tuple[list[dict], bool | None, str | None]:
    if not isinstance(page, dict):
        raise JiraSearchError("Jira enhanced search returned a non-object page", jql)
    issues = page.get("issues")
    if not isinstance(issues, list):
        raise JiraSearchError("Jira enhanced search page is missing an issues list", jql)
    is_last = page.get("isLast")
    if is_last is not None and not isinstance(is_last, bool):
        raise JiraSearchError("Jira enhanced search isLast must be boolean", jql)
    token = page.get("nextPageToken")
    if token is not None and (not isinstance(token, str) or not token):
        raise JiraSearchError("Jira enhanced search nextPageToken must be a non-empty string", jql)
    if is_last is False and token is None:
        raise JiraSearchError("Jira enhanced search marked a page non-terminal without a next token", jql)
    if is_last is True and token is not None:
        raise JiraSearchError("Jira enhanced search returned a next token on its last page", jql)
    if token is not None and not issues:
        raise JiraSearchError("Jira enhanced search returned a next token with an empty page", jql)
    for issue in issues:
        if not isinstance(issue, dict):
            raise JiraSearchError("Jira enhanced search issue is not an object", jql)
        key = issue.get("key")
        if not isinstance(key, str) or not key.strip():
            raise JiraSearchError("Jira enhanced search issue is missing a non-empty key", jql)
        if "fields" not in issue or not isinstance(issue["fields"], dict):
            raise JiraSearchError(f"Jira issue {key} fields must be an object", jql)
    return issues, is_last, token


def _named_value(value: object, field_name: str, issue_key: str) -> str:
    if not isinstance(value, dict) or not isinstance(value.get("name"), str):
        raise ValueError(f"{issue_key}: {field_name} must contain a name")
    return value["name"]


def _assignee_value(value: object, issue_key: str) -> str:
    if not isinstance(value, dict) or not isinstance(value.get("displayName"), str):
        raise ValueError(f"{issue_key}: assignee must contain displayName")
    return value["displayName"]


def _named_list(value: object, field_name: str, issue_key: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{issue_key}: {field_name} must be a list")
    return [_named_value(item, field_name, issue_key) for item in value]


def _normalize_search_issue(client: JIRA, issue: dict, requested: list[str], jql: str) -> dict:
    issue_key = issue["key"]
    raw_fields = issue.get("fields", {})
    result: dict = {"key": issue_key, "url": _issue_url(client, issue_key)}
    field_errors: list[str] = []
    missing = object()
    for field in requested:
        if field == "key":
            continue
        wire_field = _search_field_name(field)
        value = raw_fields.get(wire_field, missing)
        if value is missing:
            field_errors.append(f"{wire_field} unavailable")
            continue
        try:
            if field == "summary":
                if not isinstance(value, str):
                    raise ValueError("summary must be a string")
                result[field] = value
            elif field in {"status", "issuetype"}:
                result["type" if field == "issuetype" else field] = _named_value(value, field, issue_key)
            elif field == "assignee":
                result[field] = "Unassigned" if value is None else _assignee_value(value, issue_key)
            elif field == "created":
                if value is not None and not isinstance(value, str):
                    raise ValueError("created must be a string or null")
                result[field] = value
            elif field == "description":
                if value is not None and not isinstance(value, (str, dict)):
                    raise ValueError("description must be a string, object, or null")
                result[field] = value
            elif field == "labels":
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise ValueError("labels must be a list of strings")
                result[field] = value
            elif field in {"fixVersions", "fix_versions", "target_versions", "affected_versions", "versions"}:
                output_field = (
                    "fix_versions"
                    if field in {"fixVersions", "fix_versions"}
                    else ("affected_versions" if field == "versions" else field)
                )
                result[output_field] = _named_list(value, wire_field, issue_key)
            elif field == "priority":
                result[field] = None if value is None else _named_value(value, field, issue_key)
            elif field == "components":
                result[field] = _named_list(value, field, issue_key)
            elif field in {"issuelinks", "links"}:
                if not isinstance(value, list):
                    raise ValueError("issuelinks must be a list")
                links = []
                for link in value:
                    if not isinstance(link, dict) or not isinstance(link.get("type"), dict):
                        raise ValueError("issuelinks contains a malformed link")
                    outward = link.get("outwardIssue")
                    inward = link.get("inwardIssue")
                    if (outward is None) == (inward is None):
                        raise ValueError("issuelinks link must contain exactly one direction")
                    target = outward or inward
                    if not isinstance(target, dict) or not isinstance(target.get("key"), str):
                        raise ValueError("issuelinks target must contain a key")
                    links.append(
                        {
                            "type": _named_value(link["type"], "issuelinks.type", issue_key),
                            "direction": "outward" if outward is not None else "inward",
                            "key": target["key"],
                        }
                    )
                result["links"] = links
            else:
                result[field] = value
        except ValueError as exc:
            raise JiraSearchError(str(exc), jql) from exc
    if field_errors:
        result["field_errors"] = field_errors
    return result


def _collect_enhanced_search(
    jql: str, max_results: int, fields: list[str] | None
) -> tuple[list[dict], list[dict], bool]:
    _validate_max_results(max_results)
    requested = list(fields) if fields else list(_DEFAULT_SEARCH_FIELDS)
    wire_fields = list(dict.fromkeys(_search_field_name(field) for field in requested))
    try:
        client = get_client()
    except JIRAError as exc:
        raise JiraSearchError(str(exc), jql, getattr(exc, "status_code", None)) from exc
    except Exception as exc:
        raise JiraSearchError(str(exc), jql) from exc
    issues: list[dict] = []
    pages: list[dict] = []
    seen_keys: set[str] = set()
    seen_tokens: set[str] = set()
    next_token: str | None = None
    page_number = 1
    while True:
        try:
            page = client.enhanced_search_issues(
                jql_str=jql,
                nextPageToken=next_token,
                maxResults=max_results,
                fields=",".join(wire_fields),
                json_result=True,
            )
        except JIRAError as exc:
            status = getattr(exc, "status_code", None)
            if status is None:
                status = getattr(getattr(exc, "response", None), "status_code", None)
            raise JiraSearchError(str(exc), jql, status) from exc
        except Exception as exc:
            raise JiraSearchError(str(exc), jql) from exc
        raw_issues, is_last, returned_token = _validate_search_page(page, jql)
        normalized_page = []
        for raw_issue in raw_issues:
            key = raw_issue["key"]
            if key in seen_keys:
                raise JiraSearchError(f"Jira enhanced search returned duplicate issue key: {key}", jql)
            seen_keys.add(key)
            normalized_page.append(_normalize_search_issue(client, raw_issue, requested, jql))
        terminal = returned_token is None
        pages.append(
            {
                "page": page_number - 1,
                "count": len(normalized_page),
                "is_last": terminal,
                "has_next_page_token": returned_token is not None,
            }
        )
        issues.extend(normalized_page)
        if terminal:
            return issues, pages, True
        if returned_token in seen_tokens:
            raise JiraSearchError("Jira enhanced search repeated a next page token", jql)
        seen_tokens.add(returned_token)
        next_token = returned_token
        page_number += 1


def search_issues(jql: str, max_results: int = 50, fields: list[str] | None = None) -> dict:
    """Search all Jira Cloud enhanced-search pages and normalize their issues."""
    issues, _pages, complete = _collect_enhanced_search(jql, max_results, fields)
    return {"issues": issues, "total": len(issues), "complete": complete, "max_results": max_results}


def search_issues_paginated(jql: str, max_results: int = 100, fields: list[str] | None = None) -> dict:
    """Search all Jira Cloud enhanced-search pages with auditable page metadata."""
    issues, pages, complete = _collect_enhanced_search(jql, max_results, fields)
    return {
        "issues": issues,
        "total": len(issues),
        "complete": complete,
        "max_results": max_results,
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
        help="Comma-separated extra fields: description,description_adf,labels,created,creator,reporter,components,fix_versions,priority,resolution,url",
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
    description_group = update_issue_parser.add_mutually_exclusive_group()
    description_group.add_argument("--description")
    description_group.add_argument(
        "--description-json",
        help="Atlassian Document Format description as a JSON object",
    )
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
        description = args.description
        if args.description_json is not None:
            try:
                description = json.loads(args.description_json)
            except json.JSONDecodeError as exc:
                result = {
                    "key": args.key,
                    "updated": [],
                    "error": f"Description JSON is invalid: {exc.msg}",
                }
            else:
                if not isinstance(description, dict):
                    result = {
                        "key": args.key,
                        "updated": [],
                        "error": "Description JSON must be an object",
                    }
                else:
                    result = update_issue(
                        args.key,
                        summary=args.summary,
                        description=description,
                        labels=args.labels,
                    )
        else:
            result = update_issue(args.key, summary=args.summary, description=description, labels=args.labels)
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
