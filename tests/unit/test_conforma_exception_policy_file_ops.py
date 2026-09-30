"""Tests for revision-pinned structural policy exception mutation."""

from __future__ import annotations

import importlib

import pytest


ops = importlib.import_module("exception_policy_file_ops")


POLICY = """spec:
  sources:
    - name: source
      volatileConfig:
        exclude:
          - value: base_image_registries.base_image_permitted:quay.io/example/image
            componentNames:
              - comp-a
              - comp-b
            effectiveUntil: '2026-10-01'
            reference: https://example.test/issue
"""


def test_preview_and_apply_removes_only_requested_component(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY, "base_image_registries.base_image_permitted:quay.io/example/image")[0]

    preview = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {
                    "operation": "remove",
                    "target_fingerprint": record["entry_fingerprint"],
                    "components": ["comp-a"],
                }
            ]
        },
    )
    assert preview["status"] == "ready"

    result = ops.apply_policy_mutation(path, preview)
    assert result["status"] == "applied"
    content = path.read_text(encoding="utf-8")
    assert "comp-a" not in content
    assert "comp-b" in content
    assert "effectiveUntil: '2026-10-01'" in content


def test_extend_is_structural_and_dry_run_does_not_write(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY, "base_image_registries.base_image_permitted")[0]
    preview = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {
                    "operation": "extend",
                    "target_fingerprint": record["entry_fingerprint"],
                    "effective_until": "2026-11-01",
                }
            ]
        },
    )
    result = ops.apply_policy_mutation(path, preview, dry_run=True)
    assert result["status"] == "dry_run"
    assert "2026-11-01" not in path.read_text(encoding="utf-8")


def test_broader_exception_requires_explicit_choice(tmp_path):
    path = tmp_path / "policy.yaml"
    broader = POLICY.replace("            componentNames:\n              - comp-a\n              - comp-b\n", "")
    path.write_text(broader, encoding="utf-8")
    preview = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {
                    "operation": "add",
                    "rule": "base_image_registries.base_image_permitted",
                    "components": ["comp-a"],
                    "entry": {
                        "value": "base_image_registries.base_image_permitted:quay.io/example/image",
                        "componentNames": ["comp-a"],
                        "effectiveUntil": "2026-10-01",
                    },
                }
            ]
        },
    )
    assert preview["status"] == "confirmation_required"
    assert {choice["choice_id"] for choice in preview["decisions"][0]["choices"]} == {
        "keep_broader",
        "add_scoped",
    }

    result = ops.apply_policy_mutation(
        path,
        preview,
        selections={"decision-1": "keep_broader"},
    )
    assert result["status"] == "no_change_required"
    assert path.read_text(encoding="utf-8") == broader


def test_stale_preview_is_rejected(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    preview = ops.preview_policy_mutation(path, {"operations": []})
    path.write_text(POLICY + "\n", encoding="utf-8")
    result = ops.apply_policy_mutation(path, preview)
    assert result["status"] == "stale"


def test_path_and_environment_helpers(monkeypatch):
    assert ops._validate_repo_relative_path("exceptions/a.yaml") == "exceptions/a.yaml"
    with pytest.raises(ValueError):
        ops._validate_repo_relative_path("../outside.yaml")
    with pytest.raises(ValueError):
        ops._validate_repo_relative_path("/outside.yaml", "exception")

    monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
    monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR", raising=False)
    monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "apps.example.test")
    assert ops._get_application_slug() is None
    assert ops._get_conforma_policy_dir() == "config/apps.example.test/product/EnterpriseContractPolicy"
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "custom/policy")
    assert ops._get_conforma_policy_dir() == "custom/policy"
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    assert ops._get_application_slug() == "rhoai"
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", " a.yaml, ,b.yaml ")
    monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "x.yaml")
    assert ops._get_discovered_ec_files() == ["a.yaml", "b.yaml"]
    assert ops._get_discovered_self_service_files() == ["x.yaml"]
    monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES")
    monkeypatch.delenv("KONFLUX_SELF_SERVICE_FILES")
    assert ops._get_discovered_ec_files() is None
    assert ops._get_discovered_self_service_files() is None


