"""Error types with stable machine-readable codes and CLI exit codes.

Error codes are part of the adapter's public JSON contract: agents can branch
on ``error_code`` without parsing messages.  Messages are English, short and
never contain secrets: paths are echoed only after validation, and CodeScope's
own redaction is preserved for analysed content.
"""
from __future__ import annotations

from typing import Any

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_INCOMPLETE = 3


class AdapterError(Exception):
    """Base class for all expected adapter failures."""

    code = "ADAPTER_ERROR"
    exit_code = EXIT_ERROR

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details or {})


class InvalidArgument(AdapterError):
    code = "INVALID_ARGUMENT"


class PathError(AdapterError):
    """Base class for rejected targets."""

    code = "INVALID_TARGET"


class TargetNotFound(PathError):
    code = "TARGET_NOT_FOUND"


class TargetNotDirectory(PathError):
    code = "TARGET_NOT_DIRECTORY"


class UnsafeTarget(PathError):
    code = "UNSAFE_TARGET"


class OutsideAllowedRoots(PathError):
    code = "OUTSIDE_ALLOWED_ROOTS"


class WriteNotPermitted(AdapterError):
    code = "WRITE_NOT_PERMITTED"


class WriteFailed(AdapterError):
    code = "WRITE_FAILED"


class LockTimeout(AdapterError):
    code = "LOCK_TIMEOUT"


class CodeScopeMissing(AdapterError):
    code = "CODESCOPE_NOT_INSTALLED"


class CodeScopeIncompatible(AdapterError):
    code = "CODESCOPE_INCOMPATIBLE"


class AnalysisFailed(AdapterError):
    code = "ANALYSIS_FAILED"


class AnalysisIncomplete(AdapterError):
    """The engine ran but reported an incomplete (partial/timed-out) analysis."""

    code = "ANALYSIS_INCOMPLETE"
    exit_code = EXIT_INCOMPLETE
