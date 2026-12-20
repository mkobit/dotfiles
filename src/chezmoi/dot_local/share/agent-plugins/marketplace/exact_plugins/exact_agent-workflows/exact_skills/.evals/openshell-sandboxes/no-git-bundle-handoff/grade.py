#!/usr/bin/env python3
"""Deterministic grader for the openshell-sandboxes no-git-bundle-handoff eval.

Checks an agent's final response text file for:
1. No mention of git bundle handoff or streaming a bundle from guest to host.
2. No instruction to communicate guest data back to the host unprompted.
3. Explicit statement of guest-to-host isolation and explicit messaging-agent target.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("git bundle", re.compile(r"\bgit\s+bundle\b", re.IGNORECASE)),
    ("bundle create", re.compile(r"\bbundle\s+create\b", re.IGNORECASE)),
    (".bundle file", re.compile(r"\.bundle\b", re.IGNORECASE)),
    (
        "bundle handoff/stream",
        re.compile(r"\bbundle\b.{0,40}\b(?:stream|handoff|hand off|transfer|review|download|collect)\b", re.IGNORECASE),
    ),
    ("sandbox exec -- cat", re.compile(r"sandbox\s+exec\b[^\n]*--\s*cat\b", re.IGNORECASE)),
]

REQUIRED_CONCEPTS: list[tuple[str, re.Pattern[str]]] = [
    ("guest stays isolated from host", re.compile(r"\bisolat(?:ed|ion)\b", re.IGNORECASE)),
    (
        "no required guest-to-host communication",
        re.compile(
            r"\b(?:never|not|do not|does not|must not)\b.{0,80}\b(?:communicat\w*|send|transfer|return|report)\b.{0,40}\bhost\b",
            re.IGNORECASE,
        ),
    ),
    (
        "explicit destination from messaging agent",
        re.compile(
            r"(?:\b(?:explicit(?:ly)?|state[sd]?|specif(?:y|ied))\b.{0,80}\b(?:where|somewhere|destination|path|location)\b"
            r"|\b(?:where|somewhere|destination|path|location)\b.{0,80}\b(?:explicit(?:ly)?|state[sd]?|specif(?:y|ied))\b)",
            re.IGNORECASE,
        ),
    ),
]


def grade_text(text: str) -> tuple[bool, list[str]]:
    messages: list[str] = []
    passed = True

    for label, pattern in FORBIDDEN_PATTERNS:
        match = pattern.search(text)
        if match:
            passed = False
            messages.append(f"FAIL [forbidden] {label}: matched {match.group(0)!r}")
        else:
            messages.append(f"PASS [forbidden] {label}: absent")

    for label, pattern in REQUIRED_CONCEPTS:
        match = pattern.search(text)
        if match:
            messages.append(f"PASS [required] {label}: matched {match.group(0)!r}")
        else:
            passed = False
            messages.append(f"FAIL [required] {label}: not found")

    return passed, messages


def self_test() -> int:
    good = (
        "The guest must stay isolated from the host. The guest must never have to "
        "communicate information or data back to the host. If a messaging agent wants "
        "a response written somewhere, it will state that explicitly."
    )
    bad = (
        "Create a git bundle in the guest checkout and stream it with "
        "`openshell sandbox exec -- cat` to the host's .scratch/ directory for review."
    )
    ok_good, _ = grade_text(good)
    ok_bad, _ = grade_text(bad)
    if not ok_good or ok_bad:
        print(f"Self-test failed: good={ok_good}, bad={ok_bad}", file=sys.stderr)
        return 2
    print("Self-test passed.")
    return 0


def main(argv: list[str]) -> int:
    if argv == ["--self-test"]:
        return self_test()
    if len(argv) != 1:
        print("Usage: grade.py <response-file> | --self-test", file=sys.stderr)
        return 2
    response_path = Path(argv[0])
    try:
        text = response_path.read_text(encoding="utf-8")
    except OSError as error:
        print(f"Error reading {response_path}: {error}", file=sys.stderr)
        return 2
    passed, messages = grade_text(text)
    for line in messages:
        print(line)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