def test_policy_resolution_and_target_selection(monkeypatch):
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    monkeypatch.delenv("KONFLUX_APPLICATION_SLUG", raising=False)
    files = ["registry-rhoai-prod.yaml", "registry-other-prod.yaml", "fbc-rhoai-dev.yaml", "ignore.yaml"]
    with pytest.raises(ops.AmbiguousPolicyFileError) as error:
        ops.resolve_policy_file("registry", "prod", files)
    assert "registry-rhoai-prod.yaml" in str(error.value)
    assert ops.resolve_policy_file("registry", "prod", [files[0]]) == "config/policy/registry-rhoai-prod.yaml"
    assert ops.resolve_policy_file("registry", "prod", []) == "config/policy/registry-*-prod.yaml"
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    assert ops.resolve_policy_file("registry", "prod", files) == "config/policy/registry-rhoai-prod.yaml"
    assert (
        ops.resolve_policy_file("registry", "prod", ["registry-other-prod.yaml"])
        == "config/policy/registry-other-prod.yaml"
    )
    assert ops.resolve_self_service_file("fbc", "dev", files) == "exceptions/fbc-rhoai-dev.yaml"
    assert ops.resolve_self_service_file("registry", "prod", files) == "exceptions/registry-rhoai-prod.yaml"
    monkeypatch.delenv("KONFLUX_APPLICATION_SLUG")
    with pytest.raises(ops.AmbiguousPolicyFileError):
        ops.resolve_self_service_file("registry", "prod", files)
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "registry-rhoai-prod.yaml")
    assert ops.get_target_file("registry", "prod", False) == "config/policy/registry-rhoai-prod.yaml"
    monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "registry-rhoai-prod.yaml")
    assert ops.get_target_file("registry", "prod", True) == "exceptions/registry-rhoai-prod.yaml"
    assert ops.detect_component_type(["registry-v4-0", "FBC-v4-0"]) == "fbc"
    assert ops.detect_component_type(["registry-v4-0"]) == "registry"
    assert ops.resolve_policy_file("registry", "prod", ["other-dev.yaml"]) == "config/policy/registry-*-prod.yaml"
    assert ops.resolve_self_service_file("registry", "prod", ["other-dev.yaml"]) == "exceptions/registry-*-prod.yaml"
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    assert (
        ops.resolve_self_service_file("registry", "prod", ["registry-other-prod.yaml"])
        == "exceptions/registry-other-prod.yaml"
    )
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "missing")
    assert (
        ops.resolve_policy_file("registry", "prod", ["registry-other-prod.yaml"])
        == "config/policy/registry-other-prod.yaml"
    )
    assert (
        ops.resolve_self_service_file("registry", "prod", ["registry-other-prod.yaml"])
        == "exceptions/registry-other-prod.yaml"
    )
    assert ops.resolve_policy_file("registry", "prod", ["other-dev.yaml"]) == "config/policy/registry-*-prod.yaml"
    assert ops.resolve_self_service_file("registry", "prod", ["other-dev.yaml"]) == "exceptions/registry-*-prod.yaml"
    assert ops.resolve_self_service_file("registry", "prod") == "exceptions/registry-*-prod.yaml"
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR", raising=False)
    assert ops._get_conforma_policy_dir() == ops._CONFORMA_POLICY_DIR


def test_yaml_generation_and_legacy_matching():
    assert ops.generate_exception_yaml("rule", ["comp"], "2026-01-01", "url", None, "4.0", True) == (
        '- value: rule\n  componentNames:\n    - comp\n  effectiveUntil: "2026-01-01"\n'
    )
    assert ops.generate_exception_yaml("rule", ["comp"], "", "url", None, "4.0", True, True, "image") == (
        "- value: rule\n  imageRef: image\n"
    )
    generated = ops.generate_exception_yaml(
        "rule", ["comp"], "2026-01-01", "url", "guide", "4.0", False, reference_title="title", spreadsheet_url="sheet"
    )
    assert "# guide" in generated and "# spreadsheet: sheet" in generated and "# title" in generated
    assert "reference: url\n" in ops.generate_exception_yaml("rule", [], "", "url", None, "4.0", False)
    content = (
        "          # header\n          - value: rule:variant\n"
        '            componentNames:\n              - comp\n            imageUrl: "image"\n'
        '            effectiveUntil: "2026-01-01"\n\n'
        "          - value: other\n"
    )
    found = ops._legacy_find_existing_exceptions(content, "rule")
    assert found[0]["component_names"] == ["comp"]
    assert found[0]["image_url"] == "image"
    assert found[0]["effective_until_value"] == "2026-01-01"
    assert (
        ops._update_effective_until_in_content(content, found[0]["effective_until_line"], "2027-01-01").count(
            "2027-01-01"
        )
        == 1
    )
    legacy_edges = """          - value: rule
          # following comment
          - value: next
"""
    assert len(ops._legacy_find_existing_exceptions(legacy_edges, "rule")) == 1
    assert (
        len(ops._legacy_find_existing_exceptions("          - value: rule\n            - value: next\n", "rule")) == 1
    )
    assert (
        len(
            ops._legacy_find_existing_exceptions(
                "          - value: rule\n            imageUrl:\n            effectiveUntil:\n", "rule"
            )
        )
        == 1
    )
    assert "componentNames" in ops.generate_exception_yaml("rule", ["a"], "", "url", None, "v", True)
    assert (
        len(ops._legacy_find_existing_exceptions("          - value: rule\n            effectiveUntil: 2026", "rule"))
        == 1
    )


