"""Tests for scripts/release_dates.py."""

from __future__ import annotations

from unittest.mock import patch

import pytest

import release_dates as mod


_REMOTE_EOS_FIXTURE = {
    "supported": [
        {"version": "2.25", "support": {"end_of_support": "2027-04-26"}, "products": {"rhoai": {}}},
        {"version": "3.3", "support": {"end_of_support": "2026-10-05"}, "products": {"rhoai": {}}},
        {
            "version": "3.4",
            "support": {"end_of_support": "2026-08-12"},
            "products": {"rhoai": {"milestones": [{"type": "ga", "date": "2026-10-14"}, {"type": "ga_code_freeze", "date": "2026-08-01"}]}},
        },
        {
            "version": "3.5",
            "support": {"end_of_support": "2027-01-05"},
            "products": {"rhoai": {"milestones": [{"type": "ga", "date": "2026-11-14"}, {"type": "ga_code_freeze", "date": "2026-10-01"}]}},
        },
    ],
}


# ---------------------------------------------------------------------------
# get_eos_date
# ---------------------------------------------------------------------------


class TestGetEosDate:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_known_release_returns_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_eos_date("rhoai-3.4") == "2026-08-12"

    def test_known_release_2_25(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_eos_date("rhoai-2.25") == "2027-04-26"

    def test_known_release_3_3(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_eos_date("rhoai-3.3") == "2026-10-05"

    def test_unknown_release_returns_none(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_eos_date("rhoai-9.9") is None

    def test_empty_string_returns_none(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_eos_date("") is None

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            assert mod.get_eos_date("rhoai-3.4") is None


# ---------------------------------------------------------------------------
# get_eos_date_with_source
# ---------------------------------------------------------------------------


class TestGetEosDateWithSource:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_remote_source_returns_link(self):
        with patch.object(mod, "_get_eos_from_remote", return_value="2026-08-12"):
            date, source = mod.get_eos_date_with_source("rhoai-3.4")
        assert date == "2026-08-12"
        assert "rhai-release-data.yaml" in source
        assert source.startswith("[")

    def test_unknown_release_returns_none_and_empty_source(self):
        with patch.object(mod, "_get_eos_from_remote", return_value=None):
            date, source = mod.get_eos_date_with_source("rhoai-99.0")
        assert date is None
        assert source == ""

    def test_returns_none_when_remote_returns_none(self):
        with patch.object(mod, "_get_eos_from_remote", return_value=None):
            date, source = mod.get_eos_date_with_source("rhoai-3.4")
        assert date is None
        assert source == ""


# ---------------------------------------------------------------------------
# get_upcoming_release_date_with_source
# ---------------------------------------------------------------------------


class TestGetUpcomingReleaseDateWithSource:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_returns_date_and_link(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {
                        "version": "3.5",
                        "products": {
                            "rhoai": {
                                "milestones": [{"type": "ga", "date": "2026-08-20", "version": "3.5"}],
                            }
                        },
                    }
                ],
            },
        ):
            date, source = mod.get_upcoming_release_date_with_source("rhoai-3.5")
        assert date == "2026-08-20"
        assert "rhai-release-data.yaml" in source
        assert source.startswith("[")

    def test_returns_none_and_empty_source_when_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            date, source = mod.get_upcoming_release_date_with_source("rhoai-3.5")
        assert date is None
        assert source == ""

    def test_details_report_missing_release_data(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "could not fetch or parse rhai-release-data.yaml"

    def test_details_report_missing_milestone(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {"rhoai": {"milestones": [{"type": "ga_code_freeze", "date": "2026-08-01"}]}},
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no ga milestone was found for 3.5"


# ---------------------------------------------------------------------------
# _get_eos_from_remote
# ---------------------------------------------------------------------------


class TestGetEosFromRemote:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_returns_date_when_field_exists(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {"version": "3.5", "support": {"end_of_support": "2027-01-05"}, "products": {"rhoai": {}}},
                ],
            },
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") == "2027-01-05"

    def test_returns_none_when_field_missing(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {"version": "3.5", "support": {"phase": "maintenance"}, "products": {"rhoai": {}}},
                ],
            },
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") is None

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            assert mod._get_eos_from_remote("rhoai-3.5") is None

    def test_returns_none_when_version_not_found(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {"version": "3.4", "support": {"end_of_support": "2026-08-12"}, "products": {"rhoai": {}}},
                ],
            },
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") is None

    def test_ea_release_maps_to_base_version(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {"version": "3.5", "support": {"end_of_support": "2027-01-05"}, "products": {"rhoai": {}}},
                ],
            },
        ):
            assert mod._get_eos_from_remote("rhoai-3.5-ea.2") == "2027-01-05"


