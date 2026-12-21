"""Tests for safe, idempotent GAP component/image map updates."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import component_repo_map as mapping  # noqa: E402


def _details(**overrides) -> dict:
    inputs = {
        "product_context": "RHOAI",
        "component_name": "odh-eval-hub",
        "repo_url": "https://github.com/red-hat-data-services/eval-hub.git",
        "release_category": "Generally Available",
    }
    inputs.update(overrides)
    return {"inputs": inputs}


class TestExpectedEntries:
    def test_primary_component_uses_source_and_delivery_repo_names(self):
        repo, entries = mapping.expected_entries(_details())
        assert repo == "eval-hub"
        assert entries == {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"}

    @pytest.mark.parametrize(
        ("versioned", "canonical"),
        [
            ("odh-eval-hub-v3-6", "odh-eval-hub"),
            ("odh-eval-hub-v3-6-ea-1", "odh-eval-hub"),
            ("odh-eval-hub-3-6", "odh-eval-hub"),
        ],
    )
    def test_release_suffix_is_removed_from_component_key(self, versioned, canonical):
        assert mapping.canonical_component_name(versioned) == canonical

    def test_beta_uses_actual_beta_delivery_namespace(self):
        _, entries = mapping.expected_entries(_details(release_category="Beta"))
        assert entries["odh-eval-hub"] == "rhoai-beta/odh-eval-hub-rhel9"

    def test_additional_components_support_multi_component_sources(self):
        details = _details(
            component_repo_map=[
                {"component_name": "odh-eval-hub-v3-6", "image_repository": "rhoai/odh-eval-hub-rhel9"},
                {"component_name": "odh-eval-hub-inspectai", "image_repository": "rhoai/odh-eval-hub-inspectai-rhel9"},
            ]
        )
        repo, entries = mapping.expected_entries(details)
        assert repo == "eval-hub"
        assert entries == {
            "odh-eval-hub": "rhoai/odh-eval-hub-rhel9",
            "odh-eval-hub-inspectai": "rhoai/odh-eval-hub-inspectai-rhel9",
        }


class TestMapUpdates:
    def test_adds_multiple_entries_and_preserves_unrelated_mappings(self):
        data = {"unrelated-repo": {"odh-existing": "rhoai/odh-existing-rhel9"}}
        changed = mapping.update_map(
            data,
            "eval-hub",
            {
                "odh-eval-hub": "rhoai/odh-eval-hub-rhel9",
                "odh-eval-hub-inspectai": "rhoai/odh-eval-hub-inspectai-rhel9",
            },
        )
        assert changed
        assert data["unrelated-repo"] == {"odh-existing": "rhoai/odh-existing-rhel9"}
        assert data["eval-hub"]["odh-eval-hub-inspectai"] == "rhoai/odh-eval-hub-inspectai-rhel9"

    def test_correct_existing_mapping_is_noop(self):
        data = {"eval-hub": {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"}}
        assert not mapping.update_map(data, "eval-hub", {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"})
        mapping.verify_map(data, "eval-hub", {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"})

    def test_same_image_versioned_alias_is_canonicalized(self):
        data = {"eval-hub": {"odh-eval-hub-v3-6": "rhoai/odh-eval-hub-rhel9"}}
        assert mapping.update_map(data, "eval-hub", {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"})
        assert data == {"eval-hub": {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"}}

    def test_conflicting_mapping_is_not_overwritten(self):
        data = {"eval-hub": {"odh-eval-hub": "rhoai/old-image-rhel9"}}
        before = json.loads(json.dumps(data))
        with pytest.raises(ValueError, match="conflicting mapping"):
            mapping.update_map(data, "eval-hub", {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"})
        assert data == before

    def test_verify_fails_when_requested_entry_is_missing_or_wrong(self):
        with pytest.raises(ValueError, match="not verified on main"):
            mapping.verify_map({}, "eval-hub", {"odh-eval-hub": "rhoai/odh-eval-hub-rhel9"})

    def test_rejects_malformed_map(self):
        with pytest.raises(ValueError, match="expected an object"):
            mapping.update_map({"eval-hub": []}, "eval-hub", {"odh-eval-hub": "rhoai/x"})


@pytest.fixture
def tekton(monkeypatch, tmp_path):
    """Exercise the same CLI used for both preflight and post-merge validation."""
    from io import BytesIO

    details = tmp_path / "details.yaml"
    details.write_text(json.dumps(_details(repo_branch="rhoai-3.7", target_rhoai_version="3.7")))
    path = tmp_path / "map.json"
    path.write_text(json.dumps({"eval-hub": {"odh-eval-hub": "IMAGE_FROM_TEKTON"}}))
    pipeline = {
        "kind": "PipelineRun",
        "metadata": {"labels": {"appstudio.openshift.io/component": "odh-eval-hub-v3-7"}},
        "spec": {"params": [{"name": "output-image", "value": "quay.io/rhoai/odh-eval-hub-rhel9:{{target_branch}}"}]},
    }
    requests = []

    def fetch(request, timeout):
        requests.append(request.full_url)
        return BytesIO(json.dumps(pipeline).encode())

    monkeypatch.setattr(mapping, "urlopen", fetch)
    monkeypatch.setattr(sys, "argv", ["map", "--details", str(details), "--map-file", str(path)])
    return path, pipeline, requests


@pytest.mark.parametrize("suffix", [":{{target_branch}}", "@sha256:" + "a" * 64, ""])
def test_dynamic_image_verifies_and_preserves_marker(tekton, capsys, suffix):
    path, pipeline, requests = tekton
    pipeline["spec"]["params"][0]["value"] = "quay.io/rhoai/odh-eval-hub-rhel9" + suffix
    original = path.read_bytes()
    assert mapping.main() == 0
    assert capsys.readouterr().out.strip() == "already-correct"
    sys.argv.append("--verify")
    assert mapping.main() == 0
    assert capsys.readouterr().out.strip() == "verified"
    assert path.read_bytes() == original
    assert requests == [
        "https://api.github.com/repos/red-hat-data-services/eval-hub/contents/"
        ".tekton/odh-eval-hub-v3-7-push.yaml?ref=rhoai-3.7"
    ] * 2


@pytest.mark.parametrize("problem", ["missing", "duplicate", "label", "repository", "registry", "unavailable"])
def test_dynamic_image_rejects_unverified_output(tekton, monkeypatch, problem):
    path, pipeline, _ = tekton
    original = path.read_bytes()
    params = pipeline["spec"]["params"]
    if problem == "missing":
        params.clear()
    elif problem == "duplicate":
        params.append(params[0])
    elif problem == "label":
        pipeline["metadata"]["labels"]["appstudio.openshift.io/component"] = "odh-eval-hub-v3-6"
    elif problem == "repository":
        params[0]["value"] = "quay.io/rhoai/another-image:latest"
    elif problem == "registry":
        params[0]["value"] = "example.com/rhoai/odh-eval-hub-rhel9:latest"
    else:
        def unavailable(request, timeout):
            raise OSError("unavailable")

        monkeypatch.setattr(mapping, "urlopen", unavailable)
    assert mapping.main() == 1
    sys.argv.append("--verify")
    assert mapping.main() == 1
    assert path.read_bytes() == original


def test_static_mapping_does_not_fetch_unrelated_dynamic_images(tekton):
    path, _, requests = tekton
    path.write_text(json.dumps({"eval-hub": {
        "odh-eval-hub": "rhoai/odh-eval-hub-rhel9",
        "odh-other": "IMAGE_FROM_TEKTON",
    }}))
    sys.argv.append("--verify")
    assert mapping.main() == 0
    assert not requests
