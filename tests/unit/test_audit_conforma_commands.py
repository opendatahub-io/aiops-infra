"""Tests for deterministic Conforma command-surface inventory generation."""

from __future__ import annotations

import json
from pathlib import Path

import audit_conforma_commands as audit


def _tracked(root: Path, paths: list[str]) -> None:
    (root / ".git").mkdir()
    for relative_path in paths:
        file_path = root / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("", encoding="utf-8")


def test_inventory_finds_bootstrap_wrapper_and_direct_python(monkeypatch, tmp_path):
    paths = [
        "skills/conforma-example/SKILL.md",
        "skills/conforma-example/scripts/worker.py",
        "skills/conforma-example/todo/ignored.md",
    ]
    _tracked(tmp_path, paths)
    (tmp_path / paths[0]).write_text(
        "```bash\n"
        "python3 scripts/bootstrap_conforma_runtime.py\n"
        "~/.conforma/bin/conforma_run.sh scripts/example.py\n"
        "python3 scripts/direct.py\n"
        "```\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(audit, "tracked_files", lambda root: [root / path for path in paths])

    entries = audit.inventory(tmp_path)

    assert [entry["command_class"] for entry in entries] == ["bootstrap", "wrapper", "direct_python"]
    assert all(entry["file"] == "skills/conforma-example/SKILL.md" for entry in entries)
    assert entries[0]["wrapper_status"] == "bootstrap_exception"
    assert entries[2]["wrapper_status"] == "eligible"


def test_inventory_detects_dynamic_subprocess_dispatch(monkeypatch, tmp_path):
    path = "skills/conforma-example/scripts/worker.py"
    _tracked(tmp_path, [path])
    (tmp_path / path).write_text("import subprocess\nsubprocess.run(command, shell=True)\n", encoding="utf-8")
    monkeypatch.setattr(audit, "tracked_files", lambda root: [root / path])

    entries = audit.inventory(tmp_path)

    assert entries == [
        {
            "command_class": "dynamic_dispatch",
            "command_text": "subprocess.run(command, shell=True)",
            "child_failure_disposition": None,
            "exclusion_reason": None,
            "file": path,
            "line": 2,
            "wrapper_status": "requires_resolution",
        }
    ]


def test_write_inventory_is_sorted_and_json(monkeypatch, tmp_path):
    paths = ["skills/conforma-z/SKILL.md", "skills/conforma-a/SKILL.md"]
    _tracked(tmp_path, paths)
    for path in paths:
        (tmp_path / path).write_text("`python3 scripts/example.py`\n", encoding="utf-8")
    monkeypatch.setattr(audit, "tracked_files", lambda root: [root / path for path in reversed(paths)])

    output = tmp_path / "inventory.json"
    audit.write_inventory(tmp_path, output)

    loaded = json.loads(output.read_text(encoding="utf-8"))
    assert [entry["file"] for entry in loaded] == sorted(paths)
