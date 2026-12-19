"""Normalisation, filtering and compact summaries of CodeScope results.

CodeScope returns rich dictionaries with many optional keys.  The adapter
never changes or re-implements what the engine computes: these helpers only
select fields, normalise finding records into one shape, apply filters, sort
deterministically and cap list sizes so agents get compact, predictable JSON.

Finding shape (schema ``toolcase.codescope.result/v1``)::

    {"category": "security", "type": "unsafe_pattern", "rule": "eval_usage",
     "file": "app.py", "line": 7, "severity": "high", "confidence": 0.9,
     "fingerprint": "1efa5becc2473c13", "message": "eval_usage: ..."}

Severity normalisation maps engine grades to ``info < low < medium < high``:
CodeScope's own ``severity`` is kept when present; secret findings carry no
severity field and are classified ``high``; dead-code functions/classes are
``low`` and unused imports ``info``; complexity grades map extreme/high ->
high, moderate -> medium, low -> low; circular dependencies are ``medium``.
"""
from __future__ import annotations

import fnmatch
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Iterable

from .operations import SEVERITIES
from .paths import normalize_relative

SEVERITY_ORDER: dict[str, int] = {name: rank for rank, name in enumerate(SEVERITIES)}
CATEGORY_ORDER: dict[str, int] = {
    "security": 0,
    "dead_code": 1,
    "complexity": 2,
    "dependencies": 3,
    "delta": 4,
    "git": 5,
    "health": 6,
}
_GRADE_TO_SEVERITY = {
    "informational": "info",
    "info": "info",
    "low": "low",
    "moderate": "medium",
    "medium": "medium",
    "warning": "medium",
    "high": "high",
    "very_high": "high",
    "extreme": "high",
    "critical": "high",
    "error": "high",
}


def clean_text(value: Any, max_len: int = 200) -> str:
    """Collapse whitespace and cap a text fragment for compact output."""
    if value is None:
        return ""
    text = " ".join(str(value).split())
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def severity_slug(value: Any, default: str = "medium") -> str:
    if isinstance(value, str):
        key = value.strip().lower()
        if key in SEVERITY_ORDER:
            return key
        if key in _GRADE_TO_SEVERITY:
            return _GRADE_TO_SEVERITY[key]
    return default


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _int_key(value: Any) -> int:
    number = _as_int(value)
    return number if number is not None else 0


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def make_finding(
    *,
    category: str,
    type: str,
    rule: str,
    file: Any,
    line: Any,
    severity: str,
    confidence: Any,
    fingerprint: Any,
    message: str,
) -> dict[str, Any]:
    return {
        "category": category,
        "type": type,
        "rule": rule,
        "file": normalize_relative(file),
        "line": _as_int(line),
        "severity": severity,
        "confidence": _as_float(confidence),
        "fingerprint": fingerprint if isinstance(fingerprint, str) else None,
        "message": clean_text(message),
    }


# --------------------------------------------------------------------------
# findings


def _attach_raw(finding: dict[str, Any], raw: Any) -> dict[str, Any]:
    if isinstance(raw, Mapping):
        finding["raw"] = dict(raw)
    return finding


_SECURITY_RAW_KEYS = (
    "rule_id",
    "file",
    "line",
    "severity",
    "confidence",
    "requires_verification",
    "fingerprint",
    "value_hash",
)


def _security_raw(item: Mapping[str, Any]) -> dict[str, Any]:
    """Whitelisted engine fields only; never echoes message/context/hints.

    CodeScope's own redaction of context snippets is incomplete for some
    rules, so the adapter treats those free-text fields as unsafe to expose
    and keeps only structural metadata.
    """
    return {key: item.get(key) for key in _SECURITY_RAW_KEYS if key in item}


def security_findings(security: Any, *, with_raw: bool = False) -> list[dict[str, Any]]:
    sec = _mapping(security)
    findings: list[dict[str, Any]] = []
    for item in sec.get("secrets") or []:
        item = _mapping(item)
        rule = str(item.get("rule_id") or "secret")
        finding = make_finding(
            category="security",
            type="secret",
            rule=rule,
            file=item.get("file"),
            line=item.get("line"),
            severity="high",
            confidence=item.get("confidence"),
            fingerprint=item.get("fingerprint"),
            message=f"possible hardcoded secret ({rule}); value redacted, verify manually",
        )
        findings.append(
            _attach_raw(finding, _security_raw(item)) if with_raw else finding
        )
    for item in sec.get("unsafe_patterns") or []:
        item = _mapping(item)
        rule = str(item.get("rule_id") or "unsafe_pattern")
        finding = make_finding(
            category="security",
            type="unsafe_pattern",
            rule=rule,
            file=item.get("file"),
            line=item.get("line"),
            severity=severity_slug(item.get("severity"), "medium"),
            confidence=item.get("confidence"),
            fingerprint=item.get("fingerprint"),
            message=f"unsafe pattern '{rule}' detected; review this location",
        )
        findings.append(
            _attach_raw(finding, _security_raw(item)) if with_raw else finding
        )
    return findings


