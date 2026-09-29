"""Shared deterministic tests for Conforma setup modules."""

from __future__ import annotations

import importlib.util
import inspect
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock


def load_setup_module(path: Path, monkeypatch) -> ModuleType:
    """Load one setup file by path under a unique module name."""
    module_name = f"conforma_setup_env_{path.parent.parent.name.replace('-', '_')}"
    sys.modules.pop(module_name, None)
    monkeypatch.setenv("AIOPS_INFRA_ROOT", str(path.parents[3]))
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def exercise_setup_module(path: Path, monkeypatch, tmp_path) -> None:
    module = load_setup_module(path, monkeypatch)
    root = path.parents[3]
    assert module._find_repo_root() == root

    fake_file = tmp_path / "fake" / "skills" / "demo" / "scripts" / "_setup_env.py"
    fake_file.parent.mkdir(parents=True)
    monkeypatch.setattr(module, "__file__", str(fake_file))
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("AIOPS_INFRA_ROOT", raising=False)
    context_root = tmp_path / "context-root"
    (context_root).mkdir()
    (context_root / "pyproject.toml").write_text("[project]\nname='context'\n", encoding="utf-8")
    context_path = home / ".conforma" / ".conforma-active"
    context_path.mkdir(parents=True)
    (context_path / "context.yaml").write_text("aiops_infra_root: context\n", encoding="utf-8")
    fake_yaml = SimpleNamespace(safe_load=lambda _: {"aiops_infra_root": str(context_root)})
    monkeypatch.setitem(sys.modules, "yaml", fake_yaml)
    if "aiops_infra_root" in inspect.getsource(module._find_repo_root):
        assert module._find_repo_root() == context_root
    else:
        (context_path / "context.yaml").unlink()
    (context_path / "context.yaml").unlink(missing_ok=True)
    env_root = tmp_path / "env-root"
    env_root.mkdir()
    (env_root / "pyproject.toml").write_text("[project]\nname='env'\n", encoding="utf-8")
    monkeypatch.setenv("AIOPS_INFRA_ROOT", str(env_root))
    assert module._find_repo_root() == env_root
    monkeypatch.delenv("AIOPS_INFRA_ROOT")
    fallback = home / ".local" / "share" / "aiops-infra"
    fallback.mkdir(parents=True)
    (fallback / "pyproject.toml").write_text("[project]\nname='fallback'\n", encoding="utf-8")
    monkeypatch.setenv("AIOPS_INFRA_ROOT", str(tmp_path / "missing-env-root"))
    assert module._find_repo_root() == fallback
    monkeypatch.delenv("AIOPS_INFRA_ROOT")
    if "aiops_infra_root" in inspect.getsource(module._find_repo_root):
        (context_path / "context.yaml").write_text("ignored: true\n", encoding="utf-8")
        fake_yaml.safe_load = lambda _: {}
        assert module._find_repo_root() == fallback
        fake_yaml.safe_load = lambda _: {"aiops_infra_root": str(tmp_path / "missing-context-root")}
        assert module._find_repo_root() == fallback
        fake_yaml.safe_load = lambda _: (_ for _ in ()).throw(ValueError("bad yaml"))
        assert module._find_repo_root() == fallback
        (context_path / "context.yaml").unlink()
    assert module._find_repo_root() == fallback
    (fallback / "pyproject.toml").unlink()
    try:
        module._find_repo_root()
    except RuntimeError:
        pass
    else:
        raise AssertionError("missing repository root must fail")
    monkeypatch.setattr(module, "__file__", str(path))
    monkeypatch.setenv("AIOPS_INFRA_ROOT", str(root))

    import_results = {name: object() for name in ("gitlab", "jira", "requests", "yaml")}
    try_uv_sync = module._try_uv_sync
    try_pip_install = module._try_pip_install
    monkeypatch.setattr(module.importlib, "import_module", lambda name: import_results[name])
    module._ensure_dependencies(root)

    monkeypatch.setattr(module.importlib, "import_module", lambda name: (_ for _ in ()).throw(ImportError(name)))
    uv_mock = MagicMock(return_value=True)
    monkeypatch.setattr(module, "_try_uv_sync", uv_mock)
    monkeypatch.setattr(module, "_try_pip_install", MagicMock())
    module._ensure_dependencies(root)
    uv_mock.assert_called_once_with(root)

    monkeypatch.setattr(module, "_try_uv_sync", lambda _: False)
    pip_mock = MagicMock()
    monkeypatch.setattr(module, "_try_pip_install", pip_mock)
    monkeypatch.setattr(module.importlib, "import_module", lambda name: (_ for _ in ()).throw(ImportError(name)))
    module._ensure_dependencies(root)
    pip_mock.assert_called_once_with(root)
    missing_root = tmp_path / "missing-root"
    missing_root.mkdir()
    module._ensure_dependencies(missing_root)

    marker_root = tmp_path / "repo"
    marker_root.mkdir()
    (marker_root / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    assert try_uv_sync(marker_root) is True
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert try_uv_sync(marker_root) is False
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/uv")
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(args[0], 1)))
    assert try_uv_sync(marker_root) is False

    marker = marker_root / ".pip-install-mtime"
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    try_pip_install(marker_root)
    assert marker.is_file()
    marker.write_text(str((marker_root / "pyproject.toml").stat().st_mtime + 1), encoding="utf-8")
    try_pip_install(marker_root)
    marker.write_text("0", encoding="utf-8")
    try_pip_install(marker_root)
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("denied")))
    marker.unlink(missing_ok=True)
    try_pip_install(marker_root)
    marker.write_text("not-a-number", encoding="utf-8")
    try_pip_install(marker_root)
    try_pip_install(marker_root)
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1))
    marker.unlink(missing_ok=True)
    try_pip_install(marker_root)

    fake_environment = SimpleNamespace(load=MagicMock())
    monkeypatch.setitem(sys.modules, "konflux_environment", fake_environment)
    monkeypatch.setattr(module.importlib, "import_module", lambda name: fake_environment if name == "konflux_environment" else import_results[name])
    load_function = module._load_konflux_environment
    if len(inspect.signature(load_function).parameters):
        load_function(root)
    else:
        load_function()
    monkeypatch.setitem(sys.modules, "konflux_environment", None)
    if len(inspect.signature(load_function).parameters):
        load_function(root)
    else:
        load_function()
    fake_environment.load.assert_called()
    monkeypatch.setattr(module.importlib, "import_module", lambda _: (_ for _ in ()).throw(ImportError("missing")))
    if len(inspect.signature(load_function).parameters):
        load_function(root)
    else:
        load_function()

    if hasattr(module, "bootstrap_env"):
        module._PATH_BOOTSTRAPPED = False
        module._REPO_ROOT = None
        module._KONFLUX_ENV_LOADED = False
        monkeypatch.setattr(module, "_find_repo_root", lambda: root)
        monkeypatch.setattr(module, "_ensure_dependencies", MagicMock())
        load_mock = MagicMock(return_value=False)
        monkeypatch.setattr(module, "_load_konflux_environment", load_mock)
        assert module.bootstrap_env(install_dependencies=True, load_konflux_environment=True) == root
        assert module.bootstrap_env(install_dependencies=False, load_konflux_environment=False) == root
        assert module.bootstrap_env(install_dependencies=True, load_konflux_environment=True) == root
        module._PATH_BOOTSTRAPPED = True
        module._REPO_ROOT = root
        module._KONFLUX_ENV_LOADED = False
        assert module.bootstrap_env(install_dependencies=False, load_konflux_environment=True) == root
        module._PATH_BOOTSTRAPPED = False
        scripts_dir = str(root / "scripts")
        while scripts_dir in sys.path:
            sys.path.remove(scripts_dir)
        assert module.bootstrap_env(install_dependencies=False, load_konflux_environment=False) == root
    else:
        module._BOOTSTRAPPED = False
        module._REPO_ROOT = None
        monkeypatch.setattr(module, "_find_repo_root", lambda: root)
        monkeypatch.setattr(module, "_ensure_dependencies", MagicMock())
        monkeypatch.setattr(module, "_load_konflux_environment", MagicMock())
        scripts_dir = str(root / "scripts")
        while scripts_dir in sys.path:
            sys.path.remove(scripts_dir)
        assert module._bootstrap() == root
        assert module._bootstrap() == root
