#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML>=6.0"]
# ///
"""Update or verify component_repo_map.json entries from onboarding details.

The primary image repository is derived from the shared OS-specific suffix supplied
by the onboarding runtime; this writer never invents its own RHEL default.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import yaml

VERSION_SUFFIX = re.compile(r"-v?\d+-\d+(?:-ea-\d+)?$")


def canonical_component_name(name: str) -> str:
    """Remove a trailing numeric release identity from a Konflux component name."""
    return VERSION_SUFFIX.sub("", name)


def expected_entries(details: dict, image_repo_suffix: str) -> tuple[str, dict[str, str]]:
    inputs = details.get("inputs", details)
    repo_url = inputs.get("repo_url", "")
    repo_name = urlparse(repo_url).path.rstrip("/").split("/")[-1].removesuffix(".git")
    if not repo_name:
        raise ValueError("inputs.repo_url must identify a source repository")

    component_name = inputs.get("component_name", "")
    if not component_name:
        raise ValueError("inputs.component_name is required")
    component_name = canonical_component_name(component_name)
    image_namespace = (
        "rhoai-beta"
        if inputs.get("release_category") in {"Beta", "DevPreview"}
        else "rhoai"
    )
    entries = {component_name: f"{image_namespace}/{component_name}{image_repo_suffix}"}

    for entry in inputs.get("component_repo_map", []):
        name = canonical_component_name(entry.get("component_name", ""))
        image_repository = entry.get("image_repository", "")
        if not name or not image_repository:
            raise ValueError("each inputs.component_repo_map entry needs component_name and image_repository")
        previous = entries.get(name)
        if previous is not None and previous != image_repository:
            raise ValueError(f"conflicting requested image repositories for {name}: {previous} and {image_repository}")
        entries[name] = image_repository

    return repo_name, entries


def _validate_map(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError("component_repo_map.json must contain a JSON object")
    for repository, components in data.items():
        if not isinstance(repository, str) or not repository or not isinstance(components, dict):
            raise ValueError(f"invalid repository mapping for {repository!r}: expected an object")
        for component, image in components.items():
            if not isinstance(component, str) or not isinstance(image, str) or not image:
                raise ValueError(f"invalid component/image entry under repository {repository!r}")
    return data


def update_map(data: dict, repo_name: str, entries: dict[str, str]) -> bool:
    """Add entries without overwriting conflicts; return whether the map changed."""
    _validate_map(data)
    components = data.setdefault(repo_name, {})
    if not isinstance(components, dict):
        raise ValueError(f"mapping for source repository {repo_name!r} must be an object")

    changed = False
    for component, image in entries.items():
        aliases = [name for name in components if canonical_component_name(name) == component]
        existing_images = {components[name] for name in aliases}
        if existing_images and existing_images != {image}:
            raise ValueError(
                f"conflicting mapping for {repo_name}/{component}: "
                f"existing {sorted(existing_images)}, requested {image!r}"
            )
        if component in components and components[component] != image:
            raise ValueError(
                f"conflicting mapping for {repo_name}/{component}: "
                f"existing {components[component]!r}, requested {image!r}"
            )
        for alias in aliases:
            if alias != component:
                del components[alias]
                changed = True
        if components.get(component) != image:
            components[component] = image
            changed = True

    if changed and not components:
        del data[repo_name]
    return changed


def verify_map(data: dict, repo_name: str, entries: dict[str, str]) -> None:
    _validate_map(data)
    components = data.get(repo_name, {})
    for component, image in entries.items():
        if components.get(component) != image:
            raise ValueError(
                f"mapping is not verified on main: {repo_name}/{component} "
                f"expected {image!r}, found {components.get(component)!r}"
            )
        aliases = [name for name in components if name != component and canonical_component_name(name) == component]
        if aliases:
            raise ValueError(f"versioned aliases remain for {repo_name}/{component}: {aliases}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", required=True, help="component_onboarding_details.yaml")
    parser.add_argument("--map-file", required=True, help="config/component_repo_map.json")
    parser.add_argument(
        "--image-repo-suffix",
        required=True,
        help="Shared RHOAI image repository suffix, e.g. -rhel9 or -rhel10",
    )
    parser.add_argument("--verify", action="store_true", help="verify entries instead of updating the map")
    args = parser.parse_args()

    try:
        details = yaml.safe_load(Path(args.details).read_text(encoding="utf-8"))
        repo_name, entries = expected_entries(details, args.image_repo_suffix)
        map_path = Path(args.map_file)
        data = _validate_map(json.loads(map_path.read_text(encoding="utf-8")))
        if args.verify:
            verify_map(data, repo_name, entries)
            print("verified")
            return 0

        changed = update_map(data, repo_name, entries)
        if changed:
            map_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            print("updated")
        else:
            print("already-correct")
        return 0
    except (OSError, json.JSONDecodeError, yaml.YAMLError, AttributeError, TypeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
