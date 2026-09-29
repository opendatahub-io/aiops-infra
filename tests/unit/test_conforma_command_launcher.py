"""Tests for the wrapper-owned Python dispatch launcher."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

import conforma_command_launcher as launcher


def test_canonical_argv_strictly_resolves_target(tmp_path):
    script = tmp_path / "target.py"
    script.write_text("pass\n", encoding="utf-8")

    assert launcher.canonical_argv(script, ["quoted value"]) == [str(script.resolve()), "quoted value"]


def test_canonical_argv_rejects_missing_target(tmp_path):
    with pytest.raises(FileNotFoundError):
        launcher.canonical_argv(tmp_path / "missing.py", [])


@pytest.mark.parametrize("err", [errno.EACCES, errno.EROFS])
def test_launch_emits_marker_for_uncaught_runtime_permission_error(tmp_path, monkeypatch, capsys, err):
    script = tmp_path / "target.py"
    script.write_text("pass\n", encoding="utf-8")

    def raise_permission(*_args, **_kwargs):
        raise OSError(err, "runtime root is not writable")

    monkeypatch.setattr(launcher.runpy, "run_path", raise_permission)
    assert launcher.launch(script, ["hidden argument"]) == 1

    captured = capsys.readouterr()
    assert "runtime root is not writable" in captured.err
    assert "Traceback" in captured.err
    assert "CONFORMA_RUNTIME_FAILURE=" in captured.err
    assert "hidden argument" not in captured.err


def test_launch_preserves_system_exit_status(tmp_path, monkeypatch):
    script = tmp_path / "target.py"
    script.write_text("pass\n", encoding="utf-8")

    monkeypatch.setattr(launcher.runpy, "run_path", lambda *_args, **_kwargs: (_ for _ in ()).throw(SystemExit(7)))
    assert launcher.launch(script, []) == 7


def test_launch_exports_parent_command_identity(tmp_path, monkeypatch):
    script = tmp_path / "target.py"
    script.write_text("pass\n", encoding="utf-8")
    observed = {}

    def inspect_environment(*_args, **_kwargs):
        observed["hash"] = os.environ.get("CONFORMA_PARENT_COMMAND_SHA256")

    monkeypatch.setattr(launcher.runpy, "run_path", inspect_environment)
    assert launcher.launch(script, ["argument"]) == 0
    assert observed["hash"] == launcher.command_sha256(launcher.canonical_argv(script, ["argument"]))
