"""Frozen Pydantic v2 models for portable project storage, locking, and recovery."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rpc_native.errors import EvidenceScalar
from rpc_native.models import (
    Diagnostic,
    DiagnosticSeverity,
    RawChannelHeader,
    Rpc3DataType,
    Rpc3Format,
    SourceMode,
)

PROJECT_SCHEMA_VERSION = "1.0"
SQLITE_INDEX_SCHEMA_VERSION = 1

OpenMode = Literal["read_write", "read_only"]
ProjectIssueScope = Literal["project", "raw_signal", "index", "orphan"]


class ProjectViews(BaseModel):
    """Dual-view navigation roots stored in project.json (M0 contract §2.3)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    drive_development: dict[str, object] = Field(default_factory=dict)
    test_execution: dict[str, object] = Field(default_factory=dict)


class ProjectManifest(BaseModel):
    """Root project.json manifest with unified M0 envelope."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = PROJECT_SCHEMA_VERSION
    id: str
    kind: Literal["project"] = "project"
    name: str
    created_at: str
    created_by: str
    immutable: bool = False
    views: ProjectViews = Field(default_factory=ProjectViews)
    active_pointers: dict[str, str | None] = Field(default_factory=dict)


class StoredRawSignalManifest(BaseModel):
    """Committed raw signal manifest under signals/raw/<signal-id>/manifest.json."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = PROJECT_SCHEMA_VERSION
    id: str
    kind: Literal["raw_signal"] = "raw_signal"
    created_at: str
    created_by: str
    immutable: Literal[True] = True
    parent_id: str | None = None

    format_name: str
    source_mode: SourceMode
    source_relpath: str | None = None
    external_source_path: str | None = None
    original_filename: str
    sha256: str
    byte_size: int
    mtime_ns: int
    format: Rpc3Format
    data_type: Rpc3DataType
    time_type: str
    delta_t_raw: str
    delta_t_s: float
    sample_rate_hz: float
    frames_raw: str
    frames_completed: int
    frames_planned: int
    pts_per_frame: int
    pts_per_group: int
    valid_samples: int
    tail_pad_samples: int
    repeats: int
    partitions: int
    half_frames: int
    int_full_scale: int | None
    channels: tuple[RawChannelHeader, ...]
    raw_header_snapshot: dict[str, str]
    diagnostics: tuple[Diagnostic, ...] = ()


class SignalSummary(BaseModel):
    """Compact indexed summary returned when listing raw signals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    parent_id: str | None
    format_name: str
    source_mode: SourceMode
    source_relpath: str | None
    external_source_path: str | None
    original_filename: str
    sha256: str
    byte_size: int
    mtime_ns: int
    valid_samples: int
    tail_pad_samples: int
    channel_count: int
    sample_rate_hz: float
    created_at: str
    created_by: str
    diagnostic_codes: tuple[str, ...] = ()
    suspected_external_change: bool = False


class WriterLockInfo(BaseModel):
    """Metadata written into .writer.lock for cross-platform single-writer coordination."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pid: int
    hostname: str
    started_at: str
    lock_id: str


class QuarantinedArtifact(BaseModel):
    """Record of an uncommitted temp file or orphan asset moved to orphaned_uncommitted/."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    original_relpath: str
    quarantine_relpath: str | None
    reason: str


class RecoveryReport(BaseModel):
    """Outcome of crash-recovery scan on project open or explicit recovery."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quarantined: tuple[QuarantinedArtifact, ...] = ()
    index_rebuilt: bool = False


class IntegrityIssue(BaseModel):
    """Structured integrity finding from ProjectStore.verify_integrity()."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: DiagnosticSeverity
    scope: ProjectIssueScope
    signal_id: str | None = None
    relpath: str | None = None
    message: str
    evidence: dict[str, EvidenceScalar] = Field(default_factory=dict)


class IntegrityReport(BaseModel):
    """Result of full SHA-256 and manifest/index integrity verification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: str
    ok: bool
    blocked: bool
    checked_signals: int
    issues: tuple[IntegrityIssue, ...] = ()


class RebuildIndexReport(BaseModel):
    """Result of deterministically rebuilding project.sqlite from committed manifests."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: str
    signal_count: int
    channel_count: int
    diagnostic_count: int
    lineage_count: int
    elapsed_ms: float
    index_sha256: str


__all__ = [
    "PROJECT_SCHEMA_VERSION",
    "SQLITE_INDEX_SCHEMA_VERSION",
    "IntegrityIssue",
    "IntegrityReport",
    "OpenMode",
    "ProjectIssueScope",
    "ProjectManifest",
    "ProjectViews",
    "QuarantinedArtifact",
    "RebuildIndexReport",
    "RecoveryReport",
    "SignalSummary",
    "StoredRawSignalManifest",
    "WriterLockInfo",
]
