"""ToolCase CodeScope Adapter.

Optional integration layer between ToolCase (AI-agent toolkit) and Sabine
CodeScope (codebase analysis engine).  This package only translates: it owns
no analysis engine and neither project imports it.  Both sides are detected
at runtime, and the package itself imports neither at import time.

License: MIT — SmokerGreenOG · Sabine Codeworks.
"""
from __future__ import annotations

__version__ = "0.1.0"
ADAPTER_NAME = "toolcase-codescope-adapter"
AUTHOR = "SmokerGreenOG — Sabine Codeworks"
RESULT_SCHEMA = "toolcase.codescope.result/v1"

__all__ = ["ADAPTER_NAME", "AUTHOR", "RESULT_SCHEMA", "__version__"]
