"""Command line interface for the ToolCase CodeScope adapter.

Usage::

    toolcase-codescope-adapter [global options] <operation> [operation options]

Every operation's options come from the declarative catalogue in
``operations.py`` so CLI flags, ToolCase tool schemas and runtime validation
can never drift apart.  ``--json`` prints the stable result envelope
(``toolcase.codescope.result/v1``); the default output is a compact human
summary.  Exit codes: 0 success (with or without findings), 2 error,
3 incomplete analysis.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from . import __version__
from . import engine
from . import summarize as sm
from .operations import OPERATIONS, OPERATIONS_BY_NAME, Operation


def _write(stream: Any, text: str) -> None:
    """Write UTF-8 text safely regardless of the console code page."""
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8", "replace"))
        buffer.flush()
    else:  # pragma: no cover - replaced streams in tests
        stream.write(text)
        stream.flush()


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


def _add_operation_params(parser: argparse.ArgumentParser, operation: Operation) -> None:
    for param in operation.params:
        name = param["name"]
        flag = _flag(name)
        ptype = param["type"]
        help_text = param.get("description", "")
        if ptype == "boolean":
            parser.add_argument(flag, dest="p_" + name, action="store_true", default=None, help=help_text)
        elif ptype == "integer":
            parser.add_argument(
                flag,
                dest="p_" + name,
                type=int,
                default=None,
                required=bool(param.get("required")),
                help=help_text,
            )
        elif ptype == "array":
            enum = param.get("enum")
            if enum:
                help_text += " Choices: " + ", ".join(enum) + "."
            parser.add_argument(
                flag,
                dest="p_" + name,
                action="append",
                default=None,
                metavar="VALUE",
                required=bool(param.get("required")),
                help=help_text + " Repeat the option per value.",
            )
        else:
            kwargs: dict[str, Any] = {
                "dest": "p_" + name,
                "default": None,
                "required": bool(param.get("required")),
                "help": help_text,
            }
            if param.get("enum"):
                kwargs["choices"] = list(param["enum"])
                kwargs["metavar"] = "{" + ",".join(param["enum"]) + "}"
            parser.add_argument(flag, **kwargs)


def _add_global_options(parser: argparse.ArgumentParser, *, subcommand: bool) -> None:
    """Global flags accepted before and after the operation name."""
    default: Any = argparse.SUPPRESS if subcommand else None
    bool_default: Any = argparse.SUPPRESS if subcommand else False
    parser.add_argument(
        "--json",
        action="store_true",
        default=bool_default,
        help="Print the result envelope as JSON (schema toolcase.codescope.result/v1).",
    )
    parser.add_argument(
        "--allow-write",
        action="store_true",
        default=bool_default,
        help="Permit operations that write into the project (baseline save, suppression add/remove).",
    )
    parser.add_argument(
        "--allow-write-operation",
        action="append",
        default=default,
        metavar="NAME",
        help=(
            "Permit one named write operation (repeatable, for example baseline_save). "
            "--allow-write still permits every write operation."
        ),
    )
    parser.add_argument(
        "--allow-root",
        action="append",
        default=default,
        metavar="PATH",
        help=(
            "Restrict analysis targets to this directory tree (repeatable). Overrides "
            "TOOLCASE_CODESCOPE_ALLOWED_ROOTS."
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="toolcase-codescope-adapter",
        description=(
            "Optional adapter between ToolCase and Sabine CodeScope. Translates "
            "requests, normalises results, never re-implements analysis."
        ),
        epilog=(
            "Global options may come before or after the operation. Examples: "
            "'toolcase-codescope-adapter --json status'; "
            "'toolcase-codescope-adapter analyze --target D:/Projects/demo'; "
            "'toolcase-codescope-adapter --allow-write baseline-save --target D:/Projects/demo'. "
            "Operation names may use '-' or '_' (baseline-save equals baseline_save)."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    _add_global_options(parser, subcommand=False)
    subparsers = parser.add_subparsers(dest="_operation", metavar="OPERATION")
    for operation in OPERATIONS:
        sub = subparsers.add_parser(
            operation.name.replace("_", "-"),
            aliases=[operation.name],
            help=operation.title,
            description=operation.description,
        )
        sub.set_defaults(_operation=operation.name)
        _add_global_options(sub, subcommand=True)
        _add_operation_params(sub, operation)
    return parser


def _format_finding_line(finding: dict[str, Any]) -> str:
    severity = str(finding.get("severity") or "info")
    category = str(finding.get("category") or "?")
    rule = str(finding.get("rule") or finding.get("type") or "?")
    location = str(finding.get("file") or "")
    if finding.get("line"):
        location += f":{finding.get('line')}"
    message = str(finding.get("message") or "")
    return f"- [{severity}] {category}/{rule} {location} {message}".rstrip()


def render_human(envelope: dict[str, Any]) -> tuple[str, str]:
    """Return ``(stdout_text, stderr_text)`` for a human-readable summary."""
    status = envelope.get("status")
    operation = envelope.get("operation", "?")
    meta = envelope.get("meta") or {}
    error = envelope.get("error")
    if status == "error" and isinstance(error, dict):
        lines = [f"error [{error.get('code', 'ADAPTER_ERROR')}]: {error.get('message', '')}"]
        details = error.get("details")
        if details:
            lines.append("details: " + json.dumps(details, ensure_ascii=False, default=str))
        data = envelope.get("data") or {}
        if data:
            lines.append("partial data:")
            lines.append(json.dumps(data, ensure_ascii=False, indent=2, default=str))
        if envelope.get("findings"):
            lines.append("findings:")
            lines.extend(_format_finding_line(item) for item in envelope["findings"])
        lines.append(f"exit: {meta.get('error_code') or 'error'}")
        return "", "\n".join(lines) + "\n"
    lines = [
        f"operation: {operation}",
        f"status: {status}",
    ]
    if envelope.get("target"):
        lines.append(f"target: {envelope['target']}")
    total = meta.get("findings_total", 0)
    returned = meta.get("findings_returned", len(envelope.get("findings") or []))
    lines.append(
        f"findings: {total} total, {returned} returned"
        + (" (truncated)" if meta.get("truncated") else "")
    )
    lines.append(f"duration_ms: {meta.get('duration_ms')}  tokens_estimate: {meta.get('tokens_estimate')}")
    data = envelope.get("data") or {}
    stdout_lines: list[str] = []
    if operation == "report" and isinstance(data.get("report"), str):
        stdout_lines.extend(lines)
        stdout_lines.append("")
        stdout_lines.append(data["report"])
        return "\n".join(stdout_lines) + ("\n" if not data["report"].endswith("\n") else ""), ""
    stdout_lines.extend(lines)
    if data:
        stdout_lines.append("data:")
        stdout_lines.append(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    findings = envelope.get("findings") or []
    if findings and operation != "report":
        stdout_lines.append("findings:")
        stdout_lines.extend(_format_finding_line(item) for item in findings)
    return "\n".join(stdout_lines) + "\n", ""


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        namespace = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return int(exc.code or 0)
    operation_name = getattr(namespace, "_operation", None)
    if not operation_name:
        parser.print_help(sys.stderr)
        return 2
    operation_name = str(operation_name).replace("-", "_")
    operation = OPERATIONS_BY_NAME[operation_name]
    params: dict[str, Any] = {}
    for param in operation.params:
        value = getattr(namespace, "p_" + param["name"], None)
        if value is not None:
            params[param["name"]] = value
    allowed_roots = namespace.allow_root if namespace.allow_root else None
    allowed_write_operations = namespace.allow_write_operation or None
    try:
        envelope, exit_code = engine.execute(
            operation_name,
            params,
            allow_write=bool(namespace.allow_write),
            allowed_write_operations=allowed_write_operations,
            allowed_roots=allowed_roots,
        )
    except KeyboardInterrupt:  # pragma: no cover - interactive interrupt
        _write(sys.stderr, "interrupted\n")
        return 130
    except Exception as exc:  # pragma: no cover - engine.execute never raises for expected errors
        _write(sys.stderr, f"error: {type(exc).__name__}: {sm.clean_text(exc, 200)}\n")
        return 2
    if namespace.json:
        _write(sys.stdout, json.dumps(envelope, ensure_ascii=False, indent=2, default=str) + "\n")
    else:
        stdout_text, stderr_text = render_human(envelope)
        if stdout_text:
            _write(sys.stdout, stdout_text)
        if stderr_text:
            _write(sys.stderr, stderr_text)
    return int(exit_code)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
