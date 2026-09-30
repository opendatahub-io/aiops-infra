"""Tests for the sole direct Conforma runtime bootstrap command."""

from __future__ import annotations

import errno
import runpy
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

import bootstrap_conforma_runtime as bootstrap


def test_repository_root_is_derived_from_script_location():
    assert bootstrap.repository_root() == Path(bootstrap.__file__).resolve().parent.parent


def test_bootstrap_digest_hashes_script_and_arguments(monkeypatch):
    observed = {}

    def fake_command_sha256(arguments):
        observed["arguments"] = arguments
        return "digest"

    monkeypatch.setitem(sys.modules, "conforma_runtime_failure", SimpleNamespace(command_sha256=fake_command_sha256))

    assert bootstrap._bootstrap_digest(["--refresh"]) == "digest"
    assert observed["arguments"] == [str(Path(bootstrap.__file__).resolve()), "--refresh"]


def test_install_wrapper_delegates_to_context_operations(monkeypatch, tmp_path):
    observed = {}

    def fake_install_wrapper(root):
        observed["root"] = root
        return True

    monkeypatch.setitem(sys.modules, "conforma_context_ops", SimpleNamespace(install_wrapper=fake_install_wrapper))

    assert bootstrap.install_wrapper(tmp_path) is True
    assert observed["root"] == tmp_path


def test_main_installs_using_its_own_repository_root(monkeypatch, tmp_path):
    observed = {}
    monkeypatch.setattr(bootstrap, "repository_root", lambda: tmp_path)
    monkeypatch.setattr(bootstrap, "install_wrapper", lambda root: observed.setdefault("root", root) or True)

    assert bootstrap.main([]) == 0
    assert observed["root"] == tmp_path


@pytest.mark.parametrize("err", [errno.EACCES, errno.EROFS])
def test_main_emits_marker_for_runtime_permission_errors(monkeypatch, capsys, err):
    monkeypatch.setattr(bootstrap, "repository_root", lambda: (_ for _ in ()).throw(OSError(err, "read only")))

    assert bootstrap.main([]) == 1
    captured = capsys.readouterr()
    assert "read only" in captured.err
    assert "CONFORMA_RUNTIME_FAILURE=" in captured.err
    assert '"origin":"bootstrap"' in captured.err


def test_main_does_not_mark_non_permission_error(monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "repository_root", lambda: (_ for _ in ()).throw(OSError(errno.ENOENT, "missing")))

    with pytest.raises(OSError):
        bootstrap.main([])
    assert "CONFORMA_RUNTIME_FAILURE=" not in capsys.readouterr().err


def test_script_entrypoint_exits_successfully_after_install(monkeypatch):
    observed = {}

    def fake_install_wrapper(root):
        observed["root"] = root
        return True

    monkeypatch.setitem(sys.modules, "conforma_context_ops", SimpleNamespace(install_wrapper=fake_install_wrapper))
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(Path(bootstrap.__file__).resolve()), run_name="__main__")

    assert raised.value.code == 0
    assert observed["root"] == Path(bootstrap.__file__).resolve().parent.parent
