from __future__ import annotations

from datetime import timezone

import date_ops


def test_parse_date_accepts_supported_formats_and_whitespace():
    for value in (
        "2026-09-29T11:12:13Z",
        "2026-09-29T11:12:13",
        "2026-09-29",
        " 2026-09-29 ",
    ):
        result = date_ops.parse_date(value)
        assert result is not None
        assert result.tzinfo is timezone.utc


def test_parse_date_returns_none_for_empty_and_invalid_values():
    assert date_ops.parse_date("") is None
    assert date_ops.parse_date("not-a-date") is None
    assert date_ops.parse_date("2026-09-29T11:12:13+01:00") is None
