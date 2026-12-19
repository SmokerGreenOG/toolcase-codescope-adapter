"""Target path validation and containment helpers.

Every entry point validates the project target before any analysis or write
happens.  A target must exist, be a directory, not be a filesystem root, drive
root or the user's home directory itself, and - when allowed roots are
configured through ``TOOLCASE_CODESCOPE_ALLOWED_ROOTS`` (or ``--allow-root`` on
the CLI) - live inside one of those roots.

The adapter never writes outside the selected project: the only files it can
ask CodeScope to write are CodeScope's own baseline and suppression files at
the project root, and those writes are refused when the path resolves outside
the project through a symlink or junction.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from .errors import (
    InvalidArgument,
    OutsideAllowedRoots,
    PathError,
    TargetNotDirectory,
    TargetNotFound,
    UnsafeTarget,
)

ENV_ALLOWED_ROOTS = "TOOLCASE_CODESCOPE_ALLOWED_ROOTS"
MAX_PATH_LENGTH = 4096
MAX_FILTER_LENGTH = 256


def normalize_for_compare(path: Path | str) -> str:
    """Case-folded, normalized absolute path string for containment checks."""
    return os.path.normcase(os.path.normpath(str(path)))


def is_within(child: Path | str, root: Path | str) -> bool:
    """True when ``child`` equals ``root`` or is nested below it."""
    child_n = normalize_for_compare(child)
    root_n = normalize_for_compare(root)
    if child_n == root_n:
        return True
    prefix = root_n.rstrip("\\/") + os.sep
    return child_n.startswith(prefix)


def _validate_raw_path(raw: object, *, label: str) -> str:
    if isinstance(raw, os.PathLike):
        raw = os.fspath(raw)
    if not isinstance(raw, str):
        raise InvalidArgument(f"{label} must be a path string, got {type(raw).__name__}")
    if not raw.strip():
        raise InvalidArgument(f"{label} must not be empty")
    if "\x00" in raw:
        raise InvalidArgument(f"{label} contains a NUL byte")
    if len(raw) > MAX_PATH_LENGTH:
        raise InvalidArgument(f"{label} exceeds {MAX_PATH_LENGTH} characters")
    return raw


def resolve_allowed_roots(values: Iterable[str] | None = None) -> tuple[Path, ...] | None:
    """Resolve allowed roots from arguments or the environment.

    Returns ``None`` when no restriction is configured.
    """
    if values is None:
        env_value = os.environ.get(ENV_ALLOWED_ROOTS, "")
        values = [part for part in env_value.split(os.pathsep)]
    candidates = [str(value) for value in values if str(value).strip()]
    if not candidates:
        return None
    roots: list[Path] = []
    for candidate in candidates:
        text = _validate_raw_path(candidate, label="allowed root")
        expanded = Path(os.path.expandvars(os.path.expanduser(text)))
        try:
            resolved = expanded.resolve(strict=True)
        except FileNotFoundError:
            raise InvalidArgument(f"allowed root does not exist: {text}") from None
        except OSError as exc:
            raise InvalidArgument(f"allowed root cannot be resolved: {text} ({exc})") from None
        if not resolved.is_dir():
            raise InvalidArgument(f"allowed root is not a directory: {text}")
        roots.append(resolved)
    return tuple(roots)


def _refuse_anchor(path: Path) -> None:
    if path == Path(path.anchor):
        raise UnsafeTarget(
            "refusing to analyse a filesystem root or drive root; select a project directory"
        )


def resolve_target(
    raw: object,
    *,
    allowed_roots: Iterable[str] | None = None,
) -> Path:
    """Validate and resolve a project directory.

    ``allowed_roots=None`` reads ``TOOLCASE_CODESCOPE_ALLOWED_ROOTS``; pass an
    empty sequence to explicitly disable an environment restriction.
    """
    text = _validate_raw_path(raw, label="target")
    expanded = Path(os.path.expandvars(os.path.expanduser(text)))
    try:
        resolved = expanded.resolve(strict=True)
    except FileNotFoundError:
        raise TargetNotFound(f"target does not exist: {text}") from None
    except OSError as exc:
        raise PathError(f"target cannot be resolved: {text} ({exc})") from None
    if not resolved.is_dir():
        raise TargetNotDirectory(f"target must be a directory: {text}")
    _refuse_anchor(resolved)
    home = Path.home().resolve()
    if resolved == home:
        raise UnsafeTarget(
            "refusing to analyse the user home directory itself; select a project directory"
        )
    roots = resolve_allowed_roots(allowed_roots)
    if roots is not None and not any(is_within(resolved, root) for root in roots):
        raise OutsideAllowedRoots(
            "target is outside the configured allowed roots",
            details={"target": str(resolved), "allowed_roots": [str(root) for root in roots]},
        )
    return resolved


def ensure_write_within(root: Path, candidate: Path, *, label: str) -> Path:
    """Refuse a write target that escapes ``root`` through layout or symlink."""
    parent = candidate.parent.resolve(strict=True)
    if not is_within(parent, root):
        raise UnsafeTarget(f"refusing to write {label} outside the project directory")
    result = parent / candidate.name
    if result.is_symlink():
        try:
            link_target = result.resolve(strict=True)
        except FileNotFoundError:
            link_target = result.parent.resolve() / os.readlink(result)
        if not is_within(link_target, root):
            raise UnsafeTarget(
                f"refusing to write {label} through a symlink that leaves the project directory"
            )
    return result


def validate_file_filter(value: object) -> str | None:
    """Validate the optional ``file`` filter (glob or substring on relative paths)."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidArgument("file filter must be a string")
    text = value.strip()
    if not text:
        return None
    if "\x00" in text:
        raise InvalidArgument("file filter contains a NUL byte")
    if len(text) > MAX_FILTER_LENGTH:
        raise InvalidArgument(f"file filter exceeds {MAX_FILTER_LENGTH} characters")
    lowered = text.lower().replace("\\", "/")
    if lowered.startswith("/") or (len(lowered) > 1 and lowered[1] == ":") or lowered.startswith("~"):
        raise InvalidArgument("file filter must be relative to the project root, not absolute")
    parts = [part for part in lowered.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise InvalidArgument("file filter must not contain parent directory segments")
    return text


def normalize_relative(path_value: object) -> str:
    """Normalize an engine-reported relative path to forward slashes."""
    if not isinstance(path_value, str):
        return ""
    text = path_value.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text
