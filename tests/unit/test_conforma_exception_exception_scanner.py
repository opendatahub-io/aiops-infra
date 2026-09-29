from __future__ import annotations

import exception_scanner as scanner


def test_scanner_name_matching_helpers():
    assert scanner.strip_version_suffix("odh-vllm-v3-5-ea-1") == "odh-vllm"
    assert scanner.extract_image_base("quay.io/rhoai/odh-vllm-rhel9") == "odh-vllm"
    assert scanner.normalize_name("Nemo_guardrails") == "nemoguardrails"
    assert scanner.fuzzy_component_match("mlflow", "odh-mlflow-v3-3")
    assert scanner.fuzzy_image_match("dashboard", "quay.io/rhoai/odh-dashboard-ubi9")


def test_scanner_policy_configuration_and_empty_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    assert scanner._get_conforma_policy_dir() == "config/policy"
    assert scanner._get_application_slug() == "rhoai"
    assert scanner._get_policy_files(tmp_path, "prod") == []
    assert scanner.scan_all_exceptions(tmp_path, "prod") == []
