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
        self.labels = []
        self.events = []
        self.comments = []
        self.history = []
        self.clock = 0
        self.actor = "712020:233445fd-72e2-4191-82a9-eb41b5e5eae7"
        for label in labels:
            self.change(label, True)
        self.events.clear()

    def myself(self):
        return {"accountId": self.actor}

    def stamp(self):
        self.clock += 1
        return f"2026-12-07T15:{self.clock // 60:02d}:{self.clock % 60:02d}+00:00"

    def change(self, label, present, actor=None):
        before = " ".join(self.labels)
        if present:
            self.labels.append(label)
        else:
            self.labels.remove(label)
        self.history.append({"id": str(len(self.history) + 1), "created": self.stamp(),
                             "author": {"accountId": actor or self.actor},
                             "items": [{"field": "labels", "fromString": before,
                                        "toString": " ".join(self.labels)}]})

    def _get_json(self, path, params):
        values = self.history if path.endswith("/changelog") else self.comments
        start = params["startAt"]
        key = "values" if path.endswith("/changelog") else "comments"
        return {key: values[start:start + params["maxResults"]], "startAt": start, "total": len(values)}

    def issue(self, key):
        return SimpleNamespace(fields=SimpleNamespace(labels=list(self.labels)), update=self.update)

    def update(self, update):
        operation = update["labels"][0]
        verb, label = next(iter(operation.items()))
        self.events.append(verb)
        self.change(label, verb == "add")

    def add_comment(self, key, comment):
        created = self.stamp()
        self.comments.append({"body": comment, "author": {"accountId": self.actor},
                              "created": created, "updated": created})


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


def test_authorized_current_validation_is_reused(environment):
    workdir, _ = environment
    jira = FakeJira([validation.SERVER_LABEL, "validation-successful"])
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    validation.run(jira, "RHAI-123", workdir, schema)
    validation.verify_current(jira, "RHAI-123", workdir, schema)
    validation.run(jira, "RHAI-123", workdir, schema)
    assert jira.events == ["remove", "add"]
    assert "validation-successful" in jira.labels


def test_allowlisted_human_revalidates_and_bot_does_not_trust_human_receipt(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    calls = []
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (calls.append("checked") or ([], [])))
    jira = FakeJira()
    jira.actor = "712020:393c254f-3c3c-4a2e-b904-02737931b1fb"
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    validation.run(jira, "RHAI-123", workdir, schema)
    validation.verify_current(jira, "RHAI-123", workdir, schema)
    validation.run(jira, "RHAI-123", workdir, schema)
    assert len(calls) == 2
    jira.actor = "712020:233445fd-72e2-4191-82a9-eb41b5e5eae7"
    validation.run(jira, "RHAI-123", workdir, schema)
    assert len(calls) == 3
    validation.run(jira, "RHAI-123", workdir, schema)
    assert len(calls) == 3


def test_unknown_jira_account_is_rejected(environment):
    workdir, _ = environment
    jira = FakeJira()
    jira.actor = "not-allowed"
    with pytest.raises(validation.ValidationError, match="not in the onboarding identity allowlist"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels
    assert jira.events == []
    assert jira.comments == []


def test_invalid_attachment_blocks_without_success_marker(environment):
    workdir, inputs = environment
    inputs["inputs"].pop("repo_url")
    jira = FakeJira([validation.SERVER_LABEL])
    with pytest.raises(validation.ValidationError, match="schema validation failed"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels
    assert jira.comments and "blocked" in jira.comments[0]["body"]


def test_verify_rejects_a_changed_attachment_and_removes_marker(environment, monkeypatch):
    workdir, _ = environment
    jira = FakeJira()
    validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    validation.verify_current(jira, "RHAI-123", workdir, schema)
    monkeypatch.setattr(validation.download_jira_attachment, "find_attachment", lambda *_: SimpleNamespace(id="124"))
    with pytest.raises(validation.ValidationError, match="changed"):
        validation.verify_current(jira, "RHAI-123", workdir, schema)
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
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: ([], []))
    jira = FakeJira()
    with pytest.raises(validation.ValidationError, match="branch changed"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.SERVER_LABEL not in jira.labels


def test_skill_resets_state_and_requires_preflight_before_write_steps():
    skill = (ROOT / ".claude/skills/onboard-konflux-components-for-odh-and-rhoai/SKILL.md").read_text()
    assert '--step validate --field status --value "pending"' in skill
    assert 'if ! uv run --script "$SCRIPTS_DIR/server_onboarding_validation.py"' in skill
    assert skill.index("server_onboarding_validation.py") < skill.index("## Step 4b:")


def _rhoai(inputs):
    inputs["inputs"].update(product_context="RHOAI", target_rhoai_version="3.7", repo_branch="rhoai-3.7",
                            architectures=["x86_64"], long_description="A component", short_description="Component",
                            release_category="Generally Available")
    inputs["inputs"].pop("build_type")


def test_mismatch_blocks_then_authorized_removal_allows_same_revision(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["Stage 0 uses wrong RHEL"], []))
    jira = FakeJira()
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    with pytest.raises(validation.MismatchBlocked, match="mismatch detected"):
        validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.MISMATCH_LABEL in jira.labels
    with pytest.raises(validation.MismatchBlocked, match="is present"):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, "712020:393c254f-3c3c-4a2e-b904-02737931b1fb")
    validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.SERVER_LABEL in jira.labels
    validation.verify_current(jira, "RHAI-123", workdir, schema)


