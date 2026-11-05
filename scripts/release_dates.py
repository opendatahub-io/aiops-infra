#!/usr/bin/env python3
"""Shared RHOAI release dates lookup.

Single source of truth for RHOAI release end-of-support (EOS) dates across
all conforma skills. All dates are fetched from rhai-release-data.yaml in
the rhods-devops-infra repository (canonical upstream source).

Public API
----------
get_eos_date(release)
    Raw support_ends date string (YYYY-MM-DD) or None.

get_effective_until(release)
    Exception effectiveUntil timestamp (RFC3339) = EOS + 7 day buffer, or None.
    The +7 day buffer is only applied here; user-provided or Jira-sourced dates
    must be passed through as-is by callers.

resolve_effective_until_dates(versions)
    Batch lookup returning the same dict structure previously produced by
    preflight_check.resolve_effective_until_dates().

validate_effective_until_date(version, provided_date)
    Gate check: returns whether a provided effectiveUntil date matches the
    expected EOS + buffer for a given version. Used by consolidate_mrs.py.

CLI usage
---------
    python3 scripts/release_dates.py --release rhoai-3.4
    python3 scripts/release_dates.py --list
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from typing import Optional

try:
    import yaml as _yaml
except ImportError:
    _yaml = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_EOS_BUFFER_DAYS = 7
PRODUCT_PAGES_URL = "https://productpages.redhat.com/"

_RELEASE_DATA_REPO = "red-hat-data-services/rhods-devops-infra"
_RELEASE_DATA_PATH = "src/config/rhai-release-data.yaml"
_RELEASE_DATA_FILE = "rhai-release-data.yaml"
_RELEASE_DATA_BRANCH = "main"
_RELEASE_DATA_URL = f"https://github.com/{_RELEASE_DATA_REPO}/blob/{_RELEASE_DATA_BRANCH}/{_RELEASE_DATA_PATH}"
RELEASE_DATA_LINK = f"[{_RELEASE_DATA_FILE}]({_RELEASE_DATA_URL})"


# ---------------------------------------------------------------------------
# Upcoming release date fetching
# ---------------------------------------------------------------------------

_release_data_cache: dict | None = None


class ReleaseDataError(ValueError):
    """Raised when canonical release data cannot be loaded or is malformed."""


def _release_to_base_version(release: str) -> str:
    """Extract the base version number from a release branch name.

    Examples: "rhoai-3.5" → "3.5", "rhoai-3.5-ea.2" → "3.5", "rhoai-2.25" → "2.25".
    """
    version = re.sub(r"^rhoai-", "", release)
    return re.sub(r"-ea\.?[0-9]+$", "", version)


def _release_to_record_id(release: str) -> str:
    """Normalize a release branch to its release_id spelling in the source file."""
    version = re.sub(r"^rhoai-", "", release)
    ea_match = re.fullmatch(r"(.+)-ea\.?([0-9]+)", version)
    if ea_match:
        version = f"{ea_match.group(1)}-ea{ea_match.group(2)}"
    return f"rhoai-{version}"


def _fetch_release_data() -> dict | None:
    """Fetch, validate, and cache rhai-release-data.yaml from GitHub."""
    global _release_data_cache
    if _release_data_cache is not None:
        return _release_data_cache

    if _yaml is None:
        raise ReleaseDataError("PyYAML is not available; cannot read rhai-release-data.yaml")

    try:
        import github_ops
    except ImportError as error:
        raise ReleaseDataError("github_ops is not available; cannot fetch rhai-release-data.yaml") from error

    try:
        result = github_ops.get_file(_RELEASE_DATA_REPO, _RELEASE_DATA_PATH, ref=_RELEASE_DATA_BRANCH)
    except Exception as error:
        raise ReleaseDataError(f"Failed to fetch {_RELEASE_DATA_FILE}: {error}") from error
    if not isinstance(result, dict):
        raise ReleaseDataError(f"Failed to fetch {_RELEASE_DATA_FILE}: GitHub returned an invalid response")
    if "error" in result:
        raise ReleaseDataError(f"Failed to fetch {_RELEASE_DATA_FILE}: {result['error']}")
    content = result.get("content")
    if not isinstance(content, str):
        raise ReleaseDataError(f"Failed to fetch {_RELEASE_DATA_FILE}: response has no file content")

    try:
        data = _yaml.safe_load(content)
    except Exception as error:
        raise ReleaseDataError(f"Failed to parse {_RELEASE_DATA_FILE}: {error}") from error

    _release_records(data)

    _release_data_cache = data
    return data


def _date_string(value: object, field: str, release_id: str) -> str | None:
    """Validate an optional ISO date and normalize YAML date objects."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        raise ReleaseDataError(f"{field} for {release_id} must be an ISO date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ReleaseDataError(f"{field} for {release_id} must be an ISO date") from error
    if parsed.isoformat() != value:
        raise ReleaseDataError(f"{field} for {release_id} must use YYYY-MM-DD")
    return value