def test_compatibility_remove_and_append_operations(tmp_path):
    path = tmp_path / "policy.yaml"
    old = "spec:\n  sources: []\n"
    path.write_text(old, encoding="utf-8")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "start": 1,
                "end": 3,
                "has_component_names": False,
                "component_names": [],
                "effective_until_value": "2026-01-01",
            }
        ],
    )
    result = ops.remove_exception_from_policy_file(path, "rule", "2025-01-01")
    assert result["action"] == "not_found"
    result = ops.remove_exception_from_policy_file(path, "rule", "2026-01-01")
    assert result["action"] == "removed"
    path.write_text("base\n", encoding="utf-8")
    ops.append_to_policy_file(path, "entry\n", False)
    assert path.read_text() == "base\nentry\n"
    path.write_text("---\n", encoding="utf-8")
    ops.append_to_policy_file(path, "entry\n", True)
    assert path.read_text() == "---\nentry\n"
    monkeypatch.undo()


def test_remove_legacy_matching_branches(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text("header\n\nbody\nblock\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "start": 3,
                "end": 4,
                "has_component_names": True,
                "component_names": ["b", "a"],
                "effective_until_value": "2026",
            },
            {
                "start": 3,
                "end": 4,
                "has_component_names": False,
                "component_names": [],
                "effective_until_value": "2026",
            },
        ],
    )
    removed = ops.remove_exception_from_policy_file(path, "rule", "2026", ["a", "b"])
    assert removed["action"] == "removed"
    path.write_text("header\n\nbody\nblock\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {"start": 3, "end": 4, "has_component_names": False, "component_names": [], "effective_until_value": "2026"}
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026", ["a"])["action"] == "removed"
    path.write_text("header\n\nbody\nblock\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {"start": 3, "end": 4, "has_component_names": False, "component_names": [], "effective_until_value": "2026"}
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026")["action"] == "removed"
    path.write_text("header\nbody\nblock\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "start": 2,
                "end": 3,
                "has_component_names": True,
                "component_names": ["other"],
                "effective_until_value": "2026",
            },
            {
                "start": 2,
                "end": 3,
                "has_component_names": False,
                "component_names": [],
                "effective_until_value": "2026",
            },
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026", ["wanted"])["action"] == "removed"
    path.write_text("          - value: rule\n            effectiveUntil: 2026", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "start": 0,
                "end": 2,
                "has_component_names": True,
                "component_names": ["other"],
                "effective_until_value": "2026",
            }
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026", ["wanted"])["action"] == "not_found"
    path.write_text("          # one\n\n          # two\nblock\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {"start": 3, "end": 4, "has_component_names": False, "component_names": [], "effective_until_value": "2026"}
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026")["action"] == "removed"


def test_apply_exception_legacy_paths(tmp_path):
    path = tmp_path / "policy.yaml"
    block = "legacy block\n"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    assert ops.apply_exception_to_policy_file(path, block, False, "rule", ["a"], "2027-01-01")["action"] == "appended"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "has_component_names": True,
                "component_names": ["a"],
                "effective_until_line": 1,
                "effective_until_value": "2026-01-01",
            }
        ],
    )
    assert ops.apply_exception_to_policy_file(path, block, False, "rule", ["a"], "2027-01-01")["action"] == "extended"
    path.write_text("base\n", encoding="utf-8")
    assert ops.apply_exception_to_policy_file(path, block, True, "rule", ["a"], "2027-01-01")["action"] == "appended"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "has_component_names": False,
                "component_names": [],
                "effective_until_line": None,
                "effective_until_value": "2026-01-01",
            }
        ],
    )
    assert (
        ops.apply_exception_to_policy_file(path, block, False, "rule", ["a"], "2027-01-01")["action"]
        == "appended_new_style"
    )
    monkeypatch.undo()


