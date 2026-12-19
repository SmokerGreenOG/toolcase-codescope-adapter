"""Dependency detection, capability probing and compatibility assessment.

Every probe is local and read-only.  Nothing is installed, downloaded or sent
anywhere, and neither ToolCase nor Sabine CodeScope is imported unless its
module can already be found in this interpreter.  Results are cached for the
lifetime of the process; call ``detect(refresh=True)`` to probe again.

ToolCase is optional for the adapter: the adapter works as a standalone CLI
without it.  Sabine CodeScope is required for analysis operations, and a
missing or incompatible installation produces a clear error instead of a
guess.
"""
from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import json
import platform
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from . import ADAPTER_NAME, __version__
from .versions import version_at_least

MIN_CODESCOPE_VERSION = "2.3.0"
MIN_TOOLCASE_VERSION = "5.6.0"
PLUGIN_API_VERSION = 1
TOOLCASE_ENTRY_POINT_GROUP = "toolcase.tools"
TOOLCASE_PLUGIN_MODULE = "toolcase_core.plugins"
CODESCOPE_MODULE = "sabine_codescope"
TOOLCASE_MODULE = "toolcase_core"
CODESCOPE_DISTRIBUTION = "sabine-codescope"
TOOLCASE_DISTRIBUTION = "toolcase"
ENTRY_MODULE = "toolcase_codescope_adapter.toolcase_entry"

# public CodeScope symbols the adapter calls, addressed as attribute paths
CODESCOPE_SYMBOLS: dict[str, tuple[str, ...]] = {
    "analyze": ("analyze",),
    "quick_health": ("quick_health",),
    "scan_security": ("scan_security",),
    "find_dead_code": ("find_dead_code",),
    "version": ("version",),
    "policy": ("wrapper", "ScanPolicy"),
    "baseline.load": ("baseline", "load_baseline"),
    "baseline.save": ("baseline", "save_baseline"),
    "baseline.delta": ("baseline", "compute_delta"),
    "suppression.load": ("suppression", "load_suppressions"),
    "suppression.add": ("suppression", "add_suppression"),
    "suppression.remove": ("suppression", "remove_suppression"),
    "fingerprint.finding": ("fingerprint", "fingerprint_finding"),
    "report.json": ("report", "to_json"),
    "report.markdown": ("report", "to_markdown"),
    "report.sarif": ("report", "to_sarif"),
    "report.terminal": ("report", "to_terminal"),
    "inventory.collect": ("inventory", "collect_project_files"),
    "git_churn.analyze": ("git_churn", "analyze"),
    "cache": ("security_cache", "SecurityScanCache"),
}

# adapter capability -> CodeScope symbols it depends on
CAPABILITY_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "analysis": ("analyze", "version", "policy"),
    "health": ("quick_health",),
    "security": ("scan_security",),
    "dead_code": ("find_dead_code",),
    "complexity": ("analyze",),
    "dependencies": ("analyze",),
    "git_churn": ("git_churn.analyze", "analyze"),
    "inventory": ("inventory.collect", "policy"),
    "baseline": ("analyze", "baseline.load", "baseline.save", "baseline.delta"),
    "regression": ("analyze", "baseline.load", "baseline.delta"),
    "fingerprints": ("fingerprint.finding",),
    "suppressions": ("analyze", "suppression.load", "suppression.add", "suppression.remove"),
    "reports": ("analyze", "report.json", "report.markdown", "report.sarif", "report.terminal"),
    "incremental_cache": ("analyze", "policy", "cache"),
}

# symbols that must exist for a CodeScope installation to be usable at all
BASE_REQUIRED_SYMBOLS: tuple[str, ...] = CAPABILITY_REQUIREMENTS["analysis"]


@dataclass
class ComponentStatus:
    """Detection result for one optional dependency."""

    name: str
    distribution: str
    installed: bool = False
    importable: bool = False
    version: str | None = None
    version_source: str | None = None
    distribution_version: str | None = None
    location: str | None = None
    api: dict[str, bool] = field(default_factory=dict)
    plugin_api_version: int | None = None
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "distribution": self.distribution,
            "installed": self.installed,
            "importable": self.importable,
            "version": self.version,
            "version_source": self.version_source,
            "distribution_version": self.distribution_version,
            "location": self.location,
            "api": dict(self.api),
            "plugin_api_version": self.plugin_api_version,
            "issues": list(self.issues),
        }


