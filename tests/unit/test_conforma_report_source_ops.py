"""Tests for scripts/conforma_report_source_ops.py."""

from __future__ import annotations

import importlib
import socket

import pytest

import conforma_constants
import conforma_report_source_ops as source_ops


RELEASE = "rhoai-3.6"


class TestCsvUrlsForRelease:
    def test_production_urls_preserve_all_configured_candidates_in_order(self):
        assert source_ops.csv_urls_for_release(RELEASE, "prod") == [
            f"{conforma_constants.CONFORMA_REPORTER_URL}/blob/{RELEASE}/{path}" for path in conforma_constants.CSV_PATHS
        ]

    def test_stage_urls_preserve_all_configured_candidates_in_order(self):
        assert source_ops.csv_urls_for_release(RELEASE, "stage") == [
            f"{conforma_constants.CONFORMA_REPORTER_URL}/blob/{RELEASE}/{path}"
            for path in conforma_constants.STAGE_CSV_PATHS
        ]

    def test_unrecognised_environment_uses_the_existing_production_fallback(self):
        assert source_ops.csv_urls_for_release(RELEASE, "unsupported") == source_ops.csv_urls_for_release(
            RELEASE, "prod"
        )


class TestFetchedReportUrl:
    def test_sha_takes_precedence_over_release_branch(self):
        assert source_ops.fetched_report_url(RELEASE, "prod/report.csv", "abc123def") == (
            f"{conforma_constants.CONFORMA_REPORTER_URL}/blob/abc123def/prod/report.csv"
        )

    @pytest.mark.parametrize("source_sha", ["", None])
    def test_empty_sha_falls_back_to_the_release_branch(self, source_sha):
        assert source_ops.fetched_report_url(RELEASE, "stage/report.csv", source_sha) == (
            f"{conforma_constants.CONFORMA_REPORTER_URL}/blob/{RELEASE}/stage/report.csv"
        )


class TestValidateFetchedMetadata:
    def test_returns_the_nonfirst_fetched_path_and_sha(self):
        source_path = conforma_constants.CSV_PATHS[1]
        metadata = {"releases": {RELEASE: {"source_path": source_path, "source_sha": "abc123def"}}}

        assert source_ops.validate_fetched_metadata(RELEASE, "prod", metadata) == {
            "source_path": source_path,
            "source_sha": "abc123def",
        }

    def test_allows_an_empty_sha_for_release_branch_fallback(self):
        source_path = conforma_constants.STAGE_CSV_PATHS[0]
        metadata = {"releases": {RELEASE: {"source_path": source_path}}}

        assert source_ops.validate_fetched_metadata(RELEASE, "stage", metadata) == {
            "source_path": source_path,
            "source_sha": "",
        }

    @pytest.mark.parametrize("metadata", [None, [], "metadata", {"releases": []}, {"releases": "bad"}])
    def test_rejects_missing_or_nonmapping_releases_metadata(self, metadata):
        with pytest.raises(ValueError, match="fetch metadata must contain a releases mapping"):
            source_ops.validate_fetched_metadata(RELEASE, "prod", metadata)

    def test_rejects_a_missing_release_entry(self):
        with pytest.raises(ValueError, match=f"fetch metadata is missing release '{RELEASE}'"):
            source_ops.validate_fetched_metadata(RELEASE, "prod", {"releases": {}})

    @pytest.mark.parametrize("release_metadata", [None, [], "metadata"])
    def test_rejects_a_nonobject_release_entry(self, release_metadata):
        metadata = {"releases": {RELEASE: release_metadata}}

        with pytest.raises(ValueError, match=f"fetch metadata release '{RELEASE}' must be an object"):
            source_ops.validate_fetched_metadata(RELEASE, "prod", metadata)

    @pytest.mark.parametrize(
        "source_path",
        [None, "", 7, "prod/not-a-conforma-report.csv", conforma_constants.STAGE_CSV_PATHS[0]],
    )
    def test_rejects_invalid_or_wrong_environment_source_paths(self, source_path):
        metadata = {"releases": {RELEASE: {"source_path": source_path}}}

        with pytest.raises(ValueError, match=f"fetch metadata release '{RELEASE}' has an invalid source_path"):
            source_ops.validate_fetched_metadata(RELEASE, "prod", metadata)

    @pytest.mark.parametrize(
        "source_sha",
        [None, 7, "ABC123def", "abc12", "g" * 7, "a" * 65],
    )
    def test_rejects_malformed_source_sha_types_and_values(self, source_sha):
        metadata = {
            "releases": {
                RELEASE: {
                    "source_path": conforma_constants.CSV_PATHS[0],
                    "source_sha": source_sha,
                }
            }
        }

        with pytest.raises(ValueError, match=f"fetch metadata release '{RELEASE}' has an invalid source_sha"):
            source_ops.validate_fetched_metadata(RELEASE, "prod", metadata)

    @pytest.mark.parametrize("source_sha", ["abcdef0", "a" * 64])
    def test_accepts_lowercase_hex_shas_at_the_supported_lengths(self, source_sha):
        metadata = {
            "releases": {
                RELEASE: {
                    "source_path": conforma_constants.CSV_PATHS[0],
                    "source_sha": source_sha,
                }
            }
        }

        assert source_ops.validate_fetched_metadata(RELEASE, "prod", metadata)["source_sha"] == source_sha


def test_import_and_contract_operations_need_no_network_or_fetcher_setup(monkeypatch):
    def fail_network(*_args, **_kwargs):
        raise AssertionError("source contract must not access the network")

    monkeypatch.setattr(socket, "create_connection", fail_network)
    reloaded = importlib.reload(source_ops)

    assert reloaded.csv_urls_for_release(RELEASE, "prod")
    assert reloaded.fetched_report_url(RELEASE, conforma_constants.CSV_PATHS[0])
    assert reloaded.validate_fetched_metadata(
        RELEASE,
        "prod",
        {"releases": {RELEASE: {"source_path": conforma_constants.CSV_PATHS[0]}}},
    ) == {"source_path": conforma_constants.CSV_PATHS[0], "source_sha": ""}
