import json
from pathlib import Path

from toolcase_codescope_adapter import RESULT_SCHEMA, __version__


def _envelope(proc):
    assert proc.stdout.strip(), f"no stdout; stderr={proc.stderr!r}"
    data = json.loads(proc.stdout)
    assert data["schema"] == RESULT_SCHEMA
    return data


def test_version_flag(run_cli):
    proc = run_cli("--version")
    assert proc.returncode == 0
    assert __version__ in proc.stdout


def test_status_json_contract(run_cli):
    proc = run_cli("--json", "status")
    assert proc.returncode == 0, proc.stderr
    env = _envelope(proc)
    assert env["operation"] == "status"
    assert env["status"] in ("ok", "error")
    assert isinstance(env["data"], dict)
    assert {"codescope", "toolcase", "integration"} <= set(env["data"])
    assert "duration_ms" in env["meta"]


def test_status_global_flag_after_operation(run_cli):
    proc = run_cli("status", "--json")
    assert proc.returncode == 0
    assert _envelope(proc)["operation"] == "status"


def test_unknown_operation_is_usage_error_without_envelope(run_cli):
    proc = run_cli("--json", "definitely-not-an-operation")
    assert proc.returncode == 2
    assert proc.stdout.strip() == ""
    assert "usage" in proc.stderr.lower() or "invalid choice" in proc.stderr.lower()


def test_missing_required_argument_is_usage_error(run_cli):
    proc = run_cli("--json", "analyze")
    assert proc.returncode == 2
    assert proc.stdout.strip() == ""
    assert "--target" in proc.stderr


def test_unknown_option_is_usage_error(run_cli):
    proc = run_cli("--json", "status", "--guess")
    assert proc.returncode == 2
    assert proc.stdout.strip() == ""


def test_invalid_parameter_value_returns_error_envelope(run_cli):
    proc = run_cli("--json", "analyze", "--target", "x", "--limit", "0")
    assert proc.returncode == 2
    env = _envelope(proc)
    assert env["status"] == "error"
    assert env["error"]["code"] == "INVALID_ARGUMENT"


def test_write_operation_requires_allow_write(run_cli, sample_project):
    proc = run_cli("--json", "baseline-save", "--target", str(sample_project))
    assert proc.returncode == 2
    env = _envelope(proc)
    assert env["error"]["code"] == "WRITE_NOT_PERMITTED"
    assert env["operation"] == "baseline_save"
    assert "--allow-write" in env["error"]["message"]
    assert not (sample_project / ".codescope-baseline.json").exists()


def test_hyphen_and_underscore_operation_aliases_match(run_cli):
    hyphen = run_cli("--json", "dead-code", "--target", "definitely-missing-dir")
    underscore = run_cli("--json", "dead_code", "--target", "definitely-missing-dir")
    assert hyphen.returncode == underscore.returncode == 2
    env_h = _envelope(hyphen)
    env_u = _envelope(underscore)
    assert env_h["operation"] == env_u["operation"] == "dead_code"
    assert env_h["error"] == env_u["error"]
    assert env_h["error"]["code"] in ("TARGET_NOT_FOUND", "CODESCOPE_NOT_INSTALLED")


def test_target_outside_allowed_root_is_refused(run_cli, sample_project, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    proc = run_cli(
        "--json",
        "dead-code",
        "--target",
        str(sample_project),
        "--allow-root",
        str(allowed),
    )
    assert proc.returncode == 2
    env = _envelope(proc)
    if env["error"]["code"] == "CODESCOPE_NOT_INSTALLED":
        import pytest

        pytest.skip("CodeScope not importable in this interpreter")
    assert env["error"]["code"] == "OUTSIDE_ALLOWED_ROOTS"


def test_allowed_root_environment_variable_is_honoured(run_cli, sample_project):
    proc = run_cli(
        "--json",
        "dead-code",
        "--target",
        str(sample_project),
        extra_env={"TOOLCASE_CODESCOPE_ALLOWED_ROOTS": str(sample_project.parent)},
    )
    env = _envelope(proc)
    if proc.returncode == 0:
        assert env["status"] in ("ok", "findings")
    else:
        assert proc.returncode == 2
        assert env["error"]["code"] in ("CODESCOPE_NOT_INSTALLED", "CODESCOPE_INCOMPATIBLE")


def test_allowed_root_environment_variable_refuses_outside_target(run_cli, sample_project, tmp_path):
    allowed = tmp_path / "allowed-env"
    allowed.mkdir()
    proc = run_cli(
        "--json",
        "dead-code",
        "--target",
        str(sample_project),
        extra_env={"TOOLCASE_CODESCOPE_ALLOWED_ROOTS": str(allowed)},
    )
    assert proc.returncode == 2
    env = _envelope(proc)
    if env["error"]["code"] == "CODESCOPE_NOT_INSTALLED":
        import pytest

        pytest.skip("CodeScope not importable in this interpreter")
    assert env["error"]["code"] == "OUTSIDE_ALLOWED_ROOTS"


def test_json_output_is_utf8_even_with_non_ascii_path(run_cli, tmp_path):
    project = tmp_path / "prøject-ü"
    project.mkdir()
    proc = run_cli("--json", "inventory", "--target", str(project))
    env = _envelope(proc)
    assert env["schema"] == RESULT_SCHEMA
    assert env["operation"] == "inventory"
    if proc.returncode == 0:
        assert env["status"] in ("ok", "findings")
    else:
        assert env["status"] == "error"
        assert env["error"]["code"] in ("CODESCOPE_NOT_INSTALLED", "CODESCOPE_INCOMPATIBLE")
