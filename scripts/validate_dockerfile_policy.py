#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Validate Dockerfile naming, base images, and RHEL/UBI stage policy.

This validator is intentionally independent of Jira. It accepts an already
fetched Dockerfile and a resolved target RHEL major, then reports every
independent failure together.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shlex
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


FILENAME_PATTERNS = (
    "*Dockerfile.konflux*",
    "*Dockerfile.rhoai*",
    "rhoai.Dockerfile*",
    "Dockerfile*.konflux*",
    "Dockerfile*.rhoai*",
)
ALLOWED_REGISTRIES = {"registry.redhat.io", "registry.access.redhat.com"}
QUAY_ALLOWED_PATH = "aipcc/base-images"
DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
ARG_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HEREDOC_TOKEN_RE = re.compile(
    r"(?P<operator><<-?)(?:(?P<quote>[\"'])(?P<quoted>[^\"'\s]+)(?P=quote)|(?P<unquoted>[A-Za-z_][A-Za-z0-9_.-]*))"
)
ESCAPE_DIRECTIVE_RE = re.compile(r"^#\s*escape\s*=\s*([\\`])\s*$", re.IGNORECASE)
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
MAJOR_RE = re.compile(r"(?<![A-Za-z0-9])(?:ubi|rhel)([0-9]+)(?![A-Za-z0-9])", re.IGNORECASE)


@dataclass
class Stage:
    number: int
    alias: str
    line: int
    raw_base: str
    image: Optional[str] = None
    base_stage: Optional[int] = None
    scratch: bool = False
    resolved_base: Optional[str] = None
    major: Optional[int] = None
    major_conflict: bool = False


def _redact_source(source: str) -> str:
    """Remove URL userinfo before a source is included in an error message."""
    try:
        parsed = urllib.parse.urlsplit(source)
    except ValueError:
        return "<invalid Dockerfile source>"
    if parsed.username is None and parsed.password is None:
        return source

    hostname = parsed.hostname or ""
    if ":" in hostname:
        hostname = f"[{hostname}]"
    netloc = hostname
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urllib.parse.urlunsplit(
        (parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
    )


def _redact_exception_message(message: str, source: str, redacted: str) -> str:
    """Remove URL userinfo fragments that may survive in exception text."""
    message = message.replace(source, redacted)
    try:
        parsed = urllib.parse.urlsplit(source)
    except ValueError:
        return message

    authority = parsed.netloc
    raw_secrets: list[str] = []
    if "@" in authority:
        raw_userinfo = authority.rsplit("@", 1)[0]
        message = message.replace(raw_userinfo, "[REDACTED]")
        raw_user, separator, raw_password = raw_userinfo.partition(":")
        raw_secrets.extend((raw_user, raw_password) if separator else (raw_user,))
        if separator:
            raw_secrets.append(raw_userinfo.rpartition(":")[2])
    raw_secrets.extend((parsed.username, parsed.password))
    for secret in raw_secrets:
        if not secret:
            continue
        message = message.replace(secret, "[REDACTED]")
        decoded = urllib.parse.unquote(secret)
        if decoded != secret:
            message = message.replace(decoded, "[REDACTED]")
    return message


def fetch(source: str) -> str:
    redacted = _redact_source(source)
    try:
        if source.startswith(("http://", "https://")):
            request = urllib.request.Request(source)
            token = os.environ.get("GITHUB_TOKEN")
            parsed = urllib.parse.urlparse(source)
            if token and parsed.scheme == "https" and parsed.hostname == "raw.githubusercontent.com":
                request.add_unredirected_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(request) as response:
                return response.read().decode()
        with open(source) as handle:
            return handle.read()
    except Exception as exc:
        message = _redact_exception_message(str(exc), source, redacted)
        raise ValueError(
            f"could not read Dockerfile from {redacted!r}: {message}"
        ) from exc


def detect_escape_directive(content: str) -> str:
    """Return Docker's line-continuation escape character, if declared.

    Parser directives are recognized only in the initial directive block. Docker
    stops looking for them at an empty line, an ordinary comment, an unknown
    directive, or the first instruction.
    """
    syntax_re = re.compile(r"^#\s*syntax\s*=", re.IGNORECASE)
    check_re = re.compile(r"^#\s*check\s*=", re.IGNORECASE)
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped:
            break
        if not stripped.startswith("#"):
            break
        escape_match = ESCAPE_DIRECTIVE_RE.fullmatch(stripped)
        if escape_match:
            return escape_match.group(1)
        if syntax_re.match(stripped) or check_re.match(stripped):
            continue
        break
    return "\\"


def _heredoc_tokens(value: str) -> list[str]:
    """Return quote-preserving, complete-word heredoc tokens.

    Unlike ``shlex.split(..., posix=False)``, this scanner keeps a quoted span
    (including spaces inside it) and an escaped character in the same word. Docker's
    heredoc lexer uses backslash independently of the parser's line-continuation
    escape directive, and single quotes do not honor backslash escapes.
    """
    tokens: list[str] = []
    current: list[str] = []
    quote: Optional[str] = None
    index = 0

    while index < len(value):
        char = value[index]

        if quote is not None:
            if quote != "'" and char == "\\" and index + 1 < len(value):
                current.extend((char, value[index + 1]))
                index += 2
                continue
            if char == quote:
                quote = None
            current.append(char)
            index += 1
            continue

        if char == "\\" and index + 1 < len(value):
            current.extend((char, value[index + 1]))
            index += 2
            continue
        if char in {'"', "'"}:
            quote = char
            current.append(char)
            index += 1
            continue
        if char.isspace():
            if current:
                tokens.append("".join(current))
                current = []
            index += 1
            continue
        current.append(char)
        index += 1

    if current:
        tokens.append("".join(current))
    return [token for token in tokens if HEREDOC_TOKEN_RE.fullmatch(token)]


def _heredoc_delimiters(instruction: str) -> list[tuple[str, bool]]:
    """Return Docker-eligible heredoc delimiters and their tab-strip mode."""
    parts = instruction.split(maxsplit=1)
    if not parts:
        return []
    opcode = parts[0].upper()
    rest = parts[1].strip() if len(parts) == 2 else ""

    if opcode == "ONBUILD":
        return _heredoc_delimiters(rest)

    if opcode not in {"RUN", "COPY", "ADD"}:
        return []

    candidates: list[str] = []
    if rest.startswith("["):
        try:
            parsed = json.loads(rest)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, list):
            for item in parsed:
                if isinstance(item, str):
                    candidates.extend(_heredoc_tokens(item))
        else:
            candidates.extend(_heredoc_tokens(rest))
    else:
        candidates.extend(_heredoc_tokens(rest))

    delimiters: list[tuple[str, bool]] = []
    for token in candidates:
        match = HEREDOC_TOKEN_RE.fullmatch(token)
        if match:
            value = match.group("quoted") or match.group("unquoted")
            delimiters.append((value, token.startswith("<<-")))
    return delimiters