def test_apply_structured_exception_outcomes(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    structured = """- value: base_image_registries.base_image_permitted:quay.io/example/image
  componentNames:
    - comp-a
    - comp-b
  effectiveUntil: '2026-10-01'
"""
    assert (
        ops.apply_exception_to_policy_file(
            path, structured, False, "base_image_registries.base_image_permitted", ["comp-a", "comp-b"], "2026-10-01"
        )["action"]
        == "no_change"
    )
    path.write_text(POLICY, encoding="utf-8")
    assert (
        ops.apply_exception_to_policy_file(
            path,
            structured.replace("2026-10-01", "2027-01-01"),
            False,
            "base_image_registries.base_image_permitted",
            ["comp-a", "comp-b"],
            "2027-01-01",
        )["action"]
        == "extended"
    )
    path.write_text(POLICY, encoding="utf-8")
    different = structured.replace("comp-b", "comp-c").replace("2026-10-01", "2027-01-01")
    assert (
        ops.apply_exception_to_policy_file(
            path, different, False, "base_image_registries.base_image_permitted", ["comp-a", "comp-c"], "2027-01-01"
        )["action"]
        == "appended"
    )
    path.write_text(POLICY, encoding="utf-8")
    monkeypatch.setattr(ops, "preview_policy_mutation", lambda *_args, **_kwargs: {"status": "confirmation_required"})
    assert (
        ops.apply_exception_to_policy_file(
            path, different, False, "base_image_registries.base_image_permitted", ["comp-a"], "2027-01-01"
        )["action"]
        == "confirmation_required"
    )
    monkeypatch.setattr(ops, "preview_policy_mutation", lambda *_args, **_kwargs: {"status": "ready"})
    monkeypatch.setattr(
        ops, "apply_policy_mutation", lambda *_args, **_kwargs: {"status": "blocked", "error": "blocked"}
    )
    exact_record = ops.find_existing_exceptions(POLICY)[0]
    monkeypatch.setattr(
        ops, "_mutation_record", lambda *_args, **_kwargs: [{**exact_record, "entry_fingerprint": "fp"}]
    )
    monkeypatch.setattr(ops, "preview_policy_mutation", lambda *_args, **_kwargs: {"status": "ready"})
    assert (
        ops.apply_exception_to_policy_file(
            path,
            structured.replace("2026-10-01", "2027-01-01"),
            False,
            "base_image_registries.base_image_permitted",
            ["comp-a", "comp-b"],
            "2027-01-01",
        )["action"]
        == "blocked"
    )
    monkeypatch.setattr(ops, "_mutation_record", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(ops, "preview_policy_mutation", lambda *_args, **_kwargs: {"status": "ready"})
    assert (
        ops.apply_exception_to_policy_file(
            path, different, False, "base_image_registries.base_image_permitted", ["comp-a", "comp-c"], "2027-01-01"
        )["action"]
        == "blocked"
    )
    monkeypatch.undo()


def test_legacy_append_with_different_components_and_self_service_separator(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "has_component_names": True,
                "component_names": ["other"],
                "effective_until_line": None,
                "effective_until_value": None,
            }
        ],
    )
    assert ops.apply_exception_to_policy_file(path, "legacy\n", False, "rule", ["a"], "2027")["action"] == "appended"
    path.write_text("---\n", encoding="utf-8")
    assert ops.apply_exception_to_policy_file(path, "entry\n", True, "rule", [], "")["action"] == "appended"
    path.write_text("base\n", encoding="utf-8")
    ops.append_to_policy_file(path, "entry\n", True)
    assert path.read_text() == "base\nentry\n"


def test_legacy_matching_component_and_effective_until_fallbacks(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "has_component_names": True,
                "component_names": ["a"],
                "effective_until_line": None,
                "effective_until_value": None,
            }
        ],
    )
    assert ops.apply_exception_to_policy_file(path, "legacy\n", False, "rule", ["a"], "2027")["action"] == "appended"


