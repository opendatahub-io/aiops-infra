#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Apply all onboarding-specific Jira metadata updates:
  - Strip template tokens from title, insert component name
  - Replace description table first data row with actual values
  - Set the Target Version field to the matching RHOAI release version
  - Add component-onboarding, devops-onboarding, and disable-automated-onboarding labels

Works for both ODH and RHOAI, and for both existing and newly-created Jira tickets.
"""

import argparse
import base64
import json
import os
import re
import sys
import urllib.request

from resolve_rhel_version import resolve_base_rhel_version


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


def canonical_version_from_repo_branch(repo_branch: str) -> str:
    """Derive the canonical RHOAI version from a release branch name.

    rhoai-3.7 -> 3.7
    rhoai-3.7-ea.1 -> 3.7-ea-1
    """
    match = re.fullmatch(r"rhoai-(\d+\.\d+)(?:-ea\.(\d+))?", repo_branch)
    if not match:
        return ""
    if match.group(2):
        return f"{match.group(1)}-ea-{match.group(2)}"
    return match.group(1)


def jira_request(url, *, email, token, method="GET", data=None):
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req) as resp:
        body = resp.read()
        return resp.status, json.loads(body) if body else {}


def main():
    p = argparse.ArgumentParser(description="Update Jira metadata for component onboarding")
    p.add_argument("jira_url", help="e.g. https://redhat.atlassian.net/browse/RHOAIENG-1234")
    p.add_argument("--component-name", required=True)
    p.add_argument("--product-context", required=True, choices=["ODH", "RHOAI"])
    p.add_argument("--repo-url", required=True)
    p.add_argument("--repo-branch", required=True)
    p.add_argument("--context-path", required=True)
    p.add_argument("--dockerfile-path", required=True)
    p.add_argument("--short-description", default="")
    p.add_argument("--architectures", default="")
    p.add_argument(
        "--target-version",
        default="",
        help="Canonical RHOAI version (x.y or x.y-ea-n) used to set the Jira Target Version "
        "field (e.g. 3.6 -> '3.6 GA RHOAI RELEASE', 3.6-ea-2 -> '3.6 EA2 RHOAI RELEASE'). "
        "Required for ODH; for RHOAI it falls back to --repo-branch when omitted.",
    )
    p.add_argument(
        "--target-rhoai-version",
        default="",
        help="Deprecated alias for --target-version.",
    )
    p.add_argument("--base-rhel-version",
                   help="Resolved RHOAI base OS (legacy callers use the schema default)")
    args = p.parse_args()

    if args.product_context == "RHOAI":
        try:
            args.base_rhel_version = resolve_base_rhel_version(args.base_rhel_version)
        except ValueError as exc:
            p.error(str(exc))

    email = os.environ.get("JIRA_USER_EMAIL", "")
    token = os.environ.get("JIRA_API_TOKEN", "")
    if not email or not token:
        print("ERROR: JIRA_USER_EMAIL and JIRA_API_TOKEN must be set", file=sys.stderr)
        sys.exit(1)

    jira_server = os.environ.get("JIRA_SERVER", "https://redhat.atlassian.net")
    jira_id = args.jira_url.rstrip("/").split("/")[-1]
    api_base = f"{jira_server}/rest/api/2/issue/{jira_id}"

    # Derived values
    if args.product_context == "ODH":
        quay_image = f"quay.io/opendatahub/{args.component_name}"
    else:
        quay_image = f"quay.io/rhoai/{args.component_name}-{args.base_rhel_version}"

    clean_ctx = args.context_path.rstrip("/").lstrip("./")
    if clean_ctx and clean_ctx != ".":
        dockerfile_link = f"{args.repo_url}/blob/{args.repo_branch}/{clean_ctx}/{args.dockerfile_path}"
    else:
        dockerfile_link = f"{args.repo_url}/blob/{args.repo_branch}/{args.dockerfile_path}"

    # Fetch current issue fields
    _, issue = jira_request(f"{api_base}?fields=summary,description,labels,components,customfield_10855", email=email, token=token)
    current_summary = issue["fields"]["summary"]
    description = issue["fields"].get("description") or ""
    current_labels = issue["fields"].get("labels") or []

    warnings = []

    # --- Update title ---
    new_summary = current_summary
    for tmpl_token in ("[TEMPLATE] ", "[Template] "):
        new_summary = new_summary.replace(tmpl_token, "")
    for name_token in ("[COMPONENT NAME]", "[Component Name]"):
        new_summary = new_summary.replace(name_token, args.component_name)

    if new_summary != current_summary:
        try:
            payload = json.dumps({"fields": {"summary": new_summary}}).encode()
            jira_request(api_base, method="PUT", data=payload, email=email, token=token)
            print(f"  Title updated: {new_summary}")
        except Exception as exc:
            warnings.append(f"WARN: Could not update title — rename manually to: {new_summary} ({exc})")
    else:
        print(f"  Title unchanged: {current_summary}")

    # --- Update description table ---
    # ODH template:  ||*Upstream Git Repo*||...
    # RHOAI template: ||*Image / Quay Repo Name*||...
    lines = description.split("\n")
    odh_header_idx = next(
        (i for i, line in enumerate(lines) if line.startswith("||*Upstream Git Repo*||")),
        None,
    )
    rhoai_header_idx = next(
        (i for i, line in enumerate(lines) if line.startswith("||*Image / Quay Repo Name*||")),
        None,
    )

    if odh_header_idx is not None:
        values_row = (
            f"| {args.repo_url} "
            f"| {quay_image} "
            f"| {args.context_path} "
            f"| [{args.dockerfile_path}|{dockerfile_link}] "
            f"| |"
        )
        header_idx = odh_header_idx
    elif rhoai_header_idx is not None:
        arch_str = args.architectures.replace(",", ", ") if args.architectures else ""
        values_row = (
            f"| {quay_image} "
            f"| {args.short_description} "
            f"| {arch_str} "
            f"| {args.context_path} "
            f"| [{args.dockerfile_path}|{dockerfile_link}] "
            f"| |"
        )
        header_idx = rhoai_header_idx
    else:
        header_idx = None

    if header_idx is not None:
        # Replace first data row; drop any additional | rows after it
        lines[header_idx + 1] = values_row
        i = header_idx + 2
        while i < len(lines) and lines[i].startswith("|"):
            lines.pop(i)

        new_desc = "\n".join(lines)
        try:
            payload = json.dumps({"fields": {"description": new_desc}}).encode()
            jira_request(api_base, method="PUT", data=payload, email=email, token=token)
            print("  Description table updated.")
        except Exception as exc:
            warnings.append(
                f"WARN: Could not update description table ({exc}). Update manually:\n"
                f"  Image / Quay Repo Name   → {quay_image}\n"
                f"  Build Context            → {args.context_path}\n"
                f"  Dockerfile Link or Path  → {dockerfile_link}"
            )
    else:
        print("  No known description table found — skipping table update.")

    # --- Set Target Version ---
    target_version_name = ""
    canonical_version = args.target_version or args.target_rhoai_version
    if not canonical_version and args.product_context == "RHOAI":
        canonical_version = canonical_version_from_repo_branch(args.repo_branch)

    if canonical_version:
        try:
            target_version_name = jira_target_version_name(canonical_version)
        except ValueError as exc:
            warnings.append(f"WARN: {exc}. Set Target Version manually in Jira.")
    elif args.product_context == "ODH":
        warnings.append(
            "WARN: --target-version not provided for ODH ticket. "
            "Set Target Version manually in Jira."
        )
    else:
        warnings.append(
            "WARN: Could not determine the target RHOAI version from --target-version "
            f"or repo branch '{args.repo_branch}' "
            "(expected canonical x.y or x.y-ea-n, or branch rhoai-x.y[-ea.n]). "
            "Set Target Version manually in Jira."
        )

    if target_version_name:
        project_key = jira_id.split("-")[0]
        try:
            _, project_versions = jira_request(
                f"{jira_server}/rest/api/2/project/{project_key}/versions",
                email=email, token=token,
            )
            version_ids = {v["name"]: v["id"] for v in project_versions}
            valid_names = set(version_ids)
            if target_version_name in valid_names:
                current_tv = issue["fields"].get("customfield_10855") or []
                current_tv_names = {v["name"] for v in current_tv}
                if target_version_name not in current_tv_names:
                    payload = json.dumps(
                        {"update": {"customfield_10855": [{"add": {"id": version_ids[target_version_name]}}]}}
                    ).encode()
                    jira_request(api_base, method="PUT", data=payload, email=email, token=token)
                    print(f"  Target Version added: {target_version_name}")
                else:
                    print(f"  Target Version already set: {target_version_name}")
            else:
                minor_match = re.match(r"(\d+\.\d+)", target_version_name)
                candidates = []
                if minor_match:
                    candidates = sorted(
                        name for name in valid_names
                        if name.startswith(f"{minor_match.group(1)} ") and "RHOAI" in name
                    )
                hint = (
                    f" Available RHOAI versions: {', '.join(candidates)}."
                    if candidates else ""
                )
                warnings.append(
                    f"WARN: Target Version '{target_version_name}' not found in project "
                    f"{project_key}.{hint} Set it manually in Jira."
                )
        except Exception as exc:
            warnings.append(f"WARN: Could not set Target Version '{target_version_name}' ({exc}). Set manually in Jira.")

    # --- Ensure DevOps component is present ---
    current_components = issue["fields"].get("components") or []
    current_component_names = {c["name"] for c in current_components}
    if "DevOps" not in current_component_names:
        try:
            payload = json.dumps({"update": {"components": [{"add": {"name": "DevOps"}}]}}).encode()
            jira_request(api_base, method="PUT", data=payload, email=email, token=token)
            print("  Component added: DevOps")
        except Exception as exc:
            warnings.append(f"WARN: Could not add 'DevOps' component ({exc}). Add manually.")
    else:
        print("  Component already present: DevOps")

    # --- Add labels ---
    # disable-automated-onboarding first so CI cannot pick the ticket up between API calls.
    labels_to_add = ["disable-automated-onboarding", "component-onboarding", "devops-onboarding"]
    for label in labels_to_add:
        if label not in current_labels:
            try:
                payload = json.dumps({"fields": {"labels": current_labels + [label]}}).encode()
                jira_request(api_base, method="PUT", data=payload, email=email, token=token)
                current_labels.append(label)
                print(f"  Label added: {label}")
            except Exception as exc:
                warnings.append(f"WARN: Could not add '{label}' label ({exc}). Add manually.")
        else:
            print(f"  Label already present: {label}")

    for w in warnings:
        print(w)

    print(f"Done. {jira_id} updated.")


if __name__ == "__main__":
    main()
