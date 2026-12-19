import json

import pytest

cs = pytest.importorskip("sabine_codescope")

from toolcase_codescope_adapter import RESULT_SCHEMA, __version__  # noqa: E402

SECRET_AWS = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
SECRET_PASSWORD = "fixture-dummy-password-12345"


def _run_json(run_cli, *args, expected=(0,)):
    proc = run_cli("--json", *args)
    assert proc.returncode in expected, (
        f"exit={proc.returncode}\nstdout={proc.stdout[:800]}\nstderr={proc.stderr[:800]}"
    )
    env = json.loads(proc.stdout)
    assert env["schema"] == RESULT_SCHEMA
    assert env["adapter"]["version"] == __version__
    return env, proc


def test_analyze_summary_is_compact_and_findings_are_normalised(run_cli, sample_project):
    summary, proc = _run_json(run_cli, "analyze", "--target", str(sample_project))
    assert summary["operation"] == "analyze"
    assert summary["status"] in ("ok", "findings")
    assert summary["findings"] == []
    meta = summary["meta"]
    assert meta["findings_total"] >= 1
    assert meta["findings_returned"] == 0
    assert meta["truncated"] is True
    assert meta["token_method"] == "chars/4"
    assert meta["tokens_estimate"] > 0
    assert meta["codescope_version"] == cs.version()
    data = summary["data"]
    assert {"project", "health", "security", "dead_code", "complexity", "dependencies"} <= set(data)
    assert data["project"]["name"] == "sample"

    detail, _ = _run_json(
        run_cli,
        "analyze",
        "--target",
        str(sample_project),
        "--detail",
        "findings",
        "--limit",
        "100",
    )
    findings = detail["findings"]
    assert len(findings) >= 1
    assert detail["meta"]["findings_returned"] == len(findings)
    assert detail["meta"]["truncated"] is False or len(findings) == 100
    keys = {"category", "type", "rule", "file", "line", "severity", "confidence", "fingerprint", "message"}
    for finding in findings:
        assert keys <= set(finding)
        assert finding["severity"] in ("info", "low", "medium", "high")
        assert isinstance(finding["message"], str) and finding["message"]
        assert "raw" not in finding
    categories = {f["category"] for f in findings}
    assert "complexity" in categories
    assert "security" in categories or "dead_code" in categories

    limited, _ = _run_json(
        run_cli, "analyze", "--target", str(sample_project), "--detail", "findings", "--limit", "1"
    )
    assert len(limited["findings"]) == 1
    assert limited["meta"]["truncated"] is True


def test_security_and_full_detail_never_leak_fixture_secrets(run_cli, sample_project):
    sec, proc = _run_json(
        run_cli, "security", "--target", str(sample_project), "--detail", "full", "--limit", "100"
    )
    raw_json = proc.stdout
    assert SECRET_AWS not in raw_json
    assert SECRET_AWS[:16] not in raw_json
    assert SECRET_PASSWORD not in raw_json
    assert "fixture-dummy" not in raw_json
    assert len(sec["findings"]) >= 1
    types = {f["type"] for f in sec["findings"]}
    assert "secret" in types or "unsafe_pattern" in types
    for finding in sec["findings"]:
        if "raw" in finding:
            assert "context" not in finding["raw"]
            assert "message" not in finding["raw"]
            assert "redacted_hint" not in finding["raw"]
            assert "value" not in finding["raw"]

    full, proc = _run_json(
        run_cli, "analyze", "--target", str(sample_project), "--detail", "full", "--limit", "100"
    )
    assert SECRET_AWS not in proc.stdout
    assert SECRET_PASSWORD not in proc.stdout
    assert "fixture-dummy" not in proc.stdout
    assert full["status"] in ("ok", "findings")
    for finding in full["findings"]:
        if finding["category"] == "security" and "raw" in finding:
            assert set(finding["raw"]) <= {
                "rule_id", "file", "line", "severity", "confidence",
                "requires_verification", "fingerprint", "value_hash",
            }


def test_other_read_operations_return_expected_shapes(run_cli, sample_project):
    assert _run_json(run_cli, "health", "--target", str(sample_project))[0]["status"] == "ok"
    assert _run_json(run_cli, "inventory", "--target", str(sample_project))[0]["data"]["inventory"]["included"] >= 3
    assert _run_json(run_cli, "complexity", "--target", str(sample_project), "--detail", "findings")[0]["findings"]
    assert _run_json(run_cli, "dead-code", "--target", str(sample_project), "--detail", "findings")[0]["findings"]
    deps = _run_json(run_cli, "deps", "--target", str(sample_project))[0]
    assert "dependencies" in deps["data"]
    git = _run_json(run_cli, "git-churn", "--target", str(sample_project))[0]
    assert "git" in git["data"]
    report = _run_json(run_cli, "report", "--target", str(sample_project), "--format", "markdown")[0]
    assert report["data"]["format"] == "markdown"
    assert isinstance(report["data"]["report"], str) and report["data"]["report"]
    suppressions = _run_json(run_cli, "suppressions", "--target", str(sample_project))[0]
    assert suppressions["data"]["total"] == 0
    assert suppressions["findings"] == []


