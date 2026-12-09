"""Map canonical RHOAI versions to Jira Target Version names.

Shared by the onboarding and offboarding Jira update scripts so both use the
same ``<x.y> GA RHOAI RELEASE`` / ``<x.y> EA<n> RHOAI RELEASE`` naming.
"""

import re


def jira_target_version_name(canonical_version: str) -> str:
    """Map a canonical RHOAI version (x.y or x.y-ea-n) to the Jira Target Version name."""
    match = re.fullmatch(r"(\d+)\.(\d+)-ea-(\d+)", canonical_version)
    if match:
        return f"{match.group(1)}.{match.group(2)} EA{match.group(3)} RHOAI RELEASE"
    match = re.fullmatch(r"(\d+)\.(\d+)", canonical_version)
    if match:
        return f"{match.group(1)}.{match.group(2)} GA RHOAI RELEASE"
    raise ValueError(
        f"Cannot map '{canonical_version}' to a Jira Target Version "
        "(expected canonical form x.y or x.y-ea-n)"
    )
