"""Repository reference checks for the generic Conforma output presenter."""

from __future__ import annotations

from pathlib import Path


REPOSITORY_ROOT = Path(__file__).parents[2]
SCAN_DIRECTORIES = ("scripts", "skills", "tests", "docs", ".claude")
TEXT_SUFFIXES = {".md", ".py", ".sh", ".yaml", ".yml"}


def test_removed_presenter_name_has_no_active_references():
    removed_name = "present_conforma_" + "report"
    matches: list[str] = []

    for directory_name in SCAN_DIRECTORIES:
        directory = REPOSITORY_ROOT / directory_name
        if not directory.exists():
            continue
        for path in directory.rglob("*"):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES or path == Path(__file__):
                continue
            if removed_name in path.read_text(encoding="utf-8"):
                matches.append(str(path.relative_to(REPOSITORY_ROOT)))

    assert matches == [], "Removed presenter references remain: " + ", ".join(sorted(matches))