def _release_records(data: object) -> list[dict]:
    """Validate release selectors and return the canonical release records."""
    if not isinstance(data, dict) or not isinstance(data.get("releases"), list):
        raise ReleaseDataError(f"{_RELEASE_DATA_FILE} must contain a releases list")
    records = data["releases"]
    seen_ids: set[str] = set()
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ReleaseDataError(f"release at index {index} must be a mapping")
        release_id = record.get("release_id")
        product = record.get("product")
        supported = record.get("supported")
        if not isinstance(release_id, str) or not release_id.strip():
            raise ReleaseDataError(f"release at index {index} must have a non-empty release_id")
        if not isinstance(product, str) or not product.strip():
            raise ReleaseDataError(f"{release_id} must have a non-empty product")
        if not isinstance(supported, bool):
            raise ReleaseDataError(f"{release_id} must have a boolean supported field")
        if release_id in seen_ids:
            raise ReleaseDataError(f"duplicate release_id: {release_id}")
        seen_ids.add(release_id)
    return records


def _validate_release_details(record: dict) -> None:
    """Validate optional dates and milestones on a matched release record."""
    release_id = record["release_id"]
    for field in ("support_starts", "support_ends"):
        _date_string(record.get(field), field, release_id)
    milestones = record.get("milestones")
    if milestones is None:
        return
    if not isinstance(milestones, list):
        raise ReleaseDataError(f"milestones for {release_id} must be a list")
    for index, milestone in enumerate(milestones):
        if not isinstance(milestone, dict):
            raise ReleaseDataError(f"milestone {index} for {release_id} must be a mapping")
        milestone_type = milestone.get("type")
        if not isinstance(milestone_type, str) or not milestone_type.strip():
            raise ReleaseDataError(f"milestone {index} for {release_id} must have a non-empty type")
        if "version" in milestone and (not isinstance(milestone["version"], str) or not milestone["version"].strip()):
            raise ReleaseDataError(f"milestone {index} for {release_id} has an invalid version")
        if "upcoming" in milestone and not isinstance(milestone["upcoming"], bool):
            raise ReleaseDataError(f"milestone {index} for {release_id} has a non-boolean upcoming value")
        _date_string(milestone.get("date_start"), f"milestone {index} date_start", release_id)


def list_supported_releases(product: str = "rhoai") -> list[str]:
    """Return supported release identifiers for a product in source order."""
    records = _release_records(_fetch_release_data())
    return [record["release_id"] for record in records if record["product"] == product and record["supported"]]


def _release_record(data: object, release: str) -> dict | None:
    """Find a RHOAI record by its exact release identifier and validate its details."""
    records = _release_records(data)
    release_id = _release_to_record_id(release)
    matching = next(
        (record for record in records if record["release_id"] == release_id and record["product"] == "rhoai"),
        None,
    )
    if matching is None:
        base_release_id = f"rhoai-{_release_to_base_version(release)}"
        matching = next(
            (record for record in records if record["release_id"] == base_release_id and record["product"] == "rhoai"),
            None,
        )
    if matching is not None:
        _validate_release_details(matching)
        return matching
    return None


def _matching_milestones(record: dict, release: str, milestone_type: str) -> list[dict]:
    """Select milestones by type and exact version when versions are present."""
    milestones = record.get("milestones") or []
    ea_match = re.search(r"-ea\.?([0-9]+)$", release)
    if ea_match:
        ea_milestone_type = f"ea{ea_match.group(1)}_{milestone_type}"
        if any(item["type"] == ea_milestone_type for item in milestones):
            milestone_type = ea_milestone_type
    candidates = [item for item in milestones if item["type"] == milestone_type]
    versioned = [item for item in candidates if item.get("version") is not None]
    if versioned:
        version = _release_to_base_version(release)
        return [item for item in versioned if item["version"] == version]
    return candidates


def _first_milestone_date(milestones: list[dict], require_upcoming: bool = False) -> str | None:
    """Return the earliest start date from matching milestones."""
    dates = []
    for milestone in milestones:
        if require_upcoming and milestone.get("upcoming") is not True:
            continue
        value = _date_string(milestone.get("date_start"), "date_start", "selected release")
        if value:
            dates.append(value)
    return min(dates) if dates else None


