"""Fail-closed Jira label history and onboarding identity checks."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import yaml


class AuthorizationError(Exception):
    """Authorization evidence is missing or incomplete."""


def allowed_accounts(path: Path) -> frozenset[str]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("unsupported identity configuration")
        entries = data["users"] + data["bots"]
        ids = [entry["account_id"] for entry in entries]
        if not ids or any(not isinstance(value, str) or not value.strip() for value in ids):
            raise ValueError("account IDs must be non-empty strings")
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate account IDs")
        return frozenset(ids)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
        raise AuthorizationError(f"Invalid Jira identity allowlist: {exc}") from exc


def label_events(jira, issue_key: str, label: str) -> list[dict]:
    """Retrieve all pages and return ordered add/remove events for one label."""
    start = 0
    events = []
    seen = set()
    expected_total = None
    while True:
        try:
            page = jira._get_json(f"issue/{quote(issue_key, safe='')}/changelog",
                                  params={"startAt": start, "maxResults": 100})
            values = page["values"]
            total = page["total"]
            if not isinstance(values, list) or not isinstance(total, int) or total < 0:
                raise ValueError("invalid page")
            if expected_total is not None and total != expected_total:
                raise ValueError("changelog changed during pagination")
            expected_total = total
            if page.get("startAt", start) != start:
                raise ValueError("unexpected page offset")
            for history in values:
                history_id = str(history["id"])
                if history_id in seen:
                    raise ValueError("duplicate changelog entry")
                seen.add(history_id)
                if not isinstance(history.get("items"), list):
                    raise ValueError("missing changelog items")
                for item in history["items"]:
                    if item.get("field") != "labels":
                        continue
                    before = set((item.get("fromString") or "").split())
                    after = set((item.get("toString") or "").split())
                    if (label in before) != (label in after):
                        author = history.get("author") or {}
                        events.append({"action": "add" if label in after else "remove",
                                       "account_id": author.get("accountId"),
                                       "created": history.get("created"), "id": history_id})
            start += len(values)
            if start == total:
                break
            if start > total:
                raise ValueError("changelog exceeds advertised total")
            if not values or start > 10000:
                raise ValueError("incomplete changelog pagination")
        except Exception as exc:
            raise AuthorizationError(f"Cannot verify Jira label history for {issue_key}: {type(exc).__name__}") from exc
    if any(not event["created"] or not event["account_id"] for event in events):
        raise AuthorizationError(f"Jira history for {label} has incomplete author or timestamp")
    events.sort(key=lambda event: (event["created"], event["id"].zfill(30)))
    return events