def dead_code_findings(dead_code: Any, *, with_raw: bool = False) -> list[dict[str, Any]]:
    dc = _mapping(dead_code)
    findings: list[dict[str, Any]] = []
    groups = (
        ("functions", "function", "low"),
        ("classes", "class", "low"),
        ("imports", "import", "info"),
    )
    for key, type_name, severity in groups:
        for item in dc.get(key) or []:
            item = _mapping(item)
            name = str(item.get("name") or "?")
            classification = item.get("classification")
            message = f"unused {type_name} '{name}'"
            if classification:
                message += f" ({classification})"
            finding = make_finding(
                category="dead_code",
                type=type_name,
                rule=f"unused_{type_name}",
                file=item.get("file"),
                line=item.get("line"),
                severity=severity,
                confidence=item.get("confidence"),
                fingerprint=item.get("fingerprint"),
                message=message,
            )
            findings.append(_attach_raw(finding, item) if with_raw else finding)
    return findings


def complexity_callables(complexity: Any) -> list[dict[str, Any]]:
    """Flatten callable records from CodeScope's complexity section.

    Callables live inside ``largest_files[].callables`` and in
    ``complex_callables``; duplicates (same file, line, name) are removed.
    """
    cx = _mapping(complexity)
    seen: set[tuple[str, int | None, str]] = set()
    callables: list[dict[str, Any]] = []

    def add(entry: Mapping[str, Any], file_hint: Any) -> None:
        name = str(entry.get("name") or "?")
        file_value = normalize_relative(entry.get("file") or file_hint)
        line = _as_int(entry.get("line"))
        key = (file_value, line, name)
        if key in seen:
            return
        seen.add(key)
        callables.append(
            {
                "file": file_value,
                "name": name,
                "line": line,
                "complexity": _as_int(entry.get("complexity")),
                "grade": entry.get("grade") if isinstance(entry.get("grade"), str) else None,
                "kind": entry.get("kind") if isinstance(entry.get("kind"), str) else "function",
                "fingerprint": entry.get("fingerprint") if isinstance(entry.get("fingerprint"), str) else None,
            }
        )

    for item in cx.get("complex_callables") or []:
        if isinstance(item, Mapping):
            add(item, item.get("file"))
    for file_entry in cx.get("largest_files") or []:
        file_entry = _mapping(file_entry)
        file_name = file_entry.get("file")
        for item in file_entry.get("callables") or []:
            if isinstance(item, Mapping):
                add(item, file_name)
    return callables


def complexity_findings(complexity: Any, *, with_raw: bool = False) -> list[dict[str, Any]]:
    cx = _mapping(complexity)
    raw_by_key: dict[tuple[str, int | None, str], Mapping[str, Any]] = {}
    if with_raw:
        for item in cx.get("complex_callables") or []:
            if isinstance(item, Mapping):
                raw_by_key[(normalize_relative(item.get("file")), _as_int(item.get("line")), str(item.get("name") or "?"))] = item
        for file_entry in cx.get("largest_files") or []:
            file_entry = _mapping(file_entry)
            for item in file_entry.get("callables") or []:
                if isinstance(item, Mapping):
                    key = (normalize_relative(file_entry.get("file")), _as_int(item.get("line")), str(item.get("name") or "?"))
                    raw_by_key.setdefault(key, item)
    findings: list[dict[str, Any]] = []
    for entry in complexity_callables(cx):
        grade = entry.get("grade")
        complexity_value = entry.get("complexity")
        message = f"{entry['kind']} '{entry['name']}' complexity {complexity_value}"
        if grade:
            message += f" ({grade})"
        finding = make_finding(
            category="complexity",
            type="complex_callable",
            rule="complexity",
            file=entry["file"],
            line=entry["line"],
            severity=severity_slug(grade, "low"),
            confidence=None,
            fingerprint=entry.get("fingerprint"),
            message=message,
        )
        if with_raw:
            key = (entry["file"], entry["line"], entry["name"])
            _attach_raw(finding, raw_by_key.get(key, {"complexity": complexity_value, "grade": grade}))
        findings.append(finding)
    return findings


