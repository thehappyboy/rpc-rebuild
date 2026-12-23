"""Rebuildable SQLite metadata and lineage index (ADR-0002)."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from rpc_native.channel_map.models import ChannelMap, ChannelMapSummary
from rpc_native.errors import ProjectStoreError
from rpc_native.project.atomic import (
    commit_staged_file,
    sha256_file,
    staged_temp_file,
)
from rpc_native.project.models import (
    SQLITE_INDEX_SCHEMA_VERSION,
    RebuildIndexReport,
    SignalSummary,
    StoredRawSignalManifest,
)
from rpc_native.segments.models import DerivedSignalManifest, DerivedSignalSummary

INDEX_FILENAME = "project.sqlite"


def _sqlite_readonly_uri(db_path: Path) -> str:
    """Build an RFC-3986 percent-encoded SQLite read-only file URI (safe for #, ?, %)."""
    return f"{db_path.resolve().as_uri()}?mode=ro"

_SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE raw_signals (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    format_name TEXT NOT NULL,
    source_mode TEXT NOT NULL,
    source_relpath TEXT,
    external_source_path TEXT,
    original_filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    format TEXT NOT NULL,
    data_type TEXT NOT NULL,
    time_type TEXT NOT NULL,
    delta_t_s REAL NOT NULL,
    sample_rate_hz REAL NOT NULL,
    frames_raw TEXT NOT NULL,
    frames_completed INTEGER NOT NULL,
    frames_planned INTEGER NOT NULL,
    valid_samples INTEGER NOT NULL,
    tail_pad_samples INTEGER NOT NULL,
    channel_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    manifest_relpath TEXT NOT NULL,
    manifest_json TEXT NOT NULL
);

CREATE TABLE raw_signal_channels (
    signal_id TEXT NOT NULL,
    raw_index INTEGER NOT NULL,
    raw_map TEXT NOT NULL,
    raw_desc TEXT NOT NULL,
    raw_units TEXT NOT NULL,
    scale REAL NOT NULL,
    encoding_full_scale REAL,
    unit_parse_note TEXT,
    PRIMARY KEY (signal_id, raw_index)
);

CREATE TABLE raw_signal_diagnostics (
    signal_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    code TEXT NOT NULL,
    severity TEXT NOT NULL,
    channel_indices_json TEXT NOT NULL,
    message TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    PRIMARY KEY (signal_id, seq)
);

CREATE TABLE signal_lineage (
    child_id TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    PRIMARY KEY (child_id, parent_id, relation)
);

CREATE TABLE channel_maps (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    name TEXT NOT NULL,
    channel_count INTEGER NOT NULL,
    drive_count INTEGER NOT NULL,
    response_count INTEGER NOT NULL,
    monitor_count INTEGER NOT NULL,
    computed_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    manifest_relpath TEXT NOT NULL,
    manifest_json TEXT NOT NULL
);

CREATE TABLE derived_signals (
    id TEXT PRIMARY KEY,
    parent_id TEXT,
    derivation_kind TEXT NOT NULL,
    segment_name TEXT NOT NULL,
    road_case TEXT NOT NULL,
    source_signal_ids_json TEXT NOT NULL,
    data_relpath TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    channel_count INTEGER NOT NULL,
    total_samples INTEGER NOT NULL,
    eval_start INTEGER NOT NULL,
    eval_stop INTEGER NOT NULL,
    lead_transition_samples INTEGER NOT NULL,
    tail_transition_samples INTEGER NOT NULL,
    sample_rate_hz REAL NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    manifest_relpath TEXT NOT NULL,
    manifest_json TEXT NOT NULL
);

CREATE INDEX idx_raw_signals_sha256 ON raw_signals(sha256);
CREATE INDEX idx_raw_signals_parent ON raw_signals(parent_id);
CREATE INDEX idx_channel_maps_parent ON channel_maps(parent_id);
CREATE INDEX idx_derived_signals_sha256 ON derived_signals(sha256);
CREATE INDEX idx_derived_signals_parent ON derived_signals(parent_id);
"""


def _insert_manifest(
    conn: sqlite3.Connection,
    manifest: StoredRawSignalManifest,
    manifest_relpath: str,
) -> tuple[int, int, int]:
    """Insert one committed raw signal manifest into SQLite tables.

    Returns (channels_inserted, diagnostics_inserted, lineage_inserted).
    """
    conn.execute("DELETE FROM raw_signal_channels WHERE signal_id = ?", (manifest.id,))
    conn.execute("DELETE FROM raw_signal_diagnostics WHERE signal_id = ?", (manifest.id,))
    conn.execute("DELETE FROM signal_lineage WHERE child_id = ?", (manifest.id,))
    conn.execute("DELETE FROM raw_signals WHERE id = ?", (manifest.id,))

    conn.execute(
        """
        INSERT INTO raw_signals (
            id, parent_id, format_name, source_mode, source_relpath, external_source_path,
            original_filename, sha256, byte_size, mtime_ns, format, data_type, time_type,
            delta_t_s, sample_rate_hz, frames_raw, frames_completed, frames_planned,
            valid_samples, tail_pad_samples, channel_count, created_at, created_by,
            manifest_relpath, manifest_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            manifest.id,
            manifest.parent_id,
            manifest.format_name,
            manifest.source_mode,
            manifest.source_relpath,
            manifest.external_source_path,
            manifest.original_filename,
            manifest.sha256,
            manifest.byte_size,
            manifest.mtime_ns,
            manifest.format,
            manifest.data_type,
            manifest.time_type,
            manifest.delta_t_s,
            manifest.sample_rate_hz,
            manifest.frames_raw,
            manifest.frames_completed,
            manifest.frames_planned,
            manifest.valid_samples,
            manifest.tail_pad_samples,
            len(manifest.channels),
            manifest.created_at,
            manifest.created_by,
            manifest_relpath,
            manifest.model_dump_json(),
        ),
    )

    for ch in manifest.channels:
        conn.execute(
            """
            INSERT INTO raw_signal_channels (
                signal_id, raw_index, raw_map, raw_desc, raw_units,
                scale, encoding_full_scale, unit_parse_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                manifest.id,
                ch.raw_index,
                ch.raw_map,
                ch.raw_desc,
                ch.raw_units,
                ch.scale,
                ch.encoding_full_scale,
                ch.unit_parse_note,
            ),
        )

    for seq, diag in enumerate(manifest.diagnostics):
        conn.execute(
            """
            INSERT INTO raw_signal_diagnostics (
                signal_id, seq, code, severity, channel_indices_json, message, evidence_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                manifest.id,
                seq,
                diag.code,
                diag.severity,
                json.dumps(list(diag.channel_indices)),
                diag.message,
                json.dumps(diag.evidence, ensure_ascii=False, sort_keys=True),
            ),
        )

    lineage_count = 0
    if manifest.parent_id is not None:
        conn.execute(
            """
            INSERT INTO signal_lineage (child_id, parent_id, relation)
            VALUES (?, ?, ?)
            """,
            (manifest.id, manifest.parent_id, "version_parent"),
        )
        lineage_count = 1

    return len(manifest.channels), len(manifest.diagnostics), lineage_count


