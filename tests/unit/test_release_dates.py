"""Tests for scripts/release_dates.py."""

from __future__ import annotations

from datetime import date, datetime
from unittest.mock import patch

import pytest

import release_dates as mod


def _release_record_fixture(
    release_id: str,
    *,
    product: str = "rhoai",
    supported: bool = True,
    support_starts: str | None = None,
    support_ends: str | None = None,
    milestones: list[dict] | None = None,
) -> dict:
    return {
        "release_id": release_id,
        "product": product,
        "supported": supported,
        "support_starts": support_starts,
        "support_ends": support_ends,
        "milestones": milestones or [],
    }


def _release_data_fixture(*records: dict) -> dict:
    return {"releases": list(records)}


_REMOTE_EOS_FIXTURE = _release_data_fixture(
    _release_record_fixture("rhoai-2.25", support_ends="2027-04-26"),
    _release_record_fixture("rhoai-3.3", support_ends="2026-10-05"),
    _release_record_fixture(
        "rhoai-3.4",
        support_starts="2025-10-14",
        support_ends="2026-08-12",
        milestones=[
            {"type": "release", "version": "3.4", "date_start": "2026-10-14", "upcoming": True},
            {"type": "code_freeze", "version": "3.4", "date_start": "2026-08-01", "upcoming": False},
        ],
    ),
    _release_record_fixture(
        "rhoai-3.5",
        support_starts="2026-01-05",
        support_ends="2027-01-05",
        milestones=[
            {"type": "release", "version": "3.5", "date_start": "2026-11-14", "upcoming": True},
            {"type": "code_freeze", "version": "3.5", "date_start": "2026-10-01", "upcoming": False},
        ],
    ),
)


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
            with pytest.raises(mod.ReleaseDataError):
                mod.get_eos_date("rhoai-3.4")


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
            return_value=_release_data_fixture(
                _release_record_fixture(
                    "rhoai-3.5",
                    milestones=[{"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True}],
                )
            ),
        ):
            date, source = mod.get_upcoming_release_date_with_source("rhoai-3.5")
        assert date == "2026-08-20"
        assert "rhai-release-data.yaml" in source
        assert source.startswith("[")

    def test_returns_none_and_empty_source_when_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod.get_upcoming_release_date_with_source("rhoai-3.5")

    def test_details_report_missing_release_data(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod.get_upcoming_release_date_with_details("rhoai-3.5")

    def test_details_report_missing_milestone(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.5",
                milestones=[{"type": "code_freeze", "date_start": "2026-08-01", "version": "3.5"}],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no upcoming release milestone was found for 3.5"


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
            return_value=_release_data_fixture(_release_record_fixture("rhoai-3.5", support_ends="2027-01-05")),
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") == "2027-01-05"

    def test_returns_none_when_field_missing(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value=_release_data_fixture(_release_record_fixture("rhoai-3.5")),
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") is None

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod._get_eos_from_remote("rhoai-3.5")

    def test_returns_none_when_version_not_found(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value=_release_data_fixture(_release_record_fixture("rhoai-3.4", support_ends="2026-08-12")),
        ):
            assert mod._get_eos_from_remote("rhoai-3.5") is None

    def test_ea_release_maps_to_base_version(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value=_release_data_fixture(_release_record_fixture("rhoai-3.5", support_ends="2027-01-05")),
        ):
            assert mod._get_eos_from_remote("rhoai-3.5-ea.2") == "2027-01-05"

    def test_ea_record_without_support_end_uses_ga_support_end(self):
        fixture = _release_data_fixture(
            _release_record_fixture("rhoai-3.5-ea2"),
            _release_record_fixture("rhoai-3.5", support_ends="2027-01-05"),
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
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
                assert "release_id" in row
                assert "support_starts" in row
                assert "support_ends" in row
                assert "effective_until" in row
                assert "code_freeze_date" in row
                assert "upcoming_release_date" in row
                assert "source" in row

    def test_rhoai_3_4_present(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            releases = [r["release_id"] for r in mod.list_all()]
        assert "rhoai-3.4" in releases

    def test_effective_until_has_buffer(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            row = next(r for r in mod.list_all() if r["release_id"] == "rhoai-3.4")
        assert row["support_starts"] == "2025-10-14"
        assert row["support_ends"] == "2026-08-12"
        assert row["effective_until"] == "2026-08-19T00:00:00Z"
        assert row["code_freeze_date"] == "2026-08-01"
        assert row["upcoming_release_date"] == "2026-10-14"

    def test_source_is_rhai_release_data(self):
        with patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE):
            for row in mod.list_all():
                assert row["source"] == "rhai-release-data"

    def test_returns_empty_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod.list_all()

    def test_skips_record_that_cannot_be_reloaded(self):
        with (
            patch.object(mod, "_fetch_release_data", return_value=_REMOTE_EOS_FIXTURE),
            patch.object(mod, "_release_record", return_value=None),
        ):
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

    def test_source_ea_release_id(self):
        assert mod._release_to_base_version("rhoai-3.7-ea1") == "3.7"

    def test_double_digit_minor(self):
        assert mod._release_to_base_version("rhoai-2.25") == "2.25"

    def test_no_prefix(self):
        assert mod._release_to_base_version("3.5") == "3.5"


# ---------------------------------------------------------------------------
# Current rhai-release-data.yaml schema
# ---------------------------------------------------------------------------


_CURRENT_RELEASE_DATA_FIXTURE = {
    "releases": [
        {
            "release_id": "rhoai-3.6",
            "product": "rhoai",
            "supported": True,
            "support_starts": "2026-10-01",
            "support_ends": "2027-10-01",
            "milestones": [
                {
                    "type": "code_freeze",
                    "version": "3.6",
                    "date_start": "2026-09-15",
                    "upcoming": False,
                },
                {
                    "type": "release",
                    "version": "3.6",
                    "date_start": "2027-01-20",
                    "upcoming": True,
                },
                {
                    "type": "release",
                    "version": "3.6.1",
                    "date_start": "2027-01-10",
                    "upcoming": True,
                },
            ],
        },
        {
            "release_id": "rhoai-3.5",
            "product": "rhoai",
            "supported": False,
            "support_starts": "2025-10-01",
            "support_ends": "2026-10-01",
            "milestones": [],
        },
        {
            "release_id": "other-product-3.6",
            "product": "other-product",
            "supported": True,
            "support_starts": "2026-10-01",
            "support_ends": "2027-10-01",
            "milestones": [],
        },
    ],
}


class TestCurrentReleaseDataSchema:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        mod._release_data_cache = None
        yield
        mod._release_data_cache = None

    def test_lists_only_supported_releases_for_requested_product(self):
        with patch.object(mod, "_fetch_release_data", return_value=_CURRENT_RELEASE_DATA_FIXTURE):
            assert mod.list_supported_releases(product="rhoai") == ["rhoai-3.6"]

    def test_reads_top_level_support_end_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_CURRENT_RELEASE_DATA_FIXTURE):
            assert mod.get_eos_date("rhoai-3.6") == "2027-10-01"

    def test_uses_exact_milestone_version_and_date_start(self):
        with patch.object(mod, "_fetch_release_data", return_value=_CURRENT_RELEASE_DATA_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-3.6") == "2027-01-20"
            assert mod.get_code_freeze_date("rhoai-3.6") == "2026-09-15"

    def test_uses_earliest_upcoming_date_for_exact_version(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.6",
                milestones=[
                    {"type": "release", "version": "3.6", "date_start": "2027-02-01", "upcoming": True},
                    {"type": "release", "version": "3.6", "date_start": "2027-01-20", "upcoming": True},
                ],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_upcoming_release_date("rhoai-3.6") == "2027-01-20"

    def test_lists_supported_early_access_release_with_its_own_dates(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.7-ea1",
                milestones=[
                    {"type": "ea1_code_freeze", "version": "3.7", "date_start": "2026-12-09", "upcoming": True},
                    {"type": "ea1_release", "version": "3.7", "date_start": "2027-01-20", "upcoming": True},
                ],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            rows = mod.list_all()

        assert rows == [
            {
                "release_id": "rhoai-3.7-ea1",
                "support_starts": None,
                "support_ends": None,
                "effective_until": None,
                "code_freeze_date": "2026-12-09",
                "upcoming_release_date": "2027-01-20",
                "source": "rhai-release-data",
            }
        ]

    def test_uses_early_access_milestone_types_for_exact_record(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.7-ea1",
                milestones=[
                    {"type": "ea1_code_freeze", "version": "3.7", "date_start": "2026-12-09", "upcoming": True},
                    {"type": "ea1_release", "version": "3.7", "date_start": "2027-01-20", "upcoming": True},
                ],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_code_freeze_date("rhoai-3.7-ea.1") == "2026-12-09"
            assert mod.get_upcoming_release_date("rhoai-3.7-ea.1") == "2027-01-20"


# ---------------------------------------------------------------------------
# get_upcoming_release_date
# ---------------------------------------------------------------------------

_SAMPLE_RELEASE_DATA_YAML = """\
releases:
  - release_id: rhoai-3.5
    product: rhoai
    supported: true
    support_ends: 2027-01-05
    milestones:
      - type: release
        version: "3.5"
        date_start: 2026-08-15
        upcoming: true
  - release_id: rhoai-3.4
    product: rhoai
    supported: false
    support_ends: 2026-08-12
"""


_RHOAI_MILESTONES_FIXTURE = _release_data_fixture(
    _release_record_fixture(
        "rhoai-3.5",
        milestones=[
            {"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True},
            {"type": "code_freeze", "date_start": "2026-07-24", "version": "3.5", "upcoming": False},
        ],
    )
)

_RHOAI_36_MILESTONES_FIXTURE = _release_data_fixture(
    _release_record_fixture(
        "rhoai-3.6",
        milestones=[
            {"type": "release", "date_start": "2026-11-01", "version": "3.6", "upcoming": True},
            {"type": "release", "date_start": "2026-10-20", "version": "3.6.1", "upcoming": True},
            {"type": "code_freeze", "date_start": "2026-10-15", "version": "3.6", "upcoming": False},
        ],
    )
)

_RHOAI_OLD_MILESTONES_FIXTURE = _release_data_fixture(
    _release_record_fixture(
        "rhoai-3.3",
        milestones=[
            {"type": "release", "date_start": "2026-04-01", "version": "3.3", "upcoming": True},
            {"type": "code_freeze", "date_start": "2026-03-15", "version": "3.3", "upcoming": False},
        ],
    )
)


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
            assert mod.get_upcoming_release_date("rhoai-3.5-ea.2") == "2026-08-20"

    def test_ea1_query_returns_ea1_date(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-3.5-ea.1") == "2026-08-20"

    def test_returns_none_when_version_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_upcoming_release_date("rhoai-9.9") is None

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod.get_upcoming_release_date("rhoai-3.5")

    def test_returns_none_when_no_milestones(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value=_release_data_fixture(_release_record_fixture("rhoai-3.5")),
        ):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_milestone_has_no_date(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.5",
                milestones=[{"type": "release", "version": "3.5", "date_start": None, "upcoming": True}],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_milestone_type_not_found(self):
        with patch.object(
            mod,
            "_fetch_release_data",
            return_value=_release_data_fixture(
                _release_record_fixture(
                    "rhoai-3.5",
                    milestones=[{"type": "other", "date_start": "2026-06-15", "version": "3.5"}],
                )
            ),
        ):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_returns_none_when_release_list_empty(self):
        with patch.object(mod, "_fetch_release_data", return_value={"releases": []}):
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_rejects_data_without_releases_key(self):
        with patch.object(mod, "_fetch_release_data", return_value={"other": "stuff"}):
            with pytest.raises(mod.ReleaseDataError, match="must contain a releases list"):
                mod.get_upcoming_release_date("rhoai-3.5")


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
            assert mod.get_code_freeze_date("rhoai-3.6-ea.1") == "2026-10-15"

    def test_ea2_query_returns_ea2_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_36_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.6-ea.2") == "2026-10-15"

    def test_ga_fallback_to_generic_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_OLD_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.3") == "2026-03-15"

    def test_returns_none_when_fetch_fails(self):
        with patch.object(mod, "_fetch_release_data", return_value=None):
            with pytest.raises(mod.ReleaseDataError):
                mod.get_code_freeze_date("rhoai-3.5")

    def test_returns_none_when_version_not_found(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-9.9") is None

    def test_returns_none_when_milestone_absent(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.5",
                milestones=[{"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True}],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_code_freeze_date("rhoai-3.5") is None

    def test_ea_no_fallback_to_generic_code_freeze(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_OLD_MILESTONES_FIXTURE):
            assert mod.get_code_freeze_date("rhoai-3.3-ea.1") == "2026-03-15"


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
            with pytest.raises(mod.ReleaseDataError):
                mod.get_code_freeze_date_with_source("rhoai-3.5")

    def test_details_include_reason_when_milestone_is_missing(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.5",
                milestones=[{"type": "release", "date_start": "2026-10-14", "version": "3.5", "upcoming": True}],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no code_freeze milestone was found for 3.5"

    def test_details_include_source_when_date_is_known(self):
        with patch.object(mod, "_fetch_release_data", return_value=_RHOAI_MILESTONES_FIXTURE):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date == "2026-07-24"
        assert "rhai-release-data.yaml" in source
        assert reason == ""

    def test_details_include_past_code_freeze_date(self):
        fixture = _release_data_fixture(
            _release_record_fixture(
                "rhoai-3.5",
                milestones=[{"type": "code_freeze", "date_start": "2026-07-01", "version": "3.5", "upcoming": False}],
            )
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date == "2026-07-01"
        assert "rhai-release-data.yaml" in source
        assert reason == ""

    def test_details_report_missing_milestone(self):
        fixture = _release_data_fixture(_release_record_fixture("rhoai-3.5"))
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_code_freeze_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no code_freeze milestone was found for 3.5"

    def test_upcoming_details_report_missing_upcoming_release(self):
        fixture = _release_data_fixture(_release_record_fixture("rhoai-3.5"))
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            date, source, reason = mod.get_upcoming_release_date_with_details("rhoai-3.5")
        assert date is None
        assert source == ""
        assert reason == "no upcoming release milestone was found for 3.5"

    def test_rejects_malformed_milestone(self):
        fixture = _release_data_fixture(
            _release_record_fixture("rhoai-3.5", milestones=[{"type": "release", "date_start": "not-a-date"}])
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            with pytest.raises(mod.ReleaseDataError, match="date_start"):
                mod.get_upcoming_release_date_with_details("rhoai-3.5")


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

    def test_github_error_raises_release_data_error(self):
        with patch("github_ops.get_file", return_value={"error": "auth failed"}):
            with pytest.raises(mod.ReleaseDataError, match="auth failed"):
                mod._fetch_release_data()

    def test_github_exception_raises_release_data_error(self):
        with patch("github_ops.get_file", side_effect=RuntimeError("network unavailable")):
            with pytest.raises(mod.ReleaseDataError, match="network unavailable"):
                mod._fetch_release_data()

    @pytest.mark.parametrize("response", [[], {"content": None}])
    def test_invalid_github_response_raises_release_data_error(self, response):
        with patch("github_ops.get_file", return_value=response):
            with pytest.raises(mod.ReleaseDataError, match="invalid response|no file content"):
                mod._fetch_release_data()

    def test_github_ops_not_importable_raises_release_data_error(self):
        import builtins

        original_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name == "github_ops":
                raise ImportError("no module")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=mock_import):
            with pytest.raises(mod.ReleaseDataError, match="github_ops is not available"):
                mod._fetch_release_data()

    def test_malformed_yaml_raises_release_data_error(self):
        with patch("github_ops.get_file", return_value={"content": "[", "sha": "abc"}):
            with pytest.raises(mod.ReleaseDataError, match="Failed to parse"):
                mod._fetch_release_data()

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

    def test_yaml_unavailable_raises_release_data_error(self):
        with patch.object(mod, "_yaml", None):
            with pytest.raises(mod.ReleaseDataError, match="PyYAML is not available"):
                mod._fetch_release_data()

    def test_yaml_mapping_without_releases_raises_release_data_error(self):
        fake_yaml = type("FakeYaml", (), {"safe_load": staticmethod(lambda content: [content])})
        with (
            patch.object(mod, "_yaml", fake_yaml),
            patch("github_ops.get_file", return_value={"content": "items", "sha": "abc"}),
        ):
            with pytest.raises(mod.ReleaseDataError, match="must contain a releases list"):
                mod._fetch_release_data()

    def test_yaml_parser_exception_raises_release_data_error(self):
        def fail(_content):
            raise ValueError("invalid")

        fake_yaml = type("FakeYaml", (), {"safe_load": staticmethod(fail)})
        with (
            patch.object(mod, "_yaml", fake_yaml),
            patch("github_ops.get_file", return_value={"content": "invalid", "sha": "abc"}),
        ):
            with pytest.raises(mod.ReleaseDataError, match="Failed to parse"):
                mod._fetch_release_data()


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


class TestReleaseDataValidation:
    @pytest.mark.parametrize(
        "data,message",
        [
            (None, "must contain a releases list"),
            ({}, "must contain a releases list"),
            ({"releases": None}, "must contain a releases list"),
            ({"releases": [None]}, "must be a mapping"),
            ({"releases": [{"product": "rhoai", "supported": True}]}, "release_id"),
            ({"releases": [{"release_id": "rhoai-3.5", "supported": True}]}, "product"),
            ({"releases": [{"release_id": "rhoai-3.5", "product": "rhoai"}]}, "boolean supported"),
            (
                {"releases": [_release_record_fixture("rhoai-3.5"), _release_record_fixture("rhoai-3.5")]},
                "duplicate release_id",
            ),
        ],
    )
    def test_release_selector_schema_errors_are_rejected(self, data, message):
        with patch.object(mod, "_fetch_release_data", return_value=data):
            with pytest.raises(mod.ReleaseDataError, match=message):
                mod.list_supported_releases()

    @pytest.mark.parametrize(
        "field,value",
        [
            ("support_starts", "2026-02-30"),
            ("support_ends", 123),
            ("milestones", "not-a-list"),
        ],
    )
    def test_matched_release_optional_fields_are_validated(self, field, value):
        record = _release_record_fixture("rhoai-3.5")
        record[field] = value
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            with pytest.raises(mod.ReleaseDataError):
                mod.get_eos_date("rhoai-3.5")

    @pytest.mark.parametrize(
        "milestone,message",
        [
            (None, "must be a mapping"),
            ({}, "non-empty type"),
            ({"type": "release", "version": ""}, "invalid version"),
            ({"type": "release", "version": None}, "invalid version"),
            ({"type": "release", "upcoming": "yes"}, "non-boolean upcoming"),
            ({"type": "release", "upcoming": None}, "non-boolean upcoming"),
            ({"type": "release", "date_start": "2026-13-01"}, "date_start"),
        ],
    )
    def test_malformed_milestone_fields_are_rejected(self, milestone, message):
        record = _release_record_fixture("rhoai-3.5", milestones=[milestone])
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            with pytest.raises(mod.ReleaseDataError, match=message):
                mod.get_upcoming_release_date("rhoai-3.5")

    def test_yaml_date_objects_are_normalized(self):
        record = _release_record_fixture("rhoai-3.5", support_ends=date(2027, 1, 5))
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            assert mod.get_eos_date("rhoai-3.5") == "2027-01-05"

    def test_yaml_datetime_objects_are_normalized_to_calendar_date(self):
        record = _release_record_fixture("rhoai-3.5", support_ends=datetime(2027, 1, 5, 12, 30))
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            assert mod.get_eos_date("rhoai-3.5") == "2027-01-05"

    def test_noncanonical_iso_date_string_is_rejected(self):
        record = _release_record_fixture("rhoai-3.5", support_ends="20270105")
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            with pytest.raises(mod.ReleaseDataError, match="YYYY-MM-DD"):
                mod.get_eos_date("rhoai-3.5")

    def test_optional_dates_may_be_null(self):
        record = _release_record_fixture("rhoai-3.5")
        record["support_starts"] = None
        record["support_ends"] = None
        record["milestones"] = None
        with patch.object(mod, "_fetch_release_data", return_value=_release_data_fixture(record)):
            assert mod.get_eos_date("rhoai-3.5") is None
            assert mod.get_upcoming_release_date("rhoai-3.5") is None

    def test_historical_lookup_does_not_require_supported_flag(self):
        fixture = _release_data_fixture(
            _release_record_fixture("rhoai-3.4", supported=False, support_ends="2026-08-12")
        )
        with patch.object(mod, "_fetch_release_data", return_value=fixture):
            assert mod.get_eos_date("rhoai-3.4") == "2026-08-12"


class TestMain:
    def test_list_mode_prints_json_and_returns_zero(self, monkeypatch, capsys):
        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--list"])
        with patch.object(mod, "list_all", return_value=[{"release_id": "rhoai-3.5"}]):
            assert mod.main() == 0
        assert '"release_id": "rhoai-3.5"' in capsys.readouterr().out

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

    def test_release_data_error_prints_to_stderr_and_returns_one(self, monkeypatch, capsys):
        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--list"])
        with patch.object(mod, "list_all", side_effect=mod.ReleaseDataError("bad release data")):
            assert mod.main() == 1
        assert capsys.readouterr().err == "Error: bad release data\n"

    def test_module_entrypoint_executes_main(self, monkeypatch, capsys):
        import runpy

        monkeypatch.setattr(mod.sys, "argv", ["release_dates.py", "--release", "rhoai-3.5"])
        with patch(
            "github_ops.get_file",
            return_value={
                "content": "releases:\n  - release_id: rhoai-3.5\n    product: rhoai\n    supported: true\n    support_ends: 2027-01-05\n    milestones: []\n",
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
