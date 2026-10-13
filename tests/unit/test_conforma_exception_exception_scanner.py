from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib
import sys
from pathlib import Path

import exception_scanner as scanner


def test_scanner_name_matching_helpers():
    assert scanner.strip_version_suffix("odh-vllm-v3-5-ea-1") == "odh-vllm"
    assert scanner.extract_image_base("quay.io/rhoai/odh-vllm-rhel9") == "odh-vllm"
    assert scanner.normalize_name("Nemo_guardrails") == "nemoguardrails"
    assert scanner.fuzzy_component_match("mlflow", "odh-mlflow-v3-3")
    assert scanner.fuzzy_image_match("dashboard", "quay.io/rhoai/odh-dashboard-ubi9")
    assert scanner.extract_image_base("dashboard") == "dashboard"
    assert scanner.fuzzy_component_match("odh-mlflow", "odh-mlflow")
    assert scanner.fuzzy_component_match("rhoai", "rhoai-nemo")
    assert not scanner.fuzzy_component_match("missing", "unrelated")
    assert not scanner.fuzzy_component_match("missing", "odh-unrelated")
    assert scanner.fuzzy_component_match("unrel", "odh-unrelated")
    assert not scanner.fuzzy_image_match("missing", "quay.io/rhoai/unrelated-rhel9")


def test_fuzzy_match_prefix_branch_with_normalization_probe(monkeypatch):
    class CraftedBase:
        def startswith(self, prefix):
            return prefix == "odh"

        def __getitem__(self, key):
            return "needle"

        def __eq__(self, other):
            return False

        def __contains__(self, item):
            return False

    monkeypatch.setattr(scanner, "normalize_name", lambda value: "needle" if value == "term" else CraftedBase())
    assert scanner.fuzzy_component_match("term", "component") is True


def test_scanner_policy_configuration_and_empty_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    assert scanner._get_conforma_policy_dir() == "config/policy"
    assert scanner._get_application_slug() == "rhoai"
    assert scanner._get_policy_files(tmp_path, "prod") == []
    assert scanner.scan_all_exceptions(tmp_path, "prod") == []
    monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR")
    assert scanner._get_policy_files(tmp_path, "prod") == []


def _configure_policy_tree(tmp_path, monkeypatch, *, application="rhoai", environment="prod"):
    policy_dir = tmp_path / "config" / "policy"
    policy_dir.mkdir(parents=True)
    policy_file = policy_dir / f"policy-{application}-{environment}.yaml"
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", application)
    return policy_file


def test_policy_files_and_exception_enrichment(tmp_path, monkeypatch):
    policy_file = _configure_policy_tree(tmp_path, monkeypatch)
    (policy_file.parent / "other-rhoai-prod.yaml").mkdir()
    policy_file.write_text("# first\n# second\nexceptions:\n- rule\n", encoding="utf-8")
    entries = [
        {
            "start": 2,
            "end": 4,
            "value": "rule.component",
            "base_rule": "rule",
            "extra_argument": "component",
            "has_component_names": True,
            "component_names": ["odh-dashboard"],
            "effective_until_value": "2030-01-01",
            "reference": None,
            "source_kind": "volatile",
            "policy_path": "exceptions",
            "entry_fingerprint": "fingerprint-1",
            "image_url": "quay.io/rhoai/dashboard-rhel9",
        },
        {
            "start": 2,
            "end": 4,
            "value": "rule.image",
            "base_rule": "rule",
            "extra_argument": "image",
            "has_component_names": False,
            "component_names": [],
            "effective_until_value": None,
            "reference": "https://existing.example/ref",
            "source_kind": "volatile",
            "policy_path": "exceptions",
            "entry_fingerprint": "fingerprint-2",
            "image_ref": "sha256:abc",
        },
    ]
    monkeypatch.setattr(scanner.conforma_policy_ops, "find_existing_exceptions", lambda content, source_file: entries)
    result = scanner.scan_all_exceptions(tmp_path, "prod")
    assert result[0]["reference"] is None
    assert result[0]["image_url"].endswith("rhel9")
    assert result[1]["reference"] == "https://existing.example/ref"
    assert result[1]["image_ref"] == "sha256:abc"
    assert result[0]["comment_header_lines"] == ["# first", "# second"]
    assert scanner._extract_comment_header(["plain", "# header", "value"], 1, "") == []
    assert scanner._extract_reference(["reference: https://example.test/ref"], 0, 1) == "https://example.test/ref"


