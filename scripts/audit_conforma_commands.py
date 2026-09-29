"""Generate a deterministic inventory of Conforma skill command surfaces."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable

from _repo_root import REPO_ROOT

_EXTENSIONS = {".md", ".py", ".sh"}
_EXCLUDED_PARTS = {"todo", "done"}
_COMMAND_PREFIXES = ("python ", "python3 ", "bash ", "sh ", "~/.conforma/bin/conforma_run.sh")
BOOTSTRAP_COMMAND = "python3 scripts/bootstrap_conforma_runtime.py"


def tracked_files(root: Path) -> list[Path]:
    """Return tracked regular Conforma-skill files in deterministic order."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"],
        capture_output=True,
        text=False,
        check=True,
    )
    files: list[Path] = []
    for raw_path in result.stdout.split(b"\0"):
        if not raw_path:
            continue
        relative = Path(raw_path.decode("utf-8"))
        if len(relative.parts) < 2 or relative.parts[0] != "skills" or not relative.parts[1].startswith("conforma"):
            continue
        if relative.suffix not in _EXTENSIONS or _EXCLUDED_PARTS.intersection(relative.parts):
            continue
        path = root / relative
        if path.is_file() and not path.is_symlink():
            files.append(path)
    return sorted(files)


def shared_command_files(root: Path) -> list[Path]:
    """Return top-level shared scripts directly callable by Conforma skills."""
    scripts_dir = root / "scripts"
    return sorted(
        path
        for path in scripts_dir.glob("conforma*.py")
        if path.is_file() and not path.is_symlink()
    ) + ([scripts_dir / "run_long_task.py"] if (scripts_dir / "run_long_task.py").is_file() else [])


def _entry(path: Path, root: Path, line: int, text: str, command_class: str, wrapper_status: str, reason: str | None = None) -> dict[str, Any]:
    return {
        "file": str(path.relative_to(root)),
        "line": line,
        "command_text": text.strip(),
        "command_class": command_class,
        "wrapper_status": wrapper_status,
        "exclusion_reason": reason,
        "child_failure_disposition": None,
    }


def _classify_command(path: Path, root: Path, line: int, text: str) -> dict[str, Any] | None:
    command = text.strip()
    if not command or command.startswith("#"):
        return None
    if command == BOOTSTRAP_COMMAND:
        return _entry(path, root, line, command, "bootstrap", "bootstrap_exception", "sole pre-wrapper entry point")
    if "~/.conforma/bin/conforma_run.sh" in command:
        return _entry(path, root, line, command, "wrapper", "wrapped")
    if (command.startswith(("python ", "python3 ")) or "&& python3 " in command or "&& python " in command) and ("scripts/" in command or "skills/conforma" in command):
        return _entry(path, root, line, command, "direct_python", "eligible")
    if command.startswith(("bash ", "sh ")) and ("scripts/" in command or "skills/conforma" in command):
        return _entry(path, root, line, command, "direct_shell", "eligible")
    return None


def _markdown_entries(path: Path, root: Path, text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    in_shell_block = False
    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("```"):
            in_shell_block = line.strip().lower() in {"```bash", "```sh", "```shell"} if not in_shell_block else False
            continue
        if in_shell_block:
            candidate = _classify_command(path, root, line_number, line)
            if candidate is not None:
                entries.append(candidate)
        for inline in line.split("`")[1::2]:
            candidate = _classify_command(path, root, line_number, inline)
            if candidate is not None:
                entries.append(candidate)
    return entries


def _python_entries(path: Path, root: Path, text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return entries
    lines = text.splitlines()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = ast.unparse(node.func)
        source = ast.get_source_segment(text, node) or lines[node.lineno - 1]
        if function.startswith("subprocess.") or function in {"os.system", "os.execv", "os.execvp"}:
            dynamic = any(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True for keyword in node.keywords)
            prior_source = "\n".join(lines[: node.lineno])
            sibling_dispatch = isinstance(node.args[0], ast.Name) and "Path(__file__).resolve().parent" in prior_source
            if sibling_dispatch and not dynamic:
                child = _entry(path, root, node.lineno, source, "child_process", "child_audit", "repository-local sibling script")
                child["child_failure_disposition"] = "transformed"
                entries.append(child)
            elif dynamic:
                entries.append(_entry(path, root, node.lineno, source, "dynamic_dispatch", "requires_resolution"))
            elif not node.args or not isinstance(node.args[0], (ast.List, ast.Tuple, ast.Constant)):
                child = _entry(path, root, node.lineno, source, "child_process", "child_audit", "dynamic external-tool dispatch inherits top-level elevation")
                child["child_failure_disposition"] = "transformed"
                entries.append(child)
            else:
                child = _entry(path, root, node.lineno, source, "child_process", "child_audit", "executed inside deterministic script")
                child["child_failure_disposition"] = "propagated"
                entries.append(child)
    return entries


def _shell_entries(path: Path, root: Path, text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        candidate = _classify_command(path, root, line_number, line)
        if candidate is not None:
            entries.append(candidate)
        if "eval " in line or "${" in line and ("python" in line or "bash" in line):
            entries.append(_entry(path, root, line_number, line, "dynamic_dispatch", "requires_resolution"))
    return entries


def inventory(root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    """Return the static command inventory for active Conforma skill surfaces."""
    entries: list[dict[str, Any]] = []
    pending = [*tracked_files(root), *shared_command_files(root)]
    visited: set[Path] = set()
    while pending:
        path = pending.pop(0)
        if path in visited:
            continue
        visited.add(path)
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".md":
            entries.extend(_markdown_entries(path, root, text))
        elif path.suffix == ".py":
            entries.extend(_python_entries(path, root, text))
            try:
                tree = ast.parse(text)
            except SyntaxError:
                tree = None
            if tree is not None:
                for node in ast.walk(tree):
                    module = node.module if isinstance(node, ast.ImportFrom) else None
                    names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
                    candidates = ([module] if module else []) + names
                    for candidate in candidates:
                        if not candidate:
                            continue
                        local = root / "scripts" / f"{candidate.split('.')[0]}.py"
                        if local.is_file() and local not in visited:
                            pending.append(local)
        else:
            entries.extend(_shell_entries(path, root, text))
    return sorted(entries, key=lambda entry: (entry["file"], entry["line"], entry["command_text"]))


def write_inventory(root: Path, output_path: Path | None = None) -> list[dict[str, Any]]:
    """Emit inventory JSON to *output_path* or stdout and return its entries."""
    entries = inventory(root)
    payload = json.dumps(entries, indent=2, sort_keys=True) + "\n"
    if output_path is None:
        sys.stdout.write(payload)
    else:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
    return entries


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--output", type=Path, help="Write inventory JSON to this path")
    parser.add_argument("--fail-on-dynamic", action="store_true", help="Return non-zero for unresolved dynamic dispatch")
    args = parser.parse_args(argv)
    entries = write_inventory(args.repo_root.resolve(), args.output)
    return int(args.fail_on_dynamic and any(entry["wrapper_status"] == "requires_resolution" for entry in entries))


if __name__ == "__main__":
    raise SystemExit(main())