def logical_lines(content: str) -> list[tuple[int, str]]:
    """Return logical Dockerfile instructions with their starting line number.

    Docker comments are removed before instruction continuation is resolved, so
    comments between continuation lines do not terminate the instruction. Heredoc
    bodies are consumed through their delimiters and are never interpreted as
    Dockerfile instructions.
    """
    lines = content.splitlines()
    escape = detect_escape_directive(content)
    result: list[tuple[int, str]] = []
    pending: Optional[str] = None
    start_line = 0
    active_heredocs: list[tuple[str, bool]] = []

    for index, line in enumerate(lines):
        if active_heredocs:
            delimiter, strip_tabs = active_heredocs[0]
            candidate = line.lstrip("\t") if strip_tabs else line
            if candidate == delimiter:
                active_heredocs.pop(0)
            continue

        stripped = line.strip()

        if stripped.startswith("#") or not stripped:
            continue

        if pending is None:
            start_line = index + 1
            current = stripped
        else:
            current = f"{pending} {stripped}".strip()

        if current.endswith(escape):
            pending = current[:-1].rstrip()
            continue

        pending = None
        result.append((start_line, current))
        active_heredocs.extend(_heredoc_delimiters(current))

    return result


def parse_arg(rest: str) -> tuple[Optional[str], Optional[str]]:
    try:
        tokens = shlex.split(rest)
    except ValueError:
        return None, None
    if not tokens:
        return None, None
    assignment = tokens[0]
    if "=" not in assignment:
        return assignment, None
    name, value = assignment.split("=", 1)
    return name, value


def expand_vars(value: str, args: dict[str, str]) -> tuple[str, list[str]]:
    unresolved: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1) or match.group(2)
        if name in args:
            return args[name]
        unresolved.append(name)
        return match.group(0)

    expanded = VAR_RE.sub(replace, value)
    return expanded, unresolved