@pytest.mark.parametrize("next_actor", ["human", "bot"])
def test_human_mismatch_approval_round_trip(environment, monkeypatch, next_actor):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["wrong RHEL"], []))
    jira = FakeJira()
    human = "712020:393c254f-3c3c-4a2e-b904-02737931b1fb"
    jira.actor = human
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    with pytest.raises(validation.MismatchBlocked):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, human)
    if next_actor == "bot":
        jira.actor = "712020:233445fd-72e2-4191-82a9-eb41b5e5eae7"
    validation.run(jira, "RHAI-123", workdir, schema)
    validation.verify_current(jira, "RHAI-123", workdir, schema)
    assert validation.MISMATCH_LABEL not in jira.labels


def test_unauthorized_mismatch_removal_blocks(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["wrong RHEL"], []))
    jira = FakeJira()
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    with pytest.raises(validation.MismatchBlocked):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, "not-allowed")
    with pytest.raises(validation.MismatchBlocked, match="unauthorized.*restored"):
        validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.MISMATCH_LABEL in jira.labels
    with pytest.raises(validation.MismatchBlocked, match="is present"):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, "712020:393c254f-3c3c-4a2e-b904-02737931b1fb")
    validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.SERVER_LABEL in jira.labels


def test_unauthorized_removal_restoration_failure_still_blocks(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["wrong RHEL"], []))
    jira = FakeJira()
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    with pytest.raises(validation.MismatchBlocked):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, "not-allowed")
    original_update = jira.update

    def fail_restore(update):
        if update["labels"][0].get("add") == validation.MISMATCH_LABEL:
            raise RuntimeError("Jira unavailable")
        original_update(update)

    monkeypatch.setattr(jira, "update", fail_restore)
    with pytest.raises(validation.MismatchBlocked, match="restoring .* failed"):
        validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.SERVER_LABEL not in jira.labels


def test_verify_current_restores_unauthorized_removal(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: ([], []))
    jira = FakeJira()
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, True)
    jira.change(validation.MISMATCH_LABEL, False, "not-allowed")
    with pytest.raises(validation.ValidationError, match="unauthorized.*restored"):
        validation.verify_current(jira, "RHAI-123", workdir, schema)
    assert validation.MISMATCH_LABEL in jira.labels


def test_changed_revision_cannot_reuse_mismatch_approval(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    head = ["a" * 40]
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: head[0])
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["wrong RHEL"], []))
    jira = FakeJira()
    schema = ROOT / "schemas/component_onboarding_details.schema.json"
    with pytest.raises(validation.MismatchBlocked):
        validation.run(jira, "RHAI-123", workdir, schema)
    jira.change(validation.MISMATCH_LABEL, False, "712020:393c254f-3c3c-4a2e-b904-02737931b1fb")
    head[0] = "b" * 40
    with pytest.raises(validation.MismatchBlocked, match="mismatch detected"):
        validation.run(jira, "RHAI-123", workdir, schema)
    assert validation.MISMATCH_LABEL in jira.labels


def test_untrusted_validation_marker_is_replaced(environment):
    workdir, _ = environment
    jira = FakeJira()
    jira.change(validation.SERVER_LABEL, True, "not-allowed")
    validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert jira.events == ["remove", "add", "add"]


def test_other_dockerfile_errors_cannot_be_approved(environment, monkeypatch):
    workdir, inputs = environment
    _rhoai(inputs)
    monkeypatch.setattr(validation, "repository_snapshot", lambda _: "a" * 40)
    monkeypatch.setattr(validation, "check_dockerfile", lambda *_: (["wrong RHEL"], ["invalid digest"]))
    jira = FakeJira()
    with pytest.raises(validation.ValidationError, match="invalid digest"):
        validation.run(jira, "RHAI-123", workdir, ROOT / "schemas/component_onboarding_details.schema.json")
    assert validation.MISMATCH_LABEL not in jira.labels