# ---------------------------------------------------------------------------
# get_effective_until
# ---------------------------------------------------------------------------


class TestGetEffectiveUntil:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_adds_7_day_buffer_to_eos(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.get_effective_until("rhoai-3.4")
        assert result == "2026-08-19T00:00:00Z"

    def test_returns_rfc3339_format(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.get_effective_until("rhoai-3.4")
        assert result is not None
        assert result.endswith("T00:00:00Z")

    def test_unknown_release_returns_none(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            assert mod.get_effective_until("rhoai-99.0") is None

    def test_buffer_applied_correctly_to_2_25(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.get_effective_until("rhoai-2.25")
        assert result == "2027-05-03T00:00:00Z"

    def test_buffer_applied_correctly_to_3_3(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.get_effective_until("rhoai-3.3")
        assert result == "2026-10-12T00:00:00Z"


# ---------------------------------------------------------------------------
# resolve_effective_until_dates
# ---------------------------------------------------------------------------


class TestResolveEffectiveUntilDates:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_known_version_returns_full_entry(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.resolve_effective_until_dates(["rhoai-3.4"])
        assert "rhoai-3.4" in result
        entry = result["rhoai-3.4"]
        assert entry["effectiveUntil"] == "2026-08-19T00:00:00Z"
        assert entry["source"] == "rhai-release-data"
        assert "buffer" in entry["note"]

    def test_unknown_version_returns_none_entry(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.resolve_effective_until_dates(["rhoai-99.0"])
        entry = result["rhoai-99.0"]
        assert entry["effectiveUntil"] is None
        assert entry["source"] == "unknown"
        assert "must provide" in entry["note"]

    def test_mixed_known_and_unknown(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.resolve_effective_until_dates(["rhoai-3.4", "rhoai-99.0"])
        assert result["rhoai-3.4"]["effectiveUntil"] is not None
        assert result["rhoai-99.0"]["effectiveUntil"] is None

    def test_empty_list(self):
        assert mod.resolve_effective_until_dates([]) == {}

    def test_multiple_known_versions(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.resolve_effective_until_dates(["rhoai-3.4", "rhoai-3.3", "rhoai-2.25"])
        for ver in ["rhoai-3.4", "rhoai-3.3", "rhoai-2.25"]:
            assert result[ver]["effectiveUntil"] is not None


# ---------------------------------------------------------------------------
# validate_effective_until_date
# ---------------------------------------------------------------------------


class TestValidateEffectiveUntilDate:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_correct_date_is_valid(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.validate_effective_until_date("rhoai-3.4", "2026-08-19T00:00:00Z")
        assert result["valid"] is True
        assert result["provided"] == "2026-08-19"
        assert result["expected"] == "2026-08-19"

    def test_wrong_date_is_invalid(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.validate_effective_until_date("rhoai-3.4", "2026-08-12T00:00:00Z")
        assert result["valid"] is False
        assert result["provided"] == "2026-08-12"
        assert result["expected"] == "2026-08-19"
        assert "Expected" in result["detail"]

    def test_unknown_version_is_valid_with_no_expected(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.validate_effective_until_date("rhoai-99.0", "2099-01-01T00:00:00Z")
        assert result["valid"] is True
        assert result["expected"] is None
        assert "cannot validate" in result["detail"]

    def test_date_only_format_accepted(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.validate_effective_until_date("rhoai-3.4", "2026-08-19")
        assert result["valid"] is True

    def test_empty_provided_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            result = mod.validate_effective_until_date("rhoai-3.4", "")
        assert result["valid"] is False
        assert result["provided"] == ""


# ---------------------------------------------------------------------------
# list_all
# ---------------------------------------------------------------------------


class TestListAll:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_returns_list_of_dicts(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            rows = mod.list_all()
        assert isinstance(rows, list)
        assert len(rows) > 0

    def test_each_row_has_required_fields(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            for row in mod.list_all():
                assert "release" in row
                assert "end_of_support" in row
                assert "effective_until" in row
                assert "source" in row

    def test_rhoai_3_4_present(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            releases = [r["release"] for r in mod.list_all()]
        assert "rhoai-3.4" in releases

    def test_effective_until_has_buffer(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            row = next(r for r in mod.list_all() if r["release"] == "rhoai-3.4")
        assert row["end_of_support"] == "2026-08-12"
        assert row["effective_until"] == "2026-08-19T00:00:00Z"

    def test_source_is_rhai_release_data(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            for row in mod.list_all():
                assert row["source"] == "rhai-release-data"

    def test_returns_empty_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            assert mod.list_all() == []


# ---------------------------------------------------------------------------
# format_version_label
# ---------------------------------------------------------------------------


class TestFormatVersionLabel:
    def test_ga_release(self):
        assert mod.format_version_label("rhoai-3.4") == "RHOAI 3.4"

    def test_ea_release(self):
        assert mod.format_version_label("rhoai-3.5-ea.2") == "RHOAI 3.5 EA2"

    def test_double_digit_minor(self):
        assert mod.format_version_label("rhoai-2.25") == "RHOAI 2.25"

    def test_ea1(self):
        assert mod.format_version_label("rhoai-3.5-ea.1") == "RHOAI 3.5 EA1"


class TestProductPagesUrl:
    def test_constant_is_set(self):
        assert mod.PRODUCT_PAGES_URL == "https://productpages.redhat.com/"


class TestSourceLinksAreUrls:
    """Source links rendered in user-facing output must be proper URLs."""

    def test_release_data_link_is_github_url(self):
        assert "https://github.com/" in mod.RELEASE_DATA_LINK
        assert "rhai-release-data.yaml" in mod.RELEASE_DATA_LINK

    def test_release_data_link_is_markdown_link(self):
        assert mod.RELEASE_DATA_LINK.startswith("[")
        assert "](https://" in mod.RELEASE_DATA_LINK

    def test_eos_source_contains_url_when_found(self):
        with patch.object(mod, "_get_eos_from_remote", return_value="2026-08-12"):
            _, source = mod.get_eos_date_with_source("rhoai-3.4")
        assert "https://" in source

    def test_eos_source_empty_when_not_found(self):
        with patch.object(mod, "_get_eos_from_remote", return_value=None):
            _, source = mod.get_eos_date_with_source("rhoai-3.4")
        assert source == ""


# ---------------------------------------------------------------------------
# _release_to_base_version
# ---------------------------------------------------------------------------


class TestReleaseToBaseVersion:
    def test_ga_release(self):
        assert mod._release_to_base_version("rhoai-3.5") == "3.5"

    def test_ea_release(self):
        assert mod._release_to_base_version("rhoai-3.5-ea.2") == "3.5"

    def test_ea1_release(self):
        assert mod._release_to_base_version("rhoai-3.5-ea.1") == "3.5"

    def test_double_digit_minor(self):
        assert mod._release_to_base_version("rhoai-2.25") == "2.25"

    def test_no_prefix(self):
        assert mod._release_to_base_version("3.5") == "3.5"


# ---------------------------------------------------------------------------
# get_upcoming_release_date
# ---------------------------------------------------------------------------

_SAMPLE_RELEASE_DATA_YAML = """\
supported:
  - version: "3.5"
    products:
      rhoai:
        upcoming_release:
          date: "2026-08-15"
  - version: "3.4"
    products:
      rhoai:
        upcoming_release:
          date: "2026-07-01"
"""


class TestReleaseMilestoneType:
    def test_ga_release(self):
        assert mod._release_to_milestone_type("rhoai-3.5") == "ga"

    def test_ea1_release(self):
        assert mod._release_to_milestone_type("rhoai-3.5-ea.1") == "ea1"

    def test_ea2_release(self):
        assert mod._release_to_milestone_type("rhoai-3.5-ea.2") == "ea2"

    def test_bare_version(self):
        assert mod._release_to_milestone_type("3.5") == "ga"

    def test_bare_ea(self):
        assert mod._release_to_milestone_type("3.5-ea.1") == "ea1"


_RHOAI_MILESTONES_FIXTURE = {
    "supported": [
        {
            "version": "3.5",
            "products": {
                "rhoai": {
                    "milestones": [
                        {"type": "ea1", "date": "2026-06-15", "version": "3.5"},
                        {"type": "ea2", "date": "2026-07-16", "version": "3.5"},
                        {"type": "ga", "date": "2026-08-20", "version": "3.5"},
                        {"type": "ga_code_freeze", "date": "2026-07-24", "version": "3.5"},
                    ],
                }
            },
        }
    ],
}

_RHOAI_36_MILESTONES_FIXTURE = {
    "supported": [
        {
            "version": "3.6",
            "products": {
                "rhoai": {
                    "milestones": [
                        {"type": "ea1", "date": "2026-09-01", "version": "3.6"},
                        {"type": "ea2", "date": "2026-10-01", "version": "3.6"},
                        {"type": "ga", "date": "2026-11-01", "version": "3.6"},
                        {"type": "ea1_code_freeze", "date": "2026-08-15", "version": "3.6"},
                        {"type": "ea2_code_freeze", "date": "2026-09-15", "version": "3.6"},
                        {"type": "ga_code_freeze", "date": "2026-10-15", "version": "3.6"},
                    ],
                }
            },
        }
    ],
}

_RHOAI_OLD_MILESTONES_FIXTURE = {
    "supported": [
        {
            "version": "3.3",
            "products": {
                "rhoai": {
                    "milestones": [
                        {"type": "ga", "date": "2026-04-01", "version": "3.3"},
                        {"type": "code_freeze", "date": "2026-03-15", "version": "3.3"},
                    ],
                }
            },
        }
    ],
}


class TestGetUpcomingReleaseDate:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_ga_query_returns_ga_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-3.5") == "2026-08-20"

    def test_ea2_query_returns_ea2_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-3.5-ea.2") == "2026-07-16"

    def test_ea1_query_returns_ea1_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-3.5-ea.1") == "2026-06-15"

    def test_returns_none_when_version_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-9.9") is None

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_no_milestones(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {"version": "3.5", "products": {"rhoai": {}}},
                ],
            },
        ):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_milestone_type_not_found(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={
                "supported": [
                    {
                        "version": "3.5",
                        "products": {
                            "rhoai": {
                                "milestones": [{"type": "ea1", "date": "2026-06-15", "version": "3.5"}],
                            }
                        },
                    }
                ],
            },
        ):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_supported_list_empty(self):
        with patch.object(mod, "_fetch_release_data", return_value={"supported": []}):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_data_has_no_supported_key(self):
        with patch.object(mod, "_fetch_release_data", return_value={"other": "stuff"}):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None


class TestGetCodeFreezeDate:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_ga_query_returns_ga_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.5") == "2026-07-24"

    def test_ea1_query_returns_ea1_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_36_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.6-ea.1") == "2026-08-15"

    def test_ea2_query_returns_ea2_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_36_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.6-ea.2") == "2026-09-15"

    def test_ga_fallback_to_generic_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_OLD_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.3") == "2026-03-15"

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            assert mod.get_code_freeze_date("rhoai-3.5") is None

    def test_returns_none_when_version_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-9.9") is None

    def test_returns_none_when_milestone_absent(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {
                        "rhoai": {
                            "milestones": [{"type": "ga", "date": "2026-08-20", "version": "3.5"}],
                        }
                    },
                }
            ],
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_code_freeze_date("rhoai-3.5") is None

    def test_ea_no_fallback_to_generic_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_OLD_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.3-ea.1") is None


class TestGetCodeFreezeDateWithSource:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_returns_date_and_link(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            date, source = mod.get_code_freeze_date_with_source("rhoai-3.5")
        assert date == "2026-07-24"
        assert "rhai-release-data.yaml" in source
        assert source.startswith("[")

    def test_returns_none_and_empty_source_when_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            date, source = mod.get_code_freeze_date_with_source("rhoai-3.5")
        assert date is None
        assert source == ""

    def test_details_include_reason_when_milestone_is_missing(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {"rhoai": {"milestones": [{"type": "ga", "date": "2026-10-14"}]}},
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no ga_code_freeze milestone was found for 3.5"

    def test_details_include_source_when_date_is_known(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date == "2026-07-24"
        assert "rhai-release-data.yaml" in source
        assert reason == ""

    def test_details_handle_malformed_entries_and_generic_ga_milestone(self):
        fixture = {
            "supported": [
                None,
                {
                    "version": "3.5",
                    "products": {
                        "rhoai": {
                            "milestones": [None, {"type": "code_freeze", "date": "2026-07-01"}],
                        }
                    },
                },
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date == "2026-07-01"
        assert "rhai-release-data.yaml" in source
        assert reason == ""

    def test_details_report_missing_product_metadata(self):
        fixture = {"supported": [{"version": "3.5"}]}
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "RHOAI release data has no product metadata for 3.5"

    def test_upcoming_details_handle_malformed_milestones_and_missing_product(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {"rhoai": {"milestones": [None, {"type": "ga_code_freeze"}]}},
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no ga milestone was found for 3.5"

        with patch.object(mod, "_fetch_release_data", return_value={"supported": [{"version": "3.5"}]}):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "RHOAI release data has no product metadata for 3.5"


class TestFetchReleaseData:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_caches_result(self):
        mock_result = {"content": _SAMPLE_RELEASE_DATA_YAML, "sha": "abc"}
        with patch("github_ops.get_file", return_value=mock_result) as mock_get:
            first = mod._fetch_release_data()
            second = mod._fetch_release_data()
        mock_get.assert_called_once()
        assert first is second

    def test_github_error_returns_none(self):
        with patch("github_ops.get_file", return_value={"error": "auth failed"}):
            assert mod._fetch_release_data() is None

    def test_github_ops_not_importable_returns_none(self):
        import builtins

        original_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name == "github_ops":
                raise ImportError("no module")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=mock_import):
            assert mod._fetch_release_data() is None

    def test_malformed_yaml_returns_none(self):
        with patch("github_ops.get_file", return_value={"content": ":::bad yaml:::{{", "sha": "abc"}):
            result = mod._fetch_release_data()
            assert result is None or not isinstance(result, dict) or result == {}

    def test_import_without_yaml_dependency_sets_yaml_to_none(self):
        import builtins
        import importlib

        original_import = builtins.__import__

        def reject_yaml(name, *args, **kwargs):
            if name == "yaml":
                raise ImportError("yaml unavailable")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=reject_yaml):
            importlib.reload(mod)
        try:
            assert mod._yaml is None
        finally:
            importlib.reload(mod)

    def test_yaml_unavailable_returns_none(self, capsys):
        with patch.object(mod, "_yaml", None):
            assert mod._fetch_release_data() is None
        assert "PyYAML not available" in capsys.readouterr().err

    def test_yaml_mapping_is_not_a_dict_returns_none(self):
        fake_yaml = type("FakeYaml", (), {"safe_load": staticmethod(lambda content: [content])})
        with (
            patch.object(mod, "_yaml", fake_yaml),
            patch("github_ops.get_file", return_value={"content": "items", "sha": "abc"}),
        ):
            assert mod._fetch_release_data() is None

    def test_yaml_parser_exception_returns_none(self, capsys):
        def fail(_content):
            raise ValueError("invalid")

        fake_yaml = type("FakeYaml", (), {"safe_load": staticmethod(fail)})
        with (
            patch.object(mod, "_yaml", fake_yaml),
            patch("github_ops.get_file", return_value={"content": "invalid", "sha": "abc"}),
        ):
            assert mod._fetch_release_data() is None
        assert "Failed to parse rhai-release-data.yaml" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# list_all includes upcoming_release_date
# ---------------------------------------------------------------------------


class TestListAllUpcomingReleaseDate:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_each_row_has_upcoming_release_date_field(self):
        with (
            patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE),
            patch.object(mod, "get_upcoming_release_date", return_value=None),
        ):
            for row in mod.list_all():
                assert "upcoming_release_date" in row


class TestMalformedReleaseDataEntries:
    def test_upcoming_release_skips_non_mapping_and_missing_product(self):
        fixture = {
            "supported": [
                None,
                {"version": "3.5"},
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_upcoming_release_skips_non_mapping_milestone_and_missing_date(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {
                        "rhoai": {
                            "milestones": [None, {"type": "ga"}, {"type": "ga", "date": "2026-08-20"}],
                        }
                    },
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_upcoming_release_date("rhoai-3.5") == "2026-08-20"

    def test_eos_skips_non_mapping_entry(self):
        fixture = {"supported": [None, {"version": "3.5", "support": {"end_of_support": "2027-01-05"}}]}
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod._get_eos_from_remote("rhoai-3.5") == "2027-01-05"

    def test_code_freeze_skips_non_mapping_milestone_and_missing_date(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {
                        "rhoai": {
                            "milestones": [None, {"type": "ga_code_freeze"}, {"type": "ga_code_freeze", "date": "2026-07-24"}],
                        }
                    },
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_code_freeze_date("rhoai-3.5") == "2026-07-24"

    def test_ga_generic_code_freeze_without_date_is_not_selected(self):
        fixture = {
            "supported": [
                {
                    "version": "3.5",
                    "products": {"rhoai": {"milestones": [{"type": "code_freeze"}]}},
                }
            ]
        }
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_code_freeze_date("rhoai-3.5") is None

    def test_list_all_skips_non_mapping_and_versionless_entries(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value={"supported": [None, {}, {"version": ""}]},
        ):
            assert mod.list_all() == []


class TestMain:
    def test_list_mode_prints_json_and_returns_zero(self, monkeypatch, capsys):
        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--list"])
        with patch.object(mod, "list_all", return_value=[{"release": "rhoai-3.5"}]):
            assert mod.main() == 0
        assert '"release": "rhoai-3.5"' in capsys.readouterr().out

    def test_unknown_release_prints_json_and_returns_one(self, monkeypatch, capsys):
        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--release", "rhoai-9.9"])
        with patch.object(mod, "get_eos_date", return_value=None):
            assert mod.main() == 1
        assert '"end_of_support": null' in capsys.readouterr().out

    def test_known_release_prints_json_and_returns_zero(self, monkeypatch, capsys):
        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--release", "rhoai-3.5"])
        with (
            patch.object(mod, "get_eos_date", return_value="2027-01-05"),
            patch.object(mod, "get_effective_until", return_value="2027-01-12T00:00:00Z"),
            patch.object(mod, "get_upcoming_release_date", return_value="2026-11-14"),
        ):
            assert mod.main() == 0
        output = capsys.readouterr().out
        assert '"end_of_support": "2027-01-05"' in output
        assert '"upcoming_release_date": "2026-11-14"' in output

    def test_module_entrypoint_executes_main(self, monkeypatch, capsys):
        import runpy

        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--release", "rhoai-3.5"])
        with patch(
            "github_ops.get_file",
            return_value={
                "content": "supported:\n  - version: '3.5'\n    support:\n      end_of_support: '2027-01-05'\n",
                "sha": "abc",
            },
        ):
            with pytest.raises(SystemExit) as exc_info:
                runpy.run_path("scripts/release_dates.py", run_name="__main__")
        assert exc_info.value.code == 0
        assert '"release": "rhoai-3.5"' in capsys.readouterr().out


# ---------------------------------------------------------------------------
# resolve_release_context integration: end_of_support in output
# ---------------------------------------------------------------------------


class TestResolveReleaseContextEos:
    """Verify that resolve_release_context passes EOS date through."""

    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_resolved_result_includes_end_of_support(self, monkeypatch):
        import resolve_release_context as ctx

        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster-01.abc.xyz")
        monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

        with (
            patch.object(ctx, "list_version_dirs", return_value=["v3.4"]),
            patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE),
            patch.object(ctx.conforma_jira_ops, "resolve_target_version", return_value="3.4 GA RELEASE"),
        ):
            result = ctx.resolve("rhoai-3.4")

        assert result["status"] == "resolved"
        assert result["end_of_support"] == "2026-08-12"

    def test_confirmation_display_contains_end_of_support(self, monkeypatch):
        import resolve_release_context as ctx

        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster-01.abc.xyz")
        monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

        with (
            patch.object(ctx, "list_version_dirs", return_value=["v3.4"]),
            patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE),
            patch.object(ctx.conforma_jira_ops, "resolve_target_version", return_value="3.4 GA RELEASE"),
        ):
            result = ctx.resolve("rhoai-3.4")

        assert "End of Support (RHOAI 3.4)" in result["confirmation_display"]
        assert "2026-08-12" in result["confirmation_display"]
        assert "[rhai-release-data.yaml]" in result["confirmation_display"]
        assert "Product Pages" in result["confirmation_display"]

    def test_unknown_release_shows_unknown_in_display(self, monkeypatch):
        import resolve_release_context as ctx

        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "test-cluster-01.abc.xyz")
        monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

        with (
            patch.object(ctx, "list_version_dirs", return_value=["v9.9"]),
            patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE),
            patch.object(ctx.conforma_jira_ops, "resolve_target_version", return_value="9.9 GA RELEASE"),
        ):
            result = ctx.resolve("9.9")

        assert result["status"] == "error"
        assert "Upcoming release date is required" in result["confirmation_display"]
