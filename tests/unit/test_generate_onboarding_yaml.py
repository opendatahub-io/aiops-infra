"""Tests for scripts/generate_onboarding_yaml.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "generate_onboarding_yaml.py"

ODH_BASE = [
    sys.executable,
    str(SCRIPT),
    "--product-context",
    "ODH",
    "--component-name",
    "odh-lighthouse",
    "--repo-url",
    "https://github.com/opendatahub-io/lighthouse",
    "--repo-branch",
    "main",
    "--context-path",
    "./",
    "--dockerfile-path",
    "Dockerfile",
    "--build-type",
    "CI",
]


class TestGenerateOnboardingYaml(unittest.TestCase):
    def _run(self, extra: list[str]) -> subprocess.CompletedProcess:
        with tempfile.NamedTemporaryFile(suffix=".yaml", delete=False) as handle:
            output = handle.name
        try:
            return subprocess.run(
                [*ODH_BASE, "--output", output, *extra],
                capture_output=True,
                text=True,
                check=False,
            )
        finally:
            Path(output).unlink(missing_ok=True)

    def test_requires_slack_team_handle(self):
        result = self._run([])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("slack-team-handle", result.stderr)

    def test_writes_handle_and_optional_channel(self):
        with tempfile.NamedTemporaryFile(suffix=".yaml", delete=False) as handle:
            output = Path(handle.name)
        try:
            result = subprocess.run(
                [
                    *ODH_BASE,
                    "--output",
                    str(output),
                    "--slack-team-handle",
                    "@ai-core-platform",
                    "--slack-team-channel",
                    "#forum-openshift-ai-operator",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
            self.assertIn("slack_team_handle: ai-core-platform", text)
            self.assertIn("slack_team_channel: forum-openshift-ai-operator", text)
        finally:
            output.unlink(missing_ok=True)

    def test_omits_channel_when_empty(self):
        with tempfile.NamedTemporaryFile(suffix=".yaml", delete=False) as handle:
            output = Path(handle.name)
        try:
            result = subprocess.run(
                [
                    *ODH_BASE,
                    "--output",
                    str(output),
                    "--slack-team-handle",
                    "ai-core-platform",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
            self.assertIn("slack_team_handle: ai-core-platform", text)
            self.assertNotIn("slack_team_channel:", text)
        finally:
            output.unlink(missing_ok=True)

    def test_rejects_invalid_handle(self):
        result = self._run(["--slack-team-handle", "Not Valid"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("slack-team-handle", result.stderr)


if __name__ == "__main__":
    unittest.main()


def test_custom_build_file_paths(tmp_path):
    for product, filename, extra in [
        ("ODH", "Dockerfile", ["--build-type", "CI"]),
        (
            "ODH",
            "release/Containerfile",
            ["--build-type", "Release", "--odh-release-tag", "2.21.0"],
        ),
        (
            "RHOAI",
            "build/Containerfile.cuda",
            ["--target-rhoai-version", "3.7", "--release-category", "Tech Preview"],
        ),
    ]:
        output = tmp_path / "component.yaml"
        args = ODH_BASE[: ODH_BASE.index("--dockerfile-path")]
        args[args.index("--product-context") + 1] = product
        subprocess.run(
            [
                *args,
                "--dockerfile-path",
                filename,
                "--slack-team-handle",
                "ai-core-platform",
                "--output",
                str(output),
                *extra,
            ],
            check=True,
        )
        assert f"dockerfile_path: {filename}" in output.read_text()


def _rhoai_args():
    args = list(ODH_BASE)
    args[args.index("--product-context") + 1] = "RHOAI"
    args = args[: args.index("--build-type")]
    args += ["--slack-team-handle", "ai-core-platform"]
    return args


def _generate(tmp_path, extra):
    output = tmp_path / "component.yaml"
    subprocess.run(
        [
            *_rhoai_args(),
            "--target-rhoai-version",
            "3.7",
            "--release-category",
            "Generally Available",
            "--output",
            str(output),
            *extra,
        ],
        check=True,
    )
    return output.read_text()


def test_writes_build_args_block(tmp_path):
    digest_ref = "quay.io/aipcc/base-images/cuda13.0:123@sha256:" + "a" * 64
    content = _generate(tmp_path, ["--build-arg", f"BASE_IMAGE={digest_ref}"])
    assert "  build_args:" in content
    assert f'    BASE_IMAGE: "{digest_ref}"' in content


def test_omits_build_args_when_absent(tmp_path):
    content = _generate(tmp_path, [])
    assert "build_args" not in content


def test_rejects_malformed_build_arg(tmp_path):
    output = tmp_path / "component.yaml"
    result = subprocess.run(
        [
            *_rhoai_args(),
            "--target-rhoai-version",
            "3.7",
            "--release-category",
            "Generally Available",
            "--output",
            str(output),
            "--build-arg",
            "NOVALUE",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "--build-arg requires NAME=VALUE" in result.stderr
