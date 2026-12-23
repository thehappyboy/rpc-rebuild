"""Cross-platform atomic file commit, POSIX relative path hygiene, and .writer.lock."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import stat
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from rpc_native.errors import ProjectIntegrityError, ProjectLockError, ProjectStoreError
from rpc_native.project.models import WriterLockInfo

WRITER_LOCK_FILENAME = ".writer.lock"
_COPY_CHUNK_BYTES = 64 * 1024


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with 'Z' suffix."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def new_entity_id() -> str:
    """Generate a globally unique, time-ordered UUIDv7 identifier."""
    return str(uuid.uuid7())


def new_txid() -> str:
    """Generate a short transaction token for temporary commit files."""
    return uuid.uuid4().hex[:12]


def validate_signal_id(signal_id: str) -> str:
    """Reject empty, traversal, or path-separator characters in a signal identifier."""
    if (
        not signal_id
        or signal_id in (".", "..")
        or any(ch in signal_id for ch in ("/", "\\", "\x00"))
        or signal_id.strip() != signal_id
    ):
        raise ProjectStoreError(
            "INVALID_SIGNAL_ID",
            f"Invalid signal identifier: {signal_id!r}",
            evidence={"signal_id": signal_id},
        )
    return signal_id


def to_posix_relpath(root: Path, target: Path) -> str:
    """Convert an in-project path to a normalized POSIX '/' relative path."""
    resolved_root = root.resolve()
    resolved_target = target.resolve()
    try:
        rel = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise ProjectStoreError(
            "PATH_OUTSIDE_PROJECT",
            f"Path escapes project root: {target}",
            evidence={"root": str(resolved_root), "target": str(resolved_target)},
        ) from exc
    posix = rel.as_posix()
    if not posix or posix == "." or posix.startswith("/") or ".." in PurePosixPath(posix).parts:
        raise ProjectStoreError(
            "INVALID_RELATIVE_PATH",
            f"Invalid project-internal relative path: {posix!r}",
            evidence={"relpath": posix},
        )
    return posix


def resolve_safe_relpath(root: Path, relpath: str) -> Path:
    """Validate a POSIX relative path and resolve it inside the project root."""
    if not relpath or "\\" in relpath or relpath.startswith("/"):
        raise ProjectStoreError(
            "INVALID_RELATIVE_PATH",
            f"Project internal path must be a POSIX relative path: {relpath!r}",
            evidence={"relpath": relpath},
        )
    pure = PurePosixPath(relpath)
    if pure.is_absolute() or ".." in pure.parts:
        raise ProjectStoreError(
            "PATH_TRAVERSAL_REJECTED",
            f"Path traversal rejected in relative path: {relpath!r}",
            evidence={"relpath": relpath},
        )
    resolved_root = root.resolve()
    candidate = (resolved_root / Path(*pure.parts)).resolve()
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise ProjectStoreError(
            "PATH_TRAVERSAL_REJECTED",
            f"Resolved path escapes project root: {relpath!r}",
            evidence={"relpath": relpath},
        ) from exc
    return candidate


def sha256_file(path: Path) -> str:
    """Stream-compute hex SHA-256 of a file without loading it all into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_COPY_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def set_file_read_only(path: Path) -> None:
    """Remove write bits on a managed raw file (best-effort cross-platform)."""
    mode = path.stat().st_mode
    readonly_mode = mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)
    path.chmod(readonly_mode)


def make_writable_if_exists(path: Path) -> None:
    """Ensure a file is writable before cleanup/quarantine on Windows/POSIX."""
    if not path.exists():
        return
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IWUSR)
    except OSError:
        return