def _insert_channel_map(
    conn: sqlite3.Connection,
    channel_map: ChannelMap,
    manifest_relpath: str,
) -> int:
    """Insert one committed ChannelMap into SQLite tables. Returns lineage rows inserted."""
    conn.execute(
        "DELETE FROM signal_lineage WHERE child_id = ? AND relation = 'channel_map_parent'",
        (channel_map.id,),
    )
    conn.execute("DELETE FROM channel_maps WHERE id = ?", (channel_map.id,))

    summary = channel_map.to_summary()

    conn.execute(
        """
        INSERT INTO channel_maps (
            id, parent_id, name, channel_count, drive_count, response_count,
            monitor_count, computed_count, created_at, created_by,
            manifest_relpath, manifest_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            summary.id,
            summary.parent_id,
            summary.name,
            summary.channel_count,
            summary.drive_count,
            summary.response_count,
            summary.monitor_count,
            summary.computed_count,
            summary.created_at,
            summary.created_by,
            manifest_relpath,
            channel_map.model_dump_json(),
        ),
    )

    if channel_map.parent_id is not None:
        conn.execute(
            """
            INSERT INTO signal_lineage (child_id, parent_id, relation)
            VALUES (?, ?, ?)
            """,
            (channel_map.id, channel_map.parent_id, "channel_map_parent"),
        )
        return 1
    return 0


def _insert_derived_signal(
    conn: sqlite3.Connection,
    manifest: DerivedSignalManifest,
    manifest_relpath: str,
) -> int:
    """Insert one committed DerivedSignalManifest into SQLite tables. Returns lineage count."""
    conn.execute(
        "DELETE FROM signal_lineage WHERE child_id = ? "
        "AND relation IN ('derived_from_raw', 'derived_parent')",
        (manifest.id,),
    )
    conn.execute("DELETE FROM derived_signals WHERE id = ?", (manifest.id,))

    summary = manifest.to_summary()
    conn.execute(
        """
        INSERT INTO derived_signals (
            id, parent_id, derivation_kind, segment_name, road_case,
            source_signal_ids_json, data_relpath, sha256, byte_size, mtime_ns,
            channel_count, total_samples, eval_start, eval_stop,
            lead_transition_samples, tail_transition_samples, sample_rate_hz,
            created_at, created_by, manifest_relpath, manifest_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            summary.id,
            summary.parent_id,
            summary.derivation_kind,
            summary.segment_name,
            summary.road_case,
            json.dumps(list(summary.source_signal_ids)),
            summary.data_relpath,
            summary.sha256,
            summary.byte_size,
            summary.mtime_ns,
            summary.channel_count,
            summary.total_samples,
            summary.eval_start,
            summary.eval_stop,
            summary.lead_transition_samples,
            summary.tail_transition_samples,
            summary.sample_rate_hz,
            summary.created_at,
            summary.created_by,
            manifest_relpath,
            manifest.model_dump_json(),
        ),
    )

    lineage_count = 0
    for src_id in summary.source_signal_ids:
        conn.execute(
            """
            INSERT INTO signal_lineage (child_id, parent_id, relation)
            VALUES (?, ?, ?)
            """,
            (manifest.id, src_id, "derived_from_raw"),
        )
        lineage_count += 1
    if manifest.parent_id is not None:
        conn.execute(
            """
            INSERT INTO signal_lineage (child_id, parent_id, relation)
            VALUES (?, ?, ?)
            """,
            (manifest.id, manifest.parent_id, "derived_parent"),
        )
        lineage_count += 1
    return lineage_count