@dataclass
class Detection:
    """Combined detection snapshot used by every adapter entry point."""

    toolcase: ComponentStatus
    codescope: ComponentStatus
    capabilities: dict[str, bool]
    compatible: bool
    issues: list[dict[str, str]]
    plugin_api_version_seen: int | None = None

    @property
    def integration_mode(self) -> str:
        plugin_ready = bool(self.toolcase.api.get("plugin_api"))
        if plugin_ready and self.compatible:
            return "toolcase-plugin"
        if plugin_ready:
            return "toolcase-plugin-degraded"
        return "standalone-cli"

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter": {
                "name": ADAPTER_NAME,
                "version": __version__,
                "plugin_api_version": PLUGIN_API_VERSION,
                "entry_point_group": TOOLCASE_ENTRY_POINT_GROUP,
                "entry_point_module": ENTRY_MODULE,
            },
            "python": {
                "version": platform.python_version(),
                "implementation": platform.python_implementation(),
                "platform": sys.platform,
            },
            "toolcase": self.toolcase.to_dict(),
            "codescope": self.codescope.to_dict(),
            "capabilities": dict(self.capabilities),
            "compatible": self.compatible,
            "integration": {
                "mode": self.integration_mode,
                "toolcase_plugin_ready": bool(self.toolcase.api.get("plugin_api")),
                "plugin_api_version_seen": self.plugin_api_version_seen,
                "standalone_cli_ready": self.compatible,
            },
            "issues": [dict(issue) for issue in self.issues],
        }


