from __future__ import annotations

import fetch_conforma_tekton_result as fetcher


def test_tekton_result_owner_covers_version_and_prefix_helpers():
    assert fetcher.parse_version_shortcode("rhoai-3.5ea.2") == "v3-5-ea-2"
    assert fetcher.version_dir_to_slug("v3.5-ea.1") == "v3-5-ea-1"
    assert fetcher.build_its_prefix("registry", "rhoai", "prod", "v3-5") == "conforma-registry-rhoai-prod-v3-5"
