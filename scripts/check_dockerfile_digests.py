#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Check that every FROM instruction in a Dockerfile pins its image with a SHA digest.

Tags alone (e.g. :latest, :22.04) are not accepted.
Valid forms:
  FROM registry.example.com/image@sha256:<hex>
  FROM registry.example.com/image:tag@sha256:<hex>   # tag + digest (tag is informational)
Skipped:
  FROM scratch
  FROM $ARG_NAME          (ARG-substituted references cannot be checked statically)
  FROM --platform=... <local-stage>  (multi-stage alias with no registry hostname)
  FROM <local-stage>      (local build stage alias — no dot/colon in hostname)

Exit 0  — all checkable FROM instructions are pinned with @sha256:
Exit 1  — one or more violations found (details on stderr)
Exit 2  — Dockerfile could not be fetched/read
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse
import urllib.request


def fetch(source: str) -> str:
    try:
        if source.startswith("http://") or source.startswith("https://"):
            request = urllib.request.Request(source)
            token = os.environ.get("GITHUB_TOKEN")
            parsed = urllib.parse.urlparse(source)
            if token and parsed.scheme == "https" and parsed.hostname == "raw.githubusercontent.com":
                request.add_unredirected_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(request) as resp:
                return resp.read().decode()
        else:
            with open(source) as f:
                return f.read()
    except Exception as exc:
        print(f"ERROR: Could not read Dockerfile from {source!r}: {exc}", file=sys.stderr)
        sys.exit(2)


def parse_froms(content: str) -> list[tuple[int, str]]:
    """Return [(lineno, image_ref), ...] for every FROM instruction.

    Handles optional flags like --platform=... that precede the image reference.
    """
    results = []
    for i, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if not re.match(r"FROM\b", stripped, re.IGNORECASE):
            continue
        tokens = stripped.split()
        image_ref = None
        for token in tokens[1:]:  # skip "FROM" keyword
            if token.startswith("--"):
                continue  # skip --platform=..., --no-cache, etc.
            image_ref = token
            break
        if image_ref:
            results.append((i, image_ref))
    return results


def is_external_image(ref: str) -> bool:
    """Return True if ref looks like an external registry image.

    Local multi-stage build aliases (e.g. 'builder', 'base') have no dot or
    colon in the hostname segment and are skipped — they are not registry pulls.
    """
    name = ref.split("@")[0].split(":")[0]
    host = name.split("/")[0]
    return "." in host or ":" in host or host == "localhost"


PQC_COMMAND = "update-crypto-policies --set DEFAULT:PQ --no-reload"


def check_pqc(content: str, target: str | None) -> str:
    """Return a diagnostic if the shipped stage fails the static policy check."""
    escape = "\\"
    stages = []
    pending = ""
    heredocs = []
    for line in content.splitlines():
        if heredocs:
            if line.lstrip("\t") == heredocs[0]:
                heredocs.pop(0)
            continue
        line = line.strip()
        if line.startswith("#"):
            directive = re.fullmatch(r"#\s*escape\s*=\s*([\\`])", line, re.I)
            if directive and not stages and not pending:
                escape = directive[1]
            continue
        if not line:
            continue
        if line.endswith(escape):
            pending += line[:-1] + " "
            continue
        instruction, *arguments = (pending + line).split(maxsplit=1)
        value = arguments[0] if arguments else ""
        pending = ""
        instruction = instruction.upper()
        value = value.strip()
        if instruction == "FROM":
            alias = re.search(r"\s+AS\s+(\S+)$", value, re.I)
            stages.append((alias[1] if alias else "", []))
        elif stages:
            stages[-1][1].append((instruction, value))
            if instruction in {"RUN", "COPY", "ADD"}:
                heredocs = re.findall(r"<<-?\s*['\"]?([\w.-]+)", value)

    if target:
        selected = next((stage for stage in stages if stage[0].lower() == target.lower()), None)
    else:
        selected = stages[-1] if stages else None
    if selected is None:
        return f"Runtime stage {target or '(last FROM)'} not found."

    alias, instructions = selected
    stage = alias or "(unnamed stage)"
    configured = False
    for instruction, value in instructions:
        commands = [value]
        if instruction == "RUN":
            chain = value.split("&&")
            # Complex shell forms cannot establish that the policy command runs
            # and that its failure propagates.
            if all(
                re.fullmatch(r"[\w./:@%+=, -]+", command.strip())
                and command.split()[0] not in {"exit", "exec", "return", "eval"}
                for command in chain
            ):
                commands = chain
        for command in commands:
            if instruction == "RUN" and " ".join(command.split()) == PQC_COMMAND:
                configured = True
            elif instruction in {"RUN", "COPY", "ADD"} and (
                "/etc/crypto-policies" in command
                or ("update-crypto-policies" in command and "--set" in command)
            ):
                configured = False

    if not configured:
        return (
            f"Runtime stage {stage}: explicit policy instruction missing, "
            f"could not be verified, or was overridden. Add RUN {PQC_COMMAND} "
            "in the runtime stage and preserve the resulting policy."
        )
    return ""


def main() -> None:
    p = argparse.ArgumentParser(
        description="Verify all Dockerfile FROM instructions use @sha256 digests"
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--dockerfile-url", metavar="URL", help="HTTP(S) URL of the Dockerfile")
    src.add_argument("--dockerfile-path", metavar="PATH", help="Local filesystem path")
    p.add_argument("--require-pqc", action="store_true", help="Require the RHAI-22559 policy instruction")
    p.add_argument("--target", help="Named stage shipped by the build (default: last FROM)")
    args = p.parse_args()

    source = args.dockerfile_url or args.dockerfile_path
    content = fetch(source)
    if args.require_pqc:
        if not args.target:
            print("PQC check assumes the last FROM stage (no build target supplied).")
        error = check_pqc(content, args.target)
        if error:
            print(f"FAIL: {source}: {error}", file=sys.stderr)
            sys.exit(1)
        print("OK: Dockerfile meets the RHAI-22559 policy instruction requirement.")
    froms = parse_froms(content)

    if not froms:
        print("WARNING: No FROM instructions found in Dockerfile — nothing to check.")
        sys.exit(0)

    violations = []
    for lineno, ref in froms:
        # Skip build-time ARG substitutions, scratch, and local multi-stage aliases
        if ref.lower() == "scratch" or ref.startswith("$"):
            continue
        if not is_external_image(ref):
            continue  # local build stage alias (e.g. "builder"), not a registry pull
        if "@sha256:" not in ref:
            violations.append((lineno, ref))

    if violations:
        print(
            f"FAIL: {len(violations)} FROM instruction(s) do not pin images with SHA digests:",
            file=sys.stderr,
        )
        for lineno, ref in violations:
            print(f"  Line {lineno}: FROM {ref}", file=sys.stderr)
        print(
            "\nAll base and builder images must use @sha256 digests, not tags alone.\n"
            "Correct format:\n"
            "  FROM registry.example.com/image@sha256:<64-hex-chars>\n"
            "  FROM registry.example.com/image:tag@sha256:<64-hex-chars>  # tag optional",
            file=sys.stderr,
        )
        sys.exit(1)

    skipped = sum(
        1 for _, ref in froms
        if ref.lower() == "scratch" or ref.startswith("$") or not is_external_image(ref)
    )
    checked = len(froms) - skipped
    print(f"OK: All {checked} checkable FROM instruction(s) use @sha256 digests.")


if __name__ == "__main__":
    main()
