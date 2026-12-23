"""Portable ProjectStore: init, raw import, single-writer lock, crash recovery, verify & rebuild."""

from __future__ import annotations

import shutil
import socket
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from rpc_native.channel_map import (
    ChannelMap,
    ChannelMapSummary,
    ChannelMapValidationReport,
    ComputedEvaluationResult,
    LogicalChannel,
    evaluate_computed_channels,
    validate_channel_map,
)
from rpc_native.errors import (
    EvidenceScalar,
    ProjectIntegrityError,
    ProjectLockError,
    ProjectStoreError,
)
from rpc_native.models import SourceMode, TimeHistorySlice
from rpc_native.ports import ImporterRegistry, create_default_registry
from rpc_native.project.atomic import (
    atomic_copy_file,
    atomic_write_bytes,
    make_tree_writable,
    new_entity_id,
    new_txid,
    resolve_safe_relpath,
    sha256_file,
    to_posix_relpath,
    utc_now_iso,
    validate_signal_id,
)
from rpc_native.project.index import (
    INDEX_FILENAME,
    check_index_health,
    query_channel_map,
    query_channel_map_summaries,
    query_derived_signal_manifest,
    query_derived_signal_summaries,
    query_lineage,
    query_raw_signal_manifest,
    query_raw_signal_summaries,
    rebuild_index_atomic,
    upsert_channel_map,
    upsert_derived_signal,
    upsert_raw_signal,
)
from rpc_native.project.lock import (
    WriterLock,
    force_release_stale_lock,
    is_pid_alive_local,
    read_writer_lock,
)
from rpc_native.project.models import (
    IntegrityReport,
    OpenMode,
    ProjectManifest,
    RebuildIndexReport,
    RecoveryReport,
    SignalSummary,
    StoredRawSignalManifest,
    WriterLockInfo,
)
from rpc_native.project.recovery import (
    ORPHAN_QUARANTINE_DIR,
    load_committed_channel_maps,
    load_committed_derived_manifests,
    load_committed_raw_manifests,
    scan_and_quarantine,
    verify_project_integrity,
)
from rpc_native.readiness import ReadinessReport, evaluate_readiness
from rpc_native.segments import (
    DerivedSignalManifest,
    DerivedSignalSlice,
    DerivedSignalSummary,
    DerivedSpanLineage,
    RoadSegment,
    SampleRange,
    read_derived_f64_le_slice,
    validate_road_segment,
    write_derived_f64_le_atomic,
)

PROJECT_MANIFEST_FILENAME = "project.json"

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


