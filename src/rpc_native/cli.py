"""Command-line entry point for rpc-native."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from rpc_native.errors import RpcNativeError
from rpc_native.models import ChannelStats, InspectReport, SourceMode, TimeHistoryData
from rpc_native.ports import create_default_registry
from rpc_native.project import (
    IntegrityReport,
    ProjectManifest,
    ProjectStore,
    RebuildIndexReport,
    StoredRawSignalManifest,
)
from rpc_native.readiness import ReadinessReport
from rpc_native.segments import DerivedSignalManifest, RoadSegment, SegmentSpan
from rpc_native.server import LOOPBACK_HOST, run_server


def _finite_or_none(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _compute_channel_stats(decoded: TimeHistoryData) -> tuple[ChannelStats, ...]:
    manifest = decoded.manifest
    data = decoded.data
    stats: list[ChannelStats] = []
    for idx, ch in enumerate(manifest.channels):
        if data is None or data.shape[1] == 0:
            stats.append(
                ChannelStats(
                    raw_index=ch.raw_index,
                    valid_samples=0,
                    mean=None,
                    rms=None,
                    min_value=None,
                    max_value=None,
                )
            )
            continue
        series = data[idx]
        mean_val = float(np.mean(series))
        rms_val = float(np.sqrt(np.mean(series * series)))
        min_val = float(np.min(series))
        max_val = float(np.max(series))
        stats.append(
            ChannelStats(
                raw_index=ch.raw_index,
                valid_samples=int(series.shape[0]),
                mean=_finite_or_none(mean_val),
                rms=_finite_or_none(rms_val),
                min_value=_finite_or_none(min_val),
                max_value=_finite_or_none(max_val),
            )
        )
    return tuple(stats)


def _format_human_report(report: InspectReport) -> str:
    m = report.manifest
    lines = [
        f"file:          {m.original_filename}",
        f"format:        {m.format} / {m.data_type} ({m.time_type or 'UNSPECIFIED'})",
        f"sha256:        {m.sha256}",
        f"size_bytes:    {m.byte_size}",
        f"sample_rate:   {m.sample_rate_hz:.6g} Hz (DELTA_T={m.delta_t_raw})",
        (
            f"frames:        {m.frames_raw} "
            f"(completed={m.frames_completed}, planned={m.frames_planned}, "
            f"ppf={m.pts_per_frame}, ppg={m.pts_per_group}, repeats={m.repeats})"
        ),
        f"valid_samples: {m.valid_samples} (tail_pad_samples={m.tail_pad_samples})",
        f"channels:      {len(m.channels)}",
    ]
    for ch, st in zip(m.channels, report.channel_stats, strict=True):
        stat_str = (
            f"mean={st.mean:.6g} rms={st.rms:.6g} min={st.min_value:.6g} max={st.max_value:.6g}"
            if st.mean is not None
            and st.rms is not None
            and st.min_value is not None
            and st.max_value is not None
            else "no valid samples"
        )
        note_str = f" [{ch.unit_parse_note}]" if ch.unit_parse_note else ""
        lines.append(
            f"  CH{ch.raw_index:>2d} ({ch.raw_desc or ch.raw_map}): "
            f"units={ch.raw_units!r}{note_str} scale={ch.scale:.6g} | {stat_str}"
        )
    if m.diagnostics:
        lines.append("diagnostics:")
        for d in m.diagnostics:
            ch_info = f" channels={list(d.channel_indices)}" if d.channel_indices else ""
            lines.append(f"  [{d.severity.upper()}] {d.code}{ch_info}: {d.message}")
    else:
        lines.append("diagnostics:   none")
    return "\n".join(lines)


def _emit_error(err: RpcNativeError, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(err.to_dict(), ensure_ascii=False), file=sys.stderr)
    else:
        print(f"Error [{err.code}]: {err.message}", file=sys.stderr)


def _cmd_inspect(file_path: Path, *, as_json: bool) -> int:
    if not file_path.is_file():
        _emit_error(
            RpcNativeError(
                "FILE_NOT_FOUND",
                f"Input file not found: {file_path}",
                evidence={"path": str(file_path)},
            ),
            as_json=as_json,
        )
        return 1

    registry = create_default_registry()
    try:
        decoded = registry.read_time_history(file_path, load_data=True)
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    report = InspectReport(
        manifest=decoded.manifest,
        channel_stats=_compute_channel_stats(decoded),
    )
    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_human_report(report))
    return 0


def _format_project_manifest(manifest: ProjectManifest, root: Path) -> str:
    return "\n".join(
        [
            f"project:    {manifest.name} ({manifest.id})",
            f"root:       {root.resolve()}",
            f"schema:     {manifest.schema_version}",
            f"created_at: {manifest.created_at} by {manifest.created_by}",
        ]
    )


def _format_imported_signal(record: StoredRawSignalManifest) -> str:
    loc = record.source_relpath or record.external_source_path or "unknown"
    return "\n".join(
        [
            f"signal_id:     {record.id}",
            f"file:          {record.original_filename}",
            f"source_mode:   {record.source_mode} ({loc})",
            f"sha256:        {record.sha256}",
            f"valid_samples: {record.valid_samples} (tail_pad_samples={record.tail_pad_samples})",
            f"channels:      {len(record.channels)}",
            f"diagnostics:   {len(record.diagnostics)}",
        ]
    )


def _format_integrity_report(report: IntegrityReport) -> str:
    status = "OK" if report.ok else ("BLOCKED" if report.blocked else "WARN")
    lines = [
        f"project_id:      {report.project_id}",
        f"status:          {status}",
        f"checked_signals: {report.checked_signals}",
        f"issues:          {len(report.issues)}",
    ]
    for issue in report.issues:
        sig = f" signal={issue.signal_id}" if issue.signal_id else ""
        lines.append(f"  [{issue.severity.upper()}] {issue.code}{sig}: {issue.message}")
    return "\n".join(lines)


def _format_rebuild_report(report: RebuildIndexReport) -> str:
    return "\n".join(
        [
            f"project_id:   {report.project_id}",
            f"signals:      {report.signal_count}",
            f"channels:     {report.channel_count}",
            f"diagnostics:  {report.diagnostic_count}",
            f"lineage:      {report.lineage_count}",
            f"elapsed_ms:   {report.elapsed_ms:.3f}",
            f"index_sha256: {report.index_sha256}",
        ]
    )


def _cmd_init(
    project_dir: Path,
    *,
    name: str | None,
    created_by: str,
    as_json: bool,
) -> int:
    try:
        with ProjectStore.init_project(
            project_dir,
            name=name,
            created_by=created_by,
        ) as store:
            manifest = store.manifest
            root = store.root
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(manifest.model_dump_json(indent=2))
    else:
        print(_format_project_manifest(manifest, root))
    return 0


def _cmd_import(
    project_dir: Path,
    file_path: Path,
    *,
    source_mode: SourceMode,
    parent_id: str | None,
    created_by: str,
    as_json: bool,
) -> int:
    try:
        with ProjectStore.open(project_dir, require_writer=True) as store:
            record = store.import_raw_signal(
                file_path,
                source_mode=source_mode,
                created_by=created_by,
                parent_id=parent_id,
            )
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(record.model_dump_json(indent=2))
    else:
        print(_format_imported_signal(record))
    return 0


def _cmd_verify(project_dir: Path, *, as_json: bool) -> int:
    try:
        with ProjectStore.open(project_dir, read_only=True) as store:
            report = store.verify_integrity()
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_integrity_report(report))
    return 0 if report.ok else 1


def _format_readiness_report(report: ReadinessReport) -> str:
    lv = report.levels
    lines = [
        f"project_id:        {report.project_id}",
        f"drive_signal:      {report.drive_signal_id or 'none'}",
        f"response_signal:   {report.response_signal_id or 'none'}",
        f"channel_map:       {report.channel_map_id or 'none'}",
        f"control_objective: {report.control_objective_id or 'none'}",
        "levels:",
        f"  decodable:   {lv.decodable}",
        f"  inspectable: {lv.inspectable}",
        f"  model_ready: {lv.model_ready}",
        f"  drive_ready: {lv.drive_ready}",
    ]
    if report.diagnostics:
        lines.append(f"diagnostics:       {len(report.diagnostics)}")
        for d in report.diagnostics:
            parts: list[str] = []
            if d.affected_levels:
                parts.append(f"levels={','.join(d.affected_levels)}")
            if d.signal_id:
                parts.append(f"signal={d.signal_id}")
            if d.logical_ids:
                parts.append(f"logical={','.join(d.logical_ids)}")
            if d.channel_indices:
                parts.append(f"channels={list(d.channel_indices)}")
            meta = f" ({'; '.join(parts)})" if parts else ""
            lines.append(f"  [{d.severity.upper()}] {d.code}{meta}: {d.message}")
            if d.unblock_action:
                lines.append(f"    unblock: {d.unblock_action}")
    else:
        lines.append("diagnostics:       none")
    return "\n".join(lines)


def _cmd_check_readiness(
    project_dir: Path,
    *,
    drive_signal_id: str | None,
    response_signal_id: str | None,
    channel_map_id: str | None,
    control_objective_id: str | None,
    as_json: bool,
) -> int:
    try:
        with ProjectStore.open(project_dir, read_only=True) as store:
            report = store.evaluate_readiness(
                drive_signal_id=drive_signal_id,
                response_signal_id=response_signal_id,
                channel_map_id=channel_map_id,
                control_objective_id=control_objective_id,
            )
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_readiness_report(report))
    return 0


def _format_derived_signal(manifest: DerivedSignalManifest) -> str:
    return "\n".join(
        [
            f"derived_id:     {manifest.id}",
            f"segment:        {manifest.segment_name} ({manifest.road_case})",
            f"data_relpath:   {manifest.data_relpath}",
            f"sha256:         {manifest.sha256}",
            f"channels:       {manifest.channel_count}",
            (
                f"samples:        total={manifest.total_samples}, "
                f"eval=[{manifest.eval_range.start}, {manifest.eval_range.stop}), "
                f"lead={manifest.lead_transition_samples}, tail={manifest.tail_transition_samples}"
            ),
        ]
    )


def _cmd_slice_segment(
    project_dir: Path,
    *,
    source_signal_id: str,
    name: str,
    road_case: str,
    eval_start: int,
    eval_stop: int,
    fetch_start: int | None,
    fetch_stop: int | None,
    notes: str,
    created_by: str,
    as_json: bool,
) -> int:
    try:
        segment = RoadSegment(
            name=name,
            road_case=road_case,
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=source_signal_id,
                    eval_start=eval_start,
                    eval_stop=eval_stop,
                    fetch_start=fetch_start,
                    fetch_stop=fetch_stop,
                ),
            ),
            notes=notes,
        )
        with ProjectStore.open(project_dir, require_writer=True) as store:
            derived = store.create_road_segment_slice(segment, created_by=created_by)
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(derived.model_dump_json(indent=2))
    else:
        print(_format_derived_signal(derived))
    return 0


def _cmd_rebuild_index(project_dir: Path, *, as_json: bool) -> int:
    try:
        with ProjectStore.open(
            project_dir,
            require_writer=True,
            auto_rebuild_index=False,
        ) as store:
            report = store.rebuild_index()
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1

    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        print(_format_rebuild_report(report))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpc-native",
        description="Cross-platform offline RPC III inspection and data kernel CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser(
        "inspect",
        help="Inspect a raw time-history file and output manifest, stats, and diagnostics.",
    )
    inspect_parser.add_argument("file", type=Path, help="Path to the raw time-history file")
    inspect_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    init_parser = subparsers.add_parser(
        "init",
        help="Initialize a portable rpc-native project directory.",
    )
    init_parser.add_argument("project", type=Path, help="Target project directory")
    init_parser.add_argument("--name", type=str, default=None, help="Project display name")
    init_parser.add_argument(
        "--created-by",
        type=str,
        default="engineer",
        help="Author identifier recorded in project.json",
    )
    init_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    import_parser = subparsers.add_parser(
        "import",
        help="Import a raw time-history file into a portable project.",
    )
    import_parser.add_argument("project", type=Path, help="Existing project directory")
    import_parser.add_argument("file", type=Path, help="Raw time-history file to import")
    import_parser.add_argument(
        "--mode",
        choices=("managed_copy", "external_ref"),
        default="managed_copy",
        help="Import storage mode (default: managed_copy)",
    )
    import_parser.add_argument(
        "--parent-id",
        type=str,
        default=None,
        help="Optional parent signal ID for immutable version lineage",
    )
    import_parser.add_argument(
        "--created-by",
        type=str,
        default="engineer",
        help="Author identifier recorded in manifest.json",
    )
    import_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    verify_parser = subparsers.add_parser(
        "verify",
        help="Verify project manifests, SHA-256 checksums, orphans, and SQLite index.",
    )
    verify_parser.add_argument("project", type=Path, help="Project directory to verify")
    verify_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    rebuild_parser = subparsers.add_parser(
        "rebuild-index",
        help="Deterministically rebuild project.sqlite from committed manifests.",
    )
    rebuild_parser.add_argument("project", type=Path, help="Project directory")
    rebuild_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    readiness_parser = subparsers.add_parser(
        "check-readiness",
        help=(
            "Evaluate four-level readiness (decodable/inspectable/model_ready/drive_ready) "
            "for a project signal or drive/response pair."
        ),
    )
    readiness_parser.add_argument("project", type=Path, help="Project directory")
    readiness_parser.add_argument(
        "--drive-signal",
        type=str,
        default=None,
        dest="drive_signal_id",
        help="Committed drive raw signal ID",
    )
    readiness_parser.add_argument(
        "--response-signal",
        type=str,
        default=None,
        dest="response_signal_id",
        help="Committed response raw signal ID",
    )
    readiness_parser.add_argument(
        "--channel-map",
        type=str,
        default=None,
        dest="channel_map_id",
        help="Committed ChannelMap version ID",
    )
    readiness_parser.add_argument(
        "--control-objective",
        type=str,
        default=None,
        dest="control_objective_id",
        help="Optional ControlObjective ID under profiles/control_objectives/",
    )
    readiness_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    slice_parser = subparsers.add_parser(
        "slice-segment",
        help="Slice a RoadSegment from a committed raw signal into an immutable derived signal.",
    )
    slice_parser.add_argument("project", type=Path, help="Project directory")
    slice_parser.add_argument(
        "--signal",
        type=str,
        required=True,
        dest="source_signal_id",
        help="Committed source raw signal ID",
    )
    slice_parser.add_argument("--name", type=str, required=True, help="RoadSegment name")
    slice_parser.add_argument("--road-case", type=str, required=True, help="Road case label")
    slice_parser.add_argument(
        "--eval-start",
        type=int,
        required=True,
        help="Effective evaluation start sample index (inclusive)",
    )
    slice_parser.add_argument(
        "--eval-stop",
        type=int,
        required=True,
        help="Effective evaluation stop sample index (exclusive)",
    )
    slice_parser.add_argument(
        "--fetch-start",
        type=int,
        default=None,
        help="Outer fetch start sample index (inclusive; defaults to eval-start)",
    )
    slice_parser.add_argument(
        "--fetch-stop",
        type=int,
        default=None,
        help="Outer fetch stop sample index (exclusive; defaults to eval-stop)",
    )
    slice_parser.add_argument("--notes", type=str, default="", help="Optional segment notes")
    slice_parser.add_argument(
        "--created-by",
        type=str,
        default="engineer",
        help="Author identifier recorded in manifest.json",
    )
    slice_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output machine-readable JSON",
    )

    serve_parser = subparsers.add_parser(
        "serve",
        help="Start loopback-only (127.0.0.1) authenticated FastAPI binary slice server.",
    )
    serve_parser.add_argument("project", type=Path, help="Project directory")
    serve_parser.add_argument(
        "--host",
        type=str,
        default=LOOPBACK_HOST,
        help="Bind host (must be 127.0.0.1)",
    )
    serve_parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Local TCP port (0..65535; 0 picks an ephemeral port)",
    )
    serve_parser.add_argument(
        "--read-only",
        action="store_true",
        dest="read_only",
        help="Open project strictly read-only (zero disk writes; in-memory pyramid cache)",
    )
    serve_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Output structured JSON errors",
    )

    return parser


def _cmd_serve(
    project_dir: Path,
    *,
    host: str,
    port: int,
    read_only: bool,
    as_json: bool,
) -> int:
    def _emit_ready(bound_host: str, bound_port: int, token: str) -> None:
        # Emit handshake to stdout pipe only (never written to disk or log files).
        if as_json:
            print(
                json.dumps(
                    {
                        "host": bound_host,
                        "port": bound_port,
                        "read_only": read_only,
                        "bearer_token": token,
                    }
                ),
                flush=True,
            )
        else:
            print(
                f"Listening on http://{bound_host}:{bound_port} "
                f"(Authorization: Bearer {token})",
                flush=True,
            )

    try:
        run_server(
            project_dir,
            host=host,
            port=port,
            read_only=read_only,
            on_ready=_emit_ready,
        )
    except RpcNativeError as err:
        _emit_error(err, as_json=as_json)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "inspect":
        return _cmd_inspect(args.file, as_json=bool(args.as_json))
    if args.command == "init":
        return _cmd_init(
            args.project,
            name=args.name,
            created_by=str(args.created_by),
            as_json=bool(args.as_json),
        )
    if args.command == "import":
        return _cmd_import(
            args.project,
            args.file,
            source_mode=args.mode,
            parent_id=args.parent_id,
            created_by=str(args.created_by),
            as_json=bool(args.as_json),
        )
    if args.command == "verify":
        return _cmd_verify(args.project, as_json=bool(args.as_json))
    if args.command == "rebuild-index":
        return _cmd_rebuild_index(args.project, as_json=bool(args.as_json))
    if args.command == "check-readiness":
        return _cmd_check_readiness(
            args.project,
            drive_signal_id=args.drive_signal_id,
            response_signal_id=args.response_signal_id,
            channel_map_id=args.channel_map_id,
            control_objective_id=args.control_objective_id,
            as_json=bool(args.as_json),
        )
    if args.command == "slice-segment":
        return _cmd_slice_segment(
            args.project,
            source_signal_id=str(args.source_signal_id),
            name=str(args.name),
            road_case=str(args.road_case),
            eval_start=int(args.eval_start),
            eval_stop=int(args.eval_stop),
            fetch_start=args.fetch_start,
            fetch_stop=args.fetch_stop,
            notes=str(args.notes),
            created_by=str(args.created_by),
            as_json=bool(args.as_json),
        )
    if args.command == "serve":
        return _cmd_serve(
            args.project,
            host=str(args.host),
            port=int(args.port),
            read_only=bool(args.read_only),
            as_json=bool(args.as_json),
        )
    return 2


__all__ = ["main"]

if __name__ == "__main__":
    raise SystemExit(main())
