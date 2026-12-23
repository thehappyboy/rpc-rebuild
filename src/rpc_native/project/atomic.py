"""Cross-platform atomic file commit and POSIX relative path hygiene."""

from __future__ import annotations

import hashlib
import os
import stat
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from rpc_native.errors import ProjectIntegrityError, ProjectStoreError

_COPY_CHUNK_BYTES = 64 * 1024
_NT_REPLACE_MAX_ATTEMPTS = 5
_NT_REPLACE_RETRY_DELAY_S = 0.015
_NT_TRANSIENT_WINERRORS = frozenset({5, 32})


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


def make_tree_writable(root: Path) -> None:
    """Ensure all files inside a directory tree are writable before move or removal."""
    if root.is_dir():
        for child in root.rglob("*"):
            if child.is_file():
                make_writable_if_exists(child)
    else:
        make_writable_if_exists(root)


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


@contextmanager
def staged_temp_file(target: Path, *, txid: str | None = None) -> Iterator[Path]:
    """Yield a same-directory temp path `<name>.tmp.<txid>` and unlink it on any error."""
    target.parent.mkdir(parents=True, exist_ok=True)
    token = txid or new_txid()
    tmp_path = target.parent / f"{target.name}.tmp.{token}"
    try:
        yield tmp_path
    except Exception:
        make_writable_if_exists(tmp_path)
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def commit_staged_file(tmp_path: Path, target: Path, *, read_only: bool = False) -> None:
    """Atomically replace target with staged tmp_path, apply optional read-only mode, and fsync."""
    make_writable_if_exists(target)
    for attempt in range(_NT_REPLACE_MAX_ATTEMPTS):
        try:
            os.replace(tmp_path, target)
            break
        except PermissionError as exc:
            winerr = getattr(exc, "winerror", None)
            if (
                os.name != "nt"
                or winerr not in _NT_TRANSIENT_WINERRORS
                or attempt >= _NT_REPLACE_MAX_ATTEMPTS - 1
            ):
                raise
            time.sleep(_NT_REPLACE_RETRY_DELAY_S)
    if read_only:
        set_file_read_only(target)
    fsync_directory_best_effort(target.parent)


def atomic_write_bytes(
    target: Path,
    payload: bytes,
    *,
    txid: str | None = None,
    expected_sha256: str | None = None,
    read_only: bool = False,
) -> str:
    """Write payload via temp file + fsync + byte/SHA-256 verification + os.replace."""
    expected = expected_sha256 or hashlib.sha256(payload).hexdigest()
    with staged_temp_file(target, txid=txid) as tmp_path:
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

        commit_staged_file(tmp_path, target, read_only=read_only)
        return actual_sha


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
    src_bytes_copied = 0
    src_digest = hashlib.sha256()
    with staged_temp_file(dst, txid=txid) as tmp_path:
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

        commit_staged_file(tmp_path, dst, read_only=read_only)
        st = dst.stat()
        return verified_sha, st.st_size, st.st_mtime_ns


__all__ = [
    "atomic_copy_file",
    "atomic_write_bytes",
    "commit_staged_file",
    "fsync_directory_best_effort",
    "make_tree_writable",
    "make_writable_if_exists",
    "new_entity_id",
    "new_txid",
    "resolve_safe_relpath",
    "set_file_read_only",
    "sha256_file",
    "staged_temp_file",
    "to_posix_relpath",
    "utc_now_iso",
    "validate_signal_id",
]