def _lock_holder_evidence(
    holder: WriterLockInfo | None,
    **extra: EvidenceScalar,
) -> dict[str, EvidenceScalar]:
    evidence: dict[str, EvidenceScalar] = dict(extra)
    evidence["holder_pid"] = holder.pid if holder else None
    evidence["holder_hostname"] = holder.hostname if holder else None
    evidence["holder_started_at"] = holder.started_at if holder else None
    evidence["holder_lock_id"] = holder.lock_id if holder else None
    return evidence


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
    def index_needs_rebuild(self) -> bool:
        """True when incremental SQLite index update failed and rebuild_index() is needed."""
        return self._index_needs_rebuild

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
            raise ProjectLockError(
                "PROJECT_READ_ONLY",
                f"Cannot {action} while project is in read-only mode (lock holder: {holder_desc}).",
                evidence=_lock_holder_evidence(
                    self._lock_holder,
                    action=action,
                    mode=self._mode,
                ),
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
        lock = WriterLock(project_root)
        acquired, holder = lock.try_acquire()
        if not acquired:
            raise ProjectLockError(
                "WRITER_LOCK_HELD",
                f"Project directory is locked by another writer: "
                f"{_format_lock_holder_summary(holder)}",
                evidence=_lock_holder_evidence(holder),
            )

        try:
            for rel in _STANDARD_SUBDIRS:
                (project_root / rel).mkdir(parents=True, exist_ok=True)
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
        auto_rebuild_index: bool = True,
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
                    evidence=_lock_holder_evidence(holder),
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
            quarantined = scan_and_quarantine(project_root, mutate=(mode == "read_write"))
            index_rebuilt = False
            index_rebuild_report: RebuildIndexReport | None = None
            if mode == "read_write" and auto_rebuild_index:
                committed = load_committed_raw_manifests(project_root)
                committed_ids = {m.id for m, _ in committed}
                committed_cmaps = load_committed_channel_maps(project_root)
                committed_cmap_ids = {cm.id for cm, _ in committed_cmaps}
                committed_derived = load_committed_derived_manifests(project_root)
                committed_derived_ids = {d.id for d, _ in committed_derived}
                healthy, _ = check_index_health(
                    store.index_path,
                    expected_project_id=manifest.id,
                    committed_ids=committed_ids,
                    committed_channel_map_ids=committed_cmap_ids,
                    committed_derived_ids=committed_derived_ids,
                )
                if not healthy:
                    index_rebuild_report = rebuild_index_atomic(
                        store.index_path,
                        project_id=manifest.id,
                        manifests=committed,
                        channel_maps=committed_cmaps,
                        derived_signals=committed_derived,
                    )
                    index_rebuilt = True
            store._recovery_report = RecoveryReport(
                quarantined=tuple(quarantined),
                index_rebuilt=index_rebuilt,
                index_rebuild_report=index_rebuild_report,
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

    def recover_uncommitted(self) -> RecoveryReport:
        """Scan and (when writable) quarantine leftover temp files and orphan assets."""
        self._ensure_open()
        items = scan_and_quarantine(self._root, mutate=(self._mode == "read_write"))
        report = RecoveryReport(quarantined=tuple(items), index_rebuilt=False)
        self._recovery_report = report
        return report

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
            validate_signal_id(parent_id)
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

            stored = StoredRawSignalManifest.from_raw_manifest(
                raw_m,
                signal_id=signal_id,
                created_at=utc_now_iso(),
                created_by=created_by,
                parent_id=parent_id,
                source_mode=source_mode,
                source_relpath=source_relpath,
                external_source_path=external_source_path,
                sha256=committed_sha,
                byte_size=committed_size,
                mtime_ns=committed_mtime_ns,
            )

            manifest_path = signal_dir / "manifest.json"
            manifest_bytes = (stored.model_dump_json(indent=2) + "\n").encode("utf-8")
            atomic_write_bytes(manifest_path, manifest_bytes, txid=txid)
            manifest_relpath = to_posix_relpath(self._root, manifest_path)
        except Exception:
            if not (signal_dir / "manifest.json").exists():
                make_tree_writable(signal_dir)
                shutil.rmtree(signal_dir, ignore_errors=True)
            raise

        # Step 4 of atomic commit protocol: incremental SQLite index update (non-fatal on failure).
        try:
            upsert_raw_signal(self.index_path, stored, manifest_relpath)
        except (sqlite3.DatabaseError, OSError):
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
        summaries: list[SignalSummary] | None = None
        if not self._index_needs_rebuild:
            try:
                summaries = query_raw_signal_summaries(self.index_path)
            except (sqlite3.DatabaseError, OSError):
                summaries = None

        if summaries is None:
            committed = load_committed_raw_manifests(self._root)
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
            target: Path | None = None
            if s.source_mode == "managed_copy" and s.source_relpath:
                try:
                    target = resolve_safe_relpath(self._root, s.source_relpath)
                except ProjectStoreError:
                    target = None
            elif s.external_source_path:
                target = Path(s.external_source_path)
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
        validate_signal_id(signal_id)
        manifest: StoredRawSignalManifest | None = None
        try:
            manifest = query_raw_signal_manifest(self.index_path, signal_id)
        except (sqlite3.DatabaseError, OSError, ProjectStoreError):
            manifest = None

        if manifest is None:
            manifest_path = resolve_safe_relpath(
                self._root,
                f"signals/raw/{signal_id}/manifest.json",
            )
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
        if not self._index_needs_rebuild:
            try:
                return tuple(query_lineage(self.index_path))
            except (sqlite3.DatabaseError, OSError):
                pass
        committed = load_committed_raw_manifests(self._root)
        committed_cmaps = load_committed_channel_maps(self._root)
        committed_derived = load_committed_derived_manifests(self._root)
        rows: list[tuple[str, str, str]] = [
            (m.id, m.parent_id, "version_parent")
            for m, _ in committed
            if m.parent_id is not None
        ]
        rows.extend(
            (cm.id, cm.parent_id, "channel_map_parent")
            for cm, _ in committed_cmaps
            if cm.parent_id is not None
        )
        for derived, _ in committed_derived:
            for src_id in dict.fromkeys(s.source_signal_id for s in derived.spans):
                rows.append((derived.id, src_id, "derived_from_raw"))
            if derived.parent_id is not None:
                rows.append((derived.id, derived.parent_id, "derived_parent"))
        rows.sort()
        return tuple(rows)

    def save_channel_map(
        self,
        name: str,
        channels: Sequence[LogicalChannel],
        *,
        parent_id: str | None = None,
        created_by: str = "engineer",
    ) -> ChannelMap:
        """Persist a new immutable ChannelMap version under profiles/channel_maps/<id>.json."""
        self._ensure_writable("save channel map")
        if not name.strip():
            raise ProjectStoreError(
                "INVALID_CHANNEL_MAP_NAME",
                "ChannelMap name must be non-empty.",
            )
        if parent_id is not None:
            validate_signal_id(parent_id)
            self.get_channel_map(parent_id)

        cmap = ChannelMap(
            id=new_entity_id(),
            name=name.strip(),
            created_at=utc_now_iso(),
            created_by=created_by,
            parent_id=parent_id,
            channels=tuple(channels),
        )
        cmap_dir = self._root / "profiles" / "channel_maps"
        cmap_dir.mkdir(parents=True, exist_ok=True)
        cmap_path = cmap_dir / f"{cmap.id}.json"
        payload = (cmap.model_dump_json(indent=2) + "\n").encode("utf-8")
        atomic_write_bytes(cmap_path, payload)
        relpath = to_posix_relpath(self._root, cmap_path)

        try:
            upsert_channel_map(self.index_path, cmap, relpath)
        except (sqlite3.DatabaseError, OSError):
            self._index_needs_rebuild = True

        return cmap

    def get_channel_map(self, channel_map_id: str) -> ChannelMap:
        """Retrieve a committed immutable ChannelMap version by ID."""
        self._ensure_open()
        validate_signal_id(channel_map_id)
        cmap: ChannelMap | None = None
        if not self._index_needs_rebuild:
            try:
                cmap = query_channel_map(self.index_path, channel_map_id)
            except (sqlite3.DatabaseError, OSError, ProjectStoreError):
                self._index_needs_rebuild = True
                cmap = None

        if cmap is None:
            cmap_path = resolve_safe_relpath(
                self._root,
                f"profiles/channel_maps/{channel_map_id}.json",
            )
            if cmap_path.is_file():
                try:
                    cmap = ChannelMap.model_validate_json(cmap_path.read_text(encoding="utf-8"))
                    if cmap.id != channel_map_id:
                        raise ValueError(
                            f"ChannelMap id {cmap.id!r} != filename stem {channel_map_id!r}"
                        )
                except (OSError, ValidationError, ValueError) as exc:
                    raise ProjectStoreError(
                        "CHANNEL_MAP_MANIFEST_CORRUPT",
                        f"ChannelMap manifest is corrupt for {channel_map_id}: {exc}",
                        evidence={"channel_map_id": channel_map_id},
                    ) from exc

        if cmap is None:
            raise ProjectStoreError(
                "CHANNEL_MAP_NOT_FOUND",
                f"ChannelMap not found in project: {channel_map_id}",
                evidence={"channel_map_id": channel_map_id},
            )
        return cmap

    def list_channel_maps(self) -> tuple[ChannelMapSummary, ...]:
        """List all committed ChannelMap versions (from index or disk fallback)."""
        self._ensure_open()
        if not self._index_needs_rebuild:
            try:
                return tuple(query_channel_map_summaries(self.index_path))
            except (sqlite3.DatabaseError, OSError):
                pass
        committed_cmaps = load_committed_channel_maps(self._root)
        return tuple(
            cm.to_summary()
            for cm, _ in sorted(committed_cmaps, key=lambda pair: pair[0].id)
        )

    def validate_channel_map(self, channel_map_id: str) -> ChannelMapValidationReport:
        """Load a committed ChannelMap by ID and run full deterministic static validation."""
        cmap = self.get_channel_map(channel_map_id)
        return validate_channel_map(cmap)

    def evaluate_channel_map_computed(
        self,
        channel_map_id: str,
        *,
        side: Literal["road_side", "rig_side"] = "rig_side",
        start: int | None = None,
        stop: int | None = None,
    ) -> ComputedEvaluationResult:
        """Evaluate computed channels for a committed ChannelMap from committed raw signals."""
        cmap = self.get_channel_map(channel_map_id)
        validation = validate_channel_map(cmap)
        gating_codes = {
            "DOUBLE_SIGN_FLIP_RISK",
            "UNIT_VOLTS_NO_SENSITIVITY",
            "LOCATION_MISMATCH",
            "UNIT_DIMENSION_INCOMPATIBLE",
            "REFERENCE_END_REVERSED",
        }
        blocked_direct_ids: set[str] = set()
        gated_diagnostics = []
        for diag in validation.diagnostics:
            if diag.severity != "block" or diag.code not in gating_codes:
                continue
            diag_side = diag.evidence.get("side")
            if diag_side is not None and diag_side != side:
                continue
            lid = diag.evidence.get("logical_id")
            if isinstance(lid, str):
                blocked_direct_ids.add(lid)
                gated_diagnostics.append(diag)

        direct_series: dict[str, NDArray[np.float64]] = {}
        slice_cache: dict[str, TimeHistorySlice] = {}

        for ch in cmap.channels:
            if ch.source_kind != "direct" or ch.logical_id in blocked_direct_ids:
                continue
            side_spec = ch.road_side if side == "road_side" else ch.rig_side
            if side_spec is None or side_spec.source_channel_ref is None:
                continue
            ref = side_spec.source_channel_ref
            if ref.signal_id is None or ref.raw_index is None:
                continue
            try:
                manifest = self.get_raw_signal(ref.signal_id)
            except ProjectStoreError:
                continue
            if ref.raw_index < 1 or ref.raw_index > len(manifest.channels):
                continue

            if ref.signal_id not in slice_cache:
                s_start = 0 if start is None else start
                s_stop = manifest.valid_samples if stop is None else stop
                slice_cache[ref.signal_id] = self.read_raw_signal_slice(
                    ref.signal_id, s_start, s_stop
                )
            sl = slice_cache[ref.signal_id]
            series = np.array(sl.data[ref.raw_index - 1], dtype=np.float64, copy=True)
            for transform in side_spec.project_transforms:
                series = series * transform.factor
            direct_series[ch.logical_id] = series

        eval_res = evaluate_computed_channels(cmap, direct_series)
        if not gated_diagnostics:
            return eval_res
        return ComputedEvaluationResult(
            values=eval_res.values,
            blocked_channels=eval_res.blocked_channels,
            diagnostics=(*gated_diagnostics, *eval_res.diagnostics),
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

    def create_road_segment_slice(
        self,
        segment: RoadSegment,
        *,
        created_by: str = "engineer",
        parent_id: str | None = None,
    ) -> DerivedSignalManifest:
        """Synchronously slice all channels of a RoadSegment into an immutable derived signal."""
        self._ensure_writable("create road segment slice")
        if parent_id is not None:
            validate_signal_id(parent_id)
            self.get_derived_signal(parent_id)

        source_manifests: dict[str, StoredRawSignalManifest] = {}
        for span in segment.spans:
            if span.source_signal_id not in source_manifests:
                try:
                    source_manifests[span.source_signal_id] = self.get_raw_signal(
                        span.source_signal_id
                    )
                except ProjectStoreError as exc:
                    if exc.code == "SIGNAL_NOT_FOUND":
                        continue
                    raise

        validate_road_segment(segment, source_manifests)

        # Verify source file presence and full SHA-256 before slicing (M0 §3.4).
        source_paths: dict[str, Path] = {}
        for sid, raw_m in source_manifests.items():
            src_path = self.resolve_signal_source(sid)
            actual_sha = sha256_file(src_path)
            if actual_sha != raw_m.sha256:
                raise ProjectIntegrityError(
                    "SOURCE_HASH_MISMATCH",
                    (
                        f"Source raw signal {sid} ({raw_m.original_filename}) failed SHA-256 "
                        "verification before slicing; external modification detected."
                    ),
                    evidence={
                        "signal_id": sid,
                        "expected_sha256": raw_m.sha256,
                        "actual_sha256": actual_sha,
                    },
                )
            source_paths[sid] = src_path

        span_arrays: list[NDArray[np.float64]] = []
        span_lineages: list[DerivedSpanLineage] = []
        offset = 0
        for span in segment.spans:
            raw_m = source_manifests[span.source_signal_id]
            sl = self._registry.slice_time_history(
                source_paths[span.source_signal_id],
                span.fetch_start,
                span.fetch_stop,
            )
            span_len = int(sl.data.shape[1])
            span_arrays.append(sl.data)
            span_lineages.append(
                DerivedSpanLineage(
                    source_signal_id=raw_m.id,
                    source_sha256=raw_m.sha256,
                    source_original_filename=raw_m.original_filename,
                    source_valid_samples=raw_m.valid_samples,
                    eval_range=span.eval_range,
                    fetch_range=span.fetch_range,
                    derived_offset_start=offset,
                    derived_offset_stop=offset + span_len,
                )
            )
            offset += span_len

        combined = (
            span_arrays[0] if len(span_arrays) == 1 else np.concatenate(span_arrays, axis=1)
        )
        total_samples = int(combined.shape[1])
        first_span = segment.spans[0]
        last_span = segment.spans[-1]
        lead_transition = first_span.lead_transition_samples
        tail_transition = last_span.tail_transition_samples
        derived_eval_range = SampleRange(
            start=lead_transition,
            stop=total_samples - tail_transition,
        )

        primary_raw = source_manifests[first_span.source_signal_id]
        derived_id = new_entity_id()
        txid = new_txid()
        derived_dir = self._root / "signals" / "derived" / derived_id
        derived_dir.mkdir(parents=True, exist_ok=True)
        data_path = derived_dir / "data.bin"
        manifest_path = derived_dir / "manifest.json"

        try:
            data_sha, data_bytes, data_mtime_ns = write_derived_f64_le_atomic(
                data_path,
                combined,
                txid=txid,
            )
            data_relpath = to_posix_relpath(self._root, data_path)
            manifest = DerivedSignalManifest(
                id=derived_id,
                created_at=utc_now_iso(),
                created_by=created_by,
                parent_id=parent_id,
                segment_name=segment.name.strip(),
                road_case=segment.road_case.strip(),
                notes=segment.notes,
                spans=tuple(span_lineages),
                clock_continuity=segment.clock_continuity,
                data_relpath=data_relpath,
                sha256=data_sha,
                byte_size=data_bytes,
                mtime_ns=data_mtime_ns,
                delta_t_s=primary_raw.delta_t_s,
                sample_rate_hz=primary_raw.sample_rate_hz,
                channel_count=len(primary_raw.channels),
                total_samples=total_samples,
                eval_range=derived_eval_range,
                lead_transition_samples=lead_transition,
                tail_transition_samples=tail_transition,
                channels=primary_raw.channels,
            )
            manifest_bytes = (manifest.model_dump_json(indent=2) + "\n").encode("utf-8")
            atomic_write_bytes(manifest_path, manifest_bytes, txid=txid)
            manifest_relpath = to_posix_relpath(self._root, manifest_path)
        except Exception:
            if not manifest_path.exists():
                make_tree_writable(derived_dir)
                shutil.rmtree(derived_dir, ignore_errors=True)
            raise

        try:
            upsert_derived_signal(self.index_path, manifest, manifest_relpath)
        except (sqlite3.DatabaseError, OSError):
            self._index_needs_rebuild = True

        return manifest

    def list_derived_signals(self) -> tuple[DerivedSignalSummary, ...]:
        """List committed derived signals (from project.sqlite or disk fallback)."""
        self._ensure_open()
        summaries: list[DerivedSignalSummary] | None = None
        if not self._index_needs_rebuild:
            try:
                summaries = query_derived_signal_summaries(self.index_path)
            except (sqlite3.DatabaseError, OSError):
                summaries = None

        if summaries is None:
            committed = load_committed_derived_manifests(self._root)
            summaries = [
                m.to_summary() for m, _ in sorted(committed, key=lambda pair: pair[0].id)
            ]

        enriched: list[DerivedSignalSummary] = []
        for s in summaries:
            try:
                target = resolve_safe_relpath(self._root, s.data_relpath)
                suspected = not _quick_stat_matches(target, s.byte_size, s.mtime_ns)
            except ProjectStoreError:
                suspected = True
            enriched.append(s.model_copy(update={"suspected_external_change": suspected}))
        return tuple(enriched)

    def get_derived_signal(self, signal_id: str) -> DerivedSignalManifest:
        """Retrieve a committed immutable DerivedSignalManifest by ID."""
        self._ensure_open()
        validate_signal_id(signal_id)
        manifest: DerivedSignalManifest | None = None
        if not self._index_needs_rebuild:
            try:
                manifest = query_derived_signal_manifest(self.index_path, signal_id)
            except (sqlite3.DatabaseError, OSError, ProjectStoreError):
                self._index_needs_rebuild = True
                manifest = None

        if manifest is None:
            manifest_path = resolve_safe_relpath(
                self._root,
                f"signals/derived/{signal_id}/manifest.json",
            )
            if manifest_path.is_file():
                try:
                    manifest = DerivedSignalManifest.model_validate_json(
                        manifest_path.read_text(encoding="utf-8")
                    )
                    if manifest.id != signal_id:
                        raise ValueError(
                            f"DerivedSignal id {manifest.id!r} != dir name {signal_id!r}"
                        )
                except (OSError, ValidationError, ValueError) as exc:
                    raise ProjectStoreError(
                        "DERIVED_MANIFEST_CORRUPT",
                        f"Derived signal manifest is corrupt for {signal_id}: {exc}",
                        evidence={"signal_id": signal_id},
                    ) from exc

        if manifest is None:
            raise ProjectStoreError(
                "DERIVED_SIGNAL_NOT_FOUND",
                f"Derived signal not found in project: {signal_id}",
                evidence={"signal_id": signal_id},
            )
        return manifest

    def read_derived_signal_slice(
        self,
        signal_id: str,
        start: int,
        stop: int,
        *,
        verify_hash: bool = False,
    ) -> DerivedSignalSlice:
        """Read an on-demand sample window [start, stop) from a committed derived signal."""
        manifest = self.get_derived_signal(signal_id)
        data_path = resolve_safe_relpath(self._root, manifest.data_relpath)
        return read_derived_f64_le_slice(
            data_path,
            manifest,
            start,
            stop,
            verify_hash=verify_hash,
        )

    def evaluate_readiness(
        self,
        *,
        drive_signal_id: str | None = None,
        response_signal_id: str | None = None,
        channel_map_id: str | None = None,
        control_objective_id: str | None = None,
    ) -> ReadinessReport:
        """Evaluate independent four-level readiness for a signal or drive/response pair."""
        self._ensure_open()
        if drive_signal_id is None and response_signal_id is None:
            raise ProjectStoreError(
                "NO_SIGNAL_SPECIFIED",
                "At least one of drive_signal_id or response_signal_id must be provided.",
            )

        drive_sig = self.get_raw_signal(drive_signal_id) if drive_signal_id is not None else None
        resp_sig = (
            self.get_raw_signal(response_signal_id) if response_signal_id is not None else None
        )
        cmap = self.get_channel_map(channel_map_id) if channel_map_id is not None else None

        extra_signals: dict[str, StoredRawSignalManifest] = {}
        if cmap is not None:
            known_ids = {s.id for s in (drive_sig, resp_sig) if s is not None}
            for ch in cmap.channels:
                if ch.source_kind != "direct" or ch.rig_side is None:
                    continue
                ref = ch.rig_side.source_channel_ref
                if ref is None or ref.signal_id is None or ref.signal_id in known_ids:
                    continue
                if ref.signal_id in extra_signals:
                    continue
                try:
                    extra_signals[ref.signal_id] = self.get_raw_signal(ref.signal_id)
                except ProjectStoreError as exc:
                    if exc.code == "SIGNAL_NOT_FOUND":
                        continue
                    raise

        return evaluate_readiness(
            project_id=self._manifest.id,
            project_root=self._root,
            drive_signal=drive_sig,
            response_signal=resp_sig,
            channel_map=cmap,
            control_objective_id=control_objective_id,
            extra_signals=extra_signals,
        )

    def verify_integrity(self) -> IntegrityReport:
        """Run full SHA-256 verification across all committed raw signals, manifests, and index."""
        self._ensure_open()
        return verify_project_integrity(
            self._root,
            project_id=self._manifest.id,
            index_path=self.index_path,
        )

    def rebuild_index(self) -> RebuildIndexReport:
        """Deterministically rebuild project.sqlite from project.json and committed manifests."""
        self._ensure_writable("rebuild index")
        committed = load_committed_raw_manifests(self._root)
        committed_cmaps = load_committed_channel_maps(self._root)
        committed_derived = load_committed_derived_manifests(self._root)
        report = rebuild_index_atomic(
            self.index_path,
            project_id=self._manifest.id,
            manifests=committed,
            channel_maps=committed_cmaps,
            derived_signals=committed_derived,
        )
        self._index_needs_rebuild = False
        return report


__all__ = [
    "ORPHAN_QUARANTINE_DIR",
    "PROJECT_MANIFEST_FILENAME",
    "ProjectStore",
]
