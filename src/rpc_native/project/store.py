"""Portable ProjectStore: init, raw import, single-writer lock, crash recovery, verify & rebuild."""

from __future__ import annotations

import shutil
import socket
import sqlite3
from pathlib import Path
from types import TracebackType

from pydantic import ValidationError

from rpc_native.errors import ProjectLockError, ProjectStoreError
from rpc_native.models import SourceMode, TimeHistorySlice
from rpc_native.ports import ImporterRegistry, create_default_registry
from rpc_native.project.atomic import (
    WriterLock,
    atomic_copy_file,
    atomic_write_bytes,
    force_release_stale_lock,
    is_pid_alive_local,
    make_writable_if_exists,
    new_entity_id,
    new_txid,
    read_writer_lock,
    resolve_safe_relpath,
    sha256_file,
    to_posix_relpath,
    utc_now_iso,
)
from rpc_native.project.index import (
    INDEX_FILENAME,
    check_index_health,
    query_lineage,
    query_raw_signal_manifest,
    query_raw_signal_summaries,
    rebuild_index_atomic,
    upsert_raw_signal,
)
from rpc_native.project.models import (
    IntegrityIssue,
    IntegrityReport,
    OpenMode,
    ProjectManifest,
    QuarantinedArtifact,
    RebuildIndexReport,
    RecoveryReport,
    SignalSummary,
    StoredRawSignalManifest,
    WriterLockInfo,
)

PROJECT_MANIFEST_FILENAME = "project.json"
ORPHAN_QUARANTINE_DIR = "orphaned_uncommitted"

_STANDARD_SUBDIRS: tuple[str, ...] = (
    "profiles/specimens",
    "profiles/load_states",
    "profiles/core_configs",
    "profiles/rig_profiles",
    "profiles/channel_maps",
    "profiles/control_objectives",
    "signals/raw",
    "signals/derived",
    "models",
    "plans/reproduction",
    "plans/durability",
    "runs",
    "sessions",
    "cache/pyramids",
)


def _is_temp_artifact_name(name: str) -> bool:
    return ".tmp." in name


def _sanitize_extension(path: Path) -> str:
    suffix = path.suffix
    if not suffix or len(suffix) > 16 or any(ch in suffix for ch in ("/", "\\", "\x00")):
        return ".bin"
    return suffix


def _format_lock_holder_summary(holder: WriterLockInfo | None) -> str:
    if holder is None:
        return "unknown writer"
    alive_hint = ""
    if holder.hostname == socket.gethostname():
        alive = is_pid_alive_local(holder.pid)
        if alive is False:
            alive_hint = " (PID appears inactive on this host; inspect and take over manually)"
        elif alive is True:
            alive_hint = " (PID active on this host)"
    return (
        f"pid={holder.pid}, hostname={holder.hostname}, "
        f"started_at={holder.started_at}{alive_hint}"
    )


def _quick_stat_matches(path: Path, expected_size: int, expected_mtime_ns: int) -> bool:
    try:
        st = path.stat()
    except OSError:
        return False
    return st.st_size == expected_size and st.st_mtime_ns == expected_mtime_ns


