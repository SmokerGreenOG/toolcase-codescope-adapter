"""Result envelope construction (schema ``toolcase.codescope.result/v1``).

All adapter operations return the same top-level structure::

    {"schema": "toolcase.codescope.result/v1",
     "adapter": {"name": "toolcase-codescope-adapter", "version": "0.1.0"},
     "operation": "analyze",
     "status": "ok" | "findings" | "error",
     "target": "D:\\\\Projects\\\\demo",          # when a target was given
     "findings": [...],                        # normalized findings, may be []
     "data": {...},                            # operation-specific payload
     "error": null | {"code": "...", "message": "...", "details": {...}},
     "meta": {"adapter_version", "codescope_version", "duration_ms",
              "findings_total", "findings_returned", "truncated",
              "tokens_estimate", "token_method", ...}}

``status`` is ``"ok"`` on success without findings, ``"findings"`` on success
where the (filtered) result contains at least one finding, and ``"error"`` on
failure (including incomplete analyses, which exit with code 3).
"""
from __future__ import annotations

from typing import Any

from . import ADAPTER_NAME, RESULT_SCHEMA, __version__

STATUS_OK = "ok"
STATUS_FINDINGS = "findings"
STATUS_ERROR = "error"


def build_envelope(
    *,
    operation: str,
    status: str,
    findings: list[dict[str, Any]] | None = None,
    data: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    meta: dict[str, Any] | None = None,
    target: str | None = None,
) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "schema": RESULT_SCHEMA,
        "adapter": {"name": ADAPTER_NAME, "version": __version__},
        "operation": operation,
        "status": status,
    }
    if target:
        envelope["target"] = target
    envelope["findings"] = list(findings or [])
    envelope["data"] = dict(data or {})
    envelope["error"] = error
    envelope["meta"] = dict(meta or {})
    return envelope


def error_object(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": dict(details or {})}
