"""ToolCase plugin entry and subprocess runner for the CodeScope adapter.

This module is loaded in two ways:

1. **Plugin discovery** - ToolCase's optional plugin layer imports this module
   through the ``toolcase.tools`` entry point.  It exposes the plugin API
   version, JSON-serialisable tool entries derived from the same operation
   catalogue as the CLI (``operations.py``), and a command builder.
2. **Subprocess runner** - when an agent calls one of those tools, ToolCase's
   MCP server executes this file as a script with ``--tool`` and
   ``--json-args``.  It runs the adapter engine and prints one ToolCase
   ``toolcase.result/v1`` envelope on stdout.

The adapter never requires ToolCase for its own CLI or analysis; this module
is only used when ToolCase is present.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from toolcase_codescope_adapter import __version__, engine
from toolcase_codescope_adapter import summarize as sm
from toolcase_codescope_adapter.operations import OPERATIONS, OPERATIONS_BY_NAME, Operation

try:  # ToolCase is importable whenever it launches this module
    from toolcase_core.output import SCHEMA as TOOLCASE_SCHEMA  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - standalone use without ToolCase
    TOOLCASE_SCHEMA = "toolcase.result/v1"

PLUGIN_API_VERSION = 1

_TOOL_PREFIX = "codescope_"
_TOOL_TO_OP: dict[str, str] = {f"{_TOOL_PREFIX}{op.name}": op.name for op in OPERATIONS}


def _entry_name(operation: Operation) -> str:
    return f"{_TOOL_PREFIX}{operation.name}"


def tool_entries() -> list[dict[str, Any]]:
    """Registry-style tool entries for every adapter operation."""
    entries: list[dict[str, Any]] = []
    for operation in OPERATIONS:
        tags = list(dict.fromkeys(("codescope", "code-analysis", "static-analysis", *operation.tags)))
        entries.append(
            {
                "name": _entry_name(operation),
                "mcp_name": _entry_name(operation),
                "description": operation.description,
                "category": "CodeScope",
                "risk": operation.risk,
                "read_only": operation.read_only,
                "needs_approval": operation.needs_approval,
                "tags": tags,
                "timeout": int(operation.timeout) + 30,
                "params": [dict(param) for param in operation.params],
            }
        )
    return entries


def build_command(tool_name: str, arguments: dict[str, Any]) -> list[str]:
    """Return argv (without interpreter) for one ToolCase plugin call."""
    if tool_name not in _TOOL_TO_OP:
        raise ValueError(f"unknown CodeScope adapter tool: {tool_name!r}")
    encoded = json.dumps(arguments or {}, ensure_ascii=False, separators=(",", ":"))
    return [str(Path(__file__).resolve()), "--tool", tool_name, "--json-args", encoded]


def _write_stdout(text: str) -> None:
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8", "replace"))
        buffer.flush()
    else:  # pragma: no cover
        sys.stdout.write(text)
        sys.stdout.flush()


def _summary(tool: str, adapter_envelope: dict[str, Any]) -> str:
    status = adapter_envelope.get("status")
    error = adapter_envelope.get("error")
    meta = adapter_envelope.get("meta") or {}
    if status == "error" and isinstance(error, dict):
        return f"{tool}: {error.get('code')}: {sm.clean_text(error.get('message'), 200)}"
    if status == "findings":
        text = f"{tool}: {meta.get('findings_total', 0)} finding(s), {meta.get('findings_returned', 0)} returned"
        if meta.get("truncated"):
            text += " (truncated)"
        return text
    operation = adapter_envelope.get("operation")
    data = adapter_envelope.get("data") or {}
    if operation == "status" and isinstance(data, dict):
        codescope = data.get("codescope") or {}
        integration = data.get("integration") or {}
        return (
            f"{tool}: CodeScope {codescope.get('version') or 'not detected'}, "
            f"ToolCase {((data.get('toolcase') or {}).get('version')) or 'not detected'}, "
            f"mode {integration.get('mode') or 'unknown'}"
        )
    if operation == "baseline_save" and isinstance(data, dict) and data.get("saved"):
        return f"{tool}: saved {data.get('findings_recorded', 0)} findings to {data.get('file')}"
    if operation in ("suppress_add", "suppress_remove") and isinstance(data, dict):
        return f"{tool}: active suppressions {data.get('active', 0)}"
    return f"{tool}: ok"


def to_toolcase_envelope(tool: str, adapter_envelope: dict[str, Any], exit_code: int) -> dict[str, Any]:
    """Translate the adapter envelope into a ToolCase ``toolcase.result/v1`` envelope."""
    status = str(adapter_envelope.get("status") or "error")
    meta = dict(adapter_envelope.get("meta") or {})
    data = adapter_envelope.get("data") or {}
    findings = adapter_envelope.get("findings") or []
    error = adapter_envelope.get("error")
    total = int(meta.get("findings_total", len(findings)) or 0)
    returned = int(meta.get("findings_returned", len(findings)) or 0)
    truncated = bool(meta.get("truncated", False))
    tc_meta: dict[str, Any] = {
        **meta,
        "findings_total": total,
        "findings_returned": returned,
        "truncated": truncated,
        "findings_source": "adapter",
        "adapter": adapter_envelope.get("adapter"),
        "adapter_schema": adapter_envelope.get("schema"),
        "adapter_version": meta.get("adapter_version", __version__),
    }
    result: dict[str, Any] = {
        "schema": TOOLCASE_SCHEMA,
        "tool": tool,
        "status": status,
        "exit_code": int(exit_code),
        "summary": _summary(tool, adapter_envelope),
        "findings": findings,
        "data": data if data else None,
        "meta": tc_meta,
    }
    if status == "error" and isinstance(error, dict):
        result["error"] = f"{error.get('code')}: {sm.clean_text(error.get('message'), 300)}"
        tc_meta["error_code"] = error.get("code")
        if error.get("details") is not None:
            tc_meta["error_details"] = error.get("details")
    if adapter_envelope.get("target"):
        result["target"] = adapter_envelope["target"]
    if truncated:
        detail = meta.get("detail")
        if status == "error":
            hint = "The analysis was incomplete; see meta.error_code and retry with a higher timeout if applicable."
        elif detail == "summary":
            hint = (
                "Findings are summarised, not listed. Re-run with detail='findings' (optionally a "
                "higher limit) for the normalised findings list."
            )
        else:
            hint = "More findings exist than were returned. Raise limit (max 200) for more."
        result["hint"] = hint
    return result


def _plain_error(tool: str, code: str, message: str) -> dict[str, Any]:
    return {
        "schema": TOOLCASE_SCHEMA,
        "tool": tool,
        "status": "error",
        "exit_code": 2,
        "summary": f"{tool}: {code}: {message}",
        "error": f"{code}: {message}",
        "findings": [],
        "data": None,
        "meta": {
            "findings_total": 0,
            "findings_returned": 0,
            "truncated": False,
            "findings_source": "adapter",
            "adapter": "toolcase-codescope-adapter",
            "adapter_version": __version__,
            "error_code": code,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="toolcase-entry",
        description="ToolCase plugin runner for the CodeScope adapter (internal).",
    )
    parser.add_argument("--tool", required=True, help="Adapter tool name, e.g. codescope_analyze.")
    parser.add_argument("--json-args", required=True, help="JSON object with tool arguments.")
    parser.add_argument(
        "--allow-write",
        action="store_true",
        help="Permit write operations (forwarded by ToolCase only in write mode).",
    )
    try:
        namespace = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        if exc.code not in (0, None):
            _write_stdout(json.dumps(_plain_error("unknown", "INVALID_ARGUMENT", "invalid runner arguments"), ensure_ascii=False) + "\n")
        return int(exc.code or 0)
    tool = namespace.tool
    operation_name = _TOOL_TO_OP.get(tool)
    if operation_name is None:
        _write_stdout(json.dumps(_plain_error(tool, "INVALID_ARGUMENT", f"unknown CodeScope adapter tool: {tool}"), ensure_ascii=False) + "\n")
        return 2
    try:
        params = json.loads(namespace.json_args)
    except json.JSONDecodeError as exc:
        _write_stdout(json.dumps(_plain_error(tool, "INVALID_ARGUMENT", f"--json-args is not valid JSON: {exc}"), ensure_ascii=False) + "\n")
        return 2
    if not isinstance(params, dict):
        _write_stdout(json.dumps(_plain_error(tool, "INVALID_ARGUMENT", "--json-args must be a JSON object"), ensure_ascii=False) + "\n")
        return 2
    assert operation_name in OPERATIONS_BY_NAME
    adapter_envelope, exit_code = engine.execute(
        operation_name, params, allow_write=bool(namespace.allow_write)
    )
    envelope = to_toolcase_envelope(tool, adapter_envelope, exit_code)
    _write_stdout(json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), default=str) + "\n")
    return int(exit_code)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