def parse_from(rest: str) -> tuple[Optional[str], Optional[str]]:
    try:
        tokens = shlex.split(rest)
    except ValueError:
        return None, None
    image: Optional[str] = None
    alias: Optional[str] = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token.startswith("--"):
            continue
        image = token
        break
    while index < len(tokens):
        token = tokens[index]
        if token.upper() == "AS" and index + 1 < len(tokens):
            alias = tokens[index + 1]
            index += 2
            continue
        index += 1
    return image, alias


def is_external_image(ref: str) -> bool:
    if ref.lower() == "scratch":
        return False
    without_digest = ref.split("@", 1)[0]
    parsed = urllib.parse.urlsplit(f"//{without_digest}")
    host = parsed.hostname or ""
    return "." in host or ":" in host or host == "localhost"


def split_image(ref: str) -> tuple[str, str, Optional[str], Optional[str]]:
    without_digest = ref.split("@", 1)[0]
    digest = ref.split("@", 1)[1] if "@" in ref else None
    parsed = urllib.parse.urlsplit(f"//{without_digest}")
    host = parsed.hostname or ""
    path = parsed.path.lstrip("/")
    if ":" in path:
        repository, tag = path.rsplit(":", 1)
    else:
        repository, tag = path, None
    return host, repository, tag, digest


def registry_allowed(host: str, repository: str) -> bool:
    if host in ALLOWED_REGISTRIES:
        return True
    if host == "quay.io" and (repository == QUAY_ALLOWED_PATH or repository.startswith(f"{QUAY_ALLOWED_PATH}/")):
        return True
    return False


def detect_major(repository: str) -> tuple[Optional[int], bool]:
    matches = [int(value) for value in MAJOR_RE.findall(repository)]
    if not matches:
        return None, False
    majors = set(matches)
    if len(majors) > 1:
        return None, True
    return next(iter(majors)), False


def parse_stages(content: str) -> tuple[list[Stage], dict[str, int], list[str]]:
    stages: list[Stage] = []
    aliases: dict[str, int] = {}
    errors: list[str] = []
    global_args: dict[str, str] = {}
    seen_from = False

    for line_number, instruction_text in logical_lines(content):
        parts = instruction_text.split(maxsplit=1)
        if not parts:
            continue
        instruction = parts[0].upper()
        rest = parts[1].strip() if len(parts) > 1 else ""

        if instruction == "ARG" and not seen_from:
            name, value = parse_arg(rest)
            if name and value is not None:
                global_args[name] = expand_vars(value, global_args)[0]
            continue

        if instruction != "FROM":
            continue

        seen_from = True
        image, alias = parse_from(rest)
        if image is None:
            errors.append(f"Line {line_number}: FROM instruction has no image reference.")
            continue

        expanded, unresolved = expand_vars(image, global_args)
        if unresolved:
            names = ", ".join(sorted(set(unresolved)))
            errors.append(f"Line {line_number}: FROM references unresolved ARG(s): {names}.")
            continue

        stage_number = len(stages)
        stage = Stage(
            number=stage_number,
            alias=alias or "",
            line=line_number,
            raw_base=image,
            image=expanded,
        )
        if expanded.lower() == "scratch":
            stage.scratch = True
        else:
            try:
                external = is_external_image(expanded)
            except ValueError:
                errors.append(
                    f"Line {line_number}: malformed image reference {expanded!r}."
                )
                continue
            if external:
                stage.image = expanded
            else:
                target = aliases.get(expanded)
                if target is None:
                    errors.append(
                        f"Line {line_number}: FROM references unknown stage alias {expanded!r}."
                    )
                    continue
                stage.base_stage = target
                stage.image = None
        stages.append(stage)
        if alias:
            aliases[alias.lower()] = stage_number

    return stages, aliases, errors


def validate_filename(filename: str) -> list[str]:
    if any(fnmatch.fnmatch(filename, pattern) for pattern in FILENAME_PATTERNS):
        return []
    patterns = ", ".join(FILENAME_PATTERNS)
    return [
        f"Dockerfile filename {filename!r} does not match a MintMaker/Renovate pattern. "
        f"Allowed patterns: {patterns}."
    ]