def rebuild_index_atomic(
    db_path: Path,
    *,
    project_id: str,
    manifests: Sequence[tuple[StoredRawSignalManifest, str]],
    channel_maps: Sequence[tuple[ChannelMap, str]] = (),
    derived_signals: Sequence[tuple[DerivedSignalManifest, str]] = (),
) -> RebuildIndexReport:
    """Deterministically rebuild project.sqlite from committed manifests via atomic replace."""
    t0 = time.perf_counter()
    total_channels = 0
    total_diagnostics = 0
    total_lineage = 0
    sorted_items = sorted(manifests, key=lambda pair: pair[0].id)
    sorted_cmaps = sorted(channel_maps, key=lambda pair: pair[0].id)
    sorted_derived = sorted(derived_signals, key=lambda pair: pair[0].id)

    with staged_temp_file(db_path) as tmp_path:
        with closing(sqlite3.connect(tmp_path)) as conn:
            conn.executescript(_SCHEMA_SQL)
            for manifest, relpath in sorted_items:
                ch_n, diag_n, lin_n = _insert_manifest(conn, manifest, relpath)
                total_channels += ch_n
                total_diagnostics += diag_n
                total_lineage += lin_n

            for cmap, cmap_relpath in sorted_cmaps:
                total_lineage += _insert_channel_map(conn, cmap, cmap_relpath)

            for derived, derived_relpath in sorted_derived:
                total_lineage += _insert_derived_signal(conn, derived, derived_relpath)

            conn.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                [
                    ("schema_version", str(SQLITE_INDEX_SCHEMA_VERSION)),
                    ("project_id", project_id),
                    ("signal_count", str(len(sorted_items))),
                    ("channel_map_count", str(len(sorted_cmaps))),
                    ("derived_signal_count", str(len(sorted_derived))),
                ],
            )
            conn.commit()

        with tmp_path.open("r+b") as fh:
            os.fsync(fh.fileno())
        index_sha = sha256_file(tmp_path)
        commit_staged_file(tmp_path, db_path)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return RebuildIndexReport(
        project_id=project_id,
        signal_count=len(sorted_items),
        channel_count=total_channels,
        diagnostic_count=total_diagnostics,
        lineage_count=total_lineage,
        channel_map_count=len(sorted_cmaps),
        derived_signal_count=len(sorted_derived),
        elapsed_ms=round(elapsed_ms, 3),
        index_sha256=index_sha,
    )


