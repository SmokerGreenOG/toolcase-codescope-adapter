"""Operation catalogue: one schema for CLI flags and ToolCase tools.

Every adapter operation is declared once here.  The CLI argument parser, the
ToolCase entry-point provider and runtime validation are all generated from
these declarations, so the surfaces cannot drift apart.

Parameters are JSON-friendly dicts with the keys ``name``, ``type``
(``string``, ``integer``, ``boolean`` or ``array``), ``description``,
``required`` (optional, default False), ``default`` (optional), ``enum``
(optional), ``minimum`` / ``maximum`` (optional, integers), and ``item_type``
(optional, for arrays).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .errors import InvalidArgument

SEVERITIES = ("info", "low", "medium", "high")
DETAILS = ("summary", "findings", "full")
CATEGORIES = ("security", "dead_code", "complexity", "dependencies", "delta", "git", "health")
REPORT_FORMATS = ("markdown", "sarif", "terminal", "json")
TARGET_REQUIRED_DESCRIPTION = "Project directory to analyse (absolute, or relative to the current directory)."


@dataclass(frozen=True)
class Operation:
    name: str
    title: str
    description: str
    params: tuple[dict[str, Any], ...]
    requires: tuple[str, ...]
    read_only: bool = True
    risk: str = "Low"
    needs_approval: bool = False
    timeout: int = 120
    kind: str = "Analyse"
    category: str = "Code Intelligence"
    tags: tuple[str, ...] = ("codescope",)

    def defaults(self) -> dict[str, Any]:
        return {p["name"]: p["default"] for p in self.params if "default" in p}


def _target() -> dict[str, Any]:
    return {
        "name": "target",
        "type": "string",
        "required": True,
        "description": TARGET_REQUIRED_DESCRIPTION,
    }


def _detail() -> dict[str, Any]:
    return {
        "name": "detail",
        "type": "string",
        "enum": list(DETAILS),
        "default": "summary",
        "description": (
            "summary = compact counts only (default); findings = normalized findings list; "
            "full = findings with raw engine records and expanded sections."
        ),
    }


def _limit() -> dict[str, Any]:
    return {
        "name": "limit",
        "type": "integer",
        "default": 20,
        "minimum": 1,
        "maximum": 200,
        "description": "Maximum number of findings (or list items) returned.",
    }


def _min_severity() -> dict[str, Any]:
    return {
        "name": "min_severity",
        "type": "string",
        "enum": list(SEVERITIES),
        "description": "Return only findings at or above this severity (info < low < medium < high).",
    }


def _category() -> dict[str, Any]:
    return {
        "name": "category",
        "type": "array",
        "item_type": "string",
        "enum": list(CATEGORIES),
        "description": "Restrict sections and findings to these categories. Repeat the flag per category.",
    }


def _file() -> dict[str, Any]:
    return {
        "name": "file",
        "type": "string",
        "description": (
            "Substring or glob matched against project-relative finding paths, "
            "for example 'src/*.py' or 'auth'."
        ),
    }


def _cache() -> dict[str, Any]:
    return {
        "name": "cache",
        "type": "boolean",
        "default": False,
        "description": (
            "Enable CodeScope's authenticated per-file security cache in the user cache "
            "directory; unchanged files are reused on later scans."
        ),
    }


def _scan_timeout() -> dict[str, Any]:
    return {
        "name": "timeout",
        "type": "integer",
        "minimum": 5,
        "maximum": 3600,
        "description": "Scan time limit in seconds; an exceeded limit reports an incomplete analysis.",
    }


def _write_flag_note(text: str) -> str:
    return text + " This tool writes inside the project and requires explicit write permission."


OPERATIONS: tuple[Operation, ...] = (
    Operation(
        name="status",
        title="Integration status",
        description=(
            "Check whether ToolCase and Sabine CodeScope are installed in this Python "
            "environment, which versions and capabilities are available, and whether the "
            "integration is compatible. Needs no project target."
        ),
        params=(),
        requires=(),
        timeout=60,
    ),
    Operation(
        name="analyze",
        title="Full CodeScope analysis",
        description=(
            "Run CodeScope's full codebase analysis on a project: health score, security, "
            "dead code, complexity, dependencies, git churn and baseline delta. Returns a "
            "compact summary by default; raise detail for findings."
        ),
        params=(
            _target(),
            _detail(),
            _limit(),
            _min_severity(),
            _category(),
            _file(),
            _cache(),
            {
                "name": "skip_git",
                "type": "boolean",
                "default": False,
                "description": "Skip git churn analysis.",
            },
            {
                "name": "skip_security",
                "type": "boolean",
                "default": False,
                "description": "Skip the security scan.",
            },
            _scan_timeout(),
        ),
        requires=("analysis",),
        timeout=300,
    ),
    Operation(
        name="health",
        title="Quick project health",
        description=(
            "Fast CodeScope health score from project structure metadata only: language and "
            "file counts, heuristic score and grade, release-readiness gates. No deep analysis."
        ),
        params=(_target(),),
        requires=("health",),
        timeout=120,
    ),
    Operation(
        name="security",
        title="Security scan",
        description=(
            "CodeScope security scan for hardcoded secrets and unsafe code patterns. A "
            "lightweight pattern scanner that complements, not replaces, dedicated SAST tools."
        ),
        params=(_target(), _detail(), _limit(), _min_severity(), _file()),
        requires=("security",),
        timeout=300,
    ),
    Operation(
        name="dead_code",
        title="Dead code scan",
        description=(
            "CodeScope dead-code scan: unused functions, classes and imports with reference "
            "count, classification, confidence and fingerprints."
        ),
        params=(_target(), _detail(), _limit(), _file()),
        requires=("dead_code",),
        timeout=300,
    ),
    Operation(
        name="complexity",
        title="Complexity report",
        description=(
            "CodeScope complexity report: per-file and per-function McCabe hotspots, largest "
            "files and average complexity."
        ),
        params=(_target(), _detail(), _limit(), _file()),
        requires=("complexity",),
        timeout=300,
    ),
    Operation(
        name="deps",
        title="Dependency analysis",
        description=(
            "CodeScope dependency analysis: internal import graph, circular dependencies, "
            "orphan files and most-depended modules."
        ),
        params=(_target(), _detail(), _limit(), _file()),
        requires=("dependencies",),
        timeout=300,
    ),
    Operation(
        name="git_churn",
        title="Git churn analysis",
        description=(
            "CodeScope git churn analysis: commit and bug-commit rates, churn risk level and "
            "hotspot files for the recent history of the repository."
        ),
        params=(
            _target(),
            {
                "name": "days",
                "type": "integer",
                "default": 90,
                "minimum": 1,
                "maximum": 3650,
                "description": "Number of days of git history to analyse.",
            },
            _detail(),
            _limit(),
        ),
        requires=("git_churn",),
        timeout=120,
    ),
    Operation(
        name="inventory",
        title="Project inventory",
        description=(
            "CodeScope project inventory: files by category and language, largest files and "
            "files skipped by the scan policy."
        ),
        params=(_target(), _detail(), _limit(), _file()),
        requires=("inventory",),
        timeout=120,
    ),
    Operation(
        name="baseline",
        title="Baseline comparison",
        description=(
            "Compare the current project with its saved CodeScope baseline and report new, "
            "resolved and unchanged findings (regression detection)."
        ),
        params=(_target(), _detail(), _limit(), _min_severity(), _file()),
        requires=("regression",),
        timeout=300,
    ),
    Operation(
        name="suppressions",
        title="List suppressions",
        description=(
            "List CodeScope suppressions recorded in the project's .codescope-suppressions.yaml "
            "file, with fingerprints, reasons and authors."
        ),
        params=(_target(), _file(), _limit()),
        requires=("suppressions",),
        timeout=60,
    ),
    Operation(
        name="report",
        title="Structured report",
        description=(
            "Render a structured CodeScope report for the project in markdown, sarif, terminal "
            "or json format. Large output: request only when the full report is needed."
        ),
        params=(
            _target(),
            {
                "name": "format",
                "type": "string",
                "enum": list(REPORT_FORMATS),
                "default": "markdown",
                "description": "Report format to render.",
            },
            _scan_timeout(),
        ),
        requires=("reports",),
        timeout=300,
    ),
    Operation(
        name="baseline_save",
        title="Save baseline",
        description=_write_flag_note(
            "Save the current CodeScope findings as the project baseline "
            "(.codescope-baseline.json) for later regression checks."
        ),
        params=(_target(), _scan_timeout()),
        requires=("baseline",),
        read_only=False,
        risk="Medium",
        needs_approval=True,
        timeout=300,
        kind="Modify",
        tags=("codescope", "Filesystem", "Writes Files", "Needs Approval"),
    ),
    Operation(
        name="suppress_add",
        title="Add suppression",
        description=_write_flag_note(
            "Add a CodeScope suppression for one finding fingerprint with a reason "
            "(.codescope-suppressions.yaml)."
        ),
        params=(
            _target(),
            {
                "name": "fingerprint",
                "type": "string",
                "required": True,
                "description": "Fingerprint of the finding to suppress (reported on findings).",
            },
            {
                "name": "reason",
                "type": "string",
                "required": True,
                "description": "Why this finding is accepted; stored in the suppression file.",
            },
            {
                "name": "author",
                "type": "string",
                "description": "Name recorded as suppression author (defaults to the OS user name).",
            },
            {
                "name": "category",
                "type": "string",
                "description": "Finding category recorded with the suppression, for example security.",
            },
            {
                "name": "file_path",
                "type": "string",
                "description": "Project-relative file path recorded with the suppression.",
            },
            {
                "name": "symbol",
                "type": "string",
                "description": "Symbol name recorded with the suppression.",
            },
        ),
        requires=("suppressions",),
        read_only=False,
        risk="Medium",
        needs_approval=True,
        timeout=60,
        kind="Modify",
        tags=("codescope", "Filesystem", "Writes Files", "Needs Approval"),
    ),
    Operation(
        name="suppress_remove",
        title="Remove suppression",
        description=_write_flag_note(
            "Remove one CodeScope suppression by fingerprint (.codescope-suppressions.yaml)."
        ),
        params=(
            _target(),
            {
                "name": "fingerprint",
                "type": "string",
                "required": True,
                "description": "Fingerprint of the suppression to remove.",
            },
        ),
        requires=("suppressions",),
        read_only=False,
        risk="Medium",
        needs_approval=True,
        timeout=60,
        kind="Modify",
        tags=("codescope", "Filesystem", "Writes Files", "Needs Approval"),
    ),
)

OPERATIONS_BY_NAME: dict[str, Operation] = {op.name: op for op in OPERATIONS}
TOOL_NAMES: tuple[str, ...] = tuple(f"codescope_{op.name}" for op in OPERATIONS)


def get_operation(name: str) -> Operation:
    operation = OPERATIONS_BY_NAME.get(name)
    if operation is None:
        raise InvalidArgument(
            f"unknown operation: {name!r}; expected one of: {', '.join(OPERATIONS_BY_NAME)}"
        )
    return operation


def operation_for_tool_name(tool_name: str) -> Operation:
    """Map a ToolCase tool name (``codescope_<operation>``) back to its operation."""
    if tool_name.startswith("codescope_"):
        candidate = tool_name[len("codescope_"):]
        if candidate in OPERATIONS_BY_NAME:
            return OPERATIONS_BY_NAME[candidate]
    if tool_name in OPERATIONS_BY_NAME:
        return OPERATIONS_BY_NAME[tool_name]
    raise InvalidArgument(f"unknown tool name: {tool_name!r}")


def _check_type(operation: Operation, param: dict[str, Any], value: Any) -> Any:
    name = param["name"]
    ptype = param["type"]
    where = f"{operation.name}.{name}"
    if ptype == "string":
        if not isinstance(value, str):
            raise InvalidArgument(f"{where} must be a string")
        if param.get("enum") and value not in param["enum"]:
            raise InvalidArgument(f"{where} must be one of: {', '.join(param['enum'])}")
        return value
    if ptype == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidArgument(f"{where} must be an integer")
        if "minimum" in param and value < param["minimum"]:
            raise InvalidArgument(f"{where} must be >= {param['minimum']}")
        if "maximum" in param and value > param["maximum"]:
            raise InvalidArgument(f"{where} must be <= {param['maximum']}")
        return value
    if ptype == "boolean":
        if not isinstance(value, bool):
            raise InvalidArgument(f"{where} must be a boolean")
        return value
    if ptype == "array":
        if not isinstance(value, (list, tuple)):
            raise InvalidArgument(f"{where} must be an array of strings")
        items: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise InvalidArgument(f"{where} must contain only strings")
            if param.get("enum") and item not in param["enum"]:
                raise InvalidArgument(f"{where} items must be one of: {', '.join(param['enum'])}")
            items.append(item)
        return items
    raise InvalidArgument(f"{where} has unsupported schema type {ptype!r}")


def validate_params(operation: Operation, raw: dict[str, Any] | None) -> dict[str, Any]:
    """Validate raw parameters, apply defaults and reject unknown keys."""
    raw = dict(raw or {})
    declared = {param["name"]: param for param in operation.params}
    unknown = sorted(set(raw) - set(declared))
    if unknown:
        raise InvalidArgument(
            f"{operation.name}: unknown parameter(s): {', '.join(unknown)}",
            details={"operation": operation.name, "unknown": unknown},
        )
    result: dict[str, Any] = {}
    for param in operation.params:
        name = param["name"]
        if name in raw and raw[name] is not None:
            result[name] = _check_type(operation, param, raw[name])
        elif param.get("required"):
            raise InvalidArgument(f"{operation.name}: missing required parameter '{name}'")
        elif "default" in param:
            result[name] = param["default"]
    return result
