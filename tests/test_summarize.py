from toolcase_codescope_adapter import RESULT_SCHEMA
from toolcase_codescope_adapter import summarize as sm


def test_make_finding_shape_and_severity():
    finding = sm.make_finding(
        category="complexity",
        type="complex_callable",
        rule="complexity",
        file=".\\src\\app.py",
        line=7,
        severity="medium",
        confidence=0.5,
        fingerprint="abc",
        message="  function  'f'   is complex ",
    )
    assert set(finding) == {
        "category", "type", "rule", "file", "line", "severity",
        "confidence", "fingerprint", "message",
    }
    assert finding["file"] == "src/app.py"
    assert finding["line"] == 7
    assert finding["severity"] == "medium"
    assert finding["message"] == "function 'f' is complex"


def test_security_findings_never_echo_engine_free_text():
    secret_value = "Sup3rS3cretValueDoNotLeak"
    security = {
        "secrets": [
            {
                "file": "s.py",
                "line": 3,
                "rule_id": "generic_secret",
                "value_hash": "sha256:abc",
                "redacted_hint": "[REDACTED:abc]",
                "context": secret_value,
                "message": secret_value,
                "confidence": 0.9,
                "fingerprint": "fp1",
            }
        ],
        "unsafe_patterns": [
            {
                "file": "cfg.py",
                "line": 2,
                "rule_id": "hardcoded_password",
                "context": f'DB_PASSWORD="{secret_value}" [REDACTED:8e9a]',
                "message": secret_value,
                "severity": "high",
                "confidence": 0.75,
                "fingerprint": "fp2",
            }
        ],
    }
    findings = sm.security_findings(security, with_raw=True)
    assert len(findings) == 2
    secret, unsafe = findings
    assert secret["type"] == "secret" and secret["severity"] == "high"
    assert unsafe["type"] == "unsafe_pattern" and unsafe["severity"] == "high"
    for finding in findings:
        serialized = repr(finding)
        assert secret_value not in serialized
        assert "redacted_hint" not in finding["message"]
        assert set(finding["raw"]) <= set(sm._SECURITY_RAW_KEYS)
        assert "context" not in finding["raw"]
        assert "message" not in finding["raw"]
    assert secret["raw"]["value_hash"] == "sha256:abc"
    assert secret["raw"]["rule_id"] == "generic_secret"
    assert sm.security_findings(security) == sm.security_findings(security)

    without_raw = sm.security_findings(security, with_raw=False)
    assert all("raw" not in finding for finding in without_raw)


def test_delta_findings_whitelist_raw_fields_and_skip_secret_text():
    delta = {
        "has_baseline": True,
        "new": [
            {
                "type": "secret",
                "file": "a.py",
                "line": 1,
                "message": "leaked Sup3rS3cret",
                "context": "leaked Sup3rS3cret",
                "fingerprint": "fp9",
                "severity": "high",
            }
        ],
        "resolved": [],
    }
    findings = sm.delta_findings(delta, which="new", with_raw=True)
    assert len(findings) == 1
    finding = findings[0]
    assert finding["category"] == "delta"
    assert "Sup3rS3cret" not in repr(finding)
    assert set(finding["raw"]) <= set(sm._DELTA_RAW_KEYS)
    assert finding["raw"]["fingerprint"] == "fp9"


def test_dead_code_findings_and_filters():
    dead = {
        "functions": [{"name": "unused", "file": "a.py", "line": 4, "classification": "private"}],
        "classes": [{"name": "Old", "file": "b.py", "line": 2}],
        "imports": [{"name": "os", "file": "c.py", "line": 1}],
    }
    findings = sm.dead_code_findings(dead)
    assert [f["type"] for f in findings] == ["function", "class", "import"]
    assert findings[0]["message"] == "unused function 'unused' (private)"
    assert [f["severity"] for f in findings] == ["low", "low", "info"]

    assert sm.file_matches("src/app.py", "SRC/*.PY") is True
    assert sm.file_matches("src/app.py", "app") is True
    assert sm.file_matches("src/app.py", "tests") is False

    filtered = sm.filter_findings(
        [dict(f, severity="high") for f in findings],
        file_filter="a.py",
    )
    assert len(filtered) == 1 and filtered[0]["file"] == "a.py"


def test_sort_findings_is_deterministic_by_severity_then_location():
    findings = [
        {"severity": "low", "category": "dead_code", "rule": "r", "file": "b.py", "line": 2, "message": "m1"},
        {"severity": "high", "category": "security", "rule": "s", "file": "z.py", "line": 9, "message": "m2"},
        {"severity": "high", "category": "security", "rule": "s", "file": "a.py", "line": 2, "message": "m3"},
        {"severity": "medium", "category": "complexity", "rule": "c", "file": "a.py", "line": 1, "message": "m4"},
    ]
    ordered = sm.sort_findings(findings)
    assert [(f["severity"], f["file"]) for f in ordered] == [
        ("high", "a.py"),
        ("high", "z.py"),
        ("medium", "a.py"),
        ("low", "b.py"),
    ]
    assert sm.sort_findings(list(reversed(findings))) == ordered
    assert sm.sort_findings(findings) == ordered


def test_summary_helpers_compact_engine_shapes():
    files = sm.summary_files(
        {"total": 5, "code_files": 3, "documentation": 1, "config_files": 1, "other": 0},
        {"python": 3, "markdown": 1},
    )
    assert files == {
        "files": {"total": 5, "code_files": 3, "documentation": 1, "config_files": 1, "other": 0},
        "languages": {"python": 3, "markdown": 1},
    }

    security = sm.summary_security(
        {"total": 3, "risk": "HIGH", "secrets": [1, 2], "unsafe_patterns": [1], "placeholders_skipped": 4}
    )
    assert security == {
        "total": 3,
        "risk": "HIGH",
        "secrets": 2,
        "unsafe_patterns": 1,
        "placeholders_skipped": 4,
    }

    dead = sm.summary_dead_code({"total": 2, "functions": [1], "classes": [], "imports": [1]})
    assert dead == {"total": 2, "functions": 1, "classes": 0, "imports": 1}

    delta = sm.summary_delta(
        {"has_baseline": True, "new_count": 2, "resolved_count": 1, "unchanged_count": 5}
    )
    assert delta == {"has_baseline": True, "new": 2, "resolved": 1, "unchanged": 5}

    git = sm.summary_git({"error": "not_run"})
    assert git == {"status": "skipped", "error": "not_run"}
    assert sm.summary_git(None) is None


def test_estimate_tokens_is_positive_and_monotonic():
    small = sm.estimate_tokens("abcd" * 10)
    large = sm.estimate_tokens("abcd" * 100)
    assert isinstance(small, int) and small > 0
    assert large > small
    assert sm.estimate_tokens("x") > 0
    assert RESULT_SCHEMA == "toolcase.codescope.result/v1"