def upsert_raw_signal(
    db_path: Path,
    manifest: StoredRawSignalManifest,
    manifest_relpath: str,
) -> None:
    """Incrementally insert or update one committed raw signal into project.sqlite."""
    with closing(sqlite3.connect(db_path)) as conn:
        _insert_manifest(conn, manifest, manifest_relpath)
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('signal_count', "
            "(SELECT CAST(COUNT(*) AS TEXT) FROM raw_signals))"
        )
        conn.commit()


def upsert_channel_map(
    db_path: Path,
    channel_map: ChannelMap,
    manifest_relpath: str,
) -> None:
    """Incrementally insert or update one committed ChannelMap into project.sqlite."""
    with closing(sqlite3.connect(db_path)) as conn:
        _insert_channel_map(conn, channel_map, manifest_relpath)
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('channel_map_count', "
            "(SELECT CAST(COUNT(*) AS TEXT) FROM channel_maps))"
        )
        conn.commit()


def upsert_derived_signal(
    db_path: Path,
    manifest: DerivedSignalManifest,
    manifest_relpath: str,
) -> None:
    """Incrementally insert or update one committed DerivedSignalManifest into project.sqlite."""
    with closing(sqlite3.connect(db_path)) as conn:
        _insert_derived_signal(conn, manifest, manifest_relpath)
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('derived_signal_count', "
            "(SELECT CAST(COUNT(*) AS TEXT) FROM derived_signals))"
        )
        conn.commit()


def check_index_health(
    db_path: Path,
    *,
    expected_project_id: str,
    committed_ids: set[str],
    committed_channel_map_ids: set[str] | None = None,
    committed_derived_ids: set[str] | None = None,
) -> tuple[bool, str | None]:
    """Check whether project.sqlite exists, is readable, matches schema/project, and matches IDs."""
    if not db_path.is_file():
        return False, "INDEX_MISSING"
    try:
        with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
            quick = conn.execute("PRAGMA quick_check").fetchone()
            if quick is None or quick[0] != "ok":
                return False, "INDEX_CORRUPT"
            meta_rows = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if meta_rows.get("schema_version") != str(SQLITE_INDEX_SCHEMA_VERSION):
                return False, "INDEX_SCHEMA_MISMATCH"
            if meta_rows.get("project_id") != expected_project_id:
                return False, "INDEX_PROJECT_MISMATCH"
            indexed_ids = {
                row[0] for row in conn.execute("SELECT id FROM raw_signals").fetchall()
            }
            if indexed_ids != committed_ids:
                return False, "INDEX_OUT_OF_SYNC"
            if committed_channel_map_ids is not None:
                indexed_cmap_ids = {
                    row[0] for row in conn.execute("SELECT id FROM channel_maps").fetchall()
                }
                if indexed_cmap_ids != committed_channel_map_ids:
                    return False, "INDEX_OUT_OF_SYNC"
            if committed_derived_ids is not None:
                indexed_derived_ids = {
                    row[0] for row in conn.execute("SELECT id FROM derived_signals").fetchall()
                }
                if indexed_derived_ids != committed_derived_ids:
                    return False, "INDEX_OUT_OF_SYNC"
    except sqlite3.DatabaseError:
        return False, "INDEX_CORRUPT"
    return True, None


