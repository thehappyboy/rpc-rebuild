"""Portable project storage, single-writer lock, crash recovery, and rebuildable index."""

from __future__ import annotations

from rpc_native.project.atomic import WRITER_LOCK_FILENAME, read_writer_lock
from rpc_native.project.index import INDEX_FILENAME
from rpc_native.project.models import (
    PROJECT_SCHEMA_VERSION,
    SQLITE_INDEX_SCHEMA_VERSION,
    IntegrityIssue,
    IntegrityReport,
    OpenMode,
    ProjectIssueScope,
    ProjectManifest,
    ProjectViews,
    QuarantinedArtifact,
    RebuildIndexReport,
    RecoveryReport,
    SignalSummary,
    StoredRawSignalManifest,
    WriterLockInfo,
)
from rpc_native.project.store import (
    ORPHAN_QUARANTINE_DIR,
    PROJECT_MANIFEST_FILENAME,
    ProjectStore,
)

__all__ = [
    "INDEX_FILENAME",
    "ORPHAN_QUARANTINE_DIR",
    "PROJECT_MANIFEST_FILENAME",
    "PROJECT_SCHEMA_VERSION",
    "SQLITE_INDEX_SCHEMA_VERSION",
    "WRITER_LOCK_FILENAME",
    "IntegrityIssue",
    "IntegrityReport",
    "OpenMode",
    "ProjectIssueScope",
    "ProjectManifest",
    "ProjectStore",
    "ProjectViews",
    "QuarantinedArtifact",
    "RebuildIndexReport",
    "RecoveryReport",
    "SignalSummary",
    "StoredRawSignalManifest",
    "WriterLockInfo",
    "read_writer_lock",
]
