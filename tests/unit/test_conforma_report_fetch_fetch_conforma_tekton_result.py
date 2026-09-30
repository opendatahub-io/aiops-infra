from __future__ import annotations

import base64
import io
import json
import runpy
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest
import requests

import fetch_conforma_tekton_result as fetcher


class Response:
    def __init__(self, payload=None, text=""):
        self.payload = payload
        self.text = text

    def raise_for_status(self):
        return None

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def args(**overrides):
    values = {
        "namespace": None,
        "cluster_domain": None,
        "environment": None,
        "version": "3.5",
        "type": "registry",
        "handover": None,
        "output": None,
    }
    values.update(overrides)
    return Namespace(**values)


def proc(stdout="", returncode=0):
    return subprocess.CompletedProcess(["oc"], returncode, stdout=stdout, stderr="")


def encoded(value):
    return base64.b64encode(json.dumps(value).encode()).decode()


def test_resolution_and_context_loading(monkeypatch):
    assert fetcher._resolve("cli", {"key": "context"}, "key", "ENV", "default") == "cli"
    assert fetcher._resolve(None, {"nested": {"key": "context"}}, "nested.key") == "context"
    assert fetcher._resolve(None, {"nested": "wrong"}, "nested.key", "ENV", "default") == "default"
    monkeypatch.setenv("ENV", "from-env")
    assert fetcher._resolve(None, {}, "missing", "ENV", "default") == "from-env"
    assert fetcher._resolve(None, {}, "missing", "MISSING", "default") == "default"
    monkeypatch.setattr(fetcher.conforma_context_ops, "discover_run_dir", lambda: Path("/run"))
    monkeypatch.setattr(fetcher.conforma_context_ops, "load", lambda _: {"loaded": True})
    assert fetcher._load_context() == ({"loaded": True}, Path("/run"))
    monkeypatch.setattr(
        fetcher.conforma_context_ops, "discover_run_dir", lambda: (_ for _ in ()).throw(FileNotFoundError())
    )
    assert fetcher._load_context() == (None, None)
    monkeypatch.setattr(fetcher.conforma_context_ops, "discover_run_dir", lambda: Path("/run"))
    monkeypatch.setattr(fetcher.conforma_context_ops, "load", lambda _: (_ for _ in ()).throw(KeyError("x")))
    assert fetcher._load_context() == (None, None)


def test_resolve_config_context_environment_and_failures(monkeypatch):
    context = {
        "resolve": {"tenant": "context-tenant", "cluster_domain": "context.example", "version_dir": "v3.5"},
        "environment": "stage",
        "application": {"name": "context-app"},
    }
    monkeypatch.setattr(fetcher, "_load_context", lambda: (context, Path("/run")))
    monkeypatch.setenv("TEKTON_RESULTS_API_DOMAIN", "results.example")
    config = fetcher._resolve_config(args(namespace="cli-tenant"))
    assert config["namespace"] == "cli-tenant"
    assert config["cluster_domain"] == "context.example"
    assert config["version_input"] == "3.5"
    assert config["api_base"] == "https://results.example/apis/results.tekton.dev/v1alpha2"
    monkeypatch.setattr(fetcher, "_load_context", lambda: (None, None))
    monkeypatch.setenv("KONFLUX_NAMESPACE", "env-tenant")
    monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "env.example")
    config = fetcher._resolve_config(args(version="3.5"))
    assert config["namespace"] == "env-tenant"
    assert config["cluster_domain"] == "env.example"
    monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN")
    with pytest.raises(SystemExit):
        fetcher._resolve_config(args(cluster_domain=None))
    monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "env.example")
    with pytest.raises(SystemExit):
        fetcher._resolve_config(args(version=None))


@pytest.mark.parametrize(
    "raw,expected", [("rhoai-3.5ea.2", "v3-5-ea-2"), (" V3-5 ", "v3-5"), ("3.5 ea 2", "v3-5-ea-2"), ("bad", None)]
)
def test_version_helpers(raw, expected):
    assert fetcher.parse_version_shortcode(raw) == expected
    assert fetcher.version_dir_to_slug("v3.5-ea.1") == "v3-5-ea-1"


@pytest.mark.parametrize(
    "policy_type,expected",
    [
        ("registry", "conforma-registry-app-prod-v3-5"),
        ("chart", "conforma-registry-app-chart-stage-v3-5"),
        ("fbc", "conforma-fbc-app-prod-v3-5"),
    ],
)
def test_build_prefixes(policy_type, expected):
    environment = "stage" if policy_type == "chart" else "prod"
    assert fetcher.build_its_prefix(policy_type, "app", environment, "v3-5") == expected


