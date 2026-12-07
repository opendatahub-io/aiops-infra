"""The central preflight never reuses local labels or stale validation state."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

# The CI unit-test environment does not install the Jira client.
if "jira" not in sys.modules:
    jira = types.ModuleType("jira")
    jira.__path__ = []
    jira.JIRA = type("JIRA", (), {})
    exceptions = types.ModuleType("jira.exceptions")
    exceptions.JIRAError = type("JIRAError", (Exception,), {})
    sys.modules["jira"] = jira
    sys.modules["jira.exceptions"] = exceptions

validation = importlib.import_module("server_onboarding_validation")


class FakeJira:
    def __init__(self, labels=()):
        self.labels = list(labels)
        self.events = []
        self.comments = []

    def issue(self, key):
        return SimpleNamespace(fields=SimpleNamespace(labels=list(self.labels)), update=self.update)

    def update(self, update):
        operation = update["labels"][0]
        verb, label = next(iter(operation.items()))
        self.events.append(verb)
        if verb == "add":
            self.labels.append(label)
        else:
            self.labels.remove(label)

    def add_comment(self, key, comment):
        self.comments.append(comment)


@pytest.fixture
def environment(monkeypatch, tmp_path):
    inputs = {"inputs": {"product_context": "ODH", "component_name": "odh-example",
                         "repo_url": "https://github.com/example/component", "repo_branch": "main",
                         "context_path": "./", "dockerfile_path": "Dockerfile", "is_operator": False,
                         "build_type": "CI"}}
    monkeypatch.setattr(validation.fetch_jira_details, "fetch_issue_as_dict", lambda *_: {"fields": {"labels": []}})
    monkeypatch.setattr(validation.download_jira_attachment, "find_attachment", lambda *_: SimpleNamespace(id="123"))
    monkeypatch.setattr(validation.download_jira_attachment, "download_attachment",
                        lambda jira, attachment, output: Path(output).write_text(yaml.safe_dump(inputs)))
    return tmp_path, inputs


def test_every_run_removes_and_recreates_informational_label(environment):
    workdir, _ = environment
    jira = FakeJira([validation.SERVER_LABEL, "validation-successful"])
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    validation.run(jira, "RHAI-123", workdir, schema)
    validation.run(jira, "RHAI-123", workdir, schema)
    assert jira.events == ["remove", "add", "remove", "add"]
    assert "validation-successful" in jira.labels


def test_invalid_attachment_blocks_without_success_marker(environment):
    workdir, inputs = environment
    inputs["inputs"].pop("repo_url")
    jira = FakeJira([validation.SERVER_LABEL])
    with pytest.raises(validation.ValidationError, match="schema validation failed"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels
    assert jira.comments and "blocked" in jira.comments[0]


def test_verify_rejects_a_changed_attachment_and_removes_marker(environment, monkeypatch):
    workdir, _ = environment
    jira = FakeJira()
    validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    validation.verify_current(jira, "RHAI-123", workdir)
    monkeypatch.setattr(validation.download_jira_attachment, "find_attachment", lambda *_: SimpleNamespace(id="124"))
    with pytest.raises(validation.ValidationError, match="changed"):
        validation.verify_current(jira, "RHAI-123", workdir)
    assert validation.SERVER_LABEL not in jira.labels


def test_rhoai_version_and_branch_must_match():
    with pytest.raises(validation.ValidationError, match="expected rhoai-3.7-ea.1"):
        validation.check_branch({"product_context": "RHOAI", "target_rhoai_version": "3.7-ea-1", "repo_branch": "main"})


def test_dockerfile_paths_are_encoded_and_cannot_escape():
    inputs = {"repo_url": "https://github.com/org/repo.git", "repo_branch": "rhoai-3.7",
              "context_path": "./src", "dockerfile_path": "Dockerfile.konflux"}
    assert validation.dockerfile_url(inputs) == "https://raw.githubusercontent.com/org/repo/rhoai-3.7/src/Dockerfile.konflux"
    inputs["dockerfile_path"] = "../Dockerfile"
    with pytest.raises(validation.ValidationError, match="inside the repository"):
        validation.dockerfile_url(inputs)


def test_attachment_changed_during_validation_is_blocked(environment, monkeypatch):
    workdir, _ = environment
    attachments = iter([SimpleNamespace(id="123"), SimpleNamespace(id="124")])
    monkeypatch.setattr(validation.download_jira_attachment, "find_attachment", lambda *_: next(attachments))
    jira = FakeJira()
    with pytest.raises(validation.ValidationError, match="attachment changed"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels


def test_rhoai_dockerfile_failure_blocks_and_never_marks_success(environment, monkeypatch):
    workdir, inputs = environment
    inputs["inputs"].update(product_context="RHOAI", target_rhoai_version="3.7", repo_branch="rhoai-3.7",
                            architectures=["x86_64"], long_description="A component", short_description="Component",
                            release_category="Generally Available")
    inputs["inputs"].pop("build_type")
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (_ for _ in ()).throw(validation.ValidationError("bad digest")))
    jira = FakeJira([validation.SERVER_LABEL])
    with pytest.raises(validation.ValidationError, match="bad digest"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels


def test_changed_branch_during_validation_blocks(environment, monkeypatch):
    workdir, inputs = environment
    inputs["inputs"].update(product_context="RHOAI", target_rhoai_version="3.7", repo_branch="rhoai-3.7",
                            architectures=["x86_64"], long_description="A component", short_description="Component",
                            release_category="Generally Available")
    inputs["inputs"].pop("build_type")
    heads = iter(["a" * 40, "b" * 40])
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: next(heads))
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: None)
    jira = FakeJira()
    with pytest.raises(validation.ValidationError, match="branch changed"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels


def test_skill_resets_state_and_requires_preflight_before_write_steps():
    skill = (ROOT / ".claude/skills/onboard-konflux-components-for-odh-and-rhoai/SKILL.md").read_text()
    assert '--step validate --field status --value "pending"' in skill
    assert 'if ! uv run --script "$SCRIPTS_DIR/server_onboarding_validation.py"' in skill
    assert skill.index("server_onboarding_validation.py") < skill.index("## Step 4b:")
