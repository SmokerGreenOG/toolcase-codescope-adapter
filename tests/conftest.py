"""Shared fixtures for the adapter test suite.

The suite is split by dependency: unit tests run in any Python 3.11+
environment; integration tests call ``pytest.importorskip("sabine_codescope")``
and therefore skip cleanly when CodeScope is not importable.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def build_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for subprocess calls with the adapter importable."""
    env = os.environ.copy()
    parts = [str(SRC)]
    if env.get("PYTHONPATH"):
        parts.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(parts)
    env.pop("TOOLCASE_CODESCOPE_ALLOWED_ROOTS", None)
    env.pop("TOOLCASE_CODESCOPE_CACHE_DIR", None)
    if extra:
        env.update(extra)
    return env


@pytest.fixture
def run_cli():
    """Run ``python -m toolcase_codescope_adapter`` as a subprocess."""

    def run(*args: str, extra_env: dict[str, str] | None = None, cwd: str | Path | None = None):
        return subprocess.run(
            [sys.executable, "-m", "toolcase_codescope_adapter", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=build_env(extra_env),
            cwd=str(cwd) if cwd is not None else None,
            timeout=240,
        )

    return run


@pytest.fixture
def run_toolcase_entry():
    """Run the ToolCase plugin runner as ToolCase would (subprocess, no shell)."""

    def run(tool: str, arguments: dict | None = None, *extra: str):
        import json

        return subprocess.run(
            [
                sys.executable,
                "-m",
                "toolcase_codescope_adapter.toolcase_entry",
                "--tool",
                tool,
                "--json-args",
                json.dumps(arguments or {}),
                *extra,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=build_env(),
            timeout=240,
        )

    return run


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    """Small project with deliberately naive code to exercise every category."""
    root = tmp_path / "sample"
    root.mkdir()
    (root / "README.md").write_text("# Sample project\n", encoding="utf-8")
    (root / "pyproject.toml").write_text(
        "[project]\nname = 'sample'\nversion = '0.1.0'\n", encoding="utf-8"
    )
    (root / "helper.py").write_text(
        'def greet(name):\n    return "hi " + name\n', encoding="utf-8"
    )
    (root / "app.py").write_text(
        "\n".join(
            [
                "import subprocess",
                "from helper import greet",
                "",
                '# Test fixture values, not real credentials.',
                'AWS_SECRET_ACCESS_KEY = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"',
                'DATABASE_PASSWORD = "fixture-dummy-password-12345"',
                "",
                "def complex_fn(x):",
                "    if x > 0:",
                "        if x > 1:",
                "            if x > 2:",
                "                if x > 3:",
                "                    if x > 4:",
                '                        return greet("a")',
                '    return ""',
                "",
                "def unused_fn():",
                "    return 1",
                "",
                "def run(cmd):",
                "    return subprocess.run(cmd, shell=True)",
                "",
                "def bad(user):",
                "    return eval(user)",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return root