def test_build_prefix_rejects_unknown_policy():
    with pytest.raises(ValueError, match="Unknown policy type"):
        fetcher.build_its_prefix("unknown", "app", "prod", "v3-5")


def test_token_and_oc_listing_boundaries(monkeypatch):
    monkeypatch.setenv("KONFLUX_TOKEN", "env-token")
    assert fetcher._get_token() == "env-token"
    monkeypatch.delenv("KONFLUX_TOKEN")
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("  oc-token\n"))
    assert fetcher._get_token() == "oc-token"
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("", 1))
    with pytest.raises(SystemExit):
        fetcher._get_token()
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(SystemExit):
        fetcher._get_token()
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("one\n\ntwo\n"))
    assert fetcher._oc_list_pipelineruns("ns") == ["one", "two"]
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("", 1))
    assert fetcher._oc_list_pipelineruns("ns") == []
    monkeypatch.setattr(
        fetcher.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("oc", 1))
    )
    assert fetcher._oc_list_pipelineruns("ns") == []


def test_search_and_discover(monkeypatch):
    records = [
        {"data": {}},
        {"data": {"value": "not-json"}},
        {"data": {"value": encoded({"metadata": {"name": "other-good1"}})}},
        {"data": {"value": encoded({"metadata": {"name": "prefix-good1"}})}},
    ]
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": records}))
    assert fetcher._search_tekton_api_for_name("api", "ns", "token", "prefix") == "prefix-good1"
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": []}))
    assert fetcher._search_tekton_api_for_name("api", "ns", "token", "prefix") is None
    monkeypatch.setattr(
        fetcher.requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.RequestException("down"))
    )
    assert fetcher._search_tekton_api_for_name("api", "ns", "token", "prefix") is None
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response(ValueError("bad")))
    assert fetcher._search_tekton_api_for_name("api", "ns", "token", "prefix") is None
    monkeypatch.setattr(fetcher, "_oc_list_pipelineruns", lambda _: ["p-x1", "p-x2"])
    assert fetcher.discover_pipelinerun("p", "ns", "api", "token") == "p-x2"
    monkeypatch.setattr(fetcher, "_oc_list_pipelineruns", lambda _: ["p-future-x1"])
    assert fetcher.discover_pipelinerun("p", "ns", "api", "token") == "p-future-x1"
    monkeypatch.setattr(fetcher, "_oc_list_pipelineruns", lambda _: [])
    monkeypatch.setattr(fetcher, "_search_tekton_api_for_name", lambda *a: "p-archived")
    assert fetcher.discover_pipelinerun("p", "ns", "api", "token") == "p-archived"
    calls = iter([None, "p-future-archived"])
    monkeypatch.setattr(fetcher, "_search_tekton_api_for_name", lambda *a: next(calls))
    assert fetcher.discover_pipelinerun("p", "ns", "api", "token") == "p-future-archived"
    monkeypatch.setattr(fetcher, "_search_tekton_api_for_name", lambda *a: None)
    assert fetcher.discover_pipelinerun("p", "ns", "api", "token") is None


def test_uuid_resolution(monkeypatch):
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("live-uuid\n"))
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") == "live-uuid"
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("null\n"))
    monkeypatch.setattr(
        fetcher.requests, "get", lambda *a, **k: Response({"records": [{"name": "results/abcdef-123"}]})
    )
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") == "abcdef-123"
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": [{"name": "other"}]}))
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") is None
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": []}))
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") is None
    monkeypatch.setattr(
        fetcher.requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.RequestException("down"))
    )
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") is None
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response(ValueError("bad")))
    assert fetcher._resolve_pipelinerun_uuid("run", "ns", "api", "token") is None


def test_verify_log_resolution_live_and_archive(monkeypatch):
    monkeypatch.setattr(
        fetcher.subprocess, "run", lambda *a, **k: proc("log-id") if ".uid" in a[0][-1] else proc("pod-name")
    )
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == ("log-id", "pod-name")
    responses = iter([proc("null"), proc("null")])
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: next(responses))
    records = [{"data": {}}, {"data_type": "Log", "name": "results/result/log-id"}]
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": records}))
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == ("log-id", None)
    responses = iter([proc("null"), proc("null")])
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: next(responses))
    records = [
        {"dataType": "", "summary": {"name": "verify-task"}, "name": "results/result/result"},
        {
            "data_type": "",
            "data": {"value": encoded({"metadata": {"name": "task", "labels": {"tekton.dev/pipelineTask": "verify"}}})},
            "name": "results/result/log-2",
        },
    ]
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": records}))
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token")[0] == "log-2"
    responses = iter([proc("null"), proc("null")])
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: next(responses))
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": [{"data": {"value": "bad"}}]}))
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == (None, None)

    monkeypatch.setattr(
        fetcher.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("oc", 1))
    )
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": []}))
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == (None, None)


