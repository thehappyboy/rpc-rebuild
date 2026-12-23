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
from rpc_native.models import ChannelStats, InspectReport, TimeHistoryData
from rpc_native.ports import create_default_registry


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "inspect":
        return _cmd_inspect(args.file, as_json=bool(args.as_json))
    return 2


__all__ = ["main"]
