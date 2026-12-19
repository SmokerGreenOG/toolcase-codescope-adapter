"""End-to-end integration with the real ToolCase plugin layer and MCP server.

These tests require both Sabine CodeScope and ToolCase installed in the test
environment, plus the adapter itself installed as a distribution so its
``toolcase.tools`` entry point is discoverable.
"""
from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

import pytest

pytest.importorskip("sabine_codescope")
pytest.importorskip("toolcase_core.plugins")
pytest.importorskip("toolcase_core.mcp_server")
tc_plugins = pytest.importorskip("toolcase_core.plugins")

try:
    importlib.metadata.distribution("toolcase-codescope-adapter")
except importlib.metadata.PackageNotFoundError:  # pragma: no cover - environment guard
    pytest.skip(
        "toolcase-codescope-adapter must be installed as a distribution for entry-point discovery",
        allow_module_level=True,
    )

# Build ToolCase's cached plugin registry from the real installed entry point.
tc_plugins.loaded_plugins(refresh=True, trusted_plugins=["codescope"])
from toolcase_core.mcp_server import ToolCaseMcpServer  # noqa: E402


def _initialize(server: ToolCaseMcpServer) -> None:
    response = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert response is not None and "result" in response, response


def _call(server: ToolCaseMcpServer, name: str, arguments: dict) -> dict:
    response = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None and "result" in response, response
    return response["result"]


def test_toolcase_discovers_adapter_entry_point_and_enforces_allowlist():
    loaded = tc_plugins.load_plugins(trusted_plugins=["codescope"])
    assert not loaded.issues, loaded.issues
    assert [plugin.name for plugin in loaded.plugins] == ["codescope"]
    plugin = loaded.plugins[0]
    assert plugin.distribution == "toolcase-codescope-adapter"
    assert plugin.version == "0.1.0"
    assert len(plugin.entries) == 15
    assert sum(1 for entry in plugin.entries if entry["read_only"]) == 12
    assert sum(1 for entry in plugin.entries if not entry["read_only"]) == 3

    blocked = tc_plugins.load_plugins(trusted_plugins=["someone_else"])
    assert blocked.plugins == []
    assert any(issue["code"] == "PLUGIN_NOT_TRUSTED" for issue in blocked.issues)

    # Restore the trusted cache for the MCP tests below.
    tc_plugins.loaded_plugins(refresh=True, trusted_plugins=["codescope"])


def test_mcp_server_exposes_plugin_tools_and_gates_writes():
    read_only = ToolCaseMcpServer()
    codescope_read = {name for name in read_only.tools if name.startswith("codescope_")}
    assert len(codescope_read) == 12
    assert "codescope_status" in codescope_read
    assert "codescope_baseline_save" not in codescope_read
    assert "codescope_suppress_add" not in codescope_read

    granular = ToolCaseMcpServer(allow_write_tools=["codescope_baseline_save"])
    codescope_granular = {name for name in granular.tools if name.startswith("codescope_")}
    assert codescope_granular == codescope_read | {"codescope_baseline_save"}
    assert "codescope_suppress_add" not in granular.tools
    assert "codescope_suppress_remove" not in granular.tools

    with pytest.raises(ValueError, match="Read-only tool"):
        ToolCaseMcpServer(allow_write_tools=["codescope_analyze"])


def test_mcp_tools_call_runs_adapter_and_forwards_granular_write(sample_project):
    server = ToolCaseMcpServer(allow_write_tools=["codescope_baseline_save"])
    _initialize(server)

    listed = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert listed is not None and "result" in listed
    listed_names = {tool["name"] for tool in listed["result"]["tools"]}
    assert {"codescope_status", "codescope_analyze", "codescope_baseline_save"} <= listed_names
    assert "codescope_suppress_add" not in listed_names

    status_result = _call(server, "codescope_status", {})
    assert status_result["isError"] is False
    status = status_result["structuredContent"]
    assert status["schema"] == "toolcase.result/v1"
    assert status["tool"] == "codescope_status"
    assert status["status"] == "ok"
    assert status["exit_code"] == 0
    assert status["meta"]["adapter_version"] == "0.1.0"
    assert status["data"]["codescope"]["version"] == "2.3.0.post21"

    analyze_result = _call(
        server,
        "codescope_analyze",
        {"target": str(sample_project), "detail": "findings", "limit": 5},
    )
    assert analyze_result["isError"] is False
    analyzed = analyze_result["structuredContent"]
    assert analyzed["schema"] == "toolcase.result/v1"
    assert analyzed["tool"] == "codescope_analyze"
    assert analyzed["status"] in ("ok", "findings")
    assert 1 <= len(analyzed["findings"]) <= 5
    assert "fixture-dummy-password" not in json.dumps(analyzed)

    baseline_file = Path(sample_project) / ".codescope-baseline.json"
    assert not baseline_file.exists()
    save_result = _call(server, "codescope_baseline_save", {"target": str(sample_project)})
    assert save_result["isError"] is False
    saved = save_result["structuredContent"]
    assert saved["schema"] == "toolcase.result/v1"
    assert saved["tool"] == "codescope_baseline_save"
    assert saved["status"] == "ok"
    assert saved["data"]["saved"] is True
    assert baseline_file.exists()
