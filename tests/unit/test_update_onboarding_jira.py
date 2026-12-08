"""Unit tests for the onboarding Jira update script's Target Version handling."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import update_onboarding_jira as script  # noqa: E402


class FakeJira:
    """Minimal Jira REST double that records writes."""

    def __init__(self, version_names: list[str], current_target_versions: list[str] | None = None):
        self.version_names = version_names
        self.version_ids = {name: str(1000 + i) for i, name in enumerate(version_names)}
        self.current_target_versions = current_target_versions or []
        self.writes: list[dict] = []

    def __call__(self, url, *, email, token, method="GET", data=None):
        if method == "GET" and url.endswith("/versions"):
            return 200, [{"id": self.version_ids[name], "name": name} for name in self.version_names]
        if method == "GET":
            return 200, {
                "fields": {
                    "summary": "[AUTO] Onboard odh-demo",
                    "description": "",
                    "labels": [],
                    "components": [],
                    "customfield_10855": [{"name": name} for name in self.current_target_versions],
                }
            }
        self.writes.append(json.loads(data))
        return 200, {}

    def target_version_adds(self) -> list[str]:
        id_to_name = {v: k for k, v in self.version_ids.items()}
        return [
            id_to_name.get(item["add"].get("id"), item["add"].get("name"))
            for payload in self.writes
            for item in payload.get("update", {}).get("customfield_10855", [])
        ]

    def target_version_payloads(self) -> list[dict]:
        return [
            item
            for payload in self.writes
            for item in payload.get("update", {}).get("customfield_10855", [])
        ]


def run_main(argv: list[str], fake: FakeJira) -> str:
    env = {"JIRA_USER_EMAIL": "user@example.com", "JIRA_API_TOKEN": "token"}
    out = io.StringIO()
    with patch.dict(os.environ, env), \
            patch.object(sys, "argv", [
                "update_onboarding_jira.py",
                "https://redhat.atlassian.net/browse/RHOAIENG-1234",
                *argv,
            ]), \
            patch.object(script, "jira_request", side_effect=fake), \
            contextlib.redirect_stdout(out):
        script.main()
    return out.getvalue()


def base_args(**overrides: str) -> list[str]:
    args = {
        "--component-name": "odh-demo",
        "--product-context": "RHOAI",
        "--repo-url": "https://github.com/example/repo",
        "--repo-branch": "rhoai-3.7-ea.1",
        "--context-path": ".",
        "--dockerfile-path": "Dockerfile.konflux",
    }
    args.update(overrides)
    return [item for pair in args.items() for item in pair]


class TargetVersionNameTest(unittest.TestCase):
    def test_ga_version(self):
        self.assertEqual(
            script.jira_target_version_name("3.7"), "3.7 GA RHOAI RELEASE"
        )

    def test_ea_version(self):
        self.assertEqual(
            script.jira_target_version_name("3.7-ea-1"), "3.7 EA1 RHOAI RELEASE"
        )

    def test_invalid_version(self):
        with self.assertRaises(ValueError):
            script.jira_target_version_name("rhoai-3.7")

    def test_version_from_branch(self):
        self.assertEqual(script.canonical_version_from_repo_branch("rhoai-3.7"), "3.7")
        self.assertEqual(
            script.canonical_version_from_repo_branch("rhoai-3.7-ea.1"), "3.7-ea-1"
        )
        self.assertEqual(script.canonical_version_from_repo_branch("main"), "")
        self.assertEqual(script.canonical_version_from_repo_branch("3.7"), "")


class MainTargetVersionTest(unittest.TestCase):
    def test_writes_target_version_by_id(self):
        fake = FakeJira(["3.7 EA1 RHOAI RELEASE", "3.7 GA RHOAI RELEASE"])
        run_main(base_args(**{"--target-version": "3.7"}), fake)
        self.assertEqual(
            fake.target_version_payloads(),
            [{"add": {"id": fake.version_ids["3.7 GA RHOAI RELEASE"]}}],
        )

    def test_rhoai_derives_version_from_repo_branch(self):
        fake = FakeJira(["3.7 EA1 RHOAI RELEASE", "3.7 GA RHOAI RELEASE"])
        run_main(base_args(), fake)
        self.assertEqual(fake.target_version_adds(), ["3.7 EA1 RHOAI RELEASE"])

    def test_rhoai_prefers_explicit_target_version(self):
        fake = FakeJira(["3.7 EA1 RHOAI RELEASE", "3.7 GA RHOAI RELEASE"])
        run_main(base_args(**{"--target-version": "3.7"}), fake)
        self.assertEqual(fake.target_version_adds(), ["3.7 GA RHOAI RELEASE"])

    def test_rhoai_does_not_write_unknown_version(self):
        fake = FakeJira(["3.7 EA1 RHOAI RELEASE", "3.7 GA RHOAI RELEASE"])
        output = run_main(base_args(**{"--target-version": "3.8"}), fake)
        self.assertEqual(fake.target_version_adds(), [])
        self.assertIn("3.8 GA RHOAI RELEASE' not found in project RHOAIENG", output)

    def test_unknown_ea_lists_available_versions(self):
        fake = FakeJira(["3.6 GA RHOAI RELEASE", "3.6 EA1 RHOAI RELEASE"])
        output = run_main(base_args(**{"--target-version": "3.6-ea-2"}), fake)
        self.assertEqual(fake.target_version_adds(), [])
        self.assertIn("3.6 EA1 RHOAI RELEASE", output)
        self.assertIn("3.6 GA RHOAI RELEASE", output)

    def test_rhoai_unparseable_branch_warns(self):
        fake = FakeJira(["3.7 GA RHOAI RELEASE"])
        output = run_main(base_args(**{"--repo-branch": "main"}), fake)
        self.assertEqual(fake.target_version_adds(), [])
        self.assertIn("Could not determine the target RHOAI version", output)

    def test_odh_uses_target_version_argument(self):
        fake = FakeJira(["3.6 EA2 RHOAI RELEASE", "3.6 GA RHOAI RELEASE"])
        args = base_args(**{
            "--product-context": "ODH",
            "--repo-branch": "main",
            "--target-version": "3.6-ea-2",
        })
        run_main(args, fake)
        self.assertEqual(fake.target_version_adds(), ["3.6 EA2 RHOAI RELEASE"])

    def test_odh_missing_target_version_warns(self):
        fake = FakeJira(["3.6 GA RHOAI RELEASE"])
        output = run_main(
            base_args(**{"--product-context": "ODH", "--repo-branch": "main"}), fake
        )
        self.assertEqual(fake.target_version_adds(), [])
        self.assertIn("--target-version not provided for ODH", output)

    def test_deprecated_target_rhoai_version_alias_is_honored(self):
        fake = FakeJira(["3.6 EA2 RHOAI RELEASE"])
        args = base_args(**{
            "--product-context": "ODH",
            "--repo-branch": "main",
            "--target-rhoai-version": "3.6-ea-2",
        })
        run_main(args, fake)
        self.assertEqual(fake.target_version_adds(), ["3.6 EA2 RHOAI RELEASE"])

    def test_existing_target_version_is_not_duplicated(self):
        fake = FakeJira(
            ["3.7 EA1 RHOAI RELEASE"], current_target_versions=["3.7 EA1 RHOAI RELEASE"]
        )
        output = run_main(base_args(), fake)
        self.assertEqual(fake.target_version_adds(), [])
        self.assertIn("Target Version already set", output)


if __name__ == "__main__":
    unittest.main()
