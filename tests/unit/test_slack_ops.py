"""Tests for scripts/slack_ops.py (slackdump backend)."""

from __future__ import annotations

import json
import os
import runpy
import sqlite3
import sys
from unittest.mock import patch, MagicMock

import pytest

import slack_ops


@pytest.fixture
def fake_slackdump_cache(tmp_path, monkeypatch):
    """Set up a fake slackdump cache directory with auth file."""
    cache_dir = tmp_path / ".cache" / "slackdump"
    cache_dir.mkdir(parents=True)
    (cache_dir / "redhat-internal.slack.com.bin").write_bytes(b"fake-auth")
    (cache_dir / "workspace.txt").write_text("redhat-internal.slack.com")
    monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", cache_dir)
    return cache_dir


@pytest.fixture
def mock_slackdump_binary(monkeypatch):
    """Mock shutil.which to find slackdump."""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/local/bin/slackdump" if name == "slackdump" else None)


def _create_search_db(db_path: str, messages: list[dict]) -> None:
    """Create a minimal slackdump SQLite database with SEARCH_MESSAGE data."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE SEARCH_MESSAGE ("
        "ID INTEGER PRIMARY KEY, CHUNK_ID INTEGER, LOAD_DTTM TEXT, "
        "CHANNEL_ID TEXT, CHANNEL_NAME TEXT, TS TEXT, TXT TEXT, IDX INTEGER, DATA TEXT)"
    )
    for i, msg in enumerate(messages):
        conn.execute(
            "INSERT INTO SEARCH_MESSAGE (ID, CHUNK_ID, LOAD_DTTM, CHANNEL_ID, CHANNEL_NAME, TS, TXT, IDX, DATA) "
            "VALUES (?, 1, '2026-06-01', ?, ?, ?, ?, ?, ?)",
            (
                i + 1,
                msg.get("channel_id", "C123"),
                msg.get("channel_name", "general"),
                msg.get("ts", f"170000000{i}.000{i}00"),
                msg.get("text", "test message"),
                i,
                json.dumps(msg.get("data", {})),
            ),
        )
    conn.commit()
    conn.close()


class TestSlackdumpAvailable:
    def test_available_when_binary_and_auth_exist(self, fake_slackdump_cache, mock_slackdump_binary):
        assert slack_ops._slackdump_available() is True

    def test_not_available_without_binary(self, fake_slackdump_cache, monkeypatch):
        monkeypatch.setattr(slack_ops, "_slackdump_binary", lambda: None)
        assert slack_ops._slackdump_available() is False


class TestSlackdumpBinary:
    def test_uses_executable_local_binary(self, tmp_path, monkeypatch):
        work_dir = tmp_path / "conforma"
        local_bin = work_dir / "bin" / "slackdump"
        local_bin.parent.mkdir(parents=True)
        local_bin.write_text("#!/bin/sh\n")
        local_bin.chmod(0o755)
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(slack_ops.shutil, "which", lambda _: None)

        assert slack_ops._slackdump_binary() == str(local_bin)

    def test_auto_installs_when_binary_is_missing(self, tmp_path, monkeypatch, capsys):
        work_dir = tmp_path / "conforma"
        install_script = tmp_path / "install_slackdump.sh"
        install_script.write_text("#!/bin/sh\n")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(work_dir))
        monkeypatch.setattr(slack_ops.shutil, "which", lambda _: None)
        monkeypatch.setattr(slack_ops, "_scripts_dir", str(tmp_path))

        def install(_command, **_kwargs):
            local_bin = work_dir / "bin" / "slackdump"
            local_bin.parent.mkdir(parents=True)
            local_bin.write_text("#!/bin/sh\n")
            local_bin.chmod(0o755)
            return MagicMock(returncode=0, stderr="")

        with patch.object(slack_ops.subprocess, "run", side_effect=install):
            assert slack_ops._slackdump_binary() == str(work_dir / "bin" / "slackdump")
        assert "installed successfully" in capsys.readouterr().err

    def test_auto_install_failure_returns_none(self, tmp_path, monkeypatch, capsys):
        install_script = tmp_path / "install_slackdump.sh"
        install_script.write_text("#!/bin/sh\n")
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "conforma"))
        monkeypatch.setattr(slack_ops.shutil, "which", lambda _: None)
        monkeypatch.setattr(slack_ops, "_scripts_dir", str(tmp_path))
        with patch.object(slack_ops.subprocess, "run", return_value=MagicMock(returncode=1, stderr="boom")):
            assert slack_ops._slackdump_binary() is None
        assert "auto-install failed: boom" in capsys.readouterr().err

    def test_missing_install_script_returns_none(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "conforma"))
        monkeypatch.setattr(slack_ops.shutil, "which", lambda _: None)
        monkeypatch.setattr(slack_ops, "_scripts_dir", str(tmp_path / "missing"))
        assert slack_ops._slackdump_binary() is None

    def test_auth_files_and_workspace_fallbacks(self, tmp_path, monkeypatch):
        cache_dir = tmp_path / "cache"
        monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", cache_dir)
        assert slack_ops._slackdump_auth_files() == []
        cache_dir.mkdir()
        auth_file = cache_dir / "workspace-name.bin"
        auth_file.write_bytes(b"auth")
        assert slack_ops._slackdump_auth_files() == [auth_file]
        assert slack_ops._workspace_name() == "workspace-name"
        monkeypatch.setenv("SLACK_WORKSPACE_URL", "https://slack.example///")
        assert slack_ops._workspace_url() == "https://slack.example"

    def test_workspace_name_is_empty_without_auth(self, tmp_path, monkeypatch):
        monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", tmp_path / "cache")
        (tmp_path / "cache").mkdir()
        assert slack_ops._workspace_name() == ""

    def test_not_available_without_auth(self, tmp_path, monkeypatch, mock_slackdump_binary):
        empty_cache = tmp_path / ".cache" / "slackdump"
        empty_cache.mkdir(parents=True)
        monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", empty_cache)
        assert slack_ops._slackdump_available() is False


class TestVerifyAuth:
    def test_success(self, fake_slackdump_cache, mock_slackdump_binary, monkeypatch):
        monkeypatch.setenv("SLACK_WORKSPACE_URL", "https://redhat-internal.slack.com")
        mock_result = MagicMock(returncode=0, stdout="", stderr="")
        with patch("subprocess.run", return_value=mock_result):
            result = slack_ops.verify_auth()
        assert result["ok"] is True
        assert result["team"] == "redhat-internal.slack.com"
        assert result["team_url"] == "https://redhat-internal.slack.com"
        assert result["error"] is None

    def test_missing_binary(self, fake_slackdump_cache, monkeypatch):
        monkeypatch.setattr(slack_ops, "_slackdump_binary", lambda: None)
        result = slack_ops.verify_auth()
        assert result["ok"] is False
        assert "not found" in result["error"]
        assert "install_slackdump" in result["error"]

    def test_missing_auth(self, tmp_path, monkeypatch, mock_slackdump_binary):
        empty_cache = tmp_path / ".cache" / "slackdump"
        empty_cache.mkdir(parents=True)
        monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", empty_cache)
        result = slack_ops.verify_auth()
        assert result["ok"] is False
        assert "auth credentials" in result["error"].lower() or "slackdump login" in result["error"]

    def test_expired_session(self, fake_slackdump_cache, mock_slackdump_binary, monkeypatch):
        monkeypatch.setenv("SLACK_WORKSPACE_URL", "https://redhat-internal.slack.com")
        mock_result = MagicMock(returncode=1, stdout="", stderr="token_revoked")
        with patch("subprocess.run", return_value=mock_result):
            result = slack_ops.verify_auth()
        assert result["ok"] is False
        assert "expired" in result["error"]
        assert "slackdump login" in result["error"]

    @pytest.mark.parametrize("stderr", ["ordinary failure", "invalid_auth"])
    def test_workspace_list_failure(self, fake_slackdump_cache, mock_slackdump_binary, stderr):
        with patch("subprocess.run", return_value=MagicMock(returncode=1, stderr=stderr)):
            result = slack_ops.verify_auth()
        if stderr == "invalid_auth":
            assert "expired" in result["error"]
        else:
            assert "workspace list failed" in result["error"]

    def test_workspace_list_timeout(self, fake_slackdump_cache, mock_slackdump_binary):
        with patch("subprocess.run", side_effect=slack_ops.subprocess.TimeoutExpired("slackdump", 10)):
            result = slack_ops.verify_auth()
        assert "timed out" in result["error"]

    def test_workspace_list_missing_binary(self, fake_slackdump_cache, mock_slackdump_binary):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            result = slack_ops.verify_auth()
        assert "not found at expected path" in result["error"]


class TestSearchMessages:
    def test_returns_parsed_results(self, fake_slackdump_cache, mock_slackdump_binary):
        messages = [
            {
                "channel_id": "C123",
                "channel_name": "conforma",
                "ts": "1700000001.000100",
                "text": "hermetic_task.hermetic violation for odh-ogx-core",
                "data": {
                    "permalink": "https://redhat-internal.slack.com/archives/C123/p1700000001000100",
                    "username": "alice",
                    "thread_ts": "1700000000.000000",
                },
            },
        ]

        def fake_run(cmd, **kwargs):
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), messages)
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            results = slack_ops.search_messages("test query")

        assert len(results) == 1
        assert results[0]["channel"] == "conforma"
        assert results[0]["channel_id"] == "C123"
        assert results[0]["permalink"] == "https://redhat-internal.slack.com/archives/C123/p1700000001000100"
        assert results[0]["user"] == "alice"
        assert results[0]["thread_ts"] == "1700000000.000000"
        assert results[0]["text"] == "hermetic_task.hermetic violation for odh-ogx-core"

    def test_groups_by_thread(self, fake_slackdump_cache, mock_slackdump_binary):
        messages = [
            {
                "channel_id": "C123",
                "channel_name": "general",
                "ts": "1700000001.000100",
                "data": {
                    "permalink": "https://test.slack.com/archives/C123/p1",
                    "username": "alice",
                    "thread_ts": "1700000000.000000",
                },
            },
            {
                "channel_id": "C123",
                "channel_name": "general",
                "ts": "1700000002.000200",
                "data": {
                    "permalink": "https://test.slack.com/archives/C123/p2",
                    "username": "bob",
                    "thread_ts": "1700000000.000000",
                },
            },
        ]

        def fake_run(cmd, **kwargs):
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), messages)
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            results = slack_ops.search_messages("test query")

        assert len(results) == 1

    def test_different_threads_kept_separate(self, fake_slackdump_cache, mock_slackdump_binary):
        messages = [
            {
                "channel_id": "C123",
                "channel_name": "general",
                "ts": "1700000001.000100",
                "data": {
                    "permalink": "https://test.slack.com/archives/C123/p1",
                    "username": "alice",
                    "thread_ts": "1700000000.000000",
                },
            },
            {
                "channel_id": "C456",
                "channel_name": "conforma",
                "ts": "1700000003.000300",
                "data": {
                    "permalink": "https://test.slack.com/archives/C456/p3",
                    "username": "bob",
                    "thread_ts": "1700000003.000300",
                },
            },
        ]

        def fake_run(cmd, **kwargs):
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), messages)
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            results = slack_ops.search_messages("test query")

        assert len(results) == 2

    def test_empty_results(self, fake_slackdump_cache, mock_slackdump_binary):
        def fake_run(cmd, **kwargs):
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), [])
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            results = slack_ops.search_messages("no-match-query")

        assert results == []

    def test_not_available_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda name: None)
        empty_cache = tmp_path / ".cache" / "slackdump"
        empty_cache.mkdir(parents=True)
        monkeypatch.setattr(slack_ops, "SLACKDUMP_CACHE_DIR", empty_cache)
        results = slack_ops.search_messages("test")
        assert results == []

    def test_date_filter_in_command(self, fake_slackdump_cache, mock_slackdump_binary):
        captured_cmd = []

        def fake_run(cmd, **kwargs):
            captured_cmd.extend(cmd)
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), [])
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            slack_ops.search_messages("test", after_days=30)

        query_arg = captured_cmd[-1]
        assert "after:" in query_arg
        assert "test" in query_arg

    def test_respects_count_limit(self, fake_slackdump_cache, mock_slackdump_binary):
        messages = [
            {
                "channel_id": f"C{i}",
                "channel_name": f"channel-{i}",
                "ts": f"170000000{i}.000{i}00",
                "data": {
                    "permalink": f"https://test.slack.com/archives/C{i}/p{i}",
                    "username": f"user{i}",
                    "thread_ts": f"170000000{i}.000{i}00",
                },
            }
            for i in range(10)
        ]

        def fake_run(cmd, **kwargs):
            tmpdir = cmd[cmd.index("-o") + 1]
            _create_search_db(os.path.join(tmpdir, "slackdump.sqlite"), messages)
            return MagicMock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            results = slack_ops.search_messages("test", count=3)

        assert len(results) == 3

    def test_expired_session_returns_empty(self, fake_slackdump_cache, mock_slackdump_binary):
        mock_result = MagicMock(returncode=1, stdout="", stderr="token_revoked")
        with patch("subprocess.run", return_value=mock_result):
            results = slack_ops.search_messages("test")
        assert results == []

    @pytest.mark.parametrize(
        ("stderr", "expected"),
        [("ordinary failure", "search failed"), ("not_authed", "session expired")],
    )
    def test_search_failure(self, fake_slackdump_cache, mock_slackdump_binary, stderr, expected, capsys):
        with patch("subprocess.run", return_value=MagicMock(returncode=1, stderr=stderr)):
            assert slack_ops.search_messages("test") == []
        assert expected in capsys.readouterr().err

    def test_search_missing_database(self, fake_slackdump_cache, mock_slackdump_binary, capsys):
        with patch("subprocess.run", return_value=MagicMock(returncode=0)):
            assert slack_ops.search_messages("test") == []
        assert "no database" in capsys.readouterr().err

    def test_search_timeout_and_unexpected_error(self, fake_slackdump_cache, mock_slackdump_binary, capsys):
        with patch("subprocess.run", side_effect=slack_ops.subprocess.TimeoutExpired("slackdump", 120)):
            assert slack_ops.search_messages("test") == []
        assert "timed out" in capsys.readouterr().err
        with patch("subprocess.run", side_effect=RuntimeError("broken")):
            assert slack_ops.search_messages("test") == []
        assert "search error: broken" in capsys.readouterr().err


class TestParseSearchResults:
    def test_malformed_data_and_fallback_fields(self, tmp_path):
        db_path = tmp_path / "results.sqlite"
        _create_search_db(
            str(db_path),
            [
                {
                    "channel_id": "",
                    "channel_name": "",
                    "ts": "",
                    "text": "",
                    "data": {"text": "from-data"},
                },
            ],
        )
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE SEARCH_MESSAGE SET DATA = ?", ("not-json",))
        conn.commit()
        conn.close()
        result = slack_ops._parse_search_results(str(db_path), 1)
        assert result[0]["thread_ts"] == ""
        assert result[0]["date"] == ""
        assert result[0]["text"] == ""

    def test_data_text_and_timestamp_fallback(self, tmp_path):
        db_path = tmp_path / "results.sqlite"
        _create_search_db(
            str(db_path),
            [{"ts": "1700000000.000000", "text": "", "data": {"text": "from-data"}}],
        )
        result = slack_ops._parse_search_results(str(db_path), 1)
        assert result[0]["text"] == "from-data"
        assert result[0]["date"] == "2023-11-14"


class TestMain:
    def test_verify_auth_command(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["slack_ops.py", "verify-auth"])
        monkeypatch.setattr(slack_ops, "verify_auth", lambda: {"ok": True})
        assert slack_ops.main() == 0
        assert json.loads(capsys.readouterr().out) == {"ok": True}

    def test_search_messages_command(self, monkeypatch, capsys):
        monkeypatch.setattr(
            sys,
            "argv",
            ["slack_ops.py", "search-messages", "--query", "violation", "--count", "2", "--after-days", "4"],
        )
        observed = {}

        def fake_search(**kwargs):
            observed.update(kwargs)
            return [{"text": "ok"}]

        monkeypatch.setattr(slack_ops, "search_messages", fake_search)
        assert slack_ops.main() == 0
        assert observed == {"query": "violation", "count": 2, "after_days": 4}
        assert json.loads(capsys.readouterr().out) == [{"text": "ok"}]

    def test_unknown_command_returns_one(self, monkeypatch, capsys):
        parser = MagicMock()
        parser.parse_args.return_value = MagicMock(command="unknown")
        monkeypatch.setattr(slack_ops.argparse, "ArgumentParser", lambda **_kwargs: parser)
        assert slack_ops.main() == 1
        parser.print_help.assert_called_once_with()

    def test_module_entrypoint(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["slack_ops.py", "verify-auth"])
        monkeypatch.setattr(sys, "path", [entry for entry in sys.path if entry != slack_ops._scripts_dir])
        with pytest.raises(SystemExit) as error:
            runpy.run_path(slack_ops.__file__, run_name="__main__")
        assert error.value.code == 0
        assert "ok" in json.loads(capsys.readouterr().out)