def query_raw_signal_summaries(db_path: Path) -> list[SignalSummary]:
    """Read sorted SignalSummary rows from project.sqlite."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, parent_id, format_name, source_mode, source_relpath, external_source_path,
                   original_filename, sha256, byte_size, mtime_ns, valid_samples, tail_pad_samples,
                   channel_count, sample_rate_hz, created_at, created_by
            FROM raw_signals
            ORDER BY id ASC
            """
        ).fetchall()
        diag_rows = conn.execute(
            "SELECT signal_id, code FROM raw_signal_diagnostics ORDER BY signal_id ASC, seq ASC"
        ).fetchall()

    diag_map: dict[str, list[str]] = {}
    for row in diag_rows:
        diag_map.setdefault(str(row["signal_id"]), []).append(str(row["code"]))

    summaries: list[SignalSummary] = []
    for row in rows:
        sid = str(row["id"])
        summaries.append(
            SignalSummary(
                id=sid,
                parent_id=row["parent_id"],
                format_name=str(row["format_name"]),
                source_mode=row["source_mode"],
                source_relpath=row["source_relpath"],
                external_source_path=row["external_source_path"],
                original_filename=str(row["original_filename"]),
                sha256=str(row["sha256"]),
                byte_size=int(row["byte_size"]),
                mtime_ns=int(row["mtime_ns"]),
                valid_samples=int(row["valid_samples"]),
                tail_pad_samples=int(row["tail_pad_samples"]),
                channel_count=int(row["channel_count"]),
                sample_rate_hz=float(row["sample_rate_hz"]),
                created_at=str(row["created_at"]),
                created_by=str(row["created_by"]),
                diagnostic_codes=tuple(diag_map.get(sid, ())),
            )
        )
    return summaries