class ProjectStore:
    """Portable project directory facade with single-writer lock and deterministic recovery."""

    def __init__(
        self,
        *,
        root: Path,
        manifest: ProjectManifest,
        mode: OpenMode,
        writer_lock: WriterLock,
        lock_holder: WriterLockInfo | None,
        importer_registry: ImporterRegistry,
        recovery_report: RecoveryReport,
    ) -> None:
        self._root = root.resolve()
        self._manifest = manifest
        self._mode: OpenMode = mode
        self._writer_lock = writer_lock
        self._lock_holder = lock_holder
        self._registry = importer_registry
        self._recovery_report = recovery_report
        self._closed = False
        self._index_needs_rebuild = False

    @property
    def root(self) -> Path:
        return self._root

    @property
    def manifest(self) -> ProjectManifest:
        return self._manifest

    @property
    def mode(self) -> OpenMode:
        return self._mode

    @property
    def is_read_only(self) -> bool:
        return self._mode == "read_only"

    @property
    def lock_holder(self) -> WriterLockInfo | None:
        return self._lock_holder

    @property
    def recovery_report(self) -> RecoveryReport:
        return self._recovery_report

    @property
    def index_path(self) -> Path:
        return self._root / INDEX_FILENAME

    def __enter__(self) -> ProjectStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Release writer lock if owned and mark store closed."""
        if self._closed:
            return
        self._closed = True
        self._writer_lock.release()

    def _ensure_open(self) -> None:
        if self._closed:
            raise ProjectStoreError(
                "PROJECT_CLOSED",
                f"ProjectStore is already closed: {self._root}",
            )

    def _ensure_writable(self, action: str) -> None:
        self._ensure_open()
        if self._mode != "read_write":
            holder_desc = _format_lock_holder_summary(self._lock_holder)
            evidence: dict[str, str | int | float | bool | None] = {
                "action": action,
                "mode": self._mode,
            }
            if self._lock_holder is not None:
                evidence["holder_pid"] = self._lock_holder.pid
                evidence["holder_hostname"] = self._lock_holder.hostname
                evidence["holder_started_at"] = self._lock_holder.started_at
                evidence["holder_lock_id"] = self._lock_holder.lock_id
            raise ProjectLockError(
                "PROJECT_READ_ONLY",
                f"Cannot {action} while project is in read-only mode (lock holder: {holder_desc}).",
                evidence=evidence,
            )

    @classmethod
    def init_project(
        cls,
        root: Path | str,
        *,
        name: str | None = None,
        created_by: str = "engineer",
        importer_registry: ImporterRegistry | None = None,
    ) -> ProjectStore:
        """Create a new portable project directory and return an open read-write ProjectStore."""
        project_root = Path(root).resolve()
        manifest_path = project_root / PROJECT_MANIFEST_FILENAME
        if manifest_path.exists():
            raise ProjectStoreError(
                "PROJECT_ALREADY_EXISTS",
                f"Project manifest already exists at {manifest_path}",
                evidence={"path": str(project_root)},
            )

        project_root.mkdir(parents=True, exist_ok=True)
        for rel in _STANDARD_SUBDIRS:
            (project_root / rel).mkdir(parents=True, exist_ok=True)

        lock = WriterLock(project_root)
        acquired, holder = lock.try_acquire()
        if not acquired:
            raise ProjectLockError(
                "WRITER_LOCK_HELD",
                f"Project directory is locked by another writer: "
                f"{_format_lock_holder_summary(holder)}",
                evidence={
                    "holder_pid": holder.pid if holder else None,
                    "holder_hostname": holder.hostname if holder else None,
                    "holder_started_at": holder.started_at if holder else None,
                    "holder_lock_id": holder.lock_id if holder else None,
                },
            )

        try:
            proj_name = name.strip() if name and name.strip() else project_root.name
            manifest = ProjectManifest(
                id=new_entity_id(),
                name=proj_name,
                created_at=utc_now_iso(),
                created_by=created_by,
            )
            payload = (manifest.model_dump_json(indent=2) + "\n").encode("utf-8")
            atomic_write_bytes(manifest_path, payload)
            rebuild_index_atomic(
                project_root / INDEX_FILENAME,
                project_id=manifest.id,
                manifests=(),
            )
        except Exception:
            lock.release()
            raise

        return cls(
            root=project_root,
            manifest=manifest,
            mode="read_write",
            writer_lock=lock,
            lock_holder=lock.info,
            importer_registry=importer_registry or create_default_registry(),
            recovery_report=RecoveryReport(),
        )

    @classmethod
    def open(
        cls,
        root: Path | str,
        *,
        read_only: bool = False,
        require_writer: bool = False,
        importer_registry: ImporterRegistry | None = None,
    ) -> ProjectStore:
        """Open an existing portable project.

        - If read_only=True: opens in read-only mode without touching .writer.lock.
        - Otherwise tries to acquire .writer.lock:
          - If held by another instance (including a stale lock):
            - require_writer=True raises ProjectLockError("WRITER_LOCK_HELD").
            - require_writer=False downgrades to read-only mode with lock_holder metadata.
        """
        project_root = Path(root).resolve()
        manifest_path = project_root / PROJECT_MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise ProjectStoreError(
                "PROJECT_NOT_FOUND",
                f"Not a valid rpc-native project (missing {PROJECT_MANIFEST_FILENAME}): "
                f"{project_root}",
                evidence={"path": str(project_root)},
            )

        try:
            manifest = ProjectManifest.model_validate_json(
                manifest_path.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError, ValueError) as exc:
            raise ProjectStoreError(
                "PROJECT_MANIFEST_INVALID",
                f"Failed to parse {PROJECT_MANIFEST_FILENAME}: {exc}",
                evidence={"path": str(manifest_path)},
            ) from exc

        lock = WriterLock(project_root)
        mode: OpenMode
        lock_holder: WriterLockInfo | None

        if read_only:
            mode = "read_only"
            lock_holder = read_writer_lock(project_root)
        else:
            acquired, holder = lock.try_acquire()
            if acquired:
                mode = "read_write"
                lock_holder = lock.info
            elif require_writer:
                raise ProjectLockError(
                    "WRITER_LOCK_HELD",
                    f"Writer lock is held by {_format_lock_holder_summary(holder)}. "
                    "Close the active writer or manually confirm stale lock takeover.",
                    evidence={
                        "holder_pid": holder.pid if holder else None,
                        "holder_hostname": holder.hostname if holder else None,
                        "holder_started_at": holder.started_at if holder else None,
                        "holder_lock_id": holder.lock_id if holder else None,
                    },
                )
            else:
                mode = "read_only"
                lock_holder = holder

        store = cls(
            root=project_root,
            manifest=manifest,
            mode=mode,
            writer_lock=lock,
            lock_holder=lock_holder,
            importer_registry=importer_registry or create_default_registry(),
            recovery_report=RecoveryReport(),
        )

        try:
            quarantined = store._scan_and_quarantine(mutate=(mode == "read_write"))
            index_rebuilt = False
            if mode == "read_write":
                committed = store._load_committed_raw_manifests()
                committed_ids = {m.id for m, _ in committed}
                healthy, _ = check_index_health(
                    store.index_path,
                    expected_project_id=manifest.id,
                    committed_ids=committed_ids,
                )
                if not healthy:
                    rebuild_index_atomic(
                        store.index_path,
                        project_id=manifest.id,
                        manifests=committed,
                    )
                    index_rebuilt = True
            store._recovery_report = RecoveryReport(
                quarantined=tuple(quarantined),
                index_rebuilt=index_rebuilt,
            )
        except Exception:
            store.close()
            raise

        return store

    @staticmethod
    def takeover_stale_lock(
        root: Path | str,
        *,
        confirm: bool,
        expected_lock_id: str | None = None,
    ) -> WriterLockInfo | None:
        """Explicitly release a stale .writer.lock after manual user confirmation."""
        return force_release_stale_lock(
            Path(root),
            confirm=confirm,
            expected_lock_id=expected_lock_id,
        )

    def _scan_and_quarantine(self, *, mutate: bool) -> list[QuarantinedArtifact]:
        """Identify leftover *.tmp.* files and orphan asset directories without valid manifest."""
        quarantined: list[QuarantinedArtifact] = []
        batch_dir_name = f"{utc_now_iso().replace(':', '-').replace('.', '-')}_{new_txid()}"
        quarantine_base = self._root / ORPHAN_QUARANTINE_DIR / batch_dir_name

        def _quarantine_path(target: Path, reason: str) -> None:
            orig_rel = to_posix_relpath(self._root, target)
            if not mutate:
                quarantined.append(
                    QuarantinedArtifact(
                        original_relpath=orig_rel,
                        quarantine_relpath=None,
                        reason=reason,
                    )
                )
                return

            dest = quarantine_base / Path(*orig_rel.split("/"))
            dest.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir():
                for child in target.rglob("*"):
                    if child.is_file():
                        make_writable_if_exists(child)
            else:
                make_writable_if_exists(target)
            shutil.move(str(target), str(dest))
            quarantined.append(
                QuarantinedArtifact(
                    original_relpath=orig_rel,
                    quarantine_relpath=to_posix_relpath(self._root, dest),
                    reason=reason,
                )
            )

        # 1. Scan for leftover *.tmp.* files anywhere outside orphaned_uncommitted/.
        for candidate in sorted(self._root.rglob("*")):
            if not candidate.exists():
                continue
            rel_parts = candidate.relative_to(self._root).parts
            if rel_parts and rel_parts[0] == ORPHAN_QUARANTINE_DIR:
                continue
            if candidate.is_file() and _is_temp_artifact_name(candidate.name):
                _quarantine_path(candidate, "UNCOMMITTED_TEMP_FILE")

        # 2. Scan signals/raw/ for orphan files or directories without a valid manifest.json.
        raw_root = self._root / "signals" / "raw"
        if raw_root.is_dir():
            for entry in sorted(raw_root.iterdir()):
                if not entry.exists():
                    continue
                if entry.is_file():
                    _quarantine_path(entry, "ORPHAN_FILE_IN_RAW_ROOT")
                    continue
                if entry.is_dir():
                    manifest_file = entry / "manifest.json"
                    if not manifest_file.is_file():
                        _quarantine_path(entry, "ORPHAN_DIR_MISSING_MANIFEST")
                        continue
                    try:
                        parsed = StoredRawSignalManifest.model_validate_json(
                            manifest_file.read_text(encoding="utf-8")
                        )
                    except (OSError, ValidationError, ValueError):
                        _quarantine_path(entry, "ORPHAN_DIR_CORRUPT_MANIFEST")
                        continue
                    # Also quarantine any stray files inside a valid signal dir.
                    expected_files = {"manifest.json"}
                    if parsed.source_mode == "managed_copy" and parsed.source_relpath:
                        expected_files.add(Path(parsed.source_relpath).name)
                    for child in sorted(entry.iterdir()):
                        if child.name not in expected_files:
                            _quarantine_path(child, "ORPHAN_UNREFERENCED_FILE")

        # 3. Scan signals/derived/ for orphan files or directories without a manifest.json.
        derived_root = self._root / "signals" / "derived"
        if derived_root.is_dir():
            for entry in sorted(derived_root.iterdir()):
                if not entry.exists():
                    continue
                if entry.is_file():
                    _quarantine_path(entry, "ORPHAN_FILE_IN_DERIVED_ROOT")
                    continue
                if entry.is_dir() and not (entry / "manifest.json").is_file():
                    _quarantine_path(entry, "ORPHAN_DERIVED_DIR_MISSING_MANIFEST")

        return quarantined

    def recover_uncommitted(self) -> RecoveryReport:
        """Scan and (when writable) quarantine leftover temp files and orphan assets."""
        self._ensure_open()
        items = self._scan_and_quarantine(mutate=(self._mode == "read_write"))
        report = RecoveryReport(quarantined=tuple(items), index_rebuilt=False)
        self._recovery_report = report
        return report

    def _load_committed_raw_manifests(self) -> list[tuple[StoredRawSignalManifest, str]]:
        """Read all valid committed raw signal manifests directly from disk."""
        raw_root = self._root / "signals" / "raw"
        if not raw_root.is_dir():
            return []
        results: list[tuple[StoredRawSignalManifest, str]] = []
        for entry in sorted(raw_root.iterdir()):
            if not entry.is_dir():
                continue
            manifest_file = entry / "manifest.json"
            if not manifest_file.is_file():
                continue
            try:
                manifest = StoredRawSignalManifest.model_validate_json(
                    manifest_file.read_text(encoding="utf-8")
                )
            except (OSError, ValidationError, ValueError):
                continue
            results.append((manifest, to_posix_relpath(self._root, manifest_file)))
        return results

    def import_raw_signal(
        self,
        source_path: Path | str,
        *,
        source_mode: SourceMode = "managed_copy",
        created_by: str = "engineer",
        parent_id: str | None = None,
    ) -> StoredRawSignalManifest:
        """Import a raw time-history file through the TimeHistoryImporter port."""
        self._ensure_writable("import raw signal")
        src = Path(source_path)
        if not src.is_file():
            raise ProjectStoreError(
                "SOURCE_FILE_NOT_FOUND",
                f"Source file not found: {src}",
                evidence={"path": str(src)},
            )

        if parent_id is not None:
            # Verify parent exists among committed manifests.
            self.get_raw_signal(parent_id)

        decoded = self._registry.read_time_history(src, load_data=False)
        raw_m = decoded.manifest
        signal_id = new_entity_id()
        txid = new_txid()
        signal_dir = self._root / "signals" / "raw" / signal_id
        signal_dir.mkdir(parents=True, exist_ok=True)

        source_relpath: str | None = None
        external_source_path: str | None = None
        committed_sha = raw_m.sha256
        committed_size = raw_m.byte_size
        committed_mtime_ns = raw_m.mtime_ns

        try:
            if source_mode == "managed_copy":
                ext = _sanitize_extension(src)
                dst_data = signal_dir / f"source{ext}"
                committed_sha, committed_size, committed_mtime_ns = atomic_copy_file(
                    src,
                    dst_data,
                    txid=txid,
                    expected_sha256=raw_m.sha256,
                    read_only=True,
                )
                source_relpath = to_posix_relpath(self._root, dst_data)
            elif source_mode == "external_ref":
                external_source_path = src.resolve().as_posix()
            else:
                raise ProjectStoreError(
                    "INVALID_SOURCE_MODE",
                    f"Unsupported source_mode: {source_mode!r}",
                    evidence={"source_mode": str(source_mode)},
                )

            stored = StoredRawSignalManifest(
                id=signal_id,
                created_at=utc_now_iso(),
                created_by=created_by,
                parent_id=parent_id,
                format_name=raw_m.format_name,
                source_mode=source_mode,
                source_relpath=source_relpath,
                external_source_path=external_source_path,
                original_filename=raw_m.original_filename,
                sha256=committed_sha,
                byte_size=committed_size,
                mtime_ns=committed_mtime_ns,
                format=raw_m.format,
                data_type=raw_m.data_type,
                time_type=raw_m.time_type,
                delta_t_raw=raw_m.delta_t_raw,
                delta_t_s=raw_m.delta_t_s,
                sample_rate_hz=raw_m.sample_rate_hz,
                frames_raw=raw_m.frames_raw,
                frames_completed=raw_m.frames_completed,
                frames_planned=raw_m.frames_planned,
                pts_per_frame=raw_m.pts_per_frame,
                pts_per_group=raw_m.pts_per_group,
                valid_samples=raw_m.valid_samples,
                tail_pad_samples=raw_m.tail_pad_samples,
                repeats=raw_m.repeats,
                partitions=raw_m.partitions,
                half_frames=raw_m.half_frames,
                int_full_scale=raw_m.int_full_scale,
                channels=raw_m.channels,
                raw_header_snapshot=raw_m.raw_header_snapshot,
                diagnostics=raw_m.diagnostics,
            )

            manifest_path = signal_dir / "manifest.json"
            manifest_bytes = (stored.model_dump_json(indent=2) + "\n").encode("utf-8")
            atomic_write_bytes(manifest_path, manifest_bytes, txid=txid)
            manifest_relpath = to_posix_relpath(self._root, manifest_path)
        except Exception:
            if not (signal_dir / "manifest.json").exists():
                for child in signal_dir.rglob("*"):
                    if child.is_file():
                        make_writable_if_exists(child)
                shutil.rmtree(signal_dir, ignore_errors=True)
            raise

        # Step 4 of atomic commit protocol: incremental SQLite index update (non-fatal on failure).
        try:
            upsert_raw_signal(self.index_path, stored, manifest_relpath)
        except sqlite3.DatabaseError:
            self._index_needs_rebuild = True

        return stored

    def _resolve_source_path_unchecked(self, manifest: StoredRawSignalManifest) -> Path:
        if manifest.source_mode == "managed_copy":
            if not manifest.source_relpath:
                raise ProjectStoreError(
                    "MANAGED_SOURCE_MISSING",
                    f"Managed signal {manifest.id} is missing source_relpath in manifest.",
                    evidence={"signal_id": manifest.id},
                )
            return resolve_safe_relpath(self._root, manifest.source_relpath)
        if not manifest.external_source_path:
            raise ProjectStoreError(
                "EXTERNAL_SOURCE_MISSING",
                f"External signal {manifest.id} has no recorded external_source_path; "
                "relocate or pack the original file into the project.",
                evidence={"signal_id": manifest.id, "sha256": manifest.sha256},
            )
        return Path(manifest.external_source_path)

    def list_raw_signals(self) -> tuple[SignalSummary, ...]:
        """List committed raw signals (using project.sqlite when healthy, fallback to manifests)."""
        self._ensure_open()
        summaries: list[SignalSummary]
        try:
            summaries = query_raw_signal_summaries(self.index_path)
        except (sqlite3.DatabaseError, OSError):
            committed = self._load_committed_raw_manifests()
            summaries = [
                SignalSummary(
                    id=m.id,
                    parent_id=m.parent_id,
                    format_name=m.format_name,
                    source_mode=m.source_mode,
                    source_relpath=m.source_relpath,
                    external_source_path=m.external_source_path,
                    original_filename=m.original_filename,
                    sha256=m.sha256,
                    byte_size=m.byte_size,
                    mtime_ns=m.mtime_ns,
                    valid_samples=m.valid_samples,
                    tail_pad_samples=m.tail_pad_samples,
                    channel_count=len(m.channels),
                    sample_rate_hz=m.sample_rate_hz,
                    created_at=m.created_at,
                    created_by=m.created_by,
                    diagnostic_codes=tuple(d.code for d in m.diagnostics),
                )
                for m, _ in committed
            ]

        enriched: list[SignalSummary] = []
        for s in summaries:
            if s.source_mode == "managed_copy" and s.source_relpath:
                target = resolve_safe_relpath(self._root, s.source_relpath)
            elif s.external_source_path:
                target = Path(s.external_source_path)
            else:
                target = None
            suspected = (
                True
                if target is None
                else not _quick_stat_matches(target, s.byte_size, s.mtime_ns)
            )
            enriched.append(s.model_copy(update={"suspected_external_change": suspected}))
        return tuple(enriched)

    def get_raw_signal(self, signal_id: str) -> StoredRawSignalManifest:
        """Retrieve a committed raw signal manifest by ID."""
        self._ensure_open()
        manifest: StoredRawSignalManifest | None = None
        try:
            manifest = query_raw_signal_manifest(self.index_path, signal_id)
        except (sqlite3.DatabaseError, OSError, ProjectStoreError):
            manifest = None

        if manifest is None:
            manifest_path = self._root / "signals" / "raw" / signal_id / "manifest.json"
            if manifest_path.is_file():
                try:
                    manifest = StoredRawSignalManifest.model_validate_json(
                        manifest_path.read_text(encoding="utf-8")
                    )
                except (OSError, ValidationError, ValueError) as exc:
                    raise ProjectStoreError(
                        "SIGNAL_MANIFEST_CORRUPT",
                        f"Signal manifest is corrupt for {signal_id}: {exc}",
                        evidence={"signal_id": signal_id},
                    ) from exc

        if manifest is None:
            raise ProjectStoreError(
                "SIGNAL_NOT_FOUND",
                f"Raw signal not found in project: {signal_id}",
                evidence={"signal_id": signal_id},
            )
        return manifest

    def get_lineage(self) -> tuple[tuple[str, str, str], ...]:
        """Return indexed (child_id, parent_id, relation) version relationships."""
        self._ensure_open()
        try:
            return tuple(query_lineage(self.index_path))
        except (sqlite3.DatabaseError, OSError):
            committed = self._load_committed_raw_manifests()
            return tuple(
                (m.id, m.parent_id, "version_parent")
                for m, _ in committed
                if m.parent_id is not None
            )

    def resolve_signal_source(self, signal_id: str) -> Path:
        """Resolve a signal's backing file path, raising clear guidance if missing."""
        self._ensure_open()
        manifest = self.get_raw_signal(signal_id)
        path = self._resolve_source_path_unchecked(manifest)
        if not path.is_file():
            if manifest.source_mode == "external_ref":
                raise ProjectStoreError(
                    "EXTERNAL_SOURCE_MISSING",
                    (
                        f"External raw signal file is missing: {manifest.external_source_path}. "
                        "Please relocate the external file or pack/re-import it as managed_copy "
                        "(请重定位原文件或打包复制入库)."
                    ),
                    evidence={
                        "signal_id": manifest.id,
                        "original_filename": manifest.original_filename,
                        "external_source_path": manifest.external_source_path,
                        "sha256": manifest.sha256,
                    },
                )
            raise ProjectStoreError(
                "MANAGED_SOURCE_MISSING",
                f"Managed raw signal file is missing: {manifest.source_relpath}",
                evidence={
                    "signal_id": manifest.id,
                    "source_relpath": manifest.source_relpath,
                    "sha256": manifest.sha256,
                },
            )
        return path

    def read_raw_signal_slice(
        self,
        signal_id: str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice:
        """Read an on-demand valid-sample slice for a committed raw signal."""
        path = self.resolve_signal_source(signal_id)
        return self._registry.slice_time_history(path, start, stop)

    def verify_integrity(self) -> IntegrityReport:
        """Run full SHA-256 verification across all committed raw signals, manifests, and index."""
        self._ensure_open()
        issues: list[IntegrityIssue] = []

        # Check for any remaining uncommitted temp/orphan files without mutating disk.
        uncommitted = self._scan_and_quarantine(mutate=False)
        for item in uncommitted:
            issues.append(
                IntegrityIssue(
                    code=item.reason,
                    severity="warn",
                    scope="orphan",
                    relpath=item.original_relpath,
                    message=f"Uncommitted or orphaned artifact detected: {item.original_relpath}",
                    evidence={"original_relpath": item.original_relpath},
                )
            )

        committed = self._load_committed_raw_manifests()
        committed_ids = {m.id for m, _ in committed}

        for manifest, manifest_relpath in committed:
            if manifest.source_mode == "managed_copy":
                if not manifest.source_relpath:
                    issues.append(
                        IntegrityIssue(
                            code="MANAGED_SOURCE_MISSING",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest_relpath,
                            message=f"Managed signal {manifest.id} has no source_relpath.",
                            evidence={"signal_id": manifest.id, "sha256": manifest.sha256},
                        )
                    )
                    continue
                try:
                    data_path = resolve_safe_relpath(self._root, manifest.source_relpath)
                except ProjectStoreError as err:
                    issues.append(
                        IntegrityIssue(
                            code=err.code,
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest.source_relpath,
                            message=err.message,
                            evidence=err.evidence,
                        )
                    )
                    continue
                if not data_path.is_file():
                    issues.append(
                        IntegrityIssue(
                            code="MANAGED_SOURCE_MISSING",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest.source_relpath,
                            message=f"Managed raw file is missing: {manifest.source_relpath}",
                            evidence={
                                "signal_id": manifest.id,
                                "source_relpath": manifest.source_relpath,
                                "expected_sha256": manifest.sha256,
                            },
                        )
                    )
                    continue
                actual_sha = sha256_file(data_path)
                if actual_sha != manifest.sha256:
                    issues.append(
                        IntegrityIssue(
                            code="SOURCE_HASH_MISMATCH",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest.source_relpath,
                            message=(
                                f"Managed raw signal {manifest.id} ({manifest.original_filename}) "
                                "failed SHA-256 verification; external modification detected."
                            ),
                            evidence={
                                "signal_id": manifest.id,
                                "source_mode": "managed_copy",
                                "expected_sha256": manifest.sha256,
                                "actual_sha256": actual_sha,
                            },
                        )
                    )
            else:
                if not manifest.external_source_path:
                    issues.append(
                        IntegrityIssue(
                            code="EXTERNAL_SOURCE_MISSING",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest_relpath,
                            message=(
                                f"External signal {manifest.id} has no recorded path; "
                                "relocate or pack as managed_copy."
                            ),
                            evidence={"signal_id": manifest.id, "expected_sha256": manifest.sha256},
                        )
                    )
                    continue
                ext_path = Path(manifest.external_source_path)
                if not ext_path.is_file():
                    issues.append(
                        IntegrityIssue(
                            code="EXTERNAL_SOURCE_MISSING",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest.external_source_path,
                            message=(
                                f"External raw signal file missing: {manifest.external_source_path}"
                                ". Relocate the original file or pack it into the project "
                                "(请重定位原文件或打包入库)."
                            ),
                            evidence={
                                "signal_id": manifest.id,
                                "original_filename": manifest.original_filename,
                                "external_source_path": manifest.external_source_path,
                                "expected_sha256": manifest.sha256,
                            },
                        )
                    )
                    continue
                actual_sha = sha256_file(ext_path)
                if actual_sha != manifest.sha256:
                    issues.append(
                        IntegrityIssue(
                            code="SOURCE_HASH_MISMATCH",
                            severity="block",
                            scope="raw_signal",
                            signal_id=manifest.id,
                            relpath=manifest.external_source_path,
                            message=(
                                f"External raw signal {manifest.id} ({manifest.original_filename}) "
                                "failed SHA-256 verification; external modification detected."
                            ),
                            evidence={
                                "signal_id": manifest.id,
                                "source_mode": "external_ref",
                                "expected_sha256": manifest.sha256,
                                "actual_sha256": actual_sha,
                            },
                        )
                    )

        healthy, index_code = check_index_health(
            self.index_path,
            expected_project_id=self._manifest.id,
            committed_ids=committed_ids,
        )
        if not healthy and index_code is not None:
            issues.append(
                IntegrityIssue(
                    code=index_code,
                    severity="warn",
                    scope="index",
                    relpath=INDEX_FILENAME,
                    message=(
                        f"Index {INDEX_FILENAME} check failed ({index_code}); "
                        "run rebuild-index to deterministically restore."
                    ),
                    evidence={"index_code": index_code},
                )
            )

        blocked = any(i.severity == "block" for i in issues)
        return IntegrityReport(
            project_id=self._manifest.id,
            ok=not blocked and len(issues) == 0,
            blocked=blocked,
            checked_signals=len(committed),
            issues=tuple(issues),
        )

    def rebuild_index(self) -> RebuildIndexReport:
        """Deterministically rebuild project.sqlite from project.json and committed manifests."""
        self._ensure_writable("rebuild index")
        committed = self._load_committed_raw_manifests()
        report = rebuild_index_atomic(
            self.index_path,
            project_id=self._manifest.id,
            manifests=committed,
        )
        self._index_needs_rebuild = False
        return report


__all__ = [
    "ORPHAN_QUARANTINE_DIR",
    "PROJECT_MANIFEST_FILENAME",
    "ProjectStore",
]
