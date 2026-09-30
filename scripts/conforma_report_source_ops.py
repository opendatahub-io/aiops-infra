"""Shared Conforma report source URL and provenance operations."""

from __future__ import annotations

import re
from collections.abc import Mapping

from conforma_constants import CONFORMA_REPORTER_URL, csv_paths_for_environment

SOURCE_SHA_PATTERN = re.compile(r"[0-9a-f]{7,64}")


def csv_urls_for_release(release: str, environment: str) -> list[str]:
    """Return candidate repository URLs in the fetcher's fallback order."""
    return [
        f"{CONFORMA_REPORTER_URL}/blob/{release}/{source_path}"
        for source_path in csv_paths_for_environment(environment)
    ]


def fetched_report_url(release: str, source_path: str, source_sha: str = "") -> str:
    """Build the repository URL for the fetched report provenance."""
    return f"{CONFORMA_REPORTER_URL}/blob/{source_sha or release}/{source_path}"


def validate_fetched_metadata(release: str, environment: str, metadata: object) -> dict[str, str]:
    """Validate and return the release's fetched report provenance metadata."""
    if not isinstance(metadata, Mapping) or not isinstance(metadata.get("releases"), Mapping):
        raise ValueError("fetch metadata must contain a releases mapping")

    releases = metadata["releases"]
    if release not in releases:
        raise ValueError(f"fetch metadata is missing release '{release}'")

    release_metadata = releases[release]
    if not isinstance(release_metadata, Mapping):
        raise ValueError(f"fetch metadata release '{release}' must be an object")

    source_path = release_metadata.get("source_path")
    if not isinstance(source_path, str) or not source_path or source_path not in csv_paths_for_environment(environment):
        raise ValueError(f"fetch metadata release '{release}' has an invalid source_path")

    source_sha = release_metadata.get("source_sha", "")
    if not isinstance(source_sha, str) or (source_sha and SOURCE_SHA_PATTERN.fullmatch(source_sha) is None):
        raise ValueError(f"fetch metadata release '{release}' has an invalid source_sha")

    validated_metadata = {
        "source_path": source_path,
        "source_sha": source_sha,
    }
    created_at = release_metadata.get("created_at")
    if isinstance(created_at, str):
        validated_metadata["created_at"] = created_at
    return validated_metadata
