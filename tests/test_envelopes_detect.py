from types import SimpleNamespace

from toolcase_codescope_adapter import RESULT_SCHEMA, __version__, detect, envelopes


def test_build_envelope_shape_for_success_findings_and_error():
    ok = envelopes.build_envelope(
        operation="status",
        status=envelopes.STATUS_OK,
        data={"x": 1},
        meta={"adapter_version": __version__, "tokens_estimate": 3},
        target="D:/proj",
    )
    assert ok["schema"] == RESULT_SCHEMA
    assert ok["adapter"] == {"name": "toolcase-codescope-adapter", "version": __version__}
    assert ok["operation"] == "status"
    assert ok["status"] == "ok"
    assert ok["findings"] == []
    assert ok["data"] == {"x": 1}
    assert ok["error"] is None
    assert ok["meta"] == {"adapter_version": __version__, "tokens_estimate": 3}
    assert ok["target"] == "D:/proj"

    findings = envelopes.build_envelope(
        operation="analyze",
        status=envelopes.STATUS_FINDINGS,
        findings=[{"type": "secret"}],
    )
    assert findings["status"] == "findings"
    assert findings["findings"] == [{"type": "secret"}]
    assert findings["data"] == {}

    err = envelopes.error_object("INVALID_ARGUMENT", "bad input", {"param": "limit"})
    assert err == {
        "code": "INVALID_ARGUMENT",
        "message": "bad input",
        "details": {"param": "limit"},
    }
    assert envelopes.error_object("X", "m") == {"code": "X", "message": "m", "details": {}}
    failed = envelopes.build_envelope(
        operation="analyze",
        status=envelopes.STATUS_ERROR,
        error=envelopes.error_object("ANALYSIS_INCOMPLETE", "partial"),
    )
    assert failed["error"]["code"] == "ANALYSIS_INCOMPLETE"
    assert "exit_code" not in failed


def test_build_envelope_default_meta_is_empty_dict():
    envelope = envelopes.build_envelope(operation="status", status=envelopes.STATUS_OK)
    assert envelope["meta"] == {}
    assert envelope["data"] == {}
    assert envelope["error"] is None
    assert "target" not in envelope


def test_probe_codescope_missing_module_reports_issue():
    status = detect.probe_codescope(
        find_spec=lambda name: False,
        import_module=lambda name: (_ for _ in ()).throw(AssertionError("must not import")),
        distribution_version=lambda name: None,
    )
    assert status.installed is False
    assert status.importable is False
    assert status.version is None
    assert any("not importable" in issue for issue in status.issues)
    payload = status.to_dict()
    assert payload["name"] == "sabine-codescope"
    assert payload["installed"] is False
    assert isinstance(payload["api"], dict)


def test_probe_codescope_uses_module_version_and_flags_metadata_mismatch():
    class FakeCodeScope:
        __file__ = "fake/sabine_codescope/__init__.py"

        @staticmethod
        def version():
            return "2.3.0.post21"

    required = {
        "analyze": True,
        "quick_health": True,
        "scan_security": True,
        "find_dead_code": True,
    }

    class Module(SimpleNamespace):
        pass

    fake = Module()
    for name in detect.CODESCOPE_SYMBOLS:
        fake.__dict__[name] = SimpleNamespace() if name not in required else SimpleNamespace()
    fake.version = staticmethod(lambda: "2.3.0.post21")
    fake.__file__ = "fake/__init__.py"

    status = detect.probe_codescope(
        find_spec=lambda name: True,
        import_module=lambda name: fake,
        distribution_version=lambda name: "2.3.0.post20",
    )
    assert status.installed and status.importable
    assert status.version == "2.3.0.post21"
    assert status.version_source == "api"
    assert status.distribution_version == "2.3.0.post20"
    assert any("differs from distribution metadata" in issue for issue in status.issues)


def test_detect_current_environment_shape_and_refresh():
    detection = detect.detect(refresh=True)
    assert detection.codescope.name == "sabine-codescope"
    assert detection.toolcase.name == "toolcase"
    payload = detection.to_dict()
    for key in ("codescope", "toolcase", "issues", "capabilities", "compatible", "integration"):
        assert key in payload
    assert isinstance(payload["issues"], list)
    for issue in payload["issues"]:
        assert {"code", "severity", "component", "message"} <= set(issue)
    if not detection.codescope.importable:
        codes = {issue["code"] for issue in payload["issues"]}
        assert "CODESCOPE_NOT_INSTALLED" in codes or "CODESCOPE_IMPORT_FAILED" in codes
    elif detection.codescope.version:
        assert payload["compatible"] is True
        assert payload["capabilities"]["analysis"] is True
