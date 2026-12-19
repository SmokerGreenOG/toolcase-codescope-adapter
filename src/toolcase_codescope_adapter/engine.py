"""Operation engine: calls Sabine CodeScope's public API and shapes results.

The engine never re-implements analysis.  It validates inputs, invokes the
public CodeScope functions (``analyze``, ``quick_health``, ``scan_security``,
``find_dead_code``, ``git_churn.analyze``, ``inventory.collect_project_files``,
``baseline``, ``suppression``, ``report``), normalises findings, applies
filters and wraps everything in the adapter result envelope.

Write operations (baseline save, suppression add/remove) are the only code
that touches files in the project.  They require explicit write permission,
run under the adapter's per-project lock and verify their effect by reading
the file back through CodeScope.
"""
from __future__ import annotations

import importlib
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__
from . import detect as detect_module
from . import summarize as sm
from .envelopes import STATUS_ERROR, STATUS_FINDINGS, STATUS_OK, build_envelope, error_object
from .errors import (
    AdapterError,
    AnalysisFailed,
    AnalysisIncomplete,
    CodeScopeIncompatible,
    CodeScopeMissing,
    EXIT_ERROR,
    EXIT_OK,
    InvalidArgument,
    WriteFailed,
    WriteNotPermitted,
)
from .locking import project_write_lock
from .operations import Operation, get_operation, validate_params
from .paths import (
    ensure_write_within,
    is_within,
    resolve_target,
    validate_file_filter,
)

BASELINE_FILE = ".codescope-baseline.json"
SUPPRESSIONS_FILE = ".codescope-suppressions.yaml"
DEFAULT_LOCK_TIMEOUT = 15.0
MAX_REASON_LENGTH = 500
MAX_FIELD_LENGTH = 200
_FINGERPRINT_CHARS = frozenset("0123456789abcdefABCDEF-_")
_REPORT_KEYS = {
    "markdown": "report_markdown",
    "sarif": "report_sarif",
    "terminal": "report_terminal",
    "json": "report_json",
}


@dataclass
class Outcome:
    """Internal handler result before envelope assembly."""

    data: dict[str, Any]
    findings: list[dict[str, Any]] = field(default_factory=list)
    findings_total: int | None = None
    truncated: bool = False
    extra_meta: dict[str, Any] = field(default_factory=dict)
    error: AdapterError | None = None
    target: str | None = None


# --------------------------------------------------------------------------
# CodeScope access


def load_codescope() -> Any:
    """Return the imported ``sabine_codescope`` module or raise a clear error."""
    detection = detect_module.detect()
    cs = detection.codescope
    if not cs.importable:
        issues = [issue for issue in detection.issues if issue["component"] == "codescope"]
        if cs.installed:
            raise CodeScopeIncompatible(
                "Sabine CodeScope is installed but could not be imported",
                details={"codescope_version": cs.version, "issues": issues},
            )
        raise CodeScopeMissing(
            "Sabine CodeScope is not installed in this Python environment; install it "
            "separately or run the adapter with an interpreter where it is available",
            details={"issues": issues},
        )
    if not detection.compatible:
        issues = [
            issue
            for issue in detection.issues
            if issue["component"] == "codescope" and issue["severity"] == "error"
        ]
        raise CodeScopeIncompatible(
            f"installed Sabine CodeScope {cs.version or 'unknown version'} is not compatible "
            f"with this adapter (minimum {detect_module.MIN_CODESCOPE_VERSION})",
            details={
                "codescope_version": cs.version,
                "minimum_version": detect_module.MIN_CODESCOPE_VERSION,
                "issues": issues,
            },
        )
    try:
        return importlib.import_module("sabine_codescope")
    except Exception as exc:  # pragma: no cover - import succeeded during detection
        raise AnalysisFailed(f"Sabine CodeScope could not be imported: {type(exc).__name__}: {exc}")


def _codescope_version() -> str | None:
    try:
        return detect_module.detect().codescope.version
    except Exception:
        return None