def get_upcoming_release_date(release: str) -> Optional[str]:
    """Return the upcoming release date (YYYY-MM-DD) for a release."""
    record = _release_record(_fetch_release_data(), release)
    if record is None:
        return None
    return _first_milestone_date(_matching_milestones(record, release, "release"), require_upcoming=True)


# ---------------------------------------------------------------------------
# EOS fetching from rhai-release-data.yaml
# ---------------------------------------------------------------------------


def _get_eos_from_remote(release: str) -> Optional[str]:
    """Try to extract end-of-support date from rhai-release-data.yaml.

    Looks for ``support_ends`` on the matching release record.
    Returns YYYY-MM-DD or None if the field does not exist.
    """
    record = _release_record(_fetch_release_data(), release)
    if record is None:
        return None
    support_ends = _date_string(record.get("support_ends"), "support_ends", record["release_id"])
    if support_ends is not None or _release_to_record_id(release) == f"rhoai-{_release_to_base_version(release)}":
        return support_ends
    base_record = _release_record(_fetch_release_data(), _release_to_base_version(release))
    if base_record is None:
        return None
    return _date_string(base_record.get("support_ends"), "support_ends", base_record["release_id"])


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def format_version_label(release: str) -> str:
    """Convert a release branch name to a human-readable label.

    Examples: "rhoai-3.4" → "RHOAI 3.4", "rhoai-3.5-ea.2" → "RHOAI 3.5 EA2".
    """
    return release.replace("rhoai-", "RHOAI ").replace("-ea.", " EA")


def get_eos_date(release: str) -> Optional[str]:
    """Return the raw end-of-support date (YYYY-MM-DD) for a release.

    Fetches from rhai-release-data.yaml (canonical upstream source).
    Returns None when the release is not found.
    """
    return _get_eos_from_remote(release)


def get_eos_date_with_source(release: str) -> tuple[Optional[str], str]:
    """Return ``(date, source_link)`` for the end-of-support date.

    Fetches from rhai-release-data.yaml. The source_link is a markdown link
    to the source file.
    """
    date = _get_eos_from_remote(release)
    if date:
        return date, RELEASE_DATA_LINK
    return None, ""


def get_code_freeze_date(release: str) -> Optional[str]:
    """Return the code freeze date (YYYY-MM-DD) for a release.

    Selects the matching ``code_freeze`` milestone and returns ``date_start``.
    Past code-freeze milestones remain useful to consumers.

    Raises ReleaseDataError when canonical data cannot be fetched or validated.
    Returns None when the release or milestone is absent from valid data.
    """
    date, _, _ = get_code_freeze_date_with_details(release)
    return date


def get_code_freeze_date_with_details(release: str) -> tuple[Optional[str], str, str]:
    """Return code-freeze date, source link, and a deterministic lookup reason."""
    data = _fetch_release_data()
    record = _release_record(data, release)
    base_version = _release_to_base_version(release)
    if record is None:
        return None, "", f"release {base_version} was not found in {_RELEASE_DATA_FILE}"
    found_date = _first_milestone_date(_matching_milestones(record, release, "code_freeze"))
    if found_date:
        return found_date, RELEASE_DATA_LINK, ""
    return None, "", f"no code_freeze milestone was found for {base_version}"


def get_code_freeze_date_with_source(release: str) -> tuple[Optional[str], str]:
    """Return ``(date, source_link)`` for the code freeze date."""
    date, source, _ = get_code_freeze_date_with_details(release)
    return date, source


def get_upcoming_release_date_with_source(release: str) -> tuple[Optional[str], str]:
    """Return ``(date, source_link)`` for the upcoming release date.

    The source_link is a markdown link to the source file.
    """
    date = get_upcoming_release_date(release)
    if date:
        return date, RELEASE_DATA_LINK
    return None, ""


def get_upcoming_release_date_with_details(release: str) -> tuple[Optional[str], str, str]:
    """Return upcoming release date, source link, and a deterministic reason."""
    data = _fetch_release_data()
    record = _release_record(data, release)
    base_version = _release_to_base_version(release)
    if record is None:
        return None, "", f"release {base_version} was not found in {_RELEASE_DATA_FILE}"
    candidates = _matching_milestones(record, release, "release")
    found_date = _first_milestone_date(candidates, require_upcoming=True)
    if found_date:
        return found_date, RELEASE_DATA_LINK, ""
    return None, "", f"no upcoming release milestone was found for {base_version}"