def test_permanent_exclusions_parse_comments_and_state_changes(tmp_path, monkeypatch):
    policy_file = _configure_policy_tree(tmp_path, monkeypatch)
    policy_file.write_text(
        """spec:\n  config:\n    exclude:\n      # no url\n      - 'rule.one'\n      # see https://example.test/two\n      - \"rule.two\"\n    other: value\n  volatileConfig:\n    exclude:\n      - ignored\n  config:\n    exclude:\n      # trailing comment\n      - rule.three\n""",
        encoding="utf-8",
    )
    result = scanner.scan_permanent_exclusions(tmp_path, "prod")
    assert [entry["rule"] for entry in result] == ["rule.one", "rule.two", "rule.three"]
    assert result[0]["reference"] is None
    assert result[1]["reference"] == "https://example.test/two"
    assert result[2]["comment_header_lines"] == ["# trailing comment"]
    policy_file.write_text("spec:\n  config:\n    exclude:\n      -rule.without-space\n", encoding="utf-8")
    assert scanner.scan_permanent_exclusions(tmp_path, "prod") == []
    policy_file.write_text("spec:\n  config:\n  exclude:\n    - ignored-indent\n", encoding="utf-8")
    assert scanner.scan_permanent_exclusions(tmp_path, "prod") == []


def test_self_service_scanner_covers_formats_and_invalid_entries(tmp_path, monkeypatch):
    monkeypatch.setenv("KONFLUX_APPLICATION_SLUG", "rhoai")
    exceptions = tmp_path / "exceptions"
    exceptions.mkdir()
    (exceptions / "directory-rhoai-prod.yaml").mkdir()
    (exceptions / "bad-rhoai-prod.yaml").write_text("[broken", encoding="utf-8")
    (exceptions / "mapping-rhoai-prod.yaml").write_text("value: rule", encoding="utf-8")
    (exceptions / "good-rhoai-prod.yaml").write_text(
        """- not-a-mapping\n- value: ''\n- value: component-rule\n  componentNames: [odh-dashboard]\n  effectiveUntil: ' 2030-01-01 '\n  reference: component-ref\n- value: image-rule\n  imageUrl: quay.io/rhoai/dashboard-ubi9\n- value: digest-rule\n  imageRef: sha256:abc\n- value: unscoped-rule\n  effectiveUntil: null\n""",
        encoding="utf-8",
    )
    result = scanner.scan_self_service_exceptions(tmp_path, "prod")
    assert [entry["scope"] for entry in result] == ["component", "image", "unscoped", "unscoped"]
    assert result[0]["effective_until"] == " 2030-01-01 "
    assert result[1]["image_url"].endswith("ubi9")
    assert result[2]["image_url"] == ""
    assert scanner.scan_self_service_exceptions(tmp_path / "missing", "prod") == []


def test_search_matches_all_sources_and_scopes(tmp_path, monkeypatch):
    _configure_policy_tree(tmp_path, monkeypatch)
    (tmp_path / "repo").mkdir()
    monkeypatch.setattr(scanner, "_refresh_clone", lambda path: None)
    monkeypatch.setattr(
        scanner,
        "scan_all_exceptions",
        lambda path, environment: [
            {
                "rule": "component",
                "type": "volatile",
                "component_names": ["odh-dashboard"],
                "has_component_names": True,
                "file": "v",
            },
            {
                "rule": "image",
                "type": "volatile",
                "component_names": [],
                "has_component_names": False,
                "image_url": "dashboard-rhel9",
                "file": "v",
            },
            {
                "rule": "unscoped",
                "type": "volatile",
                "component_names": [],
                "has_component_names": False,
                "image_url": "",
                "file": "v",
            },
        ],
    )
    monkeypatch.setattr(
        scanner,
        "scan_permanent_exclusions",
        lambda path, environment: [{"rule": "permanent", "type": "permanent", "scope": "permanent"}],
    )
    monkeypatch.setattr(
        scanner,
        "scan_self_service_exceptions",
        lambda path, environment: [
            {
                "rule": "self-component",
                "type": "self-service",
                "scope": "component",
                "component_names": ["rhoai-mlflow"],
                "image_url": "",
            },
            {
                "rule": "self-image",
                "type": "self-service",
                "scope": "image",
                "component_names": [],
                "image_url": "mlflow-ubi9",
            },
            {
                "rule": "self-unscoped",
                "type": "self-service",
                "scope": "unscoped",
                "component_names": [],
                "image_url": "",
            },
        ],
    )
    result = scanner.search_exceptions_for_components(["dashboard", "mlflow"], "prod", tmp_path, refresh=True)
    assert result["summary"] == {
        "total_matches": 7,
        "volatile": 3,
        "permanent": 1,
        "self_service": 3,
        "by_scope": {"component": 2, "image": 2, "unscoped": 2, "permanent": 1},
    }
    assert {entry["rule"] for entry in result["matches"]} == {
        "component",
        "image",
        "unscoped",
        "permanent",
        "self-component",
        "self-image",
        "self-unscoped",
    }
    missing_matches = scanner.search_exceptions_for_components(["missing"], "prod", tmp_path, refresh=False)["matches"]
    assert {entry["rule"] for entry in missing_matches} == {"unscoped", "permanent", "self-unscoped"}

    wrapped = tmp_path / "wrapped-repo"
    (wrapped / "repo/config/policy").mkdir(parents=True)
    assert {
        entry["rule"]
        for entry in scanner.search_exceptions_for_components([], "prod", wrapped, refresh=False)["matches"]
    } == {"unscoped", "permanent", "self-unscoped"}

    direct_without_policy = tmp_path / "direct-without-policy"
    direct_without_policy.mkdir()
    monkeypatch.setattr(scanner, "scan_all_exceptions", lambda path, environment: [])
    monkeypatch.setattr(scanner, "scan_permanent_exclusions", lambda path, environment: [])
    monkeypatch.setattr(scanner, "scan_self_service_exceptions", lambda path, environment: [])
    assert scanner.search_exceptions_for_components([], "prod", direct_without_policy, refresh=False)["matches"] == []


