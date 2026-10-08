# Bypass the Conforma reporter confirmation gate for fresh runs

## Problem

The Conforma analysis workflow stopped and asked for confirmation when the
latest `conforma-reporter` run was unhealthy or still in progress. This was
unnecessary when a matching reporter run existed within the last three days,
because the workflow already had recent report data to prefetch and analyze.

## Implementation

- Added deterministic freshness detection for matching runs filtered by
  release and environment.
- Treat completed or in-progress runs within the previous 72 hours as fresh.
- Suppress the confirmation question when every problematic tooling-health
  result has a fresh matching run.
- Preserve health status, warnings, failure classification, and freshness
  cutoff data in the deterministic JSON output.
- Treat missing and invalid timestamps as stale.

## Validation

- `pytest tests/unit/test_conforma_tooling_health_check_tooling_health.py -v`
  — 71 passed.
- `python3 tests/check_script_coverage.py --min 99 --strict` — passed with
  `check_tooling_health.py` at 100% line, branch, and callable coverage.
- `python3 -m pytest` — 4354 passed, 5 skipped.
- `ruff check` and `git diff --check` — passed.

## Files changed

- `skills/conforma-tooling-health/scripts/check_tooling_health.py`
- `tests/unit/test_conforma_tooling_health_check_tooling_health.py`
- `skills/conforma/todo/README.md`
- `.agents/plans/2026-10-06-conforma-reporter-freshness-gate.md`

No external systems were mutated.
