import importlib.util
import runpy
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import requests


class GithubException(Exception):
    def __init__(self, status, data=None, headers=None):
        super().__init__(f"GitHub error {status}")
        self.status = status
        self.data = data or {}
        self.headers = headers or {}


github_module = ModuleType("github")
github_module.Auth = SimpleNamespace(Token=Mock())
github_module.Github = Mock()
github_module.GithubException = GithubException
SCRIPT = Path(__file__).parents[2] / "scripts" / "run_github_workflow.py"
SPEC = importlib.util.spec_from_file_location("scripts.run_github_workflow", SCRIPT)
workflow = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = workflow
with patch.dict(sys.modules, {"github": github_module}):
    SPEC.loader.exec_module(workflow)


def github_error(status, data=None):
    return GithubException(status, data or {}, {})


def exits(function, *args, **kwargs):
    with pytest.raises(SystemExit) as error:
        function(*args, **kwargs)
    return error.value.code


def args(**values):
    return SimpleNamespace(**values)


def test_auth_and_repository_helpers(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_USER", "user")
    assert workflow.require_env("GITHUB_USER", "hint") == "user"
    assert exits(workflow.require_env, "MISSING", "hint") == 1
    assert "MISSING environment variable" in capsys.readouterr().err

    assert workflow.parse_repo_path("https://github.com/acme/widgets.git") == ("acme", "widgets")
    assert exits(workflow.parse_repo_path, "https://github.com/acme") == 1

    client = Mock()
    client.get_user.return_value.login = "user"
    monkeypatch.setattr(workflow, "Github", Mock(return_value=client))
    assert workflow.get_github_client("token") is client

    for exception, expected in (
        (github_error(401), "authentication failed"),
        (github_error(500), "API error during auth"),
        (RuntimeError("connection refused"), "Cannot reach GitHub"),
        (RuntimeError("bad configuration"), "Failed to connect to GitHub"),
    ):
        failing = Mock()
        failing.get_user.side_effect = exception
        monkeypatch.setattr(workflow, "Github", Mock(return_value=failing))
        assert exits(workflow.get_github_client, "token") == 1
        assert expected in capsys.readouterr().err

    repo = object()
    github = Mock()
    github.get_repo.return_value = repo
    assert workflow.get_repo(github, "acme", "widgets") is repo
    for exception, expected in (
        (github_error(404), "Repository not found"),
        (github_error(403), "Access denied"),
        (github_error(500), "Failed to fetch repository"),
        (RuntimeError("timeout"), "Cannot reach GitHub"),
        (RuntimeError("bad response"), "Unexpected error fetching repo"),
    ):
        github.get_repo.side_effect = exception
        assert exits(workflow.get_repo, github, "acme", "widgets") == 1
        assert expected in capsys.readouterr().err
        github.get_repo.side_effect = None


def test_strip_log_timestamps():
    assert workflow.strip_log_timestamps("2024-01-15T10:30:00.123Z output") == "output"
    assert workflow.strip_log_timestamps("plain output") == "plain output"


def test_trigger_success_and_input_validation(monkeypatch, capsys):
    old = SimpleNamespace(path="old.yml")
    exact = SimpleNamespace(path=".github/workflows/deploy.yml", name="Deploy")
    suffix = SimpleNamespace(path=".github/workflows/other.yml", name="Other")
    workflow_api = Mock()
    workflow_api.get_workflows.return_value = [old, exact, suffix]
    workflow_api.get_runs.return_value = [
        SimpleNamespace(id=77, created_at=datetime.now(timezone.utc)),
    ]
    repo = SimpleNamespace(
        get_workflows=workflow_api.get_workflows,
        default_branch="main",
    )
    client = object()
    monkeypatch.setattr(workflow, "get_github_client", lambda token: client)
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    monkeypatch.setattr(workflow.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(workflow.time, "time", lambda: 100)
    parsed = args(repo_url="https://github.com/acme/widgets", workflow="./deploy.yml", ref=None, input=["a= b"])
    exact.create_dispatch = Mock()
    exact.get_runs = workflow_api.get_runs
    assert exits(workflow.cmd_trigger, parsed, "token") == 0
    assert exact.create_dispatch.call_args.kwargs == {"ref": "main", "inputs": {"a": "b"}}
    assert capsys.readouterr().out.strip() == "77"

    invalid = args(repo_url="https://github.com/acme/widgets", workflow="deploy.yml", ref="main", input=["bad"])
    assert exits(workflow.cmd_trigger, invalid, "token") == 1


@pytest.mark.parametrize(
    ("exception", "needle"),
    [
        (github_error(422, {"message": "invalid inputs"}), "workflow rejected"),
        (github_error(422, {"message": "other"}), "Details"),
        (github_error(403), "Permission denied"),
        (github_error(404), "Workflow not found or ref"),
        (github_error(500), "Failed to dispatch"),
        (RuntimeError("unexpected"), "Unexpected error dispatching"),
    ],
)
def test_trigger_dispatch_errors(monkeypatch, capsys, exception, needle):
    target = SimpleNamespace(path="deploy.yml", name="Deploy", create_dispatch=Mock(side_effect=exception))
    repo = SimpleNamespace(
        default_branch="main",
        get_workflows=Mock(return_value=[target]),
    )
    monkeypatch.setattr(workflow, "get_github_client", lambda token: object())
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    parsed = args(repo_url="https://github.com/acme/widgets", workflow="deploy.yml", ref="main", input=[])
    assert exits(workflow.cmd_trigger, parsed, "token") == 1
    assert needle.lower() in capsys.readouterr().err.lower()


def test_trigger_workflow_listing_and_polling_failures(monkeypatch, capsys):
    repo = SimpleNamespace(default_branch="main")
    repo.get_workflows = Mock(side_effect=[github_error(500), RuntimeError("listing unavailable")])
    monkeypatch.setattr(workflow, "get_github_client", lambda token: object())
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    parsed = args(repo_url="https://github.com/acme/widgets", workflow="missing.yml", ref="main", input=[])
    assert exits(workflow.cmd_trigger, parsed, "token") == 1
    assert "Failed to list workflows" in capsys.readouterr().err

    first = SimpleNamespace(path="one.yml", name="One")
    repo.get_workflows = Mock(side_effect=[[first], [first]])
    assert exits(workflow.cmd_trigger, parsed, "token") == 1
    assert "Available workflows" in capsys.readouterr().err

    repo.get_workflows = Mock(side_effect=[[first], RuntimeError("cannot list")])
    assert exits(workflow.cmd_trigger, parsed, "token") == 1
    assert "Available workflows" in capsys.readouterr().err

    target = SimpleNamespace(path="deploy.yml", name="Deploy", create_dispatch=Mock())
    target.get_runs = Mock(side_effect=[github_error(500)])
    repo.get_workflows = Mock(return_value=[target])
    clock = iter([100, 100, 161])
    monkeypatch.setattr(workflow.time, "time", lambda: next(clock))
    monkeypatch.setattr(workflow.time, "sleep", lambda seconds: None)
    parsed.workflow = "/deploy.yml"
    assert exits(workflow.cmd_trigger, parsed, "token") == 1
    assert "No workflow run appeared" in capsys.readouterr().err

    target.get_runs = Mock(return_value=[])
    clock = iter([100, 100, 161])
    monkeypatch.setattr(workflow.time, "time", lambda: next(clock))
    assert exits(workflow.cmd_trigger, parsed, "token") == 1

    old_run = SimpleNamespace(id=1, created_at=datetime(2020, 1, 1))
    target.get_runs = Mock(return_value=[old_run])
    clock = iter([100, 100, 161])
    monkeypatch.setattr(workflow.time, "time", lambda: next(clock))
    assert exits(workflow.cmd_trigger, parsed, "token") == 1


@pytest.mark.parametrize(
    "conclusion, output, code",
    [
        ("success", "status=success", 0),
        ("failure", "status=failure", 1),
        ("cancelled", "status=cancelled", 1),
        ("skipped", "status=skipped", 1),
        ("timed_out", "status=timed_out", 1),
        ("action_required", "status=action_required", 1),
        ("neutral", "status=success", 0),
        ("mystery", "status=mystery", 1),
    ],
)
def test_monitor_terminal_conclusions(monkeypatch, capsys, conclusion, output, code):
    repo = Mock()
    repo.get_workflow_run.return_value = SimpleNamespace(status="completed", conclusion=conclusion)
    monkeypatch.setattr(workflow, "get_github_client", lambda token: object())
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    monkeypatch.setattr(workflow.time, "time", lambda: 100)
    parsed = args(repo_url="https://github.com/acme/widgets", run_id=9, timeout=1, poll_interval=0)
    assert exits(workflow.cmd_monitor, parsed, "token") == code
    assert capsys.readouterr().out.strip() == output


def test_monitor_polling_errors_and_timeout(monkeypatch, capsys):
    repo = Mock()
    repo.get_workflow_run.side_effect = [
        github_error(404),
    ]
    monkeypatch.setattr(workflow, "get_github_client", lambda token: object())
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    parsed = args(repo_url="https://github.com/acme/widgets", run_id=9, timeout=1, poll_interval=0)
    assert exits(workflow.cmd_monitor, parsed, "token") == 1
    assert "not found" in capsys.readouterr().err

    run = SimpleNamespace(status="in_progress", conclusion=None)
    repo.get_workflow_run.side_effect = [github_error(500), RuntimeError("temporary")] + [run] * 100
    calls = 0

    def clock():
        nonlocal calls
        calls += 1
        return 100 if calls <= 10 else 161

    monkeypatch.setattr(workflow.time, "time", clock)
    monkeypatch.setattr(workflow.time, "sleep", lambda seconds: None)
    assert exits(workflow.cmd_monitor, parsed, "token") == 1
    output = capsys.readouterr().err
    assert "Could not fetch run status" in output
    assert "Unexpected error fetching run status" in output

    repo.get_workflow_run.side_effect = None
    repo.get_workflow_run.return_value = run
    clock = iter([100] * 4 + [161])
    monkeypatch.setattr(workflow.time, "time", lambda: next(clock))
    assert exits(workflow.cmd_monitor, parsed, "token") == 1
    assert "status=timeout" in capsys.readouterr().out


def log_args(step="Build"):
    return args(repo_url="https://github.com/acme/widgets", run_id=9, step=step)


def setup_logs(monkeypatch, jobs):
    run = Mock()
    run.jobs.return_value = jobs
    repo = Mock()
    repo.get_workflow_run.return_value = run
    monkeypatch.setattr(workflow, "get_github_client", lambda token: object())
    monkeypatch.setattr(workflow, "get_repo", lambda *unused: repo)
    return run, repo


def test_step_logs_success_and_fallback(monkeypatch, capsys):
    job = SimpleNamespace(id=3, name="build", steps=[SimpleNamespace(name="Build dependencies")])
    run, repo = setup_logs(monkeypatch, [job])
    response = Mock(
        text="2024-01-15T10:30:00.000Z ##[group]Build dependencies\n2024-01-15T10:30:01.000Z output\n2024-01-15T10:30:02.000Z ##[endgroup]"
    )
    monkeypatch.setattr(workflow.requests, "get", Mock(return_value=response))
    workflow.cmd_get_step_logs(log_args("build"), "token")
    assert "output" in capsys.readouterr().out

    response.text = "2024-01-15T10:30:00.000Z ##[group]Another step\nplain"
    workflow.cmd_get_step_logs(log_args("build"), "token")
    captured = capsys.readouterr()
    assert "Another step" in captured.out and "Could not locate" in captured.err


def test_step_logs_lookup_and_download_errors(monkeypatch, capsys):
    run, repo = setup_logs(monkeypatch, [])
    repo.get_workflow_run.side_effect = github_error(404)
    assert exits(workflow.cmd_get_step_logs, log_args(), "token") == 1
    assert "not found" in capsys.readouterr().err

    repo.get_workflow_run.side_effect = github_error(500)
    assert exits(workflow.cmd_get_step_logs, log_args(), "token") == 1
    assert "Failed to fetch run" in capsys.readouterr().err

    repo.get_workflow_run.side_effect = None
    repo.get_workflow_run.return_value = run
    run.jobs.side_effect = github_error(500)
    assert exits(workflow.cmd_get_step_logs, log_args(), "token") == 1
    assert "Failed to fetch jobs" in capsys.readouterr().err

    missing_job = SimpleNamespace(name="build", steps=[SimpleNamespace(name="Test")])
    run.jobs.side_effect = None
    run.jobs.return_value = [missing_job]
    assert exits(workflow.cmd_get_step_logs, log_args(), "build") == 1
    assert "No step matching" in capsys.readouterr().err

    matching = SimpleNamespace(id=3, name="build", steps=[SimpleNamespace(name="Build")])
    run.jobs.return_value = [matching]
    for exception, needle in (
        (requests.HTTPError(response=SimpleNamespace(status_code=410)), "no longer available"),
        (requests.HTTPError(response=SimpleNamespace(status_code=403)), "Permission denied"),
        (requests.HTTPError(response=SimpleNamespace(status_code=500)), "Failed to download"),
        (requests.RequestException("offline"), "Network error"),
    ):
        monkeypatch.setattr(workflow.requests, "get", Mock(side_effect=exception))
        assert exits(workflow.cmd_get_step_logs, log_args(), "token") == 1
        assert needle in capsys.readouterr().err


def test_parser_and_main_dispatch(monkeypatch):
    parser = workflow.build_parser()
    trigger = parser.parse_args(["trigger", "--repo-url", "u", "--workflow", "w"])
    assert trigger.subcommand == "trigger"
    monitor = parser.parse_args(["monitor", "--repo-url", "u", "--run-id", "1"])
    assert monitor.timeout == 30
    logs = parser.parse_args(["get-step-logs", "--repo-url", "u", "--run-id", "1", "--step", "x"])
    assert logs.step == "x"

    monkeypatch.setenv("GITHUB_USER", "user")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    for subcommand, function in (
        ("trigger", "cmd_trigger"),
        ("monitor", "cmd_monitor"),
        ("get-step-logs", "cmd_get_step_logs"),
    ):
        parsed = SimpleNamespace(subcommand=subcommand)
        monkeypatch.setattr(workflow, "build_parser", lambda parsed=parsed: SimpleNamespace(parse_args=lambda: parsed))
        called = Mock()
        monkeypatch.setattr(workflow, function, called)
        workflow.main()
        called.assert_called_once_with(parsed, "token")

    monkeypatch.delenv("GITHUB_USER")
    assert exits(workflow.main) == 1


def test_main_unknown_subcommand_and_script_entrypoint(monkeypatch):
    class FakeParser:
        required = False

        def __init__(self, *unused, **kwargs):
            pass

        def add_subparsers(self, **unused):
            return self

        def add_parser(self, *unused, **kwargs):
            return self

        def add_argument(self, *unused, **kwargs):
            return None

        def parse_args(self):
            return SimpleNamespace(subcommand="unknown")

        def print_help(self):
            print("help")

    monkeypatch.setenv("GITHUB_USER", "user")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(workflow.argparse, "ArgumentParser", FakeParser)
    assert exits(workflow.main) == 1
    with patch.dict(sys.modules, {"github": github_module}):
        assert exits(runpy.run_path, str(SCRIPT), run_name="__main__") == 1