def test_verify_log_live_command_failures(monkeypatch):
    calls = iter([FileNotFoundError(), subprocess.TimeoutExpired("oc", 1)])

    def run(*args, **kwargs):
        error = next(calls)
        raise error

    monkeypatch.setattr(fetcher.subprocess, "run", run)
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response({"records": []}))
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == (None, None)
    responses = iter([proc("null"), proc("null")])
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: next(responses))
    monkeypatch.setattr(
        fetcher.requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.RequestException("down"))
    )
    assert fetcher._resolve_verify_log("run", "result", "ns", "api", "token") == (None, None)


def test_log_extraction_and_fetch_boundaries(monkeypatch):
    text = 'before\nstep-detailed-report :-\n{"ok": true}\nstep-other :-\nafter'
    assert fetcher.extract_report_from_log(text) == '{"ok": true}'
    assert fetcher.extract_report_from_log("no marker") == ""
    monkeypatch.setattr(fetcher.requests, "get", lambda *a, **k: Response(text="payload"))
    assert fetcher._fetch_log_from_api("api", "ns", "result", "log", "token") == "payload"
    monkeypatch.setattr(
        fetcher.requests, "get", lambda *a, **k: (_ for _ in ()).throw(requests.RequestException("down"))
    )
    assert fetcher._fetch_log_from_api("api", "ns", "result", "log", "token") == ""
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("pod-log"))
    assert fetcher._fetch_log_from_pod("pod", "step", "ns") == "pod-log"
    monkeypatch.setattr(fetcher.subprocess, "run", lambda *a, **k: proc("", 1))
    assert fetcher._fetch_log_from_pod("pod", "step", "ns") == ""
    monkeypatch.setattr(
        fetcher.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("oc", 1))
    )
    assert fetcher._fetch_log_from_pod("pod", "step", "ns") == ""


def test_handover_status_and_output(tmp_path, monkeypatch, capsys):
    completed = fetcher.build_handover({"metadata": {"created_at": "fixed"}}, "run", "ns", "/tmp/report")
    failed = fetcher.build_handover({}, "run", "ns", None)
    assert completed["report_fetch"]["status"] == "completed"
    assert failed["report_fetch"]["error"] == "Log payload returned empty."
    output_file = tmp_path / "handover.json"
    fetcher._write_output(completed, str(output_file))
    assert json.loads(output_file.read_text())["report_fetch"]["status"] == "completed"
    fetcher._write_output(failed, None)
    assert "failed" in capsys.readouterr().out
    config = {"run_dir": None, "namespace": "ns", "policy_type": "registry"}
    fetcher._write_step_status(config, "run", "/tmp/report", None)
    calls = []
    monkeypatch.setattr(fetcher.conforma_context_ops, "update_step", lambda *a, **k: calls.append((a, k)))
    config["run_dir"] = Path("/run")
    fetcher._write_step_status(config, "run", "/tmp/report", None)
    fetcher._write_step_status(config, "run", None, "failure")
    assert [call[0][2] for call in calls] == ["completed", "failed"]
    monkeypatch.setattr(
        fetcher.conforma_context_ops, "update_step", lambda *a, **k: (_ for _ in ()).throw(RuntimeError())
    )
    fetcher._write_step_status(config, "run", "/tmp/report", None)
    fetcher._write_failure({**config, "output_file": None}, {}, "failure")


def test_main_success_with_live_pod_fallback(tmp_path, monkeypatch):
    output = tmp_path / "output.json"
    handover = tmp_path / "input.json"
    handover.write_text(json.dumps({"existing": True}))
    monkeypatch.setattr(
        fetcher.sys,
        "argv",
        ["fetcher", "run-verify", "--cluster-domain", "cluster", "--handover", str(handover), "--output", str(output)],
    )
    monkeypatch.setattr(fetcher, "_get_token", lambda: "token")
    monkeypatch.setattr(fetcher, "_resolve_pipelinerun_uuid", lambda *a: "uuid")
    monkeypatch.setattr(fetcher, "_resolve_verify_log", lambda *a: ("log", "pod"))
    monkeypatch.setattr(fetcher, "_fetch_log_from_api", lambda *a: "")
    monkeypatch.setattr(fetcher, "_fetch_log_from_pod", lambda *a: "step-detailed-report :-\nreport")
    monkeypatch.setattr(fetcher, "_write_step_status", lambda *a: None)
    assert fetcher.main() == 0
    assert json.loads(output.read_text())["report_fetch"]["status"] == "completed"


