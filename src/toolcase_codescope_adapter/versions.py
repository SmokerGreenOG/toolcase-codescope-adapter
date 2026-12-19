"""Minimal version parsing and comparison without third-party dependencies.

Only plain release versions and post-releases are accepted (``2.3.0``,
``2.3.0.post21``), which covers the versions both integration partners use.
Anything else returns ``None`` instead of being guessed at.
"""
from __future__ import annotations

import re

_PATTERN = re.compile(r"^\s*v?(\d+(?:\.\d+)*)(?:\.?post(\d+))?\s*$", re.IGNORECASE)
VersionKey = tuple[tuple[int, int, int], int]


def parse_version(text: object) -> VersionKey | None:
    """Return ``((major, minor, micro), post)`` or ``None`` when unparseable."""
    if not isinstance(text, str):
        return None
    match = _PATTERN.match(text)
    if not match:
        return None
    parts = [int(part) for part in match.group(1).split(".")]
    parts = (parts + [0, 0, 0])[:3]
    post = int(match.group(2) or 0)
    return ((parts[0], parts[1], parts[2]), post)


def compare_versions(left: object, right: object) -> int | None:
    """Return -1, 0, 1, or ``None`` when either version is unparseable."""
    left_key = parse_version(left)
    right_key = parse_version(right)
    if left_key is None or right_key is None:
        return None
    return (left_key > right_key) - (left_key < right_key)


def version_at_least(installed: object, minimum: object) -> bool | None:
    """Return True/False when both versions parse, ``None`` otherwise."""
    result = compare_versions(installed, minimum)
    return None if result is None else result >= 0
