"""Install the Conforma wrapper before any wrapper-mediated command can run."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Sequence


def repository_root() -> Path:
    """Resolve this repository from this script's own fixed location."""
    return Path(__file__).resolve().parent.parent


def _bootstrap_digest(arguments: Sequence[str]) -> str:
    from conforma_runtime_failure import command_sha256

    return command_sha256([str(Path(__file__).resolve()), *arguments])


def install_wrapper(root: Path) -> bool:
    """Delay the non-stdlib import until the guarded bootstrap execution."""
    import conforma_context_ops

    return conforma_context_ops.install_wrapper(root)


def main(arguments: Sequence[str] | None = None) -> int:
    """Install or refresh the wrapper, marking only EACCES/EROFS failures."""
    arguments = list(sys.argv[1:] if arguments is None else arguments)
    try:
        root = repository_root()
        install_wrapper(root)
        return 0
    except OSError as error:
        from conforma_runtime_failure import is_runtime_permission_error, marker

        if not is_runtime_permission_error(error):
            raise
        traceback.print_exc()
        print(marker("bootstrap", error.errno, _bootstrap_digest(arguments)), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