def query_raw_signal_manifest(db_path: Path, signal_id: str) -> StoredRawSignalManifest | None:
    """Fetch a committed raw signal manifest JSON from project.sqlite by signal ID."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        row = conn.execute(
            "SELECT manifest_json FROM raw_signals WHERE id = ?",
            (signal_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        return StoredRawSignalManifest.model_validate_json(str(row[0]))
    except Exception as exc:
        raise ProjectStoreError(
            "INDEX_CORRUPT",
            f"Indexed manifest JSON is corrupt for signal {signal_id}",
            evidence={"signal_id": signal_id},
        ) from exc


def query_channel_map_summaries(db_path: Path) -> list[ChannelMapSummary]:
    """Read sorted ChannelMapSummary rows from project.sqlite."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, parent_id, name, channel_count, drive_count, response_count,
                   monitor_count, computed_count, created_at, created_by
            FROM channel_maps
            ORDER BY id ASC
            """
        ).fetchall()
    return [
        ChannelMapSummary(
            id=str(row["id"]),
            parent_id=row["parent_id"],
            name=str(row["name"]),
            channel_count=int(row["channel_count"]),
            drive_count=int(row["drive_count"]),
            response_count=int(row["response_count"]),
            monitor_count=int(row["monitor_count"]),
            computed_count=int(row["computed_count"]),
            created_at=str(row["created_at"]),
            created_by=str(row["created_by"]),
        )
        for row in rows
    ]


def query_channel_map(db_path: Path, channel_map_id: str) -> ChannelMap | None:
    """Fetch a committed ChannelMap JSON from project.sqlite by ID."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        row = conn.execute(
            "SELECT manifest_json FROM channel_maps WHERE id = ?",
            (channel_map_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        return ChannelMap.model_validate_json(str(row[0]))
    except Exception as exc:
        raise ProjectStoreError(
            "INDEX_CORRUPT",
            f"Indexed ChannelMap JSON is corrupt for {channel_map_id}",
            evidence={"channel_map_id": channel_map_id},
        ) from exc


def query_derived_signal_summaries(db_path: Path) -> list[DerivedSignalSummary]:
    """Read sorted DerivedSignalSummary rows from project.sqlite."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, parent_id, derivation_kind, segment_name, road_case,
                   source_signal_ids_json, data_relpath, sha256, byte_size, mtime_ns,
                   channel_count, total_samples, eval_start, eval_stop,
                   lead_transition_samples, tail_transition_samples, sample_rate_hz,
                   created_at, created_by
            FROM derived_signals
            ORDER BY id ASC
            """
        ).fetchall()
    return [
        DerivedSignalSummary(
            id=str(row["id"]),
            parent_id=row["parent_id"],
            derivation_kind=str(row["derivation_kind"]),
            segment_name=str(row["segment_name"]),
            road_case=str(row["road_case"]),
            source_signal_ids=tuple(json.loads(str(row["source_signal_ids_json"]))),
            data_relpath=str(row["data_relpath"]),
            sha256=str(row["sha256"]),
            byte_size=int(row["byte_size"]),
            mtime_ns=int(row["mtime_ns"]),
            channel_count=int(row["channel_count"]),
            total_samples=int(row["total_samples"]),
            eval_start=int(row["eval_start"]),
            eval_stop=int(row["eval_stop"]),
            lead_transition_samples=int(row["lead_transition_samples"]),
            tail_transition_samples=int(row["tail_transition_samples"]),
            sample_rate_hz=float(row["sample_rate_hz"]),
            created_at=str(row["created_at"]),
            created_by=str(row["created_by"]),
        )
        for row in rows
    ]


def query_derived_signal_manifest(
    db_path: Path,
    signal_id: str,
) -> DerivedSignalManifest | None:
    """Fetch a committed DerivedSignalManifest JSON from project.sqlite by signal ID."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        row = conn.execute(
            "SELECT manifest_json FROM derived_signals WHERE id = ?",
            (signal_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        return DerivedSignalManifest.model_validate_json(str(row[0]))
    except Exception as exc:
        raise ProjectStoreError(
            "INDEX_CORRUPT",
            f"Indexed DerivedSignalManifest JSON is corrupt for {signal_id}",
            evidence={"signal_id": signal_id},
        ) from exc


def query_lineage(db_path: Path) -> list[tuple[str, str, str]]:
    """Return sorted (child_id, parent_id, relation) rows from signal_lineage."""
    with closing(sqlite3.connect(_sqlite_readonly_uri(db_path), uri=True)) as conn:
        rows = conn.execute(
            "SELECT child_id, parent_id, relation FROM signal_lineage "
            "ORDER BY child_id ASC, parent_id ASC, relation ASC"
        ).fetchall()
    return [(str(r[0]), str(r[1]), str(r[2])) for r in rows]


__all__ = [
    "INDEX_FILENAME",
    "check_index_health",
    "query_channel_map",
    "query_channel_map_summaries",
    "query_derived_signal_manifest",
    "query_derived_signal_summaries",
    "query_lineage",
    "query_raw_signal_manifest",
    "query_raw_signal_summaries",
    "rebuild_index_atomic",
    "upsert_channel_map",
    "upsert_derived_signal",
    "upsert_raw_signal",
]
