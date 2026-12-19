import json
from pathlib import Path

import pytest

from toolcase_codescope_adapter import __version__, toolcase_entry as te

TOOLCASE_SCHEMA = "toolcase.result/v1"


def test_plugin_constants_and_entries_contract():
    assert te.PLUGIN_API_VERSION == 1
    entries = te.tool_entries()
    assert len(entries) == 15
    names = [entry["name"] for entry in entries]
    assert len(set(names)) == 15
    assert all(name.startswith("codescope_") for name in names)
    json.dumps(entries, ensure_ascii=False)

    by_name = {entry["name"]: entry for entry in entries}
    analyze = by_name["codescope_analyze"]
    assert analyze["read_only"] is True
    assert analyze["needs_approval"] is False
    assert analyze["category"] == "CodeScope"
    assert analyze["timeout"] >= 300
    assert "codescope" in analyze["tags"]
    params = {p["name"]: p for p in analyze["params"]}
    assert params["target"]["required"] is True
    assert params["detail"]["enum"] == ["summary", "findings", "full"]
    assert params["limit"]["minimum"] == 1 and params["limit"]["maximum"] == 200

    for name in ("codescope_baseline_save", "codescope_suppress_add", "codescope_suppress_remove"):
        entry = by_name[name]
        assert entry["read_only"] is False
        assert entry["needs_approval"] is True
        assert "Needs Approval" in entry["tags"]
    # Tool entries must never mutate each other or the catalog.
    analyze["params"].clear()
    assert te.tool_entries()[1]["params"]


def test_build_command_serialises_arguments_and_rejects_unknown_tool():
    argv = te.build_command("codescope_analyze", {"target": "D:/demo", "limit": 5})
    assert argv[0].endswith("toolcase_entry.py")
    assert argv[1:3] == ["--tool", "codescope_analyze"]
    assert argv[3] == "--json-args"
    assert json.loads(argv[4]) == {"target": "D:/demo", "limit": 5}
    assert te.build_command("codescope_status", {})[1:3] == ["--tool", "codescope_status"]

    with pytest.raises(ValueError, match="unknown CodeScope adapter tool"):
        te.build_command("codescope_nope", {})
    with pytest.raises(ValueError):
        te.build_command("__import__", {})


def test_status_runner_emits_single_toolcase_envelope(run_toolcase_entry):
    proc = run_toolcase_entry("codescope_status", {})
    assert proc.returncode == 0, proc.stderr
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 1
    env = json.loads(lines[0])
    assert env["schema"] == TOOLCASE_SCHEMA
    assert env["tool"] == "codescope_status"
    assert env["status"] in ("ok", "error")
    assert env["exit_code"] in (0, 2)
    assert env["meta"]["adapter"] == {"name": "toolcase-codescope-adapter", "version": __version__}
    assert env["meta"]["adapter_schema"] == "toolcase.codescope.result/v1"
    assert "codescope_status:" in env["summary"]


def test_runner_reports_unknown_tool_with_error_envelope(run_toolcase_entry):
    proc = run_toolcase_entry("codescope_nope", {})
    assert proc.returncode == 2
    env = json.loads(proc.stdout.strip())
    assert env["schema"] == TOOLCASE_SCHEMA
    assert env["status"] == "error"
    assert env["exit_code"] == 2
    assert "INVALID_ARGUMENT" in env["error"]
    assert env["findings"] == []


def test_runner_rejects_malformed_json_arguments(run_toolcase_entry):
    import subprocess
    import sys

    from conftest import build_env

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "toolcase_codescope_adapter.toolcase_entry",
            "--tool",
            "codescope_status",
            "--json-args",
            "{not json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=build_env(),
        timeout=60,
    )
    assert proc.returncode == 2
    env = json.loads(proc.stdout.strip())
    assert env["schema"] == TOOLCASE_SCHEMA
    assert env["status"] == "error"
    assert env["error"].startswith("INVALID_ARGUMENT")


def test_runner_forwards_allow_write_flag_after_arguments(run_toolcase_entry, sample_project):
    proc = run_toolcase_entry(
        "codescope_baseline_save",
        {"target": str(sample_project)},
        "--allow-write",
    )
    env = json.loads(proc.stdout.strip())
    assert env["schema"] == TOOLCASE_SCHEMA
    assert env["tool"] == "codescope_baseline_save"
    assert env["exit_code"] in (0, 2)
    if env["exit_code"] == 0:
        assert (sample_project / ".codescope-baseline.json").exists()
    else:
        assert env["meta"].get("error_code") in ("CODESCOPE_NOT_INSTALLED", "CODESCOPE_INCOMPATIBLE")