def _default_find_spec(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _default_import_module(name: str) -> Any:
    return importlib.import_module(name)


def _default_distribution_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _has_path(module: Any, path: tuple[str, ...]) -> bool:
    target: Any = module
    for part in path:
        target = getattr(target, part, None)
        if target is None:
            return False
    return True


def probe_codescope(
    *,
    find_spec: Callable[[str], bool] = _default_find_spec,
    import_module: Callable[[str], Any] = _default_import_module,
    distribution_version: Callable[[str], str | None] = _default_distribution_version,
) -> ComponentStatus:
    """Probe the installed Sabine CodeScope through its public API."""
    status = ComponentStatus(name="sabine-codescope", distribution=CODESCOPE_DISTRIBUTION)
    status.distribution_version = distribution_version(CODESCOPE_DISTRIBUTION)
    if not find_spec(CODESCOPE_MODULE):
        status.installed = bool(status.distribution_version)
        status.issues.append(
            "module 'sabine_codescope' is not importable in this Python environment"
        )
        return status
    status.installed = True
    try:
        module = import_module(CODESCOPE_MODULE)
    except Exception as exc:  # import can fail for broken or partial installs
        status.issues.append(f"import of 'sabine_codescope' failed: {type(exc).__name__}: {exc}")
        return status
    status.importable = True
    status.location = getattr(module, "__file__", None)
    status.api = {name: _has_path(module, path) for name, path in CODESCOPE_SYMBOLS.items()}

    api_version: str | None = None
    version_fn = getattr(module, "version", None)
    if callable(version_fn):
        try:
            reported = version_fn()
        except Exception as exc:
            status.issues.append(f"version() failed: {type(exc).__name__}: {exc}")
        else:
            if isinstance(reported, str) and reported.strip():
                api_version = reported.strip()
    if api_version:
        status.version = api_version
        status.version_source = "api"
    elif status.distribution_version:
        status.version = status.distribution_version
        status.version_source = "metadata"
    if (
        api_version
        and status.distribution_version
        and api_version != status.distribution_version
    ):
        # Observed in editable installs: code reports a newer version than the
        # stale dist-info. The module API is authoritative, but say so.
        status.issues.append(
            f"module version {api_version} differs from distribution metadata "
            f"{status.distribution_version}; using module version"
        )
    return status


def probe_toolcase(
    *,
    find_spec: Callable[[str], bool] = _default_find_spec,
    import_module: Callable[[str], Any] = _default_import_module,
    distribution_version: Callable[[str], str | None] = _default_distribution_version,
) -> ComponentStatus:
    """Probe an installed ToolCase and its plugin extension point."""
    status = ComponentStatus(name="toolcase", distribution=TOOLCASE_DISTRIBUTION)
    status.distribution_version = distribution_version(TOOLCASE_DISTRIBUTION)
    if not find_spec(TOOLCASE_MODULE):
        status.installed = bool(status.distribution_version)
        status.issues.append("module 'toolcase_core' is not importable in this Python environment")
        return status
    status.installed = True
    try:
        module = import_module(TOOLCASE_MODULE)
    except Exception as exc:
        status.issues.append(f"import of 'toolcase_core' failed: {type(exc).__name__}: {exc}")
        return status
    status.importable = True
    status.location = getattr(module, "__file__", None)

    api: dict[str, bool] = {
        "registry": find_spec("toolcase_core.registry"),
        "mcp_specs": find_spec("toolcase_core.mcp_specs"),
        "mcp_server": find_spec("toolcase_core.mcp_server"),
        "plugin_api": False,
    }
    if find_spec(TOOLCASE_PLUGIN_MODULE):
        try:
            plugin_module = import_module(TOOLCASE_PLUGIN_MODULE)
        except Exception as exc:
            status.issues.append(
                f"import of '{TOOLCASE_PLUGIN_MODULE}' failed: {type(exc).__name__}: {exc}"
            )
        else:
            api_version = getattr(plugin_module, "PLUGIN_API_VERSION", None)
            if isinstance(api_version, int):
                status.plugin_api_version = api_version
                api["plugin_api"] = api_version >= PLUGIN_API_VERSION
    status.api = api

    manifest_version = _toolcase_manifest_version(status.location)
    status.version = status.distribution_version or manifest_version
    if status.version:
        status.version_source = "metadata" if status.distribution_version else "manifest"
    return status


def _toolcase_manifest_version(location: str | None) -> str | None:
    """Read ``manifest.json`` next to the ``toolcase_core`` package, if any."""
    if not location:
        return None
    manifest = Path(location).resolve().parent.parent / "manifest.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and version.strip() else None


def _compute_capabilities(codescope: ComponentStatus) -> dict[str, bool]:
    available: dict[str, bool] = {}
    for capability, symbols in CAPABILITY_REQUIREMENTS.items():
        available[capability] = all(codescope.api.get(symbol, False) for symbol in symbols)
    return available


def _evaluate_issues(detection: Detection) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    cs = detection.codescope
    if not cs.installed:
        issues.append(
            {
                "code": "CODESCOPE_NOT_INSTALLED",
                "severity": "error",
                "component": "codescope",
                "message": (
                    "Sabine CodeScope is not installed in this Python environment. "
                    "Install it separately (see README) or run the adapter with an "
                    "interpreter where it is available; nothing was installed automatically."
                ),
            }
        )
    elif not cs.importable:
        issues.append(
            {
                "code": "CODESCOPE_IMPORT_FAILED",
                "severity": "error",
                "component": "codescope",
                "message": "Sabine CodeScope is present but could not be imported: "
                + "; ".join(cs.issues),
            }
        )
    else:
        if not cs.version:
            issues.append(
                {
                    "code": "CODESCOPE_VERSION_UNKNOWN",
                    "severity": "error",
                    "component": "codescope",
                    "message": "Sabine CodeScope did not report a version via version() or metadata.",
                }
            )
        else:
            at_least = version_at_least(cs.version, MIN_CODESCOPE_VERSION)
            if at_least is None:
                issues.append(
                    {
                        "code": "CODESCOPE_VERSION_UNRECOGNIZED",
                        "severity": "error",
                        "component": "codescope",
                        "message": f"Sabine CodeScope version {cs.version!r} is not a recognised release version.",
                    }
                )
            elif not at_least:
                issues.append(
                    {
                        "code": "CODESCOPE_TOO_OLD",
                        "severity": "error",
                        "component": "codescope",
                        "message": f"Sabine CodeScope {cs.version} is older than the supported minimum {MIN_CODESCOPE_VERSION}.",
                    }
                )
        missing = [symbol for symbol in BASE_REQUIRED_SYMBOLS if not cs.api.get(symbol, False)]
        if missing:
            issues.append(
                {
                    "code": "CODESCOPE_MISSING_API",
                    "severity": "error",
                    "component": "codescope",
                    "message": "Sabine CodeScope lacks required public API: " + ", ".join(sorted(missing)),
                }
            )
        if cs.issues and cs.importable:
            issues.append(
                {
                    "code": "CODESCOPE_DETECTION_NOTE",
                    "severity": "info",
                    "component": "codescope",
                    "message": "; ".join(cs.issues),
                }
            )

    tc = detection.toolcase
    if not tc.importable:
        issues.append(
            {
                "code": "TOOLCASE_NOT_INSTALLED",
                "severity": "info",
                "component": "toolcase",
                "message": "ToolCase is not importable here; adapter operations stay available through the standalone CLI.",
            }
        )
    elif not tc.api.get("plugin_api"):
        issues.append(
            {
                "code": "TOOLCASE_PLUGIN_API_UNAVAILABLE",
                "severity": "warning",
                "component": "toolcase",
                "message": (
                    "ToolCase is installed but does not provide the 'toolcase.tools' "
                    "plugin entry point (toolcase_core.plugins with PLUGIN_API_VERSION "
                    f">= {PLUGIN_API_VERSION}). Tools are not registered automatically; "
                    "use the standalone CLI or upgrade ToolCase."
                ),
            }
        )
    return issues


def detect(*, refresh: bool = False) -> Detection:
    """Detect ToolCase and CodeScope and return a cached snapshot."""
    if refresh:
        _detect_cached.cache_clear()
    return _detect_cached()


@lru_cache(maxsize=1)
def _detect_cached() -> Detection:
    toolcase = probe_toolcase()
    codescope = probe_codescope()
    capabilities = _compute_capabilities(codescope)
    compatible = all(capabilities.get(cap, False) for cap in ("analysis",))
    detection = Detection(
        toolcase=toolcase,
        codescope=codescope,
        capabilities=capabilities,
        compatible=compatible,
        issues=[],
        plugin_api_version_seen=toolcase.plugin_api_version,
    )
    detection.issues = _evaluate_issues(detection)
    return detection