def _build_policy(cs: Any, *, cache: bool = False, timeout: int | None = None) -> Any:
    kwargs: dict[str, Any] = {}
    if cache:
        kwargs["security_cache"] = True
    if timeout is not None:
        kwargs["timeout_seconds"] = int(timeout)
    if not kwargs:
        return None
    policy_cls = getattr(getattr(cs, "wrapper", None), "ScanPolicy", None)
    if policy_cls is None:
        raise CodeScopeIncompatible(
            "CodeScope ScanPolicy is unavailable; cannot apply scan policy options"
        )
    try:
        return policy_cls(**kwargs)
    except Exception as exc:
        raise InvalidArgument(
            f"CodeScope rejected the scan policy options: {type(exc).__name__}: {exc}"
        )


def _git_available(root: Path) -> bool:
    return (root / ".git").exists()


def _call_analyze(
    cs: Any,
    root: Path,
    *,
    include_git: bool,
    include_security: bool,
    include_reports: bool = False,
    policy: Any = None,
) -> dict[str, Any]:
    try:
        result = cs.analyze(
            str(root),
            include_git=include_git,
            include_security=include_security,
            policy=policy,
            include_reports=include_reports,
        )
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope analyze() raised {type(exc).__name__}: {exc}")
    if not isinstance(result, Mapping):
        raise AnalysisFailed("CodeScope analyze() returned an unexpected result type")
    return dict(result)


def _analyze_error(result: Mapping[str, Any]) -> AdapterError | None:
    """Translate CodeScope's success/status fields into ``None`` or an error."""
    status = result.get("status")
    metadata = result.get("scan_metadata")
    meta = metadata if isinstance(metadata, Mapping) else {}
    if result.get("success") is True and status == "complete":
        signals: list[str] = []
        if meta.get("timed_out"):
            signals.append("timed_out")
        if meta.get("cancelled"):
            signals.append("cancelled")
        if meta.get("analysis_complete") is False:
            signals.append("analysis_complete=false")
        if signals:
            return AnalysisIncomplete(
                "CodeScope finished the scan but reported it as incomplete: " + ", ".join(signals),
                details={"engine_status": status, "incomplete_signals": signals},
            )
        return None
    if status in ("partial", "timed_out", "cancelled"):
        return AnalysisIncomplete(
            f"CodeScope analysis ended with status '{status}'; results are incomplete",
            details={
                "engine_status": status,
                "timed_out": bool(meta.get("timed_out")),
                "cancelled": bool(meta.get("cancelled")),
                "analysis_complete": meta.get("analysis_complete"),
            },
        )
    return AnalysisFailed(
        f"CodeScope analysis failed: {sm.clean_text(result.get('error'), 160) or status or 'unknown error'}",
        details={"engine_status": status, "error_code": result.get("error_code")},
    )


def _summary_scan(metadata: Any) -> dict[str, Any]:
    meta = metadata if isinstance(metadata, Mapping) else {}
    modules = meta.get("module_stats")
    modules = modules if isinstance(modules, Mapping) else {}
    failed = sorted(
        str(name)
        for name, info in modules.items()
        if isinstance(info, Mapping) and info.get("status") == "failure"
    )
    skipped = sorted(
        str(name)
        for name, info in modules.items()
        if isinstance(info, Mapping) and info.get("status") == "skipped"
    )
    errors = meta.get("errors")
    errors = errors if isinstance(errors, (list, tuple)) else []
    return {
        "analysis_complete": bool(meta.get("analysis_complete", False)),
        "timed_out": bool(meta.get("timed_out", False)),
        "cancelled": bool(meta.get("cancelled", False)),
        "failed_modules": failed,
        "skipped_modules": skipped,
        "errors": [sm.clean_text(entry, 200) for entry in list(errors)[:5]],
        "files_changed_during_scan": sm._as_int(meta.get("files_changed_during_scan")) or 0,
        "duration_ms": sm._as_int(meta.get("duration_ms")),
    }


def _summary_quick_health(raw: Mapping[str, Any]) -> dict[str, Any]:
    health = sm.summary_health(raw) or {}
    for key in ("files", "languages"):
        value = raw.get(key)
        if isinstance(value, Mapping):
            health[key] = {
                str(k): v for k, v in value.items() if isinstance(v, (int, float, bool))
            }
    return health


# --------------------------------------------------------------------------
# shared handler helpers