def get_effective_until(release: str) -> Optional[str]:
    """Return the exception effectiveUntil timestamp (RFC3339) for a release.

    Applies a +7 day buffer to the EOS date.  The buffer is ONLY applied to
    dates sourced from this module — user-provided or Jira-sourced dates must
    be used as-is by callers.

    Returns None when the release is not found.
    """
    raw = get_eos_date(release)
    if raw is None:
        return None
    dt = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    dt += timedelta(days=_EOS_BUFFER_DAYS)
    return dt.strftime("%Y-%m-%dT00:00:00Z")


def resolve_effective_until_dates(rhoai_versions: list[str]) -> dict[str, dict]:
    """Batch-resolve effectiveUntil dates for a list of release strings.

    Drop-in replacement for the former preflight_check.resolve_effective_until_dates().
    """
    results: dict[str, dict] = {}
    for ver in rhoai_versions:
        effective_until = get_effective_until(ver)
        if effective_until:
            results[ver] = {
                "effectiveUntil": effective_until,
                "source": "rhai-release-data",
                "note": f"End-of-support date + {_EOS_BUFFER_DAYS} day buffer",
            }
        else:
            results[ver] = {
                "effectiveUntil": None,
                "source": "unknown",
                "note": f"No EOS date configured for {ver}. User must provide.",
            }
    return results


def validate_effective_until_date(version: str, provided_date: str) -> dict:
    """Validate that a provided effectiveUntil date matches the expected EOS + buffer.

    Used by consolidate_mrs.py when consolidating per-version exception MRs.

    Args:
        version:       RHOAI release string, e.g. "rhoai-3.4".
        provided_date: RFC3339 or YYYY-MM-DD date string from the existing MR.

    Returns a dict with:
        valid:    bool   — True if dates match (or no expectation exists).
        provided: str    — YYYY-MM-DD portion of the input date.
        expected: str | None — YYYY-MM-DD of EOS + buffer, or None if unknown.
        detail:   str    — Human-readable explanation.
    """
    provided_ymd = provided_date[:10] if provided_date else ""
    expected_full = get_effective_until(version)

    if expected_full is None:
        return {
            "valid": True,
            "provided": provided_ymd,
            "expected": None,
            "detail": f"No EOS date configured for {version}; cannot validate.",
        }

    expected_ymd = expected_full[:10]
    valid = provided_ymd == expected_ymd
    detail = (
        f"Date matches expected EOS + {_EOS_BUFFER_DAYS}d."
        if valid
        else (f"Expected {expected_ymd} (EOS + {_EOS_BUFFER_DAYS}d), got {provided_ymd}.")
    )
    return {
        "valid": valid,
        "provided": provided_ymd,
        "expected": expected_ymd,
        "detail": detail,
    }


def list_all() -> list[dict]:
    """Return supported RHOAI releases with current support and milestone dates."""
    releases = [
        record["release_id"]
        for record in _release_records(_fetch_release_data())
        if record["product"] == "rhoai" and record["supported"]
    ]
    rows = []
    for release in releases:
        record = _release_record(_fetch_release_data(), release)
        if record is None:
            continue
        rows.append(
            {
                "release_id": release,
                "support_starts": _date_string(record.get("support_starts"), "support_starts", release),
                "support_ends": _date_string(record.get("support_ends"), "support_ends", release),
                "effective_until": get_effective_until(release),
                "code_freeze_date": get_code_freeze_date(release),
                "upcoming_release_date": get_upcoming_release_date(release),
                "source": "rhai-release-data",
            }
        )
    return sorted(rows, key=lambda r: r["release_id"])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description="RHOAI release dates lookup")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--release", help="Release to look up (e.g. rhoai-3.4)")
    group.add_argument("--list", action="store_true", help="List all known releases")
    args = parser.parse_args()

    try:
        if args.list:
            json.dump(list_all(), sys.stdout, indent=2)
            print()
            return 0

        eos = get_eos_date(args.release)
        if eos is None:
            print(
                json.dumps(
                    {
                        "release": args.release,
                        "end_of_support": None,
                        "effective_until": None,
                        "source": "unknown",
                        "note": f"No EOS date configured for {args.release}.",
                    },
                    indent=2,
                )
            )
            return 1

        print(
            json.dumps(
                {
                    "release": args.release,
                    "end_of_support": eos,
                    "effective_until": get_effective_until(args.release),
                    "upcoming_release_date": get_upcoming_release_date(args.release),
                    "source": "rhai-release-data",
                },
                indent=2,
            )
        )
        return 0
    except ReleaseDataError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