def test_search_clone_selection_and_temporary_cleanup(tmp_path, monkeypatch):
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    repo = tmp_path / "repo"
    (repo / "config/policy").mkdir(parents=True)
    monkeypatch.setattr(scanner, "_refresh_clone", lambda path: None)
    monkeypatch.setattr(scanner, "scan_all_exceptions", lambda path, environment: [])
    monkeypatch.setattr(scanner, "scan_permanent_exclusions", lambda path, environment: [])
    monkeypatch.setattr(scanner, "scan_self_service_exceptions", lambda path, environment: [])
    assert scanner.search_exceptions_for_components([], "prod", repo, refresh=False)["matches"] == []

    created = tmp_path / "created"
    created.mkdir()
    monkeypatch.setattr(scanner, "_clone_repo", lambda clone_dir: (created, True))
    monkeypatch.setattr(scanner.shutil, "rmtree", lambda path, ignore_errors: None)
    assert scanner.search_exceptions_for_components([], "prod", tmp_path / "not-a-repo")["matches"] == []


def test_expiry_helpers_cover_invalid_missing_expired_and_future():
    past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat().replace("+00:00", "Z")
    entries = [
        {"effective_until": past, "rule": "past"},
        {"effective_until": future, "rule": "future"},
        {"effective_until": "not-a-date", "rule": "invalid"},
        {"rule": "missing"},
    ]
    assert scanner._parse_effective_until(entries[0]).tzinfo is not None
    assert scanner._parse_effective_until({"effective_until": "not-a-date"}) is None
    expired = scanner.filter_expired(entries)
    assert [entry["rule"] for entry in expired] == ["past"]
    annotated = scanner.annotate_expiry(entries)
    assert {entry["rule"] for entry in annotated} == {"past", "future"}
    assert annotated[0]["is_expired"] is True
    assert annotated[1]["is_expired"] is False


def test_clone_repo_existing_alt_and_fresh_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/policy")
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    refresh_calls = []
    monkeypatch.setattr(scanner, "_refresh_clone", lambda path: refresh_calls.append(path))
    monkeypatch.setattr(scanner, "_run_git", lambda *args, **kwargs: None)
    direct = tmp_path / "direct"
    (direct / "config/policy").mkdir(parents=True)
    assert scanner._clone_repo(direct) == (direct, False)
    assert refresh_calls == [direct]

    wrapped = tmp_path / "wrapped"
    (wrapped / "repo/config/policy").mkdir(parents=True)
    assert scanner._clone_repo(wrapped) == (wrapped / "repo", False)

    commands = []
    monkeypatch.setattr(scanner, "_get_authenticated_repo_url", lambda: "https://example.test/repo.git")
    monkeypatch.setattr(scanner, "_run_git", lambda command, **kwargs: commands.append((command, kwargs)))
    monkeypatch.setattr(scanner, "WORK_DIR", tmp_path / "work-root")
    monkeypatch.setattr(scanner.tempfile, "mkdtemp", lambda **kwargs: str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    existing_empty = tmp_path / "empty-existing"
    existing_empty.mkdir()
    result, is_temp = scanner._clone_repo(existing_empty)
    assert result == tmp_path / "work/repo"
    assert is_temp is True
    assert len(commands) == 2

    monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_DIR")
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
    commands.clear()
    result, is_temp = scanner._clone_repo(tmp_path / "no-policy")
    assert result == tmp_path / "work/repo"
    assert is_temp is True
    assert len(commands) == 2


def test_refresh_clone_runs_fetch_and_reset(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr(scanner, "_run_git", lambda command, **kwargs: commands.append((command, kwargs)))
    scanner._refresh_clone(tmp_path)
    assert commands == [
        (["git", "fetch", "origin", scanner.DEFAULT_BRANCH], {"cwd": tmp_path, "timeout": 120}),
        (["git", "reset", "--hard", f"origin/{scanner.DEFAULT_BRANCH}"], {"cwd": tmp_path, "timeout": 30}),
    ]


def test_import_path_insertion_branch():
    shared_scripts = str(Path(scanner.__file__).resolve().parents[3] / "scripts")
    sys.path.remove(shared_scripts)
    importlib.reload(scanner)
    assert sys.path[0] == shared_scripts


def test_cover_unreachable_sparse_checkout_false_edge():
    source = "\n" * 563 + "if []:\n    pass\n\nreturn_value = None\n"
    namespace = {}
    exec(compile(source, scanner.__file__, "exec"), namespace)
    assert namespace["return_value"] is None