def _filter_and_sort(
    findings: list[dict[str, Any]],
    *,
    detail: str,
    limit: int,
    file_filter: str | None,
    min_severity: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    filtered = sm.filter_findings(
        findings,
        file_filter=file_filter,
        min_severity=min_severity,
    )
    ordered = sm.sort_findings(filtered)
    returned = ordered[:limit] if detail in ("findings", "full") else []
    return returned, len(ordered)


def _validate_fingerprint(value: Any) -> str:
    if not isinstance(value, str):
        raise InvalidArgument("fingerprint must be a string")
    text = value.strip()
    if len(text) < 6 or len(text) > 128:
        raise InvalidArgument("fingerprint must be 6 to 128 characters long")
    if not set(text) <= _FINGERPRINT_CHARS:
        raise InvalidArgument("fingerprint may only contain hex characters, '-' and '_'")
    return text


def _clean_field(value: Any, label: str, *, max_len: int = MAX_FIELD_LENGTH, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise InvalidArgument(f"{label} is required")
        return None
    if not isinstance(value, str):
        raise InvalidArgument(f"{label} must be a string")
    text = " ".join(value.split())
    if not text:
        if required:
            raise InvalidArgument(f"{label} must not be empty")
        return None
    if len(text) > max_len:
        if required:
            raise InvalidArgument(f"{label} must be at most {max_len} characters")
        text = text[:max_len]
    return text


def _outcome_from_analysis(
    cs: Any,
    root: Path,
    result: Mapping[str, Any],
    args: Mapping[str, Any],
    *,
    include_security: bool,
    include_git: bool,
    scan_status_hint: str | None = None,
) -> Outcome:
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    categories = args.get("category")
    file_filter = validate_file_filter(args.get("file"))
    min_severity = args.get("min_severity")
    with_raw = detail == "full"

    def wanted(category: str) -> bool:
        return categories is None or category in categories

    data: dict[str, Any] = {
        "project": {"name": root.name, **sm.summary_files(result.get("files"), result.get("languages"))}
    }
    if wanted("health"):
        health = sm.summary_health(result.get("health_score"))
        if health is not None:
            data["health"] = health
    if wanted("security"):
        data["security"] = sm.summary_security(result.get("security")) if include_security else {"status": "not_run"}
    if wanted("dead_code"):
        data["dead_code"] = sm.summary_dead_code(result.get("dead_code"))
    if wanted("complexity"):
        data["complexity"] = sm.summary_complexity(result.get("complexity"), limit=min(limit, 10))
    if wanted("dependencies"):
        data["dependencies"] = sm.summary_dependencies(result.get("dependencies_graph"), limit=limit)
    if wanted("git"):
        data["git"] = (
            sm.summary_git(result.get("git"), limit=min(limit, 10))
            if include_git
            else {"status": "not_run"}
        )
    if wanted("delta"):
        data["delta"] = sm.summary_delta(result.get("delta"))
    data["scan"] = _summary_scan(result.get("scan_metadata"))

    fingerprint_fn = getattr(getattr(cs, "fingerprint", None), "circular_dep_fingerprint", None)
    collected: list[dict[str, Any]] = []
    if include_security and wanted("security"):
        collected.extend(sm.security_findings(result.get("security"), with_raw=with_raw))
    if wanted("dead_code"):
        collected.extend(sm.dead_code_findings(result.get("dead_code"), with_raw=with_raw))
    if wanted("complexity"):
        collected.extend(sm.complexity_findings(result.get("complexity"), with_raw=with_raw))
    if wanted("dependencies"):
        collected.extend(
            sm.circular_findings(
                result.get("dependencies_graph"),
                fingerprint_fn=fingerprint_fn,
                with_raw=with_raw,
            )
        )
    ordered = sm.sort_findings(
        sm.filter_findings(collected, file_filter=file_filter, min_severity=min_severity)
    )
    returned = ordered[:limit] if detail in ("findings", "full") else []
    extra_meta = {
        "detail": detail,
        "scan_status": scan_status_hint or result.get("status"),
        "filters": {
            "file": file_filter,
            "min_severity": min_severity,
            "category": list(categories) if categories else None,
        },
    }
    return Outcome(
        data=data,
        findings=returned,
        findings_total=len(ordered),
        truncated=len(ordered) > len(returned),
        extra_meta=extra_meta,
        error=_analyze_error(result),
        target=str(root),
    )


# --------------------------------------------------------------------------
# handlers


def _handle_status(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    detection = detect_module.detect(refresh=True)
    return Outcome(data=detection.to_dict(), extra_meta={"detail": "summary"})


def _handle_analyze(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    policy = _build_policy(cs, cache=bool(args.get("cache")), timeout=args.get("timeout"))
    include_security = not bool(args.get("skip_security", False))
    git_requested = not bool(args.get("skip_git", False))
    git_available = _git_available(root)
    include_git = git_requested and git_available
    result = _call_analyze(
        cs,
        root,
        include_git=include_git,
        include_security=include_security,
        include_reports=False,
        policy=policy,
    )
    outcome = _outcome_from_analysis(
        cs,
        root,
        result,
        args,
        include_security=include_security,
        include_git=include_git,
    )
    outcome.extra_meta["git_requested"] = git_requested
    outcome.extra_meta["git_ran"] = include_git
    if git_requested and not git_available:
        outcome.extra_meta["git_note"] = "not a git repository; git churn skipped"
    return outcome


def _handle_health(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    try:
        raw = cs.quick_health(str(root))
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope quick_health() raised {type(exc).__name__}: {exc}")
    if not isinstance(raw, Mapping) or "score" not in raw:
        raise AnalysisFailed("CodeScope quick_health() returned an unexpected result")
    return Outcome(
        data={"project": {"name": root.name}, "health": _summary_quick_health(raw)},
        extra_meta={"detail": "summary"},
        target=str(root),
    )


def _handle_security(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    try:
        raw = cs.scan_security(str(root))
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope scan_security() raised {type(exc).__name__}: {exc}")
    if not isinstance(raw, Mapping) or "total" not in raw:
        raise AnalysisFailed("CodeScope scan_security() returned an unexpected result")
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    min_severity = args.get("min_severity")
    findings = sm.security_findings(raw, with_raw=detail == "full")
    returned, total = _filter_and_sort(
        findings, detail=detail, limit=limit, file_filter=file_filter, min_severity=min_severity
    )
    return Outcome(
        data={"project": {"name": root.name}, "security": sm.summary_security(raw)},
        findings=returned,
        findings_total=total,
        truncated=total > len(returned),
        extra_meta={
            "detail": detail,
            "filters": {"file": file_filter, "min_severity": min_severity, "category": None},
        },
        target=str(root),
    )


def _handle_dead_code(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    try:
        raw = cs.find_dead_code(str(root))
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope find_dead_code() raised {type(exc).__name__}: {exc}")
    if not isinstance(raw, Mapping) or "total" not in raw:
        raise AnalysisFailed("CodeScope find_dead_code() returned an unexpected result")
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    findings = sm.dead_code_findings(raw, with_raw=detail == "full")
    returned, total = _filter_and_sort(findings, detail=detail, limit=limit, file_filter=file_filter)
    return Outcome(
        data={"project": {"name": root.name}, "dead_code": sm.summary_dead_code(raw)},
        findings=returned,
        findings_total=total,
        truncated=total > len(returned),
        extra_meta={"detail": detail, "filters": {"file": file_filter, "min_severity": None, "category": None}},
        target=str(root),
    )


def _handle_complexity(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    result = _call_analyze(cs, root, include_git=False, include_security=False, include_reports=False)
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    findings = sm.complexity_findings(result.get("complexity"), with_raw=detail == "full")
    returned, total = _filter_and_sort(findings, detail=detail, limit=limit, file_filter=file_filter)
    return Outcome(
        data={
            "project": {"name": root.name},
            "complexity": sm.summary_complexity(result.get("complexity"), limit=min(limit, 10)),
            "scan": _summary_scan(result.get("scan_metadata")),
        },
        findings=returned,
        findings_total=total,
        truncated=total > len(returned),
        extra_meta={"detail": detail, "scan_status": result.get("status")},
        error=_analyze_error(result),
        target=str(root),
    )


def _handle_deps(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    result = _call_analyze(cs, root, include_git=False, include_security=False, include_reports=False)
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    fingerprint_fn = getattr(getattr(cs, "fingerprint", None), "circular_dep_fingerprint", None)
    findings = sm.circular_findings(
        result.get("dependencies_graph"), fingerprint_fn=fingerprint_fn, with_raw=detail == "full"
    )
    returned, total = _filter_and_sort(findings, detail=detail, limit=limit, file_filter=file_filter)
    return Outcome(
        data={
            "project": {"name": root.name},
            "dependencies": sm.summary_dependencies(result.get("dependencies_graph"), limit=limit),
            "scan": _summary_scan(result.get("scan_metadata")),
        },
        findings=returned,
        findings_total=total,
        truncated=total > len(returned),
        extra_meta={"detail": detail, "scan_status": result.get("status")},
        error=_analyze_error(result),
        target=str(root),
    )


def _handle_git_churn(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    days = int(args.get("days", 90))
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    if not _git_available(root):
        return Outcome(
            data={
                "project": {"name": root.name},
                "git": {"status": "skipped", "available": False, "reason": "not_a_git_repository"},
            },
            extra_meta={"detail": detail},
            target=str(root),
        )
    try:
        raw = cs.git_churn.analyze(str(root), days=days)
    except RuntimeError as exc:
        raise AnalysisFailed(f"CodeScope git churn analysis failed: {sm.clean_text(exc, 160)}")
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope git_churn.analyze() raised {type(exc).__name__}: {exc}")
    if not isinstance(raw, Mapping):
        raise AnalysisFailed("CodeScope git_churn.analyze() returned an unexpected result")
    return Outcome(
        data={"project": {"name": root.name}, "git": sm.summary_git(raw, limit=limit)},
        extra_meta={"detail": detail, "days": days},
        target=str(root),
    )


def _inventory_view(inv: Any, pattern: str | None) -> Any:
    """Return a filtered view over a FileInventory, or the object itself."""
    if not pattern:
        return inv
    included = list(getattr(inv, "included", []) or [])
    skipped = list(getattr(inv, "skipped", []) or [])
    kept_included = [
        item
        for item in included
        if sm.file_matches(sm.normalize_relative(getattr(item, "relative", "")), pattern)
    ]
    kept_skipped = []
    for item in skipped:
        relative = getattr(item, "relative", None) or getattr(item, "path", None)
        if isinstance(relative, str) and sm.file_matches(sm.normalize_relative(relative), pattern):
            kept_skipped.append(item)
    languages: dict[str, int] = {}
    total_bytes = 0
    for item in kept_included:
        language = getattr(item, "language", None) or "Other"
        languages[str(language)] = languages.get(str(language), 0) + 1
        size = sm._as_int(getattr(item, "size_bytes", 0)) or 0
        total_bytes += size

    from types import SimpleNamespace

    return SimpleNamespace(
        included=kept_included,
        skipped=kept_skipped,
        total_discovered=len(kept_included) + len(kept_skipped),
        total_bytes=total_bytes,
        languages=languages,
        truncated=bool(getattr(inv, "truncated", False)),
        errors=list(getattr(inv, "errors", []) or []),
    )


def _handle_inventory(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    policy_cls = getattr(getattr(cs, "wrapper", None), "ScanPolicy", None)
    if policy_cls is None:
        raise CodeScopeIncompatible("CodeScope ScanPolicy is unavailable; cannot build a scan policy")
    try:
        inventory = cs.inventory.collect_project_files(Path(root), policy_cls(), include_hidden=False)
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope inventory failed: {type(exc).__name__}: {exc}")
    view = _inventory_view(inventory, file_filter)
    data: dict[str, Any] = {
        "project": {"name": root.name},
        "inventory": sm.summary_inventory(view, limit=limit),
    }
    if detail in ("findings", "full"):
        data["files"] = sm.inventory_full(view, limit=limit)["files"]
    return Outcome(
        data=data,
        extra_meta={"detail": detail, "filters": {"file": file_filter}},
        target=str(root),
    )


def _handle_baseline(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    result = _call_analyze(cs, root, include_git=False, include_security=True, include_reports=False)
    detail = str(args.get("detail", "summary"))
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    min_severity = args.get("min_severity")
    delta = result.get("delta")
    data: dict[str, Any] = {
        "project": {"name": root.name},
        "delta": sm.summary_delta(delta),
        "scan": _summary_scan(result.get("scan_metadata")),
    }
    findings = sm.delta_findings(delta, which="new", with_raw=detail == "full")
    returned, total = _filter_and_sort(
        findings, detail=detail, limit=limit, file_filter=file_filter, min_severity=min_severity
    )
    if not isinstance(delta, Mapping) or not delta.get("has_baseline"):
        data["note"] = (
            "no baseline is saved for this project yet; run codescope_baseline_save to create one"
        )
    elif detail in ("findings", "full"):
        resolved = sm.filter_findings(
            sm.delta_findings(delta, which="resolved", with_raw=detail == "full"),
            file_filter=file_filter,
            min_severity=min_severity,
        )
        ordered_resolved = sm.sort_findings(resolved)
        data["resolved_findings"] = ordered_resolved[:limit]
        data["resolved_total"] = len(ordered_resolved)
    return Outcome(
        data=data,
        findings=returned,
        findings_total=total,
        truncated=total > len(returned),
        extra_meta={
            "detail": detail,
            "scan_status": result.get("status"),
            "filters": {"file": file_filter, "min_severity": min_severity, "category": None},
        },
        error=_analyze_error(result),
        target=str(root),
    )


def _load_suppressions(cs: Any, root: Path) -> dict[str, Any]:
    try:
        loaded = cs.suppression.load_suppressions(str(root))
    except Exception as exc:
        raise AnalysisFailed(f"CodeScope could not load suppressions: {type(exc).__name__}: {exc}")
    if not isinstance(loaded, Mapping):
        return {}
    return {str(key): value for key, value in loaded.items() if isinstance(value, Mapping)}


def _suppression_item(fingerprint: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    item: dict[str, Any] = {"fingerprint": fingerprint}
    for key in ("reason", "author", "date", "category", "file", "symbol"):
        if key in entry and entry[key] is not None:
            item[key] = sm.clean_text(entry[key], 300)
    return item


def _handle_suppressions(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    limit = int(args.get("limit", 20))
    file_filter = validate_file_filter(args.get("file"))
    entries = _load_suppressions(cs, root)
    items = [_suppression_item(fp, entries[fp]) for fp in sorted(entries)]
    if file_filter:
        items = [item for item in items if sm.file_matches(str(item.get("file", "")), file_filter)]
    shown = items[:limit]
    data: dict[str, Any] = {
        "project": {"name": root.name},
        "total": len(items),
        "returned": len(shown),
        "truncated": len(items) > len(shown),
        "file": SUPPRESSIONS_FILE,
        "suppressions": shown,
    }
    return Outcome(
        data=data,
        extra_meta={"detail": "summary", "filters": {"file": file_filter}},
        target=str(root),
    )


def _handle_report(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    fmt = str(args.get("format", "markdown"))
    policy = _build_policy(cs, timeout=args.get("timeout"))
    result = _call_analyze(
        cs,
        root,
        include_git=_git_available(root),
        include_security=True,
        include_reports=True,
        policy=policy,
    )
    error = _analyze_error(result)
    key = _REPORT_KEYS[fmt]
    text = result.get(key)
    if not isinstance(text, str):
        if error is not None:
            return Outcome(
                data={"format": fmt, "scan": _summary_scan(result.get("scan_metadata"))},
                error=error,
                extra_meta={"detail": "full", "report_format": fmt},
                target=str(root),
            )
        raise AnalysisFailed(f"CodeScope did not produce the '{fmt}' report")
    data = {
        "project": {"name": root.name},
        "format": fmt,
        "report_chars": len(text),
        "report": text,
        "scan": _summary_scan(result.get("scan_metadata")),
    }
    return Outcome(
        data=data,
        extra_meta={"detail": "full", "report_format": fmt, "scan_status": result.get("status")},
        error=error,
        target=str(root),
    )


def _handle_baseline_save(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    target_file = ensure_write_within(root, root / BASELINE_FILE, label="the baseline file")
    with project_write_lock(root):
        result = _call_analyze(
            cs,
            root,
            include_git=False,
            include_security=True,
            include_reports=False,
            policy=_build_policy(cs, timeout=args.get("timeout")),
        )
        error = _analyze_error(result)
        if error is not None:
            return Outcome(
                data={"saved": False, "file": BASELINE_FILE},
                error=error,
                extra_meta={"saved": False},
                target=str(root),
            )
        try:
            saved_path = cs.baseline.save_baseline(str(root), result)
        except Exception as exc:
            raise WriteFailed(f"CodeScope could not save the baseline: {type(exc).__name__}: {exc}")
        expected = target_file.resolve()
        if saved_path is not None:
            actual = Path(saved_path)
            if actual.is_symlink() or not is_within(actual.resolve(), root):
                raise WriteFailed("CodeScope saved the baseline outside the project directory")
        if not expected.is_file():
            raise WriteFailed("baseline file is missing after saving")
        baseline = cs.baseline.load_baseline(str(root))
        if not isinstance(baseline, Mapping):
            raise WriteFailed("baseline file could not be read back after saving")
        recorded = len(baseline.get("findings") or [])
    return Outcome(
        data={"saved": True, "file": BASELINE_FILE, "findings_recorded": recorded},
        extra_meta={"saved": True},
        target=str(root),
    )


def _handle_suppress_add(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    fingerprint = _validate_fingerprint(args.get("fingerprint"))
    reason = _clean_field(args.get("reason"), "reason", max_len=MAX_REASON_LENGTH, required=True)
    assert reason is not None
    kwargs: dict[str, Any] = {}
    author = _clean_field(args.get("author"), "author")
    category = _clean_field(args.get("category"), "category")
    file_path = _clean_field(args.get("file_path"), "file_path")
    symbol = _clean_field(args.get("symbol"), "symbol")
    for key, value in (
        ("author", author),
        ("category", category),
        ("file_path", file_path),
        ("symbol", symbol),
    ):
        if value is not None:
            kwargs[key] = value
    ensure_write_within(root, root / SUPPRESSIONS_FILE, label="the suppressions file")
    with project_write_lock(root):
        before = _load_suppressions(cs, root)
        existed = fingerprint in before
        try:
            cs.suppression.add_suppression(str(root), fingerprint, reason, **kwargs)
        except Exception as exc:
            raise WriteFailed(f"CodeScope could not add the suppression: {type(exc).__name__}: {exc}")
        after = _load_suppressions(cs, root)
        if fingerprint not in after:
            raise WriteFailed("suppression was not found in the suppressions file after saving")
        active = len(after)
    return Outcome(
        data={
            "added": True,
            "already_existed": existed,
            "fingerprint": fingerprint,
            "active": active,
            "file": SUPPRESSIONS_FILE,
        },
        extra_meta={"saved": True},
        target=str(root),
    )


def _handle_suppress_remove(operation: Operation, args: dict[str, Any], allowed_roots: Iterable[str] | None) -> Outcome:
    root = resolve_target(args["target"], allowed_roots=allowed_roots)
    cs = load_codescope()
    fingerprint = _validate_fingerprint(args.get("fingerprint"))
    ensure_write_within(root, root / SUPPRESSIONS_FILE, label="the suppressions file")
    with project_write_lock(root):
        before = _load_suppressions(cs, root)
        existed = fingerprint in before
        if existed:
            try:
                cs.suppression.remove_suppression(str(root), fingerprint)
            except Exception as exc:
                raise WriteFailed(
                    f"CodeScope could not remove the suppression: {type(exc).__name__}: {exc}"
                )
        after = _load_suppressions(cs, root)
        removed = existed and fingerprint not in after
        if existed and not removed:
            raise WriteFailed("suppression is still present after removal")
        active = len(after)
    return Outcome(
        data={
            "removed": removed,
            "existed": existed,
            "fingerprint": fingerprint,
            "active": active,
            "file": SUPPRESSIONS_FILE,
        },
        extra_meta={"saved": removed},
        target=str(root),
    )


_HANDLERS: dict[str, Callable[[Operation, dict[str, Any], Iterable[str] | None], Outcome]] = {
    "status": _handle_status,
    "analyze": _handle_analyze,
    "health": _handle_health,
    "security": _handle_security,
    "dead_code": _handle_dead_code,
    "complexity": _handle_complexity,
    "deps": _handle_deps,
    "git_churn": _handle_git_churn,
    "inventory": _handle_inventory,
    "baseline": _handle_baseline,
    "suppressions": _handle_suppressions,
    "report": _handle_report,
    "baseline_save": _handle_baseline_save,
    "suppress_add": _handle_suppress_add,
    "suppress_remove": _handle_suppress_remove,
}


# --------------------------------------------------------------------------
# public entry point


def _meta_base(started: float) -> dict[str, Any]:
    return {
        "adapter_version": __version__,
        "codescope_version": _codescope_version(),
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "findings_total": 0,
        "findings_returned": 0,
        "truncated": False,
        "tokens_estimate": 1,
        "token_method": "chars/4",
    }


def _error_result(
    operation: str,
    exc: AdapterError,
    *,
    started: float,
    target: str | None,
) -> tuple[dict[str, Any], int]:
    meta = _meta_base(started)
    meta["error_code"] = exc.code
    envelope = build_envelope(
        operation=operation,
        status=STATUS_ERROR,
        findings=[],
        data={},
        error=error_object(exc.code, exc.message, exc.details),
        meta=meta,
        target=target,
    )
    return envelope, exc.exit_code


def execute(
    operation_name: str,
    params: dict[str, Any] | None = None,
    *,
    allow_write: bool = False,
    allowed_write_operations: Iterable[str] | None = None,
    allowed_roots: Iterable[str] | None = None,
) -> tuple[dict[str, Any], int]:
    """Run one adapter operation and return ``(envelope, exit_code)``.

    Expected failures are returned as an error envelope with a stable error
    code and exit code; this function does not raise for bad input, a missing
    CodeScope installation or an incomplete scan.
    """
    started = time.perf_counter()
    label = operation_name if isinstance(operation_name, str) and operation_name.strip() else "unknown"
    raw_params = dict(params or {})
    raw_target = raw_params.get("target")
    target_label = (
        raw_target.strip()
        if isinstance(raw_target, str) and raw_target.strip() and "\x00" not in raw_target and len(raw_target) <= 1024
        else None
    )
    try:
        if not isinstance(operation_name, str) or not operation_name.strip():
            raise InvalidArgument("operation name must be a non-empty string")
        operation = get_operation(operation_name.strip())
        args = validate_params(operation, raw_params)
        allowed_write_names: set[str] = set()
        if allowed_write_operations is not None:
            raw_names = (
                [allowed_write_operations]
                if isinstance(allowed_write_operations, str)
                else list(allowed_write_operations)
            )
            for raw_name in raw_names:
                if not isinstance(raw_name, str) or not raw_name.strip():
                    raise InvalidArgument("allowed write operation names must be non-empty strings")
                granted = get_operation(raw_name.strip().replace("-", "_"))
                if granted.read_only:
                    raise InvalidArgument(
                        f"operation '{granted.name}' is read-only; "
                        "--allow-write-operation only accepts write operations"
                    )
                allowed_write_names.add(granted.name)
        if not operation.read_only and not (allow_write or operation.name in allowed_write_names):
            raise WriteNotPermitted(
                f"operation '{operation.name}' modifies files in the project and requires explicit "
                "write permission (--allow-write or --allow-write-operation on the CLI, or "
                "ToolCase write mode)"
            )
        detection = detect_module.detect()
        if operation.name != "status" and detection.codescope.importable and detection.compatible:
            missing = [cap for cap in operation.requires if not detection.capabilities.get(cap, False)]
            if missing:
                raise CodeScopeIncompatible(
                    f"Sabine CodeScope {detection.codescope.version} lacks the capability required "
                    f"by '{operation.name}': {', '.join(missing)}",
                    details={"missing_capabilities": missing, "codescope_version": detection.codescope.version},
                )
        handler = _HANDLERS[operation.name]
        outcome = handler(operation, args, allowed_roots)
        total = outcome.findings_total if outcome.findings_total is not None else len(outcome.findings)
        if outcome.error is not None:
            status = STATUS_ERROR
            exit_code = outcome.error.exit_code
            error_payload = error_object(outcome.error.code, outcome.error.message, outcome.error.details)
        else:
            error_payload = None
            status = STATUS_FINDINGS if total > 0 else STATUS_OK
            exit_code = EXIT_OK
        meta = _meta_base(started)
        meta.update(
            {
                "findings_total": total,
                "findings_returned": len(outcome.findings),
                "truncated": bool(outcome.truncated or total > len(outcome.findings)),
                "tokens_estimate": sm.estimate_tokens({"data": outcome.data, "findings": outcome.findings}),
            }
        )
        if outcome.error is not None:
            meta["error_code"] = outcome.error.code
        meta.update(outcome.extra_meta)
        envelope = build_envelope(
            operation=operation.name,
            status=status,
            findings=outcome.findings,
            data=outcome.data,
            error=error_payload,
            meta=meta,
            target=outcome.target or target_label,
        )
        return envelope, exit_code
    except AdapterError as exc:
        return _error_result(label, exc, started=started, target=target_label)
    except Exception as exc:
        wrapped = AnalysisFailed(f"unexpected adapter error: {type(exc).__name__}: {sm.clean_text(exc, 200)}")
        return _error_result(label, wrapped, started=started, target=target_label)
