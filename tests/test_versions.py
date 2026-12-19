from toolcase_codescope_adapter.versions import (
    compare_versions,
    parse_version,
    version_at_least,
)


def test_parse_version_accepts_release_and_post_release():
    assert parse_version("2.3.0.post21") == ((2, 3, 0), 21)
    assert parse_version("v2.3") == ((2, 3, 0), 0)
    assert parse_version(" 5.6.0 ") == ((5, 6, 0), 0)
    assert parse_version("2.3.0-rc1") is None
    assert parse_version(None) is None
    assert parse_version(123) is None


def test_compare_versions_orders_post_and_patch_levels():
    assert compare_versions("2.3.0.post21", "2.3.0") == 1
    assert compare_versions("2.3.0.post2", "2.3.0.post10") == -1
    assert compare_versions("2.3.10", "2.3.9") == 1
    assert compare_versions("5.6.0", "5.6.0") == 0
    assert compare_versions("garbage", "1.0") is None


def test_version_at_least_handles_minimums_and_invalid_inputs():
    assert version_at_least("2.3.0", "2.3.0") is True
    assert version_at_least("2.3.1", "2.3.0") is True
    assert version_at_least("2.2.9.post99", "2.3.0") is False
    assert version_at_least(None, "2.3.0") is None
