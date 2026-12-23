"""Tests for schemas/component_onboarding_details.schema.json."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_PATH = REPO_ROOT / "schemas" / "component_onboarding_details.schema.json"


def _schema() -> dict:
    return json.loads(Path(SCHEMA_PATH).read_text(encoding="utf-8"))


def _odh_payload(component_name: str) -> dict:
    return {
        "inputs": {
            "product_context": "ODH",
            "component_name": component_name,
            "repo_url": "https://github.com/opendatahub-io/example",
            "repo_branch": "main",
            "context_path": "./",
            "dockerfile_path": "Dockerfile",
            "is_operator": False,
            "build_type": "CI",
            "slack_team_handle": "openshift-ai-devtestops-ic",
        }
    }


def _errors_for(component_name: str) -> list[str]:
    validator = Draft202012Validator(_schema())
    return [
        e.message
        for e in validator.iter_errors(_odh_payload(component_name))
        if list(e.absolute_path)[-1:] == ["component_name"] or "component_name" in e.message
    ]


def _run_validate_cli(tmp_path: Path, component_name: str) -> subprocess.CompletedProcess:
    yaml_file = tmp_path / "component_onboarding_details.yaml"
    yaml_file.write_text(yaml.safe_dump(_odh_payload(component_name)), encoding="utf-8")
    return subprocess.run(
        [
            "uv",
            "run",
            "--script",
            str(REPO_ROOT / "scripts" / "validate_yaml_schema.py"),
            str(yaml_file),
            str(SCHEMA_PATH),
        ],
        capture_output=True,
        text=True,
        check=False,
    )


class TestSlackTeamHandleOptional:
    """slack_team_handle/slack_team_channel must NOT be required — many components
    were already onboarded/in-flight before RHOAIENG-85559 added these fields, and
    their pipeline_state.json 'validate' step is already marked done and never
    re-validated, but any *not-yet-validated* older YAML must still pass here."""

    def test_accepts_payload_without_slack_team_handle(self):
        payload = _odh_payload("odh-dashboard")
        del payload["inputs"]["slack_team_handle"]
        validator = Draft202012Validator(_schema())
        validator.validate(payload)  # must not raise

    def test_accepts_payload_with_slack_team_handle_and_channel(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["slack_team_channel"] = "forum-openshift-ai-operator"
        validator = Draft202012Validator(_schema())
        validator.validate(payload)  # must not raise

    def test_rejects_invalid_slack_team_handle_format_when_present(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["slack_team_handle"] = "Not A Handle"
        validator = Draft202012Validator(_schema())
        with pytest.raises(Exception):
            validator.validate(payload)


class TestComponentNameAccepted:
    @pytest.mark.parametrize(
        "component_name",
        [
            "odh-dashboard",
            "odh-my-component",
            "odh-vllm",
            "odh-vllm-cpu",
            "odh-ml-pipelines",
            "odh-component-1",
        ],
    )
    def test_accepts_base_names_without_version_suffix(self, component_name: str):
        validator = Draft202012Validator(_schema())
        validator.validate(_odh_payload(component_name))


class TestComponentNameRejectsVersionSuffix:
    @pytest.mark.parametrize(
        "component_name",
        [
            "odh-foo-v2",
            "odh-bar-3-4",
            "odh-dashboard-v3-4",
            "odh-mlflow-v3-5-ea-1",
            "odh-operator-fbc-v2-25",
        ],
    )
    def test_rejects_trailing_version_like_suffix(self, component_name: str):
        errors = _errors_for(component_name)
        assert errors, f"expected {component_name!r} to fail schema validation"


class TestComponentNameKeepsMainConstraints:
    @pytest.mark.parametrize("suffix", ["rhel9", "rhel10", "rhel123"])
    def test_rejects_rhel_suffix(self, suffix):
        errors = _errors_for(f"odh-dashboard-{suffix}")
        assert errors, f"expected odh-dashboard-{suffix} to fail schema validation"

    def test_accepts_name_at_max_length(self):
        at_limit = "odh-" + ("a" * 46)
        assert len(at_limit) == 50
        Draft202012Validator(_schema()).validate(_odh_payload(at_limit))

    @pytest.mark.parametrize("length", [51, 52])
    def test_rejects_names_over_max_length(self, length: int):
        too_long = "odh-" + ("a" * (length - 4))
        assert len(too_long) == length
        errors = _errors_for(too_long)
        assert errors, f"expected {length}-character names to fail schema validation"


class TestComponentRepoMapInput:
    def test_accepts_explicit_additional_component_image_mapping(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["component_repo_map"] = [
            {
                "component_name": "odh-dashboard-operator",
                "image_repository": "rhoai/odh-dashboard-operator-rhel9",
            }
        ]
        Draft202012Validator(_schema()).validate(payload)

    def test_rejects_image_repository_without_rhoai_namespace(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["component_repo_map"] = [
            {"component_name": "odh-extra", "image_repository": "quay.io/example/odh-extra"}
        ]
        with pytest.raises(Exception):
            Draft202012Validator(_schema()).validate(payload)


class TestRhoaiPullRequestComponentLabel:
    def test_max_component_name_fits_krd_pr_pipelines_label(self):
        component_name = "odh-" + ("a" * 46)
        assert len(component_name) == 50

        # KRD still registers pr-pipelines-<component>. That prefix, not the
        # versioned pull-pipeline label, is what the 50-character cap protects.
        label = f"pr-pipelines-{component_name}"
        assert len(label) == 63

    def test_pull_pipeline_uses_versioned_development_identity(self):
        renderer = (
            REPO_ROOT / "scripts" / "render_rhoai_pipelinerun.sh"
        ).read_text(encoding="utf-8")
        create_pipeline_script = (
            REPO_ROOT / "scripts" / "run_step_create_pull_pipelines.sh"
        ).read_text(encoding="utf-8")

        combined = renderer + create_pipeline_script
        assert (
            "appstudio.openshift.io/application: rhoai-${VERSION_VAR}"
            in renderer
        )
        assert (
            "appstudio.openshift.io/component: ${COMPONENT_NAME}-${VERSION_VAR}"
            in renderer
        )
        assert (
            "serviceAccountName: build-pipeline-${COMPONENT_NAME}-${VERSION_VAR}"
            in renderer
        )
        assert "pr-pipelines-${COMPONENT_NAME}" not in combined
        assert "build-pipeline-pull-request-pipelines" not in combined

    def test_krd_still_registers_pr_pipelines_component(self):
        krd_script = (REPO_ROOT / "scripts" / "run_step_krd.sh").read_text(
            encoding="utf-8"
        )

        assert "name: pr-pipelines-${COMPONENT_NAME}" in krd_script
        assert "componentName: pr-pipelines-${COMPONENT_NAME}" in krd_script


class TestValidateYamlSchemaCli:
    def test_cli_accepts_base_name(self, tmp_path):
        result = _run_validate_cli(tmp_path, "odh-dashboard")
        assert result.returncode == 0, result.stderr
        assert "Validation passed." in result.stdout

    def test_cli_rejects_version_suffix(self, tmp_path):
        result = _run_validate_cli(tmp_path, "odh-foo-v2")
        assert result.returncode == 1
        assert "component_name" in result.stderr
        assert "version-like suffix" in result.stderr


class TestBaseRhelVersion:
    @pytest.mark.parametrize("version", ["rhel9"])
    def test_accepts_current_supported_version(self, version):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["product_context"] = "RHOAI"
        payload["inputs"].pop("build_type")
        payload["inputs"].update({
            "base_rhel_version": version,
            "architectures": ["x86_64"],
            "target_rhoai_version": "3.7",
            "long_description": "Example component",
            "short_description": "Example",
            "release_category": "Generally Available",
        })
        Draft202012Validator(_schema()).validate(payload)

    @pytest.mark.parametrize("version", ["rhel8", "rhel10", "rhel11", "10", "rhel-invalid"])
    def test_rejects_unsupported_version(self, version):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["product_context"] = "RHOAI"
        payload["inputs"].pop("build_type")
        payload["inputs"].update({
            "base_rhel_version": version,
            "architectures": ["x86_64"],
            "target_rhoai_version": "3.7",
            "long_description": "Example component",
            "short_description": "Example",
            "release_category": "Generally Available",
        })
        assert list(Draft202012Validator(_schema()).iter_errors(payload))

    def test_odh_must_not_set_version(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["base_rhel_version"] = "rhel9"
        assert list(Draft202012Validator(_schema()).iter_errors(payload))


class TestBuildArgsOptional:
    """build_args lets a component declare build-time ARG overrides (NAME -> VALUE)
    so the RHOAI Step 5c Dockerfile validation can resolve ARG-substituted FROM
    references statically, e.g. FROM ${BASE_IMAGE} with no Dockerfile default."""

    DIGEST_PINNED = (
        "quay.io/aipcc/base-images/cuda13.0-torch2.13-el9.8:1797603569"
        "@sha256:eb9b8d2facfc462680f9d396a9b326f062f89fc2c86c284ea49039240231353f"
    )

    def test_accepts_payload_without_build_args(self):
        validator = Draft202012Validator(_schema())
        validator.validate(_odh_payload("odh-dashboard"))  # must not raise

    def test_accepts_digest_pinned_build_args(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["build_args"] = {"BASE_IMAGE": self.DIGEST_PINNED}
        validator = Draft202012Validator(_schema())
        validator.validate(payload)  # must not raise

    def test_rejects_non_string_build_args_value(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["build_args"] = {"BASE_IMAGE": 123}
        validator = Draft202012Validator(_schema())
        with pytest.raises(Exception):
            validator.validate(payload)

    def test_rejects_empty_build_args_value(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["build_args"] = {"BASE_IMAGE": ""}
        validator = Draft202012Validator(_schema())
        with pytest.raises(Exception):
            validator.validate(payload)

    def test_rejects_invalid_build_args_name(self):
        payload = _odh_payload("odh-dashboard")
        payload["inputs"]["build_args"] = {"1-BAD": "value"}
        validator = Draft202012Validator(_schema())
        with pytest.raises(Exception):
            validator.validate(payload)