def fsync_directory_best_effort(directory: Path) -> None:
    """Flush directory entry metadata on POSIX (no-op on Windows where dir fsync is unsupported)."""
    if os.name == "nt":
        return
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def atomic_write_bytes(
    target: Path,
    payload: bytes,
    *,
    txid: str | None = None,
    expected_sha256: str | None = None,
) -> str:
    """Write payload via temp file + fsync + byte/SHA-256 verification + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    token = txid or new_txid()
    tmp_path = target.parent / f"{target.name}.tmp.{token}"
    expected = expected_sha256 or hashlib.sha256(payload).hexdigest()

    try:
        with tmp_path.open("wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())

        actual_size = tmp_path.stat().st_size
        if actual_size != len(payload):
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_SIZE_MISMATCH",
                f"Temp file byte length mismatch for {target.name}",
                evidence={"expected_bytes": len(payload), "actual_bytes": actual_size},
            )
        actual_sha = sha256_file(tmp_path)
        if actual_sha != expected:
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_HASH_MISMATCH",
                f"Temp file SHA-256 mismatch for {target.name}",
                evidence={"expected_sha256": expected, "actual_sha256": actual_sha},
            )

        make_writable_if_exists(target)
        os.replace(tmp_path, target)
        fsync_directory_best_effort(target.parent)
        return actual_sha
    except Exception:
        make_writable_if_exists(tmp_path)
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def atomic_copy_file(
    src: Path,
    dst: Path,
    *,
    txid: str | None = None,
    expected_sha256: str | None = None,
    read_only: bool = True,
) -> tuple[str, int, int]:
    """Stream-copy src to dst via temp file + fsync + SHA-256 check + os.replace.

    Returns (sha256, byte_size, mtime_ns) of the committed destination file.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    token = txid or new_txid()
    tmp_path = dst.parent / f"{dst.name}.tmp.{token}"

    src_bytes_copied = 0
    src_digest = hashlib.sha256()
    try:
        with src.open("rb") as src_fh, tmp_path.open("wb") as dst_fh:
            while True:
                chunk = src_fh.read(_COPY_CHUNK_BYTES)
                if not chunk:
                    break
                dst_fh.write(chunk)
                src_digest.update(chunk)
                src_bytes_copied += len(chunk)
            dst_fh.flush()
            os.fsync(dst_fh.fileno())

        copied_sha = src_digest.hexdigest()
        if expected_sha256 is not None and copied_sha != expected_sha256:
            raise ProjectIntegrityError(
                "SOURCE_HASH_MISMATCH",
                f"Source file changed during import copy: {src.name}",
                evidence={
                    "expected_sha256": expected_sha256,
                    "actual_sha256": copied_sha,
                },
            )

        actual_size = tmp_path.stat().st_size
        if actual_size != src_bytes_copied:
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_SIZE_MISMATCH",
                f"Copied temp file size mismatch for {dst.name}",
                evidence={"expected_bytes": src_bytes_copied, "actual_bytes": actual_size},
            )

        verified_sha = sha256_file(tmp_path)
        if verified_sha != copied_sha:
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_HASH_MISMATCH",
                f"Copied temp file SHA-256 verification failed for {dst.name}",
                evidence={"expected_sha256": copied_sha, "actual_sha256": verified_sha},
            )

        make_writable_if_exists(dst)
        os.replace(tmp_path, dst)
        if read_only:
            set_file_read_only(dst)
        fsync_directory_best_effort(dst.parent)
        st = dst.stat()
        return verified_sha, st.st_size, st.st_mtime_ns
    except Exception:
        make_writable_if_exists(tmp_path)
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def read_writer_lock(root: Path) -> WriterLockInfo | None:
    """Read existing .writer.lock metadata if present; returns None when unlocked."""
    lock_path = root / WRITER_LOCK_FILENAME
    if not lock_path.exists():
        return None
    # Brief retry loop in case another process just created the lock and is flushing JSON.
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
    "atomic_copy_file",
    "atomic_write_bytes",
    "force_release_stale_lock",
    "fsync_directory_best_effort",
    "is_pid_alive_local",
    "make_writable_if_exists",
    "new_entity_id",
    "new_txid",
    "read_writer_lock",
    "resolve_safe_relpath",
    "set_file_read_only",
    "sha256_file",
    "to_posix_relpath",
    "utc_now_iso",
    "validate_signal_id",
]
