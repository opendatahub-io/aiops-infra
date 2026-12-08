"""Tests for scripts/generate_offboarding_yaml.py."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "generate_offboarding_yaml.py"


class TestGenerateOffboardingYaml(unittest.TestCase):
    def _run(self, args: list[str]) -> tuple[subprocess.CompletedProcess, dict | None]:
        with tempfile.NamedTemporaryFile(suffix=".yaml", delete=False) as handle:
            output = Path(handle.name)
        try:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--output", str(output), *args],
                capture_output=True,
                text=True,
                check=False,
            )
            data = yaml.safe_load(output.read_text(encoding="utf-8")) if result.returncode == 0 else None
            return result, data
        finally:
            output.unlink(missing_ok=True)

    def _odh_args(self, *extra: str) -> list[str]:
        return [
            "--product-context", "ODH",
            "--component-name", "odh-example",
            "--repo-url", "https://github.com/opendatahub-io/example",
            "--build-type", "CI",
            *extra,
        ]

    def test_odh_requires_target_version(self):
        result, _ = self._run(self._odh_args())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("target-rhoai-version", result.stderr)

    def test_odh_writes_target_version(self):
        result, data = self._run(self._odh_args("--target-rhoai-version", "3.7-ea-1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        assert data is not None
        self.assertEqual(data["inputs"]["target_rhoai_version"], "3.7-ea-1")
        self.assertEqual(data["inputs"]["build_type"], "CI")

    def test_rhoai_requires_target_version(self):
        result, _ = self._run([
            "--product-context", "RHOAI",
            "--component-name", "odh-example",
            "--repo-url", "https://github.com/opendatahub-io/example",
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("target-rhoai-version", result.stderr)

    def test_rhoai_writes_target_version(self):
        result, data = self._run([
            "--product-context", "RHOAI",
            "--component-name", "odh-example",
            "--repo-url", "https://github.com/opendatahub-io/example",
            "--target-rhoai-version", "3.7",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        assert data is not None
        self.assertEqual(data["inputs"]["target_rhoai_version"], "3.7")
        self.assertNotIn("build_type", data["inputs"])


if __name__ == "__main__":
    unittest.main()
