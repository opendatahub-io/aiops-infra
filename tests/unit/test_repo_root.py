from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).parents[2] / "scripts" / "_repo_root.py"


def load_repo_root(monkeypatch, tmp_path, *, context=None, env_root=None, fallback=False):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    if context is not None:
        context_path = home / ".conforma" / ".conforma-active"
        context_path.mkdir(parents=True)
        (context_path / "context.yaml").write_text(context, encoding="utf-8")
    if env_root is None:
        monkeypatch.delenv("AIOPS_INFRA_ROOT", raising=False)
    else:
        monkeypatch.setenv("AIOPS_INFRA_ROOT", str(env_root))
    if fallback:
        fallback_root = home / ".local" / "share" / "aiops-infra"
        fallback_root.mkdir(parents=True)
        (fallback_root / "pyproject.toml").write_text("", encoding="utf-8")

    name = f"repo_root_test_{id(tmp_path)}"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_find_repo_root_prefers_repository_parent(monkeypatch, tmp_path):
    module = load_repo_root(monkeypatch, tmp_path)
    assert module.REPO_ROOT == MODULE_PATH.parents[1]


def test_context_root_is_used_when_module_is_outside_repository(monkeypatch, tmp_path):
    root = tmp_path / "context-root"
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(
        monkeypatch,
        tmp_path,
        context=f"aiops_infra_root: {root}\n",
    )
    assert module.REPO_ROOT == root


def test_environment_root_is_used_when_context_is_invalid(monkeypatch, tmp_path):
    root = tmp_path / "environment-root"
    root.mkdir()
    (root / "pyproject.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(
        monkeypatch,
        tmp_path,
        context="not: [valid",
        env_root=root,
    )
    assert module.REPO_ROOT == root


def test_fallback_root_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(monkeypatch, tmp_path, fallback=True)
    assert module.REPO_ROOT == tmp_path / "home" / ".local" / "share" / "aiops-infra"


def test_context_without_root_key_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(
        monkeypatch,
        tmp_path,
        context="other_setting: true\n",
        fallback=True,
    )
    assert module.REPO_ROOT == tmp_path / "home" / ".local" / "share" / "aiops-infra"


def test_invalid_context_root_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(
        monkeypatch,
        tmp_path,
        context="aiops_infra_root: /missing/context-root\n",
        fallback=True,
    )
    assert module.REPO_ROOT == tmp_path / "home" / ".local" / "share" / "aiops-infra"


def test_invalid_environment_root_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    module = load_repo_root(
        monkeypatch,
        tmp_path,
        env_root=tmp_path / "missing-environment-root",
        fallback=True,
    )
    assert module.REPO_ROOT == tmp_path / "home" / ".local" / "share" / "aiops-infra"


def test_missing_root_has_actionable_error(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "resolve", lambda self: tmp_path / "external" / "_repo_root.py")
    with pytest.raises(RuntimeError, match="Cannot find aiops-infra repo root"):
        load_repo_root(monkeypatch, tmp_path)