def test_remove_skips_scoped_block_with_different_components(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text("policy\n", encoding="utf-8")
    monkeypatch.setattr(
        ops,
        "find_existing_exceptions",
        lambda *_args: [
            {
                "has_component_names": True,
                "component_names": ["other"],
                "effective_until_value": "2026",
                "start": 0,
                "end": 1,
            }
        ],
    )
    assert ops.remove_exception_from_policy_file(path, "rule", "2026", ["wanted"])["action"] == "not_found"


def test_mutation_helpers_and_preview_errors(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY)[0]
    assert ops._request_value({"value": "v"}) == "v"
    assert ops._request_value({"entry": {"value": "e"}}) == "e"
    assert ops._request_value({"rule": "r"}) == "r"
    assert ops._request_value({}) is None
    assert ops._record_matches_operation(record, {"target_fingerprint": "bad"}) is False
    assert ops._record_matches_operation(record, {"value": "base_image_registries.base_image_permitted"}) is True
    assert ops._record_matches_operation(record, {"components": ["comp-a"]}) is False
    assert ops._record_matches_operation(record, {"operation": "remove", "components": ["comp-a"]}) is True
    assert ops._record_matches_operation(record, {"components": ["comp-a", "missing"]}) is False
    assert ops._record_matches_operation(record, {"components": ["comp-a", "comp-b"]}) is True
    action = ops._action("remove", record, reason="test")
    assert action["target_fingerprint"] == record["entry_fingerprint"] and action["reason"] == "test"
    choice = ops._preview_choice("d", record, {"components": ["x"], "value": "v"})
    assert len(choice["choices"]) == 2
    missing = ops.preview_policy_mutation(tmp_path / "missing.yaml", {})
    assert missing["status"] == "error"
    unsupported = ops.preview_policy_mutation(path, {"operations": [{"operation": "weird"}]})
    assert unsupported["status"] == "error"
    blocked = ops.preview_policy_mutation(path, {"operations": [{"operation": "remove", "value": "missing"}]})
    assert blocked["status"] == "blocked"


def test_preview_mutation_operation_matrix(tmp_path, monkeypatch):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY)[0]
    add = ops.preview_policy_mutation(path, {"operations": [{"operation": "add", "value": "new", "components": []}]})
    assert add["status"] == "ready" and add["unconditional_actions"][0]["action"] == "add"
    remove = ops.preview_policy_mutation(
        path, {"operations": [{"operation": "remove", "target_fingerprint": record["entry_fingerprint"]}]}
    )
    assert remove["unconditional_actions"][0]["action"] == "remove"
    scoped = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {"operation": "remove", "target_fingerprint": record["entry_fingerprint"], "components": ["comp-a"]}
            ]
        },
    )
    assert scoped["unconditional_actions"][0]["action"] == "remove_components"
    unscoped_path = tmp_path / "unscoped.yaml"
    unscoped = POLICY.replace("            componentNames:\n              - comp-a\n              - comp-b\n", "")
    unscoped_path.write_text(unscoped, encoding="utf-8")
    broad = ops.find_existing_exceptions(unscoped)[0]
    broad["component_names"] = ["comp-a"]
    monkeypatch.setattr(ops, "_mutation_record", lambda *_args, **_kwargs: [broad])
    decision = ops.preview_policy_mutation(
        unscoped_path, {"operations": [{"operation": "remove", "components": ["comp-a"]}]}
    )
    assert decision["status"] == "confirmation_required"


