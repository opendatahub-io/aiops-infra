from __future__ import annotations

import coverage_status_ops as ops


def test_coverage_status_owner_exercises_url_and_next_step_fallbacks(monkeypatch):
    monkeypatch.setattr(ops.conforma_mr_ops, "GITLAB_HOST", "git.example")
    monkeypatch.setattr(ops.conforma_mr_ops, "GITLAB_PROJECT", "team/project")
    urls = ops.build_search_urls("rule:x", "https://slack.example")
    assert urls["mr"].startswith("https://git.example/team/project")
    assert "/search/rule%3Ax" in urls["slack"]
    assert ops.determine_status_and_next_steps("unknown", [], [], 0)[0] == "No exception coverage"


def test_coverage_status_owner_exercises_expiry_and_metadata_edges(tmp_path):
    assert ops.extract_exception_expiry({"status": "permanent"})["is_permanent"]
    assert ops.extract_exception_expiry({"active_exceptions": [{"effectiveUntil": "bad"}]})["display_expiry"] == ""
    metadata = tmp_path / "metadata.json"
    metadata.write_text('{"releases": {"r": {"source_path": "report.csv"}}}', encoding="utf-8")
    assert ops.load_report_metadata("r", str(metadata))["source_path"] == "report.csv"
