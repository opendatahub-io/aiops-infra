"""Wrapper-owned Python dispatcher with runtime-permission marker handling."""

from __future__ import annotations

import argparse
import os
import runpy
import sys
import traceback
from pathlib import Path
from typing import Sequence

from conforma_runtime_failure import command_sha256, is_runtime_permission_error, marker


def canonical_argv(target: Path | str, arguments: Sequence[str]) -> list[str]:
    """Return strict-resolved target path and unchanged arguments for auditing."""
    resolved_target = Path(target).resolve(strict=True)
    if not resolved_target.is_file():
        raise FileNotFoundError(f"Script not found: {resolved_target}")
    return [str(resolved_target), *arguments]


def _system_exit_code(error: SystemExit) -> int:
    if error.code is None:
        return 0
    if isinstance(error.code, int):
        return error.code
    print(error.code, file=sys.stderr)
    return 1


def launch(target: Path | str, arguments: Sequence[str]) -> int:
    """Run *target* as ``__main__``, marking only uncaught EACCES/EROFS errors."""
    argv = canonical_argv(target, arguments)
    previous_argv = sys.argv
    previous_path = list(sys.path)
    previous_digest = os.environ.get("CONFORMA_PARENT_COMMAND_SHA256")
    digest = command_sha256(argv)
    try:
        os.environ["CONFORMA_PARENT_COMMAND_SHA256"] = digest
        sys.argv = argv
        sys.path.insert(0, str(Path(argv[0]).parent))
        runpy.run_path(argv[0], run_name="__main__")
        return 0
    except SystemExit as error:
        return _system_exit_code(error)
    except OSError as error:
        if not is_runtime_permission_error(error):
            raise
        traceback.print_exc()
        print(marker("launcher", error.errno, digest), file=sys.stderr)
        return 1
    finally:
        sys.argv = previous_argv
        sys.path[:] = previous_path
        if previous_digest is None:
            os.environ.pop("CONFORMA_PARENT_COMMAND_SHA256", None)
        else:
            os.environ["CONFORMA_PARENT_COMMAND_SHA256"] = previous_digest


def main(argv: Sequence[str] | None = None) -> int:
    """Run the parser used exclusively by ``conforma_run.sh``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="Strict-resolved target script path")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    parsed = parser.parse_args(argv)
    return launch(parsed.target, parsed.arguments)


if __name__ == "__main__":
    raise SystemExit(main())
