#!/usr/bin/env python3
"""Dynamic per-script Conforma coverage gate."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = REPO_ROOT / "tests" / "unit"
DEFAULT_MIN_PCT = 99.0
LIVE_DOC_NAMES = {"SKILL.md", "README.md"}
LOCAL_PATH_RE = re.compile(r"(?<![\w./-])((?:scripts|skills)/[^\s`'\"(),;]+\.py)")
LOCAL_MODULE_RE = re.compile(r"\b(?:python3?|python)\s+-m\s+([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")


@dataclass(frozen=True)
class CallableRecord:
    file: str
    qualified_name: str
    kind: str
    definition_line: int
    body_lines: tuple[int, ...]
    exclusion_reason: str | None = None


@dataclass(frozen=True)
class DiscoveryError:
    source: str
    line: int
    expression: str
    message: str


def _relative(path: Path, root: Path = REPO_ROOT) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _resolve_repository_path(path: Path, repo_root: Path) -> Path:
    """Resolve a local path and reject paths or symlinks escaping the repository."""
    resolved_root = repo_root.resolve()
    resolved = path.resolve(strict=False)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as error:
        raise ValueError("local path escapes repository") from error
    return resolved


def _skill_dirs(repo_root: Path) -> list[Path]:
    return sorted(p for p in repo_root.glob("skills/conforma*") if p.is_dir() and not p.is_symlink())


def discover_skill_scripts(repo_root: Path = REPO_ROOT) -> list[Path]:
    """Discover regular Python files in every Conforma skill script folder."""
    result: list[Path] = []
    for skill in _skill_dirs(repo_root):
        scripts = skill / "scripts"
        if not scripts.is_dir() or scripts.is_symlink():
            continue
        result.extend(
            path
            for path in scripts.rglob("*.py")
            if path.is_file() and not path.is_symlink() and path.name != "__init__.py"
        )
    return sorted(result, key=lambda path: _relative(path, repo_root))


def _live_documents(repo_root: Path) -> Iterable[Path]:
    for skill in _skill_dirs(repo_root):
        for path in skill.rglob("*.md"):
            parts = path.relative_to(skill).parts
            if any(part in {"todo", "done", "plans", "history", "historical"} for part in parts):
                continue
            if path.name in LIVE_DOC_NAMES or "workflows" in parts or "references" in parts:
                yield path


def _repository_python_files(repo_root: Path) -> list[Path]:
    return sorted(
        path
        for path in repo_root.rglob("*.py")
        if path.is_file() and not path.is_symlink() and ".git" not in path.parts and ".venv" not in path.parts
    )


def _module_index(repo_root: Path) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    for path in _repository_python_files(repo_root):
        relative = path.relative_to(repo_root).with_suffix("")
        parts = list(relative.parts)
        if parts[-1] == "__init__":
            parts.pop()
        if parts and parts[0] == "scripts":
            module = ".".join(parts[1:])
        elif len(parts) >= 3 and parts[0] == "skills" and "scripts" in parts:
            module = ".".join(parts[parts.index("scripts") + 1 :])
        else:
            continue
        index.setdefault(module, []).append(path)
    return index


def _literal_script_paths(tree: ast.AST, source: Path, repo_root: Path) -> list[tuple[Path, int, str]]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.replace("\\", "/")
            if value.startswith(("scripts/", "skills/")) and value.endswith(".py"):
                found.append((repo_root / value, getattr(node, "lineno", 0), value))
    return found


def _resolve_import(module: str, index: dict[str, list[Path]]) -> list[Path]:
    candidates = index.get(module, [])
    if candidates:
        return candidates
    candidates = index.get(module.rsplit(".", 1)[-1], [])
    return candidates if len(candidates) == 1 else []


def _call_name(node: ast.Call) -> str:
    try:
        return ast.unparse(node.func)
    except AttributeError:
        return ""


def _dynamic_dispatch_errors(tree: ast.AST, source: Path, repo_root: Path) -> list[DiscoveryError]:
    errors: list[DiscoveryError] = []
    local_path_names = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        and node.value.value.replace("\\", "/").startswith(("scripts/", "skills/"))
        for target in node.targets
        if isinstance(target, ast.Name)
    }

    def _contains_dynamic_value(node: ast.AST) -> bool:
        if isinstance(node, ast.Constant):
            return False
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return any(_contains_dynamic_value(element) for element in node.elts)
        return True

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name in {"exec", "eval", "runpy.run_path"}:
            if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                errors.append(
                    DiscoveryError(
                        _relative(source, repo_root),
                        getattr(node, "lineno", 0),
                        name,
                        "dynamic local dispatch is not supported",
                    )
                )
                continue
        if name in {
            "subprocess.run",
            "subprocess.call",
            "subprocess.check_call",
            "subprocess.check_output",
            "os.system",
        }:
            constants = [
                child.value
                for child in ast.walk(node)
                if isinstance(child, ast.Constant) and isinstance(child.value, str)
            ]
            has_local_literal = any(value.replace("\\", "/").startswith(("scripts/", "skills/")) for value in constants)
            has_named_local_path = any(
                isinstance(child, ast.Name) and child.id in local_path_names for child in ast.walk(node)
            )
            has_dynamic_argument = bool(node.args) and (_contains_dynamic_value(node.args[0]) or has_named_local_path)
            if (has_local_literal or has_named_local_path) and has_dynamic_argument:
                errors.append(
                    DiscoveryError(
                        _relative(source, repo_root),
                        getattr(node, "lineno", 0),
                        name,
                        "dynamic local dispatch is not supported",
                    )
                )
    return errors


def _python_dependencies(
    source: Path, repo_root: Path, index: dict[str, list[Path]]
) -> tuple[list[Path], list[DiscoveryError]]:
    try:
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    except (OSError, SyntaxError) as error:
        return [], [
            DiscoveryError(_relative(source, repo_root), getattr(error, "lineno", 0) or 0, "<source>", str(error))
        ]
    dependencies: list[Path] = []
    errors: list[DiscoveryError] = []
    package_parts = list(source.relative_to(repo_root).with_suffix("").parts)
    if package_parts[-1] == "__init__":
        package_parts.pop()
    errors.extend(_dynamic_dispatch_errors(tree, source, repo_root))
    for node in ast.walk(tree):
        modules: list[str] = []
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.level:
                base = package_parts[: len(package_parts) - node.level]
                modules.append(".".join(base + [node.module]))
            else:
                modules.append(node.module)
        for module in modules:
            normalized_module = module.lstrip(".")
            if isinstance(node, ast.ImportFrom) and node.level:
                local_base = source.parent
                for _ in range(node.level - 1):
                    local_base = local_base.parent
                local_candidate = local_base / (node.module.replace(".", "/") + ".py")
            else:
                local_candidate = source.parent / (normalized_module.replace(".", "/") + ".py")
            if local_candidate.is_file():
                dependencies.append(local_candidate)
                continue
            resolved = _resolve_import(normalized_module, index)
            dependencies.extend(resolved)
            is_relative = isinstance(node, ast.ImportFrom) and node.level > 0
            if not resolved and (is_relative or normalized_module.startswith(("scripts.", "skills."))):
                errors.append(
                    DiscoveryError(
                        _relative(source, repo_root),
                        getattr(node, "lineno", 0),
                        normalized_module,
                        "local import could not be resolved",
                    )
                )
    for candidate, line, expression in _literal_script_paths(tree, source, repo_root):
        try:
            resolved = _resolve_repository_path(candidate, repo_root)
        except ValueError as error:
            errors.append(DiscoveryError(_relative(source, repo_root), line, expression, str(error)))
            continue
        if resolved.is_file():
            dependencies.append(resolved)
        else:
            errors.append(DiscoveryError(_relative(source, repo_root), line, expression, "local script does not exist"))
    return dependencies, errors


def discover_targets(repo_root: Path = REPO_ROOT) -> tuple[list[Path], list[DiscoveryError]]:
    """Discover targets and reachable root Python dependencies to a fixed point."""
    targets = set(discover_skill_scripts(repo_root))
    errors: list[DiscoveryError] = []
    index = _module_index(repo_root)
    pending = list(targets)
    for document in _live_documents(repo_root):
        try:
            text = document.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            errors.append(DiscoveryError(_relative(document, repo_root), 0, "<document>", str(error)))
            continue
        for line_number, line in enumerate(text.splitlines(), 1):
            for match in LOCAL_PATH_RE.finditer(line.replace("\\", "/")):
                expression = match.group(1)
                try:
                    candidate_roots = [document.parent, repo_root] if expression.startswith("scripts/") else [repo_root]
                    candidate = next(
                        (
                            _resolve_repository_path(candidate_root / expression, repo_root)
                            for candidate_root in candidate_roots
                            if (candidate_root / expression).exists()
                        ),
                        _resolve_repository_path(candidate_roots[0] / expression, repo_root),
                    )
                except ValueError as error:
                    errors.append(DiscoveryError(_relative(document, repo_root), line_number, expression, str(error)))
                    continue
                if candidate.is_file():
                    if candidate not in targets:
                        targets.add(candidate)
                        pending.append(candidate)
                else:
                    errors.append(
                        DiscoveryError(
                            _relative(document, repo_root), line_number, expression, "local script does not exist"
                        )
                    )
            for match in LOCAL_MODULE_RE.finditer(line):
                module = match.group(1)
                for candidate in _resolve_import(module, index):
                    if candidate not in targets:
                        targets.add(candidate)
                        pending.append(candidate)
    while pending:
        source = pending.pop(0)
        dependencies, source_errors = _python_dependencies(source, repo_root, index)
        errors.extend(source_errors)
        for dependency in dependencies:
            if dependency not in targets and dependency.is_file():
                targets.add(dependency)
                pending.append(dependency)
    return sorted(targets, key=lambda path: _relative(path, repo_root)), sorted(
        errors, key=lambda error: (error.source, error.line, error.expression)
    )


def expected_test_file(target: str | Path, repo_root: Path = REPO_ROOT) -> Path:
    """Derive the canonical repository test-owner path."""
    relative = Path(target).relative_to(repo_root) if Path(target).is_absolute() else Path(target)
    parts = list(relative.parts)
    tests_dir = repo_root / "tests" / "unit"
    if parts[0] == "scripts":
        return tests_dir / f"test_{relative.stem.lstrip('_')}.py"
    scripts_index = parts.index("scripts")
    skill = parts[1].replace("-", "_")
    nested = [part.rsplit(".", 1)[0].lstrip("_") for part in parts[scripts_index + 1 :]]
    return tests_dir / f"test_{skill}_{'_'.join(nested)}.py"


def _node_lines(node: ast.AST) -> set[int]:
    return {child.lineno for child in ast.walk(node) if hasattr(child, "lineno")}


def _meaningful_body_lines(body: list[ast.stmt]) -> tuple[int, ...]:
    lines: set[int] = set()
    for statement in body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        lines.update(_node_lines(statement))
    return tuple(sorted(lines))


def callable_records(source: Path, repo_root: Path = REPO_ROOT) -> list[CallableRecord]:
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    records: list[CallableRecord] = []

    def visit(node: ast.AST, scope: list[str], in_class: bool = False) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body = list(node.body)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(getattr(body[0], "value", None), ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                body = body[1:]
            body_lines = _meaningful_body_lines(body)
            exclusion = None
            if not body_lines or all(
                isinstance(child, ast.Pass)
                or (
                    isinstance(child, ast.Expr)
                    and isinstance(getattr(child, "value", None), ast.Constant)
                    and child.value.value is Ellipsis
                )
                for child in body
            ):
                exclusion = "structurally_empty_or_stub"
            is_property = any(
                isinstance(decorator, ast.Name) and decorator.id == "property" for decorator in node.decorator_list
            )
            is_generator = any(isinstance(child, (ast.Yield, ast.YieldFrom)) for child in ast.walk(node))
            if in_class:
                kind = (
                    "property"
                    if is_property
                    else (
                        "generator_method"
                        if is_generator
                        else "async_method"
                        if isinstance(node, ast.AsyncFunctionDef)
                        else "method"
                    )
                )
            else:
                kind = (
                    "generator"
                    if is_generator
                    else "async_function"
                    if isinstance(node, ast.AsyncFunctionDef)
                    else "function"
                )
            records.append(
                CallableRecord(
                    _relative(source, repo_root),
                    ".".join(scope + [node.name]),
                    kind,
                    node.lineno,
                    body_lines,
                    exclusion,
                )
            )
            for child in node.body:
                visit(child, scope + [node.name], False)
            return
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                visit(child, scope + [node.name], True)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scope, in_class)

    visit(tree, [])
    return records


def canonical_report_path(path: str, repo_root: Path = REPO_ROOT) -> str:
    candidate = Path(path.replace("\\", "/"))
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(repo_root.resolve())
        except ValueError:
            return candidate.as_posix()
    return candidate.as_posix().removeprefix("./")


def _ratio(covered: int, total: int) -> float | None:
    return None if total == 0 else covered / total * 100


def _passes_ratio(covered: int, total: int, minimum: float, *, strict: bool = False) -> bool:
    if total == 0:
        return True
    ratio = Fraction(covered, total)
    threshold = Fraction(str(minimum)) / 100
    return ratio > threshold if strict else ratio >= threshold


def check_targets(
    report: dict,
    targets: list[str],
    minimum: float,
    repo_root: Path = REPO_ROOT,
    *,
    strict: bool = False,
) -> list[dict]:
    files = {canonical_report_path(path, repo_root): entry for path, entry in report.get("files", {}).items()}
    results = []
    for target in sorted(targets):
        owner = expected_test_file(target, repo_root)
        result = {"target": target, "owner": str(owner.relative_to(repo_root)), "status": "FAIL"}
        if not owner.is_file():
            result["error"] = "missing_test_owner"
            results.append(result)
            continue
        entry = files.get(canonical_report_path(target, repo_root))
        if entry is None:
            result["error"] = "missing_coverage_entry"
            results.append(result)
            continue
        summary = entry.get("summary", {})
        try:
            covered = int(summary["covered_lines"])
            statements = int(summary["num_statements"])
            covered_branches = int(summary["covered_branches"])
            branches = int(summary["num_branches"])
            if (
                min(covered, statements, covered_branches, branches) < 0
                or covered > statements
                or covered_branches > branches
            ):
                raise ValueError("coverage counts are outside valid bounds")
        except (KeyError, TypeError, ValueError) as error:
            result["error"] = f"malformed_summary:{error}"
            results.append(result)
            continue
        line_ok = _passes_ratio(covered, statements, minimum, strict=strict)
        branch_ok = branches == 0 or _passes_ratio(covered_branches, branches, minimum, strict=strict)
        source = repo_root / target
        try:
            records = callable_records(source, repo_root)
            executed_lines_value = entry.get("executed_lines")
            if not isinstance(executed_lines_value, list) or not all(
                isinstance(line, int) for line in executed_lines_value
            ):
                raise ValueError("executed_lines must be a list of integers")
            executed_lines = set(executed_lines_value)
            checkable = [record for record in records if record.exclusion_reason is None]
            covered_callables = [record for record in checkable if executed_lines.intersection(record.body_lines)]
            callable_pct = _ratio(len(covered_callables), len(checkable))
            uncovered_callables = [record for record in checkable if record not in covered_callables]
        except (OSError, SyntaxError, ValueError) as error:
            result["error"] = f"callable_analysis_failed:{error}"
            results.append(result)
            continue
        callable_ok = _passes_ratio(len(checkable) - len(uncovered_callables), len(checkable), minimum, strict=strict)
        result.update(
            {
                "line_pct": _ratio(covered, statements),
                "branch_pct": _ratio(covered_branches, branches),
                "branch_status": "not_applicable" if branches == 0 else "measured",
                "callable_pct": callable_pct,
                "callable_status": "PASS" if callable_ok else "FAIL",
                "uncovered_callables": [record.qualified_name for record in uncovered_callables],
                "status": "PASS" if line_ok and branch_ok and callable_ok else "FAIL",
            }
        )
        results.append(result)
    return results


def format_report(results: list[dict], minimum: float, *, strict: bool = False) -> str:
    comparison = ">" if strict else ">="
    lines = [f"Per-script coverage gate (line, branch, and callable threshold: {comparison} {minimum}%)", ""]
    for result in results:
        line = "missing" if result.get("line_pct") is None else f"{result['line_pct']:.2f}%"
        branch = (
            result.get("branch_status")
            if result.get("branch_status") == "not_applicable"
            else ("missing" if result.get("branch_pct") is None else f"{result['branch_pct']:.2f}%")
        )
        callable_coverage = "not_applicable" if result.get("callable_pct") is None else f"{result['callable_pct']:.2f}%"
        lines.append(
            f"{result['target']}: line={line} branch={branch} callable={callable_coverage} {result['status']}"
            + (f" ({result['error']})" if result.get("error") else "")
        )
    return "\n".join(lines) + "\n"


def run_coverage(coverage_data_file: Path) -> int:
    command = [
        sys.executable,
        "-m",
        "coverage",
        "run",
        "--branch",
        f"--data-file={coverage_data_file}",
        "-m",
        "pytest",
        "tests/unit",
        "-q",
    ]
    result = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True)
    if result.returncode:
        sys.stderr.write(result.stdout)
        sys.stderr.write(result.stderr)
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Dynamic per-script Conforma coverage gate")
    parser.add_argument("--min", type=float, default=DEFAULT_MIN_PCT)
    parser.add_argument("--scope-prefix")
    parser.add_argument("--discover-only", action="store_true")
    parser.add_argument("--strict", action="store_true", help="require coverage ratios to be above the threshold")
    args = parser.parse_args()
    targets, errors = discover_targets()
    if args.scope_prefix:
        prefix = args.scope_prefix.rstrip("/") + "/"
        targets = [path for path in targets if _relative(path).startswith(prefix)]
    if not targets:
        print("ERROR: discovery scope selected no targets", file=sys.stderr)
        return 1
    if errors:
        for error in errors:
            print(f"DISCOVERY_ERROR {error.source}:{error.line}: {error.expression}: {error.message}", file=sys.stderr)
        return 1
    if args.discover_only:
        print("\n".join(_relative(path) for path in targets))
        return 0
    temporary_root = REPO_ROOT / "tmp"
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=temporary_root) as directory:
        data_file = Path(directory) / ".coverage"
        if run_coverage(data_file):
            return 1
        report_path = Path(directory) / "coverage.json"
        result = subprocess.run(
            [sys.executable, "-m", "coverage", "json", f"--data-file={data_file}", "-o", str(report_path)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            print(result.stderr, file=sys.stderr, end="")
            return 1
        report = json.loads(report_path.read_text(encoding="utf-8"))
        results = check_targets(report, [_relative(path) for path in targets], args.min, strict=args.strict)
        print(format_report(results, args.min, strict=args.strict), end="")
        return 0 if all(result["status"] == "PASS" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
