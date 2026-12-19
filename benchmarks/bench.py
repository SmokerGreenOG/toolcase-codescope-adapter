#!/usr/bin/env python3
"""Reproducible local benchmark for toolcase-codescope-adapter.

Measures wall-clock time and response-size/token savings of the adapter over a
deterministic synthetic Python project. CodeScope itself is the engine in both
paths; the raw comparison calls ``sabine_codescope.analyze`` directly.

Usage (with CodeScope importable):

    python benchmarks/bench.py
    python benchmarks/bench.py --runs 5 --files 12 --json-out report.json

The script is read-only towards the repository: the synthetic project lives in
a temporary directory and is removed on exit unless ``--keep`` is passed.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

BENCH_SCHEMA = "toolcase-codescope-adapter.benchmark/v1"


def build_fixture(root: Path, files: int) -> dict[str, int]:
    """Create a deterministic multi-module Python project."""
    pkg = root / "app"
    pkg.mkdir(parents=True, exist_ok=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (root / "README.md").write_text("# Benchmark fixture\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[project]\nname = 'bench-fixture'\nversion = '0.1.0'\n", encoding="utf-8"
    )
    total_files = 0
    total_bytes = 0
    for index in range(files):
        lines = [
            "import os",
            "import subprocess",
        ]
        if index > 0:
            lines.append(f"from app.module_{index - 1:02d} import function_{index - 1:02d}")
        lines.extend(
            [
                "",
                f"API_KEY = 'bench-dummy-key-{index:02d}'",
                "",
                f"def function_{index:02d}(value):",
                "    total = 0",
                "    for item in range(value):",
                "        if item % 2 == 0:",
                "            total += item",
                "        elif item % 3 == 0:",
                "            total -= item",
                "        else:",
                "            total += 1",
                "    return total",
                "",
            ]
        )
        for helper in range(8):
            lines.extend(
                [
                    f"def helper_{index:02d}_{helper}(x):",
                    "    if x > 0:",
                    "        if x > 2:",
                    "            if x > 4:",
                    "                return x * 2",
                    "    return x",
                    "",
                ]
            )
        lines.extend(
            [
                f"def unused_{index:02d}():",
                "    return 42",
                "",
                f"def run_{index:02d}(cmd):",
                "    return subprocess.run(cmd, shell=True)",
                "",
                f"def parse_{index:02d}(text):",
                "    return eval(text)",
                "",
            ]
        )
        file_path = pkg / f"module_{index:02d}.py"
        text = "\n".join(lines)
        file_path.write_text(text, encoding="utf-8")
        total_files += 1
        total_bytes += len(text.encode("utf-8"))
    total_files += 3
    total_bytes += sum(
        p.stat().st_size for p in [root / "README.md", root / "pyproject.toml", pkg / "__init__.py"]
    )
    return {"files": total_files, "dirs": 1, "bytes": total_bytes}


def payload_chars(envelope: dict[str, Any]) -> int:
    return len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")))


def timed(fn, runs: int) -> tuple[float, list[float], Any]:
    durations: list[float] = []
    result: Any = None
    for _ in range(runs):
        started = time.perf_counter()
        result = fn()
        durations.append(time.perf_counter() - started)
    return statistics.median(durations), durations, result


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    import sabine_codescope as cs

    from toolcase_codescope_adapter import ADAPTER_NAME, RESULT_SCHEMA, __version__
    from toolcase_codescope_adapter import engine, summarize

    temp_ctx: tempfile.TemporaryDirectory[str] | None = None
    if args.workdir:
        workdir = Path(args.workdir)
        workdir.mkdir(parents=True, exist_ok=True)
        temp_ctx = tempfile.TemporaryDirectory(prefix="bench-", dir=str(workdir))
        root = Path(temp_ctx.name)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="codescope-bench-")
        root = Path(temp_ctx.name)

    try:
        fixture = build_fixture(root, args.files)
        runs = max(1, args.runs)

        def direct_analyze():
            return cs.analyze(str(root), include_git=False, include_reports=False)

        raw_seconds, raw_runs, raw_result = timed(direct_analyze, runs)
        raw_serialized = json.dumps(raw_result, ensure_ascii=False, separators=(",", ":"))
        raw_chars = len(raw_serialized)
        raw_tokens = summarize.estimate_tokens(raw_serialized)

        def adapter_call(operation: str, params: dict[str, Any]):
            def call():
                envelope, exit_code = engine.execute(
                    operation, params, allow_write=False, allowed_roots=None
                )
                if exit_code != 0 or envelope.get("error"):
                    raise RuntimeError(
                        f"{operation} failed with exit code {exit_code}: {envelope.get('error')}"
                    )
                return envelope

            return call

        summary_fn = adapter_call(
            "analyze", {"target": str(root), "detail": "summary", "skip_git": True}
        )
        summary_seconds, summary_runs, summary_env = timed(summary_fn, runs)
        summary_chars = payload_chars(summary_env)
        summary_tokens = summarize.estimate_tokens(
            json.dumps(summary_env, ensure_ascii=False, separators=(",", ":"))
        )

        findings_fn = adapter_call(
            "analyze",
            {"target": str(root), "detail": "findings", "limit": 20, "skip_git": True},
        )
        findings_seconds, findings_runs, findings_env = timed(findings_fn, runs)
        findings_chars = payload_chars(findings_env)
        findings_tokens = summarize.estimate_tokens(
            json.dumps(findings_env, ensure_ascii=False, separators=(",", ":"))
        )

        health_fn = adapter_call("health", {"target": str(root)})
        health_seconds, health_runs, health_env = timed(health_fn, runs)
        health_tokens = summarize.estimate_tokens(
            json.dumps(health_env, ensure_ascii=False, separators=(",", ":"))
        )

        def status_call():
            envelope, exit_code = engine.execute("status", {})
            if exit_code != 0:
                raise RuntimeError(f"status failed: {exit_code}")
            return envelope

        status_seconds, status_runs, status_env = timed(status_call, runs)

        total_findings = int(summary_env["meta"]["findings_total"])
        findings_total = int(findings_env["meta"]["findings_total"])
        assert findings_total == total_findings, "summary and findings totals disagree"

        report: dict[str, Any] = {
            "schema": BENCH_SCHEMA,
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "codescope_version": cs.version(),
                "adapter_name": ADAPTER_NAME,
                "adapter_version": __version__,
                "adapter_schema": RESULT_SCHEMA,
            },
            "fixture": {**fixture, "python_files": args.files, "kind": "synthetic deterministic"},
            "runs": runs,
            "metrics": {
                "direct_analyze_raw": {
                    "seconds_median": raw_seconds,
                    "seconds_runs": raw_runs,
                    "payload_chars": raw_chars,
                    "tokens_estimate": raw_tokens,
                },
                "adapter_analyze_summary": {
                    "seconds_median": summary_seconds,
                    "seconds_runs": summary_runs,
                    "payload_chars": summary_chars,
                    "tokens_estimate": summary_tokens,
                    "findings_total": total_findings,
                    "findings_returned": int(summary_env["meta"]["findings_returned"]),
                },
                "adapter_analyze_findings_limit_20": {
                    "seconds_median": findings_seconds,
                    "seconds_runs": findings_runs,
                    "payload_chars": findings_chars,
                    "tokens_estimate": findings_tokens,
                    "findings_total": findings_total,
                    "findings_returned": int(findings_env["meta"]["findings_returned"]),
                    "truncated": bool(findings_env["meta"]["truncated"]),
                },
                "adapter_health": {
                    "seconds_median": health_seconds,
                    "seconds_runs": health_runs,
                    "tokens_estimate": health_tokens,
                },
                "adapter_status": {
                    "seconds_median": status_seconds,
                    "seconds_runs": status_runs,
                    "tokens_estimate": summarize.estimate_tokens(
                        json.dumps(status_env, ensure_ascii=False, separators=(",", ":"))
                    ),
                },
            },
            "comparison": {
                "raw_analyze_tokens": raw_tokens,
                "summary_tokens": summary_tokens,
                "summary_vs_raw_ratio": round(summary_tokens / raw_tokens, 4) if raw_tokens else None,
                "token_reduction_percent": round((1 - summary_tokens / raw_tokens) * 100, 1)
                if raw_tokens
                else None,
                "adapter_overhead_ms_median_vs_direct": round(
                    (summary_seconds - raw_seconds) * 1000, 2
                ),
                "note": "tokens are estimated with the adapter's chars/4 heuristic",
            },
        }
        return report
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


def render_markdown(report: dict[str, Any]) -> str:
    env = report["environment"]
    metrics = report["metrics"]
    comparison = report["comparison"]
    lines = [
        "# Adapter benchmark",
        "",
        f"- CodeScope: {env['codescope_version']}",
        f"- Adapter: {env['adapter_name']} {env['adapter_version']}",
        f"- Python: {env['python']} on {env['platform']}",
        f"- Fixture: {report['fixture']['kind']}, {report['fixture']['files']} files, "
        f"{report['fixture']['bytes']} bytes ({report['fixture']['python_files']} Python modules)",
        f"- Runs per metric: {report['runs']} (median reported)",
        "",
        "| Path | Median time (ms) | Payload tokens (est.) | Findings returned / total |",
        "| --- | ---: | ---: | ---: |",
    ]

    def row(label: str, key: str) -> str:
        m = metrics[key]
        returned = m.get("findings_returned", "-")
        total = m.get("findings_total", "-")
        return (
            f"| {label} | {m['seconds_median'] * 1000:.1f} | {m.get('tokens_estimate', '-')} | "
            f"{returned} / {total} |"
        )

    lines.extend(
        [
            row("CodeScope analyze (raw JSON)", "direct_analyze_raw"),
            row("Adapter analyze (summary)", "adapter_analyze_summary"),
            row("Adapter analyze (findings, limit 20)", "adapter_analyze_findings_limit_20"),
            row("Adapter health", "adapter_health"),
            row("Adapter status", "adapter_status"),
            "",
            f"Raw analyze payload: {comparison['raw_analyze_tokens']} tokens (est.).",
            f"Adapter summary payload: {comparison['summary_tokens']} tokens (est.), "
            f"{comparison['token_reduction_percent']}% reduction versus raw CodeScope JSON.",
            f"Adapter median overhead versus direct analyze: "
            f"{comparison['adapter_overhead_ms_median_vs_direct']} ms.",
            "",
            "Token counts use the adapter's documented chars/4 heuristic, not a real tokenizer.",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3, help="measured runs per metric (default 3)")
    parser.add_argument("--files", type=int, default=12, help="synthetic Python modules (default 12)")
    parser.add_argument("--workdir", default=None, help="directory for the temporary fixture")
    parser.add_argument("--json-out", default=None, help="write the JSON report to this path")
    parser.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    args = parser.parse_args(argv)

    try:
        report = run_benchmark(args)
    except ImportError as exc:
        print(f"benchmark requires an importable sabine_codescope: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - report benchmark failures clearly
        print(f"benchmark failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