def circular_findings(
    dependencies_graph: Any,
    *,
    fingerprint_fn=None,
    with_raw: bool = False,
) -> list[dict[str, Any]]:
    dg = _mapping(dependencies_graph)
    findings: list[dict[str, Any]] = []
    for cycle in dg.get("circular") or []:
        cycle_text = str(cycle)
        fingerprint = None
        if callable(fingerprint_fn):
            try:
                fingerprint = fingerprint_fn(cycle_text)
            except Exception:
                fingerprint = None
        finding = make_finding(
            category="dependencies",
            type="circular_dependency",
            rule="circular_dependency",
            file=None,
            line=None,
            severity="medium",
            confidence=None,
            fingerprint=fingerprint,
            message=f"circular dependency: {cycle_text}",
        )
        if with_raw:
            finding["raw"] = {"cycle": cycle_text}
        findings.append(finding)
    return findings


_DELTA_RAW_KEYS = (
    "type",
    "rule_id",
    "rule",
    "file",
    "line",
    "severity",
    "confidence",
    "fingerprint",
)


def delta_findings(delta: Any, *, which: str = "new", with_raw: bool = False) -> list[dict[str, Any]]:
    """Normalise ``delta['new']`` or ``delta['resolved']`` entries as findings.

    Baseline records can carry engine messages; only structural fields are
    kept in ``raw`` so stored secret snippets are never echoed back.
    """
    data = _mapping(delta)
    findings: list[dict[str, Any]] = []
    for item in data.get(which) or []:
        item = _mapping(item)
        type_name = str(item.get("type") or "finding")
        finding = make_finding(
            category="delta",
            type=type_name,
            rule=type_name,
            file=item.get("file"),
            line=item.get("line"),
            severity="medium",
            confidence=None,
            fingerprint=item.get("fingerprint"),
            message=f"{which} since baseline: {type_name}",
        )
        if with_raw:
            _attach_raw(finding, {key: item.get(key) for key in _DELTA_RAW_KEYS if key in item})
        findings.append(finding)
    return findings


# --------------------------------------------------------------------------
# filtering and ordering


def file_matches(path: str, pattern: str) -> bool:
    """Case-insensitive glob or substring match on a relative path."""
    candidate = (path or "").lower()
    needle = pattern.lower()
    if any(char in needle for char in "*?["):
        return fnmatch.fnmatchcase(candidate, needle)
    return needle in candidate


def filter_findings(
    findings: Iterable[dict[str, Any]],
    *,
    file_filter: str | None = None,
    categories: Iterable[str] | None = None,
    min_severity: str | None = None,
) -> list[dict[str, Any]]:
    min_rank = SEVERITY_ORDER.get(min_severity or "info", 0)
    allowed = set(categories) if categories else None
    result: list[dict[str, Any]] = []
    for finding in findings:
        if allowed is not None and finding["category"] not in allowed:
            continue
        if SEVERITY_ORDER.get(finding["severity"], 0) < min_rank:
            continue
        if file_filter and not file_matches(finding["file"], file_filter):
            continue
        result.append(finding)
    return result