def validate_image(stage: Stage, expected_major: int) -> list[str]:
    errors: list[str] = []
    if stage.image is None:
        return errors

    host, repository, tag, digest = split_image(stage.image)
    if not registry_allowed(host, repository):
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): base image "
            f"{stage.image!r} uses an unapproved registry. Allowed registries are "
            "registry.redhat.io, registry.access.redhat.com, and quay.io/aipcc/base-images."
        )
    if not tag:
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): base image "
            f"{stage.image!r} is missing a tag."
        )
    if not digest:
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): base image "
            f"{stage.image!r} is missing a SHA-256 digest."
        )
    elif not DIGEST_RE.search(f"@{digest}"):
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): base image "
            f"{stage.image!r} has an invalid SHA-256 digest."
        )

    major, conflict = detect_major(repository)
    stage.major = major
    stage.major_conflict = conflict
    if conflict:
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): base image "
            f"{stage.image!r} contains conflicting RHEL/UBI major indicators."
        )
    elif major is None:
        errors.append(
            f"Stage {stage.number} ({stage.alias or 'unnamed'}): unable to determine "
            f"RHEL/UBI major from base image {stage.image!r}."
        )
    return errors


def resolve_stage_bases(stages: list[Stage]) -> None:
    for stage in stages:
        if stage.scratch:
            stage.resolved_base = None
            stage.major = None
        elif stage.base_stage is not None:
            base = stages[stage.base_stage]
            stage.resolved_base = base.resolved_base
            stage.major = base.major
            stage.major_conflict = base.major_conflict
        elif stage.image is not None:
            stage.resolved_base = stage.image


def select_stage(stages: list[Stage], target: Optional[str]) -> Optional[Stage]:
    if target is None:
        return stages[-1] if stages else None
    if target.isdigit():
        number = int(target)
        if 0 <= number < len(stages):
            return stages[number]
        return None
    for stage in stages:
        if stage.alias and stage.alias.lower() == target.lower():
            return stage
    return None


def validate(
    content: str,
    filename: str,
    expected_major: int = 9,
    target: Optional[str] = None,
    skip_mixed: bool = False,
) -> list[str]:
    errors = validate_filename(filename)
    stages, _aliases, parse_errors = parse_stages(content)
    errors.extend(parse_errors)
    if not stages:
        errors.append("Dockerfile contains no FROM stages.")
        return errors

    for stage in stages:
        if stage.scratch:
            errors.append(
                f"Stage {stage.number} ({stage.alias or 'unnamed'}): FROM scratch does not "
                "provide a RHEL/UBI base image."
            )
        elif stage.image is not None:
            errors.extend(validate_image(stage, expected_major))
    resolve_stage_bases(stages)

    if not skip_mixed:
        for stage in stages:
            if stage.major is None:
                continue
            if stage.major != expected_major:
                errors.append(
                    f"Stage {stage.number} ({stage.alias or 'unnamed'}) uses RHEL/UBI "
                    f"{stage.major}, but RHEL_VERSION is {expected_major}."
                )

    selected = select_stage(stages, target)
    if selected is None:
        errors.append(f"Target stage {target!r} was not found.")
    elif selected.major is None:
        errors.append(
            f"Final runtime stage {selected.number} ({selected.alias or 'unnamed'}) has an "
            "unknown RHEL/UBI major."
        )
    elif selected.major != expected_major:
        errors.append(
            f"Final runtime stage {selected.number} ({selected.alias or 'unnamed'}) uses "
            f"RHEL/UBI {selected.major}, but RHEL_VERSION is {expected_major}."
        )

    return errors


def source_filename(source: str, override: Optional[str]) -> str:
    if override:
        return override
    if source.startswith(("http://", "https://")):
        path = urllib.parse.urlparse(source).path
        return path.rstrip("/").rsplit("/", 1)[-1] or "Dockerfile"
    return Path(source).name


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--dockerfile-url", metavar="URL")
    source.add_argument("--dockerfile-path", metavar="PATH")
    parser.add_argument("--filename", help="Override the Dockerfile filename for policy checks")
    parser.add_argument("--rhel-version", type=int, default=9, choices=(9, 10))
    parser.add_argument("--target", help="Runtime stage alias or zero-based stage number")
    parser.add_argument("--skip-mixed-ubi-version-check", action="store_true")
    args = parser.parse_args()

    source_value = args.dockerfile_url or args.dockerfile_path
    if not source_value:
        parser.error("a Dockerfile source is required")

    try:
        content = fetch(source_value)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)

    errors = validate(
        content=content,
        filename=source_filename(source_value, args.filename),
        expected_major=args.rhel_version,
        target=args.target,
        skip_mixed=args.skip_mixed_ubi_version_check,
    )
    if errors:
        print(f"ERROR: Dockerfile policy validation failed with {len(errors)} issue(s):", file=sys.stderr)
        for number, error in enumerate(errors, 1):
            print(f"  {number}. {error}", file=sys.stderr)
        sys.exit(1)
    print("OK: Dockerfile policy validation passed.")


if __name__ == "__main__":
    main()
