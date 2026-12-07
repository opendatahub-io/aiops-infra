"""Contract tests for RHOAI writers that consume the shared OS suffix."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _load_script(name: str):
    scripts_dir = REPO_ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    path = scripts_dir / name
    spec = importlib.util.spec_from_file_location(name.removesuffix(".py"), path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("product", "suffix", "expected"),
    [
        ("ODH", "", "quay.io/opendatahub/odh-sample"),
        ("RHOAI", "-rhel9", "quay.io/rhoai/odh-sample-rhel9"),
        ("RHOAI", "-rhel10", "quay.io/rhoai/odh-sample-rhel10"),
    ],
)
def test_jira_writer_uses_shared_suffix(product, suffix, expected):
    update_jira = _load_script("update_onboarding_jira.py")
    assert update_jira.derived_quay_image(product, "odh-sample", suffix) == expected


@pytest.mark.parametrize("suffix", ["-rhel9", "-rhel10"])
def test_delivery_repo_writer_uses_shared_suffix(tmp_path, monkeypatch, suffix):
    delivery = _load_script("append_delivery_repo_entry.py")
    monkeypatch.setattr(
        delivery,
        "resolve_base_rhel_version",
        lambda version, schema_path=None: version or "rhel9",
    )
    yaml_path = tmp_path / "rhoai.yaml"
    yaml_path.write_text("repositories:\n  - repository: existing\n")

    version = suffix.removeprefix("-")
    with pytest.MonkeyPatch.context() as argv_patch:
        argv_patch.setattr(
            sys,
            "argv",
            [
                "append_delivery_repo_entry.py",
                "--yaml-file", str(yaml_path),
                "--repository-name", f"rhoai/odh-sample{suffix}",
                "--base-rhel-version", version,
                "--content-stream-tag", "v3.7",
                "--display-name", "ODH Sample",
                "--short-description", "Sample",
                "--long-description", "Sample component",
            ],
        )
        delivery.main()

    content = yaml_path.read_text()
    assert f"base_rhel_version: {version}" in content
    assert f"repository: rhoai/odh-sample{suffix}" in content


@pytest.mark.parametrize("category", ["Beta", "DevPreview"])
def test_product_listing_scripts_use_preview_product_line(category):
    immediate = (
        REPO_ROOT / "scripts" / "run_step_update_product_listing.sh"
    ).read_text(encoding="utf-8")
    deferred = (
        REPO_ROOT / "scripts" / "deferred_product_listing.sh"
    ).read_text(encoding="utf-8")

    for source in (immediate, deferred):
        assert "PRODUCT_LINE=\"rhoai\"" in source
        assert '"$RELEASE_CATEGORY" == "Beta" || "$RELEASE_CATEGORY" == "DevPreview"' in source
        assert "registry.access.redhat.com/${PRODUCT_LINE}/${COMPONENT_NAME}${IMAGE_REPO_SUFFIX}" in source


def test_component_repo_map_runner_passes_shared_suffix():
    runner = (
        REPO_ROOT / "scripts" / "run_step_component_repo_map.sh"
    ).read_text(encoding="utf-8")

    assert 'parse_component_details.sh' in runner
    assert '--image-repo-suffix="$IMAGE_REPO_SUFFIX"' in runner
    assert '--image-repo-suffix "$IMAGE_REPO_SUFFIX"' not in runner
