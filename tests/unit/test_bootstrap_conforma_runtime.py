"""Tests for the sole direct Conforma runtime bootstrap command."""

from __future__ import annotations

import errno
from pathlib import Path

import pytest

import bootstrap_conforma_runtime as bootstrap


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