def test_main_version_dir_and_tty_input(monkeypatch):
    config = {
        "namespace": "ns",
        "cluster_domain": "cluster",
        "environment": "prod",
        "app_name": "app",
        "version_input": None,
        "version_dir": "v3.5",
        "policy_type": "registry",
        "api_base": "api",
        "run_dir": None,
        "handover_file": None,
        "output_file": None,
    }
    monkeypatch.setattr(fetcher, "_resolve_config", lambda args: config)
    monkeypatch.setattr(fetcher.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(fetcher, "_get_token", lambda: "token")
    monkeypatch.setattr(fetcher, "discover_pipelinerun", lambda *a: "run")
    monkeypatch.setattr(fetcher, "_resolve_pipelinerun_uuid", lambda *a: "uuid")
    monkeypatch.setattr(fetcher, "_resolve_verify_log", lambda *a: ("log", None))
    monkeypatch.setattr(fetcher, "_fetch_log_from_api", lambda *a: "step-detailed-report :-\nreport")
    monkeypatch.setattr(fetcher, "_write_step_status", lambda *a: None)
    monkeypatch.setattr(fetcher.sys, "argv", ["fetcher"])
    assert fetcher.main() == 0


def test_main_missing_handover_file_branch(monkeypatch, tmp_path):
    config = {
        "namespace": "ns",
        "version_input": "run",
        "version_dir": None,
        "handover_file": str(tmp_path / "missing.json"),
        "output_file": None,
        "api_base": "api",
    }
    monkeypatch.setattr(fetcher, "_resolve_config", lambda args: config)
    monkeypatch.setattr(fetcher, "_get_token", lambda: "token")
    monkeypatch.setattr(fetcher, "_resolve_pipelinerun_uuid", lambda *a: None)
    monkeypatch.setattr(fetcher, "_write_failure", lambda *a: None)
    monkeypatch.setattr(fetcher.sys, "argv", ["fetcher"])
    assert fetcher.main() == 1


def test_main_without_resolved_version_exposes_unbound_name(monkeypatch):
    config = {
        "namespace": "ns",
        "version_input": None,
        "version_dir": None,
        "handover_file": "",
        "output_file": None,
        "api_base": "api",
    }
    monkeypatch.setattr(fetcher, "_resolve_config", lambda args: config)
    monkeypatch.setattr(fetcher, "_get_token", lambda: "token")
    monkeypatch.setattr(fetcher.sys, "stdin", type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(fetcher.sys, "argv", ["fetcher"])
    with pytest.raises(UnboundLocalError):
        fetcher.main()


def test_module_entrypoint_exits_before_external_calls(monkeypatch):
    monkeypatch.setattr(fetcher.sys, "argv", ["fetcher"])
    monkeypatch.setattr(
        fetcher.conforma_context_ops, "discover_run_dir", lambda: (_ for _ in ()).throw(FileNotFoundError())
    )
    with pytest.raises(SystemExit):
        runpy.run_path(str(Path(fetcher.__file__)), run_name="__main__")


@pytest.mark.parametrize("failure", ["discover", "uuid", "log", "empty"])
def test_main_failure_paths(failure, monkeypatch, tmp_path):
    monkeypatch.setattr(
        fetcher.sys, "argv", ["fetcher", "3.5", "--cluster-domain", "cluster", "--output", str(tmp_path / "out.json")]
    )
    monkeypatch.setattr(fetcher, "_get_token", lambda: "token")
    monkeypatch.setattr(fetcher.sys, "stdin", io.StringIO("{}"))
    monkeypatch.setattr(fetcher, "_write_failure", lambda *a: None)
    monkeypatch.setattr(fetcher, "discover_pipelinerun", lambda *a: None if failure == "discover" else "run")
    monkeypatch.setattr(fetcher, "_resolve_pipelinerun_uuid", lambda *a: None if failure == "uuid" else "uuid")
    monkeypatch.setattr(fetcher, "_resolve_verify_log", lambda *a: (None, None) if failure == "log" else ("log", None))
    monkeypatch.setattr(
        fetcher, "_fetch_log_from_api", lambda *a: "" if failure == "empty" else "step-detailed-report :-\nreport"
    )
    monkeypatch.setattr(fetcher, "_write_step_status", lambda *a: None)
    assert fetcher.main() == 1
