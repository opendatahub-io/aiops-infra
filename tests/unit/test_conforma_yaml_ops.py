from __future__ import annotations

import yaml

import conforma_yaml_ops


class _HttpLikeString(str):
    def __contains__(self, item):
        return False


def test_needs_quoting_covers_yaml_sensitive_values():
    for value in (
        "2026-09-29",
        "name: value",
        "http://example.com",
        "https://example.com",
        "ftp://example.com",
        "#comment",
        "true",
    ):
        assert conforma_yaml_ops.needs_quoting(value)

    assert not conforma_yaml_ops.needs_quoting("")
    assert not conforma_yaml_ops.needs_quoting("plain text")


def test_needs_quoting_handles_http_prefix_after_colon_check():
    assert conforma_yaml_ops.needs_quoting(_HttpLikeString("http://example.com"))


def test_quote_strings_recursively_quotes_keys_values_and_nested_lists():
    result = conforma_yaml_ops.quote_strings_recursively(
        {
            "date: value": "2026-09-29",
            "items": ["https://example.com", 7, {"enabled": "false"}],
        }
    )

    assert isinstance(next(iter(result)), conforma_yaml_ops.QuotedStr)
    assert isinstance(result["date: value"], conforma_yaml_ops.QuotedStr)
    assert isinstance(result["items"][0], conforma_yaml_ops.QuotedStr)
    assert result["items"][1] == 7
    assert isinstance(result["items"][2]["enabled"], conforma_yaml_ops.QuotedStr)


def test_safe_yaml_dump_adds_header_and_preserves_explicit_quotes():
    dumped = conforma_yaml_ops.safe_yaml_dump(
        {"date": "2026-09-29", "plain": "value"},
        comment_header="# generated",
    )

    assert dumped.startswith("# generated\n\n")
    assert 'date: "2026-09-29"' in dumped
    assert yaml.safe_load(dumped.split("\n\n", 1)[1]) == {
        "date": "2026-09-29",
        "plain": "value",
    }


def test_safe_yaml_dump_without_header_returns_yaml_body_only():
    dumped = conforma_yaml_ops.safe_yaml_dump({"plain": "value"})

    assert dumped == "plain: value\n"