def sort_findings(findings: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic order: severity high->low, category, file, line, rule, fingerprint."""
    return sorted(
        findings,
        key=lambda f: (
            -SEVERITY_ORDER.get(f["severity"], 0),
            CATEGORY_ORDER.get(f["category"], 9),
            f["file"],
            f.get("line") or 0,
            f["rule"],
            f.get("fingerprint") or "",
            f["message"],
        ),
    )


# --------------------------------------------------------------------------
# compact section summaries


def _truncate(seq: Any, limit: int) -> list[Any]:
    if not isinstance(seq, (list, tuple)):
        return []
    return list(seq[: max(0, limit)])


def summary_files(files: Any, languages: Any) -> dict[str, Any]:
    data = _mapping(files)
    return {
        "files": {
            "total": _as_int(data.get("total")) or 0,
            "code_files": _as_int(data.get("code_files")) or 0,
            "documentation": _as_int(data.get("documentation")) or 0,
            "config_files": _as_int(data.get("config_files")) or 0,
            "other": _as_int(data.get("other")) or 0,
        },
        "languages": {str(k): v for k, v in _mapping(languages).items()},
    }


def summary_health(health: Any) -> dict[str, Any] | None:
    hs = _mapping(health)
    if not hs:
        return None
    result: dict[str, Any] = {
        "score": hs.get("score"),
        "grade": hs.get("grade"),
        "release_ready": hs.get("release_ready"),
        "analysis_complete": hs.get("analysis_complete"),
        "score_coverage": _as_float(hs.get("score_coverage")),
        "heuristic_score": hs.get("heuristic_score"),
        "heuristic_grade": hs.get("heuristic_grade"),
    }
    gates = hs.get("verified_gates")
    if isinstance(gates, Mapping):
        result["verified_gates"] = {
            str(k): v for k, v in gates.items() if isinstance(v, (bool, type(None)))
        }
    breakdown = hs.get("breakdown")
    if isinstance(breakdown, Mapping):
        scalar_breakdown = {
            str(k): v for k, v in breakdown.items() if isinstance(v, (int, float, bool))
        }
        if scalar_breakdown:
            result["breakdown"] = scalar_breakdown
    return result


def summary_security(security: Any) -> dict[str, Any]:
    sec = _mapping(security)
    result: dict[str, Any] = {
        "total": _as_int(sec.get("total")) or 0,
        "risk": sec.get("risk"),
        "secrets": len(sec.get("secrets") or []),
        "unsafe_patterns": len(sec.get("unsafe_patterns") or []),
    }
    placeholders = _as_int(sec.get("placeholders_skipped"))
    if placeholders is not None:
        result["placeholders_skipped"] = placeholders
    warnings = sec.get("warnings")
    if isinstance(warnings, (list, tuple)) and warnings:
        result["warnings_count"] = len(warnings)
    cache_stats = sec.get("cache_stats")
    if isinstance(cache_stats, Mapping) and cache_stats:
        result["cache"] = {
            str(k): v for k, v in cache_stats.items() if isinstance(v, (int, float, bool))
        }
    return result


def summary_dead_code(dead_code: Any) -> dict[str, Any]:
    dc = _mapping(dead_code)
    return {
        "total": _as_int(dc.get("total")) or 0,
        "functions": len(dc.get("functions") or []),
        "classes": len(dc.get("classes") or []),
        "imports": len(dc.get("imports") or []),
    }


def summary_complexity(complexity: Any, *, limit: int = 5) -> dict[str, Any]:
    cx = _mapping(complexity)
    callables = complexity_callables(cx)
    hotspots = sorted(
        [c for c in callables if isinstance(c.get("complexity"), int)],
        key=lambda c: (-_int_key(c.get("complexity")), c["file"], _int_key(c.get("line")), c["name"]),
    )
    largest = []
    for entry in cx.get("largest_files") or []:
        entry = _mapping(entry)
        largest.append(
            {
                "file": normalize_relative(entry.get("file")),
                "loc": _as_int(entry.get("loc")),
                "complexity": _as_int(entry.get("complexity")),
                "callables": len(entry.get("callables") or []),
            }
        )
    largest.sort(key=lambda e: (-_int_key(e["loc"]), e["file"]))
    return {
        "files_analyzed": _as_int(cx.get("files_analyzed")),
        "avg_complexity": _as_float(cx.get("avg_complexity")),
        "complex_files": len(cx.get("complex_files") or []),
        "complex_callables": len(cx.get("complex_callables") or []),
        "complex_callables_suppressed": _as_int(cx.get("complex_callables_suppressed")),
        "top_callables": _truncate(hotspots, limit),
        "largest_files": _truncate(largest, limit),
    }


def summary_dependencies(dependencies_graph: Any, *, limit: int = 10) -> dict[str, Any]:
    dg = _mapping(dependencies_graph)
    most_depended = []
    for entry in dg.get("most_depended") or []:
        entry = _mapping(entry)
        most_depended.append({"file": entry.get("file"), "imported_by": _as_int(entry.get("imported_by"))})
    return {
        "nodes": _as_int(dg.get("nodes")),
        "edges": _as_int(dg.get("edges")),
        "circular": [str(c) for c in dg.get("circular") or []],
        "circular_suppressed": [str(c) for c in dg.get("circular_suppressed") or []],
        "orphans": [str(o) for o in _truncate(dg.get("orphans") or [], limit)],
        "most_depended": _truncate(most_depended, limit),
        "import_categories": {
            str(k): v for k, v in _mapping(dg.get("import_categories")).items() if isinstance(v, int)
        },
    }


def summary_git(git: Any, *, limit: int = 5) -> dict[str, Any] | None:
    if git is None:
        return None
    data = _mapping(git)
    if "error" in data and data.get("error"):
        return {"status": "skipped" if data.get("error") == "not_run" else "error", "error": str(data.get("error"))}
    hot_files = []
    for entry in data.get("hot_files") or []:
        entry = _mapping(entry)
        hot_files.append({"file": entry.get("file"), "changes": _as_int(entry.get("changes"))})
    return {
        "status": "ok",
        "total_commits": _as_int(data.get("total_commits")),
        "bug_commits": _as_int(data.get("bug_commits")),
        "bug_rate": _as_float(data.get("bug_rate")),
        "churn_rate": _as_float(data.get("churn_rate")),
        "risk_score": _as_float(data.get("risk_score")),
        "risk_level": data.get("risk_level"),
        "authors": _as_int(data.get("authors")),
        "insertions": _as_int(data.get("insertions")),
        "deletions": _as_int(data.get("deletions")),
        "period_days": _as_int(data.get("period_days")),
        "warnings_count": len(data.get("warnings") or []),
        "hot_files": _truncate(hot_files, limit),
    }


def summary_delta(delta: Any) -> dict[str, Any]:
    data = _mapping(delta)
    return {
        "has_baseline": bool(data.get("has_baseline")),
        "new": _as_int(data.get("new_count")) or 0,
        "resolved": _as_int(data.get("resolved_count")) or 0,
        "unchanged": _as_int(data.get("unchanged_count")) or 0,
    }


def summary_inventory(inv: Any, *, limit: int = 10) -> dict[str, Any]:
    """Summarise a CodeScope ``FileInventory`` (or any attribute-compatible object)."""
    included = list(_attr(inv, "included", []) or [])
    skipped = list(_attr(inv, "skipped", []) or [])
    errors = list(_attr(inv, "errors", []) or [])
    largest = []
    for item in included:
        largest.append(
            {
                "file": normalize_relative(_attr(item, "relative", "")),
                "language": _attr(item, "language"),
                "size_bytes": _as_int(_attr(item, "size_bytes")),
            }
        )
    largest.sort(key=lambda e: (-_int_key(e["size_bytes"]), e["file"]))
    skipped_items = []
    for item in skipped:
        if isinstance(item, Mapping):
            rel = item.get("relative") or item.get("path") or item.get("file")
            reason = item.get("reason") or item.get("skip_reason")
        else:
            rel = _attr(item, "relative", None) or _attr(item, "path", None)
            reason = _attr(item, "reason", None) or _attr(item, "skip_reason", None)
        skipped_items.append({"file": normalize_relative(rel), "reason": clean_text(reason, 80)})
    return {
        "included": len(included),
        "skipped": len(skipped),
        "total_discovered": _as_int(_attr(inv, "total_discovered")),
        "total_bytes": _as_int(_attr(inv, "total_bytes")),
        "languages": {str(k): v for k, v in _mapping(_attr(inv, "languages", {})).items()},
        "truncated": bool(_attr(inv, "truncated", False)),
        "errors": len(errors),
        "largest_files": _truncate(largest, limit),
        "skipped_detail": _truncate(skipped_items, limit),
    }


def inventory_full(inv: Any, *, limit: int) -> dict[str, Any]:
    """Expanded inventory listing (capped by ``limit``), sorted largest first."""
    included = list(_attr(inv, "included", []) or [])
    items = []
    for item in included:
        items.append(
            {
                "file": normalize_relative(_attr(item, "relative", "")),
                "language": _attr(item, "language"),
                "ext": _attr(item, "ext"),
                "size_bytes": _as_int(_attr(item, "size_bytes")),
            }
        )
    items.sort(key=lambda e: (-_int_key(e["size_bytes"]), e["file"]))
    return {"files": _truncate(items, limit), "files_total": len(items)}


def safe_json_dump(obj: Any) -> str:
    """JSON for internal size measurement; never raises on odd engine values."""
    return json.dumps(obj, ensure_ascii=False, default=str, sort_keys=False)


def estimate_tokens(obj: Any) -> int:
    """Rough token estimate (JSON characters / 4) used in result metadata."""
    return max(1, len(safe_json_dump(obj)) // 4)
