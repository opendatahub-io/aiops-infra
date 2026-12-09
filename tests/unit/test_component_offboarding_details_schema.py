"""Tests for schemas/component_offboarding_details.schema.json."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_PATH = REPO_ROOT / "schemas" / "component_offboarding_details.schema.json"


def _errors(inputs: dict) -> list[str]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    return [error.message for error in validator.iter_errors({"inputs": inputs})]


def _base(product: str) -> dict:
    return {
        "product_context": product,
        "component_name": "odh-example",
        "repo_url": "https://github.com/opendatahub-io/example",
        "is_operator": False,
    }


def test_target_rhoai_version_required_for_both_products():
    for product in ("ODH", "RHOAI"):
        inputs = _base(product)
        if product == "ODH":
            inputs["build_type"] = "CI"
        errors = _errors(inputs)
        assert any("target_rhoai_version" in error for error in errors), product


def test_build_type_still_required_for_odh():
    inputs = {**_base("ODH"), "target_rhoai_version": "3.7"}
    assert any("build_type" in error for error in _errors(inputs))


def test_valid_payloads_pass():
    odh = {**_base("ODH"), "build_type": "CI", "target_rhoai_version": "3.7-ea-1"}
    rhoai = {**_base("RHOAI"), "target_rhoai_version": "3.7"}
    assert _errors(odh) == []
    assert _errors(rhoai) == []