def test_baseline_save_and_delta_regression_detection(run_cli, sample_project):
    baseline_file = sample_project / ".codescope-baseline.json"
    saved, _ = _run_json(
        run_cli, "--allow-write", "baseline-save", "--target", str(sample_project)
    )
    assert saved["status"] == "ok"
    assert saved["data"]["saved"] is True
    assert saved["data"]["file"] == ".codescope-baseline.json"
    assert saved["data"]["findings_recorded"] >= 1
    assert baseline_file.exists()
    stored = json.loads(baseline_file.read_text(encoding="utf-8"))
    assert "findings" in stored

    compared, _ = _run_json(run_cli, "baseline", "--target", str(sample_project))
    assert compared["data"]["delta"]["has_baseline"] is True
    assert compared["data"]["delta"]["new"] == 0
    assert compared["data"]["delta"]["resolved"] == 0

    analyzed, _ = _run_json(run_cli, "analyze", "--target", str(sample_project))
    assert analyzed["data"]["delta"]["has_baseline"] is True
    assert analyzed["data"]["delta"]["new"] == 0

    saved_again, _ = _run_json(
        run_cli, "--allow-write", "baseline-save", "--target", str(sample_project)
    )
    assert saved_again["data"]["findings_recorded"] == saved["data"]["findings_recorded"]


def test_suppressions_add_list_remove_roundtrip(run_cli, sample_project):
    findings, _ = _run_json(
        run_cli,
        "analyze",
        "--target",
        str(sample_project),
        "--detail",
        "findings",
        "--limit",
        "200",
    )
    candidates = [f for f in findings["findings"] if f.get("fingerprint")]
    assert candidates, "fixture should produce at least one fingerprinted finding"
    finding = candidates[0]
    fingerprint = finding["fingerprint"]

    added, _ = _run_json(
        run_cli,
        "--allow-write",
        "suppress-add",
        "--target",
        str(sample_project),
        "--fingerprint",
        fingerprint,
        "--reason",
        "accepted in test",
        "--author",
        "pytest",
        "--category",
        finding["category"],
        "--file-path",
        finding["file"],
    )
    assert added["data"]["added"] is True
    assert added["data"]["fingerprint"] == fingerprint
    assert added["data"]["active"] == 1
    assert (sample_project / ".codescope-suppressions.yaml").exists()

    listed, _ = _run_json(run_cli, "suppressions", "--target", str(sample_project))
    assert listed["status"] == "ok"
    assert listed["findings"] == []
    assert listed["data"]["total"] == 1
    assert listed["data"]["returned"] == 1
    assert listed["data"]["suppressions"][0]["fingerprint"] == fingerprint
    assert listed["data"]["suppressions"][0]["reason"] == "accepted in test"

    removed, _ = _run_json(
        run_cli,
        "--allow-write",
        "suppress-remove",
        "--target",
        str(sample_project),
        "--fingerprint",
        fingerprint,
    )
    assert removed["data"]["removed"] is True
    assert removed["data"]["existed"] is True
    assert removed["data"]["active"] == 0

    again, _ = _run_json(
        run_cli,
        "--allow-write",
        "suppress-remove",
        "--target",
        str(sample_project),
        "--fingerprint",
        fingerprint,
    )
    assert again["data"]["removed"] is False
    assert again["data"]["existed"] is False


def test_errors_are_structured_and_do_not_touch_project(run_cli, sample_project):
    missing, _ = _run_json(
        run_cli, "analyze", "--target", str(sample_project / "nope"), expected=(2,)
    )
    assert missing["status"] == "error"
    assert missing["error"]["code"] == "TARGET_NOT_FOUND"
    assert missing["findings"] == []

    traversal, _ = _run_json(
        run_cli,
        "dead-code",
        "--target",
        str(sample_project),
        "--file",
        "../outside.py",
        expected=(2,),
    )
    assert traversal["error"]["code"] == "INVALID_ARGUMENT"

    bad_limit, _ = _run_json(
        run_cli, "security", "--target", str(sample_project), "--limit", "999", expected=(2,)
    )
    assert bad_limit["error"]["code"] == "INVALID_ARGUMENT"


def test_incomplete_analysis_maps_to_exit_code_3_and_structured_error(run_cli, sample_project):
    env, _ = _run_json(
        run_cli,
        "analyze",
        "--target",
        str(sample_project),
        "--timeout",
        "5",
        "--skip-git",
        expected=(0, 3),
    )
    if env["status"] == "error":
        assert env["error"]["code"] in ("ANALYSIS_INCOMPLETE", "ANALYSIS_FAILED")
        assert env["meta"]["error_code"] in ("ANALYSIS_INCOMPLETE", "ANALYSIS_FAILED")


def test_benchmark_script_reports_measured_reduction(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "benchmarks" / "bench.py"
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--runs",
            "1",
            "--files",
            "2",
            "--workdir",
            str(tmp_path),
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ.copy(),
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["schema"] == "toolcase-codescope-adapter.benchmark/v1"
    metrics = report["metrics"]
    assert metrics["adapter_analyze_summary"]["findings_total"] >= 1
    assert metrics["adapter_analyze_findings_limit_20"]["findings_returned"] <= 20
    comparison = report["comparison"]
    assert comparison["raw_analyze_tokens"] > 0
    assert 0 < comparison["summary_tokens"] < comparison["raw_analyze_tokens"]
    assert comparison["token_reduction_percent"] > 0
    assert report["environment"]["codescope_version"] == cs.version()
