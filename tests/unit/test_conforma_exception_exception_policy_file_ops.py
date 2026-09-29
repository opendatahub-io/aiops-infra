from __future__ import annotations

import exception_policy_file_ops as ops


def test_policy_file_owner_exercises_noop_preview(tmp_path):
    path = tmp_path / "policy.yaml"
    path.write_text("spec:\n  sources: []\n", encoding="utf-8")
    preview = ops.preview_policy_mutation(path, {"operations": []})
    assert preview["status"] == "ready"
    assert ops.apply_policy_mutation(path, preview)["status"] == "no_change_required"
