#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Check image digests and runtime PQC setup for component onboarding.

Exit 0 for static success, 1 for violations and 2 for input or fetch errors.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse
import urllib.request
from typing import NamedTuple


def fetch(source: str) -> str:
    try:
        if source.startswith(("http://", "https://")):
            request = urllib.request.Request(source)
            token = os.environ.get("GITHUB_TOKEN")
            parsed = urllib.parse.urlparse(source)
            if (
                token
                and parsed.scheme == "https"
                and parsed.hostname == "raw.githubusercontent.com"
            ):
                request.add_unredirected_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(request) as resp:
                return resp.read().decode()
        else:
            with open(source) as f:
                return f.read()
    except (OSError, ValueError) as exc:
        print(
            f"ERROR: Could not read Dockerfile from {source!r}: {exc}", file=sys.stderr
        )
        sys.exit(2)


PQC_COMMAND = "update-crypto-policies --set DEFAULT:PQ --no-reload"
PQC_RUNTIME_BASES = ("ubi9/ubi-minimal-pqc", "ubi10/ubi-minimal:10.2")
VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")


def instructions(content: str):
    """Yield logical instructions, keeping heredoc bodies separate from Dockerfile instructions."""
    escape = "\\"
    pending = ""
    instruction = ""
    heredocs = []
    for number, line in enumerate(content.splitlines(), 1):
        if heredocs:
            if line.lstrip("\t") == heredocs[0]:
                heredocs.pop(0)
            elif instruction == "RUN":
                yield number, "RUN_BODY", line.strip()
            continue
        line = line.strip()
        if not line or line.startswith("#"):
            directive = re.fullmatch(r"#\s*escape\s*=\s*([\\`])", line, re.IGNORECASE)
            if directive and not pending:
                escape = directive[1]
            continue
        if not pending:
            start = number
        if line.endswith(escape):
            pending += line[:-1]
            continue
        instruction, *arguments = (pending + line).split(maxsplit=1)
        pending = ""
        instruction = instruction.upper()
        value = arguments[0].strip() if arguments else ""
        if instruction in {"RUN", "COPY", "ADD"}:
            heredocs = re.findall(r"<<-?\s*['\"]?([\w.-]+)", value)
        yield start, instruction, value


def expand(value, args):
    return VARIABLE.sub(lambda match: args.get(match[1] or match[2], match[0]), value)


class Stage(NamedTuple):
    line: int
    ref: str
    alias: str
    commands: list[tuple[int, str, str]]


def stages(content, overrides=None):
    """Only ARGs declared before the first FROM are in scope for image references."""
    args = {}
    result = []
    for line, op, value in instructions(content):
        if op == "ARG" and not result:
            name, _, default = value.partition("=")
            default = expand(default.strip("\"'"), args)
            args[name] = (overrides or {}).get(name, default or f"${name}")
        elif op == "FROM":
            fields = [field for field in value.split() if not field.startswith("--")]
            alias = fields[2] if len(fields) == 3 and fields[1].upper() == "AS" else ""
            ref = expand(fields[0], args) if fields else ""
            result.append(Stage(line, ref, alias, []))
        elif result:
            result[-1].commands.append((line, op, value))
    return result


def check_images(parsed):
    errors = []
    aliases = set()
    for line, ref, alias, _ in parsed:
        if ref.lower() not in aliases and ref.lower() != "scratch":
            if not ref or "$" in ref:
                errors.append(
                    f"Line {line}: unresolved FROM {ref}. Supply a global ARG default or --build-arg NAME=VALUE."
                )
            elif not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", ref):
                errors.append(
                    f"Line {line}: FROM {ref} must end in @sha256: followed by 64 lowercase hex digits."
                )
        if alias:
            aliases.add(alias.lower())
    return errors


def changes_policy(op, command):
    """Detect direct policy resets and writes without inferring package or user state."""
    if op in {"COPY", "ADD"}:
        return bool(command and "/etc/crypto-policies" in command.split()[-1])
    if op not in {"RUN", "RUN_BODY"}:
        return False
    if re.search(r"\bupdate-crypto-policies\s+.*--set\b", command):
        return True
    if "/etc/crypto-policies" not in command:
        return False
    if re.search(r"\b(?:rm|mv|tee|sed\s+-i)\s", command):
        return True
    return bool(
        re.search(
            r"(?:>|\b(?:cp|install)\s+\S+\s+)\s*['\"]?/etc/crypto-policies\b", command
        )
    )


def runtime_base_guidance(ref):
    registry, _, image = ref.partition("@")[0].partition("/")
    if (
        registry in {"registry.redhat.io", "registry.access.redhat.com"}
        and image in PQC_RUNTIME_BASES
    ):
        return f"{image} supports PQC. RHOAI onboarding still requires explicit setup. Verify tool and policy availability first."
    options = " or ".join(f"registry.redhat.io/{image}" for image in PQC_RUNTIME_BASES)
    return f"For a minimal runtime, consider a digest-pinned {options} if compatible."


def runtime_error(parsed, target):
    if not parsed:
        return "No FROM stage found."
    selected = (
        parsed[-1]
        if not target
        else next((s for s in parsed if s.alias.lower() == target.lower()), None)
    )
    if selected is None:
        return f"Runtime stage {target} not found."
    _, ref, alias, commands = selected
    stage = f"Runtime stage {alias or '(unnamed stage)'}"
    error = f"missing explicit RUN {PQC_COMMAND}. {runtime_base_guidance(ref)}"
    for line, op, value in commands:
        chain = value.split("&&") if op == "RUN" else [value]
        # Only accept a simple command or a chain whose failures propagate.
        if not all(
            re.fullmatch(r"[\w./:@%+=, -]+", part.strip())
            and part.split()[0] not in {"exit", "exec", "return", "eval"}
            for part in chain
        ):
            chain = [value]
        for part in chain:
            command = " ".join(part.split())
            if op == "RUN" and command == PQC_COMMAND:
                error = ""
            elif not error and changes_policy(op, command):
                error = f"line {line} may override DEFAULT:PQ. Run the policy setup after this change."
    return f"{stage}: {error}" if error else ""


def check_pqc(content: str, target: str | None) -> str:
    return runtime_error(stages(content), target)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--dockerfile-url", metavar="URL")
    src.add_argument("--dockerfile-path", metavar="PATH")
    p.add_argument(
        "--require-pqc",
        action="store_true",
        help="Check the onboarding runtime policy instruction",
    )
    p.add_argument("--target", help="Shipped stage (default: last FROM)")
    p.add_argument(
        "--build-arg",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="Override a global image ARG",
    )
    args = p.parse_args()
    source = args.dockerfile_url or args.dockerfile_path
    if any(not re.fullmatch(r"[A-Za-z_]\w*=\S+", arg) for arg in args.build_arg):
        p.error("--build-arg requires NAME=VALUE")
    parsed = stages(fetch(source), dict(arg.split("=", 1) for arg in args.build_arg))
    errors = check_images(parsed)
    if args.require_pqc:
        if not args.target:
            print("PQC check assumes the last FROM stage (no build target supplied).")
        if error := runtime_error(parsed, args.target):
            errors.append(error)
    elif not parsed:
        errors.append("No FROM stage found.")
    if errors:
        for error in errors:
            print(f"FAIL: {source}: {error}", file=sys.stderr)
        sys.exit(1)
    print("OK: External FROM references are digest-pinned.")
    if args.require_pqc:
        print("OK: Dockerfile meets the RHOAI onboarding PQC instruction requirement.")
        print("Static check only. The built image was not inspected.")


if __name__ == "__main__":
    main()