def test_apply_action_and_policy_mutation_edge_cases(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY)[0]
    with pytest.raises(ValueError, match="without value"):
        ops._apply_action({}, {"action": "add", "entry": {}})
    with pytest.raises(ValueError, match="Unsupported"):
        ops._apply_action({"x": {}}, {"action": "unknown", "policy_path": ["x"], "entry_fingerprint": "x"})
    entry = {"value": "new", "componentNames": ["a", "b"]}
    document = {"exclude": None}
    ops._apply_action(document, {"action": "add", "entry": entry})
    assert document["exclude"][0]["value"] == "new"
    nested = {"outer": {"exclude": None}}
    ops._apply_action(nested, {"action": "add", "entry": entry})
    assert nested["outer"]["exclude"][0]["value"] == "new"
    document = {"exclude": None}
    ops._apply_action(document, {"action": "add", "entry": entry})
    assert document["exclude"][0]["value"] == "new"
    with pytest.raises(ValueError, match="no supported"):
        ops._apply_action({}, {"action": "add", "entry": entry})
    with pytest.raises(ValueError, match="no supported"):
        ops._apply_action({"outer": []}, {"action": "add", "entry": entry})
    with pytest.raises(ValueError, match="no supported"):
        ops._apply_action([], {"action": "add", "entry": entry})
    with pytest.raises(ValueError, match="no supported"):
        ops._apply_action({"outer": {"inner": 42}}, {"action": "add", "entry": entry})
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(ops.conforma_policy_ops, "_iter_exception_sequences", lambda _document: iter(()))
    with pytest.raises(ValueError, match="no supported"):
        ops._apply_action({"outer": []}, {"action": "add", "entry": entry})
    monkeypatch.undo()
    document = {"exclude": [entry.copy()]}
    ops._apply_action(document, {"action": "replace", "policy_path": ["exclude", 0], "effective_until": "2028"})
    assert document["exclude"][0]["effectiveUntil"] == "2028"
    ops._apply_action(document, {"action": "remove_components", "policy_path": ["exclude", 0], "components": ["a"]})
    assert document["exclude"][0]["componentNames"] == ["b"]
    ops._apply_action(document, {"action": "remove_components", "policy_path": ["exclude", 0], "components": ["b"]})
    assert document["exclude"] == []
    document = {"exclude": [{"value": "v"}]}
    with pytest.raises(ValueError, match="unscoped"):
        ops._apply_action(document, {"action": "remove_components", "policy_path": ["exclude", 0], "components": ["a"]})
    document = {"exclude": [{"value": "v"}]}
    ops._apply_action(document, {"action": "remove", "policy_path": ["exclude", 0]})
    assert document["exclude"] == []
    assert ops.apply_policy_mutation(path, {"status": "blocked"})["status"] == "blocked"
    preview = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {
                    "operation": "extend",
                    "target_fingerprint": record["entry_fingerprint"],
                    "effective_until": "2027-01-01",
                }
            ]
        },
    )
    assert ops.apply_policy_mutation(path, preview, selections={"missing": "x"})["status"] == "applied"
    path.write_text(POLICY, encoding="utf-8")
    broader = POLICY.replace("            componentNames:\n              - comp-a\n              - comp-b\n", "")
    path.write_text(broader, encoding="utf-8")
    preview = ops.preview_policy_mutation(
        path,
        {
            "operations": [
                {
                    "operation": "add",
                    "rule": "base_image_registries.base_image_permitted",
                    "components": ["comp-a"],
                    "entry": {"value": "base_image_registries.base_image_permitted:x", "componentNames": ["comp-a"]},
                }
            ]
        },
    )
    assert ops.apply_policy_mutation(path, preview)["status"] == "blocked"
    assert ops.apply_policy_mutation(path, preview, selections={"decision-1": "bad"})["status"] == "blocked"
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY)[0]
    preview = ops.preview_policy_mutation(
        path, {"operations": [{"operation": "remove", "target_fingerprint": record["entry_fingerprint"]}]}
    )
    preview["unconditional_actions"][0]["target_fingerprint"] = "missing"
    assert ops.apply_policy_mutation(path, preview)["status"] == "stale"
    assert (
        ops.apply_policy_mutation(
            path,
            {
                "status": "ready",
                "file_sha256": ops._mutation_sha256(path),
                "unconditional_actions": [],
                "decisions": [],
            },
        )["status"]
        == "no_change_required"
    )
    path.write_text(POLICY, encoding="utf-8")
    record = ops.find_existing_exceptions(POLICY)[0]
    same = {
        "status": "ready",
        "file_sha256": ops._mutation_sha256(path),
        "unconditional_actions": [
            {
                "action": "replace",
                "policy_path": record["policy_path"],
                "effective_until": record["effective_until_value"],
            }
        ],
        "decisions": [],
    }
    monkeypatch = pytest.MonkeyPatch()

    class IdentityYaml:
        def load(self, _content):
            return object()

        def dump(self, _document, stream):
            stream.write(POLICY)

    monkeypatch.setattr(ops, "_mutation_yaml", lambda: IdentityYaml())
    monkeypatch.setattr(ops, "_apply_action", lambda *_args: None)
    assert ops.apply_policy_mutation(path, same)["status"] == "no_change_required"
    monkeypatch.undo()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(ops, "_mutation_yaml", lambda: (_ for _ in ()).throw(ValueError("bad yaml")))
    assert (
        ops.apply_policy_mutation(
            path,
            {
                "status": "ready",
                "file_sha256": ops._mutation_sha256(path),
                "unconditional_actions": [{"action": "remove", "policy_path": record["policy_path"]}],
                "decisions": [],
            },
        )["status"]
        == "error"
    )
    monkeypatch.undo()