def test_policy_validator_is_invoked_and_classifies_mismatch(monkeypatch):
    digest = "0123456789abcdef" * 4
    content = (f"FROM registry.redhat.io/ubi10/ubi:10.0@sha256:{digest} AS runtime\n"
               "RUN update-crypto-policies --set DEFAULT:PQ --no-reload\n")
    monkeypatch.setattr(validation.docker_policy, "fetch", lambda _: content)
    monkeypatch.setattr(validation.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""))
    inputs = {"product_context": "RHOAI", "repo_url": "https://github.com/org/repo", "repo_branch": "rhoai-3.7",
              "context_path": ".", "dockerfile_path": "Dockerfile.konflux"}
    mismatches, other = validation.check_dockerfile(inputs, "a" * 40)
    assert any("Final runtime stage 0" in error for error in mismatches)
    assert other == []


@pytest.mark.parametrize("builder,runtime,declared", [(8, 9, 9), (8, 8, 9), (9, 8, 9), (10, 10, 10), (9, 10, 10), (10, 9, 10)])
def test_all_stage_version_mismatches_are_approvable(monkeypatch, builder, runtime, declared):
    digest = "0123456789abcdef" * 4
    content = (f"FROM registry.redhat.io/ubi{builder}/ubi:{builder}.0@sha256:{digest} AS builder\n"
               f"FROM registry.redhat.io/ubi{runtime}/ubi:{runtime}.0@sha256:{digest} AS runtime\n"
               "RUN update-crypto-policies --set DEFAULT:PQ --no-reload\n")
    monkeypatch.setattr(validation.docker_policy, "fetch", lambda _: content)
    monkeypatch.setattr(validation.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""))
    inputs = {"product_context": "RHOAI", "repo_url": "https://github.com/org/repo", "repo_branch": "rhoai-3.7",
              "context_path": ".", "dockerfile_path": "Dockerfile.konflux",
              "base_rhel_version": f"rhel{declared}"}
    mismatches, other = validation.check_dockerfile(inputs, "a" * 40)
    assert any("Stage 0" in error for error in mismatches) == (builder != declared)
    assert any("Final runtime stage 1" in error for error in mismatches) == (runtime != declared)
    assert other == []


@pytest.mark.parametrize("declared,runtime,expected_clean", [("rhel10", 10, True), ("rhel10", 9, False)])
def test_check_dockerfile_honours_declared_base_rhel_version(monkeypatch, declared, runtime, expected_clean):
    digest = "0123456789abcdef" * 4
    content = f"FROM registry.redhat.io/ubi{runtime}/ubi:{runtime}.0@sha256:{digest} AS runtime\n"
    monkeypatch.setattr(validation.docker_policy, "fetch", lambda _: content)
    monkeypatch.setattr(validation.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""))
    inputs = {"product_context": "RHOAI", "repo_url": "https://github.com/org/repo", "repo_branch": "rhoai-3.7",
              "context_path": ".", "dockerfile_path": "Dockerfile.konflux", "base_rhel_version": declared}
    mismatches, other = validation.check_dockerfile(inputs, "a" * 40)
    assert (mismatches == [] and other == []) == expected_clean
    if not expected_clean:
        assert other == []
        assert any("RHEL_VERSION is 10" in error for error in mismatches)


def test_check_dockerfile_defaults_missing_version_to_rhel9(monkeypatch):
    digest = "0123456789abcdef" * 4
    content = f"FROM registry.redhat.io/ubi9/ubi:9.0@sha256:{digest} AS runtime\n"
    monkeypatch.setattr(validation.docker_policy, "fetch", lambda _: content)
    monkeypatch.setattr(validation.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="", stderr=""))
    inputs = {"product_context": "RHOAI", "repo_url": "https://github.com/org/repo", "repo_branch": "rhoai-3.7",
              "context_path": ".", "dockerfile_path": "Dockerfile.konflux"}
    assert validation.check_dockerfile(inputs, "a" * 40) == ([], [])


def test_history_paginates_and_fails_on_missing_author():
    jira = FakeJira()
    for index in range(102):
        jira.change("label-" + str(index), True)
    jira.change(validation.MISMATCH_LABEL, True)
    jira.change(validation.MISMATCH_LABEL, False)
    events = validation.authorization.label_events(jira, "RHAI-123", validation.MISMATCH_LABEL)
    assert [event["action"] for event in events] == ["add", "remove"]
    jira.history[-1]["author"] = {}
    with pytest.raises(validation.authorization.AuthorizationError, match="incomplete"):
        validation.authorization.label_events(jira, "RHAI-123", validation.MISMATCH_LABEL)
