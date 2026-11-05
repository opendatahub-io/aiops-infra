"""Tests for the repository pre-commit hook."""

from pathlib import Path


_HOOK_PATH = Path(__file__).resolve().parents[2] / ".githooks" / "pre-commit"


def test_hook_clears_git_environment_before_running_checks():
    hook = _HOOK_PATH.read_text(encoding="utf-8")
    unset_line = hook.index("unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR")
    test_suite_line = hook.index("python3 -m pytest")

    assert unset_line < test_suite_line
