"""Cross-platform single-writer .writer.lock coordination (macOS & Windows)."""

from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path

from rpc_native.errors import ProjectLockError
from rpc_native.project.atomic import (
    fsync_directory_best_effort,
    make_writable_if_exists,
    new_txid,
    utc_now_iso,
)
from rpc_native.project.models import WriterLockInfo

WRITER_LOCK_FILENAME = ".writer.lock"


def read_writer_lock(root: Path) -> WriterLockInfo | None:
    """Read existing .writer.lock metadata if present; returns None when unlocked."""
    lock_path = root / WRITER_LOCK_FILENAME
    if not lock_path.exists():
        return None
    raw_text = ""
    for attempt in range(5):
        try:
            raw_text = lock_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        except OSError:
            raw_text = ""
        if raw_text:
            break
        if attempt < 4:
            time.sleep(0.01)
    if not raw_text:
        return WriterLockInfo(
            pid=-1,
            hostname="unknown",
            started_at="unknown",
            lock_id="unreadable",
        )
    try:
        data = json.loads(raw_text)
        return WriterLockInfo.model_validate(data)
    except Exception:
        return WriterLockInfo(
            pid=-1,
            hostname="unknown",
            started_at="unknown",
            lock_id="corrupt",
        )


def is_pid_alive_local(pid: int) -> bool | None:
    """Best-effort check whether a PID on the current host is alive (no Win32 API).

    On POSIX, uses signal 0. On Windows, signal 0 is CTRL_C_EVENT, so we only
    confirm the current PID and return None for other PIDs (manual inspection).
    """
    if pid <= 0:
        return None
    if pid == os.getpid():
        return True
    if os.name == "nt":
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


class WriterLock:
    """Cross-platform single-writer lock backed by atomic O_CREAT|O_EXCL on .writer.lock."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._lock_path = self._root / WRITER_LOCK_FILENAME
        self._info: WriterLockInfo | None = None

    @property
    def info(self) -> WriterLockInfo | None:
        return self._info

    @property
    def is_held(self) -> bool:
        return self._info is not None

    def try_acquire(self) -> tuple[bool, WriterLockInfo | None]:
        """Atomically acquire .writer.lock.

        Never silently steals an existing or stale lock.
        Returns (True, own_info) on success, or (False, holder_info) if already locked.
        """
        if self._info is not None:
            return True, self._info

        candidate = WriterLockInfo(
            pid=os.getpid(),
            hostname=socket.gethostname(),
            started_at=utc_now_iso(),
            lock_id=new_txid(),
        )
        payload = (candidate.model_dump_json(indent=2) + "\n").encode("utf-8")

        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        try:
            fd = os.open(self._lock_path, flags, 0o600)
        except FileExistsError:
            holder = read_writer_lock(self._root)
            return False, holder

        try:
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("Short write of 0 bytes while writing .writer.lock")
                view = view[written:]
            os.fsync(fd)
        except Exception:
            os.close(fd)
            make_writable_if_exists(self._lock_path)
            self._lock_path.unlink(missing_ok=True)
            raise
        else:
            os.close(fd)

        fsync_directory_best_effort(self._root)
        self._info = candidate
        return True, candidate

    def release(self) -> None:
        """Release .writer.lock only if still owned by this instance."""
        if self._info is None:
            return
        own_id = self._info.lock_id
        self._info = None
        current = read_writer_lock(self._root)
        if current is not None and current.lock_id == own_id:
            make_writable_if_exists(self._lock_path)
            self._lock_path.unlink(missing_ok=True)


def force_release_stale_lock(
    root: Path,
    *,
    confirm: bool,
    expected_lock_id: str | None = None,
) -> WriterLockInfo | None:
    """Explicit manual takeover helper for stale .writer.lock files."""
    if not confirm:
        raise ProjectLockError(
            "LOCK_TAKEOVER_NOT_CONFIRMED",
            "Manual confirmation (confirm=True) is required to release a stale writer lock.",
        )
    lock_path = root.resolve() / WRITER_LOCK_FILENAME
    existing = read_writer_lock(root)
    if existing is None:
        return None
    if expected_lock_id is not None and existing.lock_id != expected_lock_id:
        raise ProjectLockError(
            "LOCK_HOLDER_CHANGED",
            "Writer lock holder changed before takeover completed.",
            evidence={
                "expected_lock_id": expected_lock_id,
                "actual_lock_id": existing.lock_id,
                "holder_pid": existing.pid,
                "holder_hostname": existing.hostname,
            },
        )
    make_writable_if_exists(lock_path)
    lock_path.unlink(missing_ok=True)
    return existing


__all__ = [
    "WRITER_LOCK_FILENAME",
    "WriterLock",
    "force_release_stale_lock",
    "is_pid_alive_local",
    "read_writer_lock",
]
