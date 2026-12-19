"""Cross-process advisory lock for the adapter's own write operations.

Only baseline-save and suppression add/remove take this lock.  Analysis stays
lock-free and read-only, and CodeScope's own security cache keeps its own
locking inside CodeScope.  Lock files live in the per-user adapter cache
directory, never inside the analysed project, so repositories stay clean and
no second cache system is introduced.

The lock is advisory: it serialises adapter processes and threads that write
to the same project.  A timeout produces a ``LOCK_TIMEOUT`` error instead of a
silent lost update.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .errors import LockTimeout

ENV_CACHE_DIR = "TOOLCASE_CODESCOPE_CACHE_DIR"
DEFAULT_LOCK_TIMEOUT = 15.0
_POLL_SECONDS = 0.05

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def adapter_cache_dir() -> Path:
    """Per-user cache directory for adapter bookkeeping (lock files only)."""
    override = os.environ.get(ENV_CACHE_DIR, "").strip()
    if override:
        base = Path(os.path.expanduser(override))
    elif os.name == "nt":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        home_base = Path(local) if local else Path.home() / "AppData" / "Local"
        base = home_base / "toolcase-codescope-adapter"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
        home_base = Path(os.path.expanduser(xdg)) if xdg else Path.home() / ".cache"
        base = home_base / "toolcase-codescope-adapter"
    return base / "locks"


def project_lock_key(project_root: Path | str) -> str:
    normalized = os.path.normcase(os.path.normpath(str(Path(project_root).resolve())))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


def lock_path_for(project_root: Path | str) -> Path:
    return adapter_cache_dir() / f"{project_lock_key(project_root)}.lock"


def _os_try_lock(handle) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _os_unlock(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def _thread_lock_for(path: Path) -> threading.Lock:
    key = str(path)
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def project_write_lock(
    project_root: Path | str,
    *,
    timeout: float = DEFAULT_LOCK_TIMEOUT,
) -> Iterator[Path]:
    """Serialise adapter writes for one project across threads and processes."""
    path = lock_path_for(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + max(0.0, float(timeout))
    thread_lock = _thread_lock_for(path)
    if not thread_lock.acquire(timeout=max(0.0, float(timeout))):
        raise LockTimeout(
            f"timed out after {timeout:.1f}s waiting for the project write lock",
            details={"lock_file": str(path)},
        )
    handle = None
    try:
        handle = open(path, "a+b")
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        while True:
            if _os_try_lock(handle):
                break
            if time.monotonic() >= deadline:
                raise LockTimeout(
                    f"timed out after {timeout:.1f}s waiting for the project write lock",
                    details={"lock_file": str(path)},
                )
            time.sleep(_POLL_SECONDS)
        try:
            yield path
        finally:
            _os_unlock(handle)
    finally:
        if handle is not None:
            handle.close()
        thread_lock.release()
