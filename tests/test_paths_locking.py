import os
import threading
import time
from pathlib import Path

import pytest

from toolcase_codescope_adapter import errors, locking, paths


def test_resolve_target_accepts_directory_and_rejects_bad_paths(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    resolved = paths.resolve_target(str(project), allowed_roots=[])
    assert resolved == project.resolve()

    with pytest.raises(errors.TargetNotFound):
        paths.resolve_target(str(tmp_path / "missing"), allowed_roots=[])
    afile = tmp_path / "file.txt"
    afile.write_text("x", encoding="utf-8")
    with pytest.raises(errors.TargetNotDirectory):
        paths.resolve_target(str(afile), allowed_roots=[])
    with pytest.raises(errors.InvalidArgument):
        paths.resolve_target("", allowed_roots=[])
    with pytest.raises(errors.InvalidArgument):
        paths.resolve_target("bad\x00path", allowed_roots=[])
    with pytest.raises(errors.InvalidArgument):
        paths.resolve_target("x" * (paths.MAX_PATH_LENGTH + 1), allowed_roots=[])
    with pytest.raises(errors.UnsafeTarget):
        paths.resolve_target(str(Path.home()), allowed_roots=[])
    with pytest.raises(errors.UnsafeTarget):
        paths.resolve_target(tmp_path.anchor, allowed_roots=[])


def test_allowed_roots_argument_and_environment(tmp_path, monkeypatch):
    allowed = tmp_path / "allowed"
    other = tmp_path / "other"
    project = allowed / "proj"
    project.mkdir(parents=True)
    other.mkdir()

    assert paths.resolve_target(str(project), allowed_roots=[str(allowed)]) == project.resolve()
    with pytest.raises(errors.OutsideAllowedRoots) as exc:
        paths.resolve_target(str(other), allowed_roots=[str(allowed)])
    assert exc.value.code == "OUTSIDE_ALLOWED_ROOTS"

    monkeypatch.setenv(paths.ENV_ALLOWED_ROOTS, os.pathsep.join([str(allowed), str(other)]))
    assert paths.resolve_target(str(other)) == other.resolve()
    with pytest.raises(errors.OutsideAllowedRoots):
        paths.resolve_target(str(project), allowed_roots=[str(other)])

    monkeypatch.delenv(paths.ENV_ALLOWED_ROOTS, raising=False)
    assert paths.resolve_target(str(other), allowed_roots=[]) == other.resolve()


def test_allowed_roots_rejects_missing_or_file_roots(tmp_path):
    with pytest.raises(errors.InvalidArgument):
        paths.resolve_allowed_roots([str(tmp_path / "missing")])
    afile = tmp_path / "x.txt"
    afile.write_text("x", encoding="utf-8")
    with pytest.raises(errors.InvalidArgument):
        paths.resolve_allowed_roots([str(afile)])


def test_ensure_write_within_blocks_outside_paths_and_in_project_allowed(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    inside = paths.ensure_write_within(root, root / ".codescope-baseline.json", label="baseline")
    assert inside == root.resolve() / ".codescope-baseline.json"

    with pytest.raises(errors.UnsafeTarget):
        paths.ensure_write_within(root, tmp_path / "outside.json", label="baseline")


def test_ensure_write_within_blocks_symlink_escape(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = root / ".codescope-baseline.json"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available for this user")
    with pytest.raises(errors.UnsafeTarget):
        paths.ensure_write_within(root, link, label="baseline")


@pytest.mark.parametrize(
    "value",
    [
        "../secret.txt",
        "src/../../x",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "C:relative",
        "~/private",
        "bad\x00name",
        "a" * (paths.MAX_FILTER_LENGTH + 1),
    ],
)
def test_validate_file_filter_rejects_unsafe_values(value):
    with pytest.raises(errors.InvalidArgument):
        paths.validate_file_filter(value)


def test_validate_file_filter_accepts_relative_patterns():
    assert paths.validate_file_filter(None) is None
    assert paths.validate_file_filter("   ") is None
    assert paths.validate_file_filter("src/app.py") == "src/app.py"
    assert paths.validate_file_filter("src/*.py") == "src/*.py"
    assert paths.validate_file_filter("app") == "app"
    with pytest.raises(errors.InvalidArgument):
        paths.validate_file_filter(3)


def test_normalize_relative_converts_separators():
    assert paths.normalize_relative(".\\src\\app.py") == "src/app.py"
    assert paths.normalize_relative("./a/b.py") == "a/b.py"
    assert paths.normalize_relative(None) == ""


def test_project_write_lock_uses_cache_override_and_serialises_threads(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    monkeypatch.setenv(locking.ENV_CACHE_DIR, str(cache))
    project = tmp_path / "proj"
    project.mkdir()
    lock_file = locking.lock_path_for(project)
    assert locking.adapter_cache_dir() == cache / "locks"

    held = threading.Event()
    release = threading.Event()
    errors_seen = []

    def holder():
        with locking.project_write_lock(project, timeout=2.0):
            held.set()
            release.wait(5.0)

    def contender():
        held.wait(5.0)
        try:
            with locking.project_write_lock(project, timeout=0.15):
                pass
        except Exception as exc:  # captured for assertion
            errors_seen.append(exc)

    t1 = threading.Thread(target=holder)
    t2 = threading.Thread(target=contender)
    t1.start()
    t2.start()
    t2.join(5.0)
    release.set()
    t1.join(5.0)

    assert len(errors_seen) == 1
    assert isinstance(errors_seen[0], errors.LockTimeout)
    assert "lock_file" in errors_seen[0].details

    with locking.project_write_lock(project, timeout=1.0) as acquired:
        assert acquired == lock_file
    assert lock_file.exists()
    assert lock_file.parent == cache / "locks"


def test_project_lock_key_is_stable_and_path_normalised(tmp_path):
    first = locking.project_lock_key(tmp_path)
    second = locking.project_lock_key(str(tmp_path).upper() if os.name == "nt" else str(tmp_path))
    assert first == second
    assert len(first) == 32
    assert time.monotonic() >= 0
