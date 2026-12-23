"""Validation, native little-endian float64 codec, and on-demand slicing for RoadSegments."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from rpc_native.errors import ProjectIntegrityError, ProjectStoreError, RoadSegmentError
from rpc_native.models import RawChannelHeader, RawSignalManifest
from rpc_native.segments.models import (
    DERIVED_DTYPE,
    DerivedSignalManifest,
    DerivedSignalSlice,
    RoadSegment,
    SampleRange,
)

_F64_BYTES = 8
_HASH_CHUNK_BYTES = 64 * 1024


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def validate_road_segment(
    segment: RoadSegment,
    source_manifests: Mapping[str, RawSignalManifest],
) -> None:
    """Validate RoadSegment spans against committed source manifests and clock-continuity rules."""
    distinct_sources = list(dict.fromkeys(span.source_signal_id for span in segment.spans))

    if len(distinct_sources) > 1:
        cc = segment.clock_continuity
        if (
            cc is None
            or not cc.verified
            or not cc.evidence_type.strip()
            or not cc.reference_note.strip()
            or not (cc.verified_by and cc.verified_by.strip())
        ):
            raise RoadSegmentError(
                "MISSING_CLOCK_CONTINUITY",
                (
                    f"RoadSegment {segment.name!r} spans {len(distinct_sources)} distinct source "
                    "recordings without verified clock continuity evidence; silent splicing is "
                    "forbidden."
                ),
                evidence={
                    "segment_name": segment.name,
                    "source_count": len(distinct_sources),
                    "first_source_id": distinct_sources[0],
                    "second_source_id": distinct_sources[1],
                },
            )

    n_spans = len(segment.spans)
    baseline_delta_t: float | None = None
    baseline_channels: tuple[RawChannelHeader, ...] | None = None
    last_fetch_stop_by_source: dict[str, int] = {}

    for idx, span in enumerate(segment.spans):
        src = source_manifests.get(span.source_signal_id)
        if src is None:
            raise RoadSegmentError(
                "SOURCE_SIGNAL_NOT_FOUND",
                f"Span {idx} references unknown source signal {span.source_signal_id!r}.",
                evidence={"span_index": idx, "source_signal_id": span.source_signal_id},
            )

        if span.fetch_stop > src.valid_samples:
            raise RoadSegmentError(
                "SEGMENT_OUT_OF_VALID_RANGE",
                (
                    f"Span {idx} fetch_stop ({span.fetch_stop}) exceeds source signal "
                    f"{span.source_signal_id!r} valid_samples ({src.valid_samples}; "
                    f"tail_pad_samples={src.tail_pad_samples}). "
                    "Segments must never cross into tail padding."
                ),
                evidence={
                    "span_index": idx,
                    "source_signal_id": span.source_signal_id,
                    "fetch_start": span.fetch_start,
                    "fetch_stop": span.fetch_stop,
                    "valid_samples": src.valid_samples,
                    "tail_pad_samples": src.tail_pad_samples,
                },
            )

        # For multi-span segments, forbid interior transition buffers so the derived
        # eval_range remains a single exact contiguous evaluation window.
        if n_spans > 1:
            if idx < n_spans - 1 and span.tail_transition_samples > 0:
                raise RoadSegmentError(
                    "INTERIOR_SPAN_TRANSITION_NOT_ALLOWED",
                    (
                        f"Span {idx} of multi-span segment {segment.name!r} has "
                        f"{span.tail_transition_samples} interior tail transition samples; "
                        "only the final span may carry trailing transition samples."
                    ),
                    evidence={
                        "span_index": idx,
                        "tail_transition_samples": span.tail_transition_samples,
                    },
                )
            if idx > 0 and span.lead_transition_samples > 0:
                raise RoadSegmentError(
                    "INTERIOR_SPAN_TRANSITION_NOT_ALLOWED",
                    (
                        f"Span {idx} of multi-span segment {segment.name!r} has "
                        f"{span.lead_transition_samples} interior lead transition samples; "
                        "only the first span may carry leading transition samples."
                    ),
                    evidence={
                        "span_index": idx,
                        "lead_transition_samples": span.lead_transition_samples,
                    },
                )

        # Enforce monotonic non-overlapping ordering for repeated spans on the same source.
        prev_stop = last_fetch_stop_by_source.get(span.source_signal_id)
        if prev_stop is not None and span.fetch_start < prev_stop:
            raise RoadSegmentError(
                "OVERLAPPING_OR_UNORDERED_SPANS",
                (
                    f"Span {idx} on source {span.source_signal_id!r} starts at "
                    f"{span.fetch_start}, overlapping or preceding prior span stop {prev_stop}."
                ),
                evidence={
                    "span_index": idx,
                    "source_signal_id": span.source_signal_id,
                    "fetch_start": span.fetch_start,
                    "previous_fetch_stop": prev_stop,
                },
            )
        last_fetch_stop_by_source[span.source_signal_id] = span.fetch_stop

        if baseline_delta_t is None or baseline_channels is None:
            baseline_delta_t = src.delta_t_s
            baseline_channels = src.channels
        else:
            if not math.isclose(src.delta_t_s, baseline_delta_t, rel_tol=1e-9, abs_tol=0.0):
                raise RoadSegmentError(
                    "SPAN_TIMEBASE_MISMATCH",
                    (
                        f"Span {idx} delta_t_s ({src.delta_t_s}) does not match "
                        f"span 0 delta_t_s ({baseline_delta_t})."
                    ),
                    evidence={
                        "span_index": idx,
                        "source_signal_id": span.source_signal_id,
                        "delta_t_s": src.delta_t_s,
                        "expected_delta_t_s": baseline_delta_t,
                    },
                )
            if len(src.channels) != len(baseline_channels):
                raise RoadSegmentError(
                    "SPAN_CHANNEL_COUNT_MISMATCH",
                    (
                        f"Span {idx} channel_count ({len(src.channels)}) does not match "
                        f"span 0 channel_count ({len(baseline_channels)})."
                    ),
                    evidence={
                        "span_index": idx,
                        "source_signal_id": span.source_signal_id,
                        "channel_count": len(src.channels),
                        "expected_channel_count": len(baseline_channels),
                    },
                )
            for ch_idx, (base_ch, cur_ch) in enumerate(
                zip(baseline_channels, src.channels, strict=True), start=1
            ):
                if base_ch.raw_units.strip() != cur_ch.raw_units.strip():
                    raise RoadSegmentError(
                        "SPAN_CHANNEL_METADATA_MISMATCH",
                        (
                            f"Span {idx} channel {ch_idx} units ({cur_ch.raw_units!r}) do not "
                            f"match span 0 units ({base_ch.raw_units!r})."
                        ),
                        channel_indices=(ch_idx,),
                        evidence={
                            "span_index": idx,
                            "source_signal_id": span.source_signal_id,
                            "channel_index": ch_idx,
                            "units": cur_ch.raw_units,
                            "expected_units": base_ch.raw_units,
                        },
                    )


def compute_derived_eval_range(
    segment: RoadSegment,
    total_samples: int,
) -> tuple[SampleRange, int, int]:
    """Compute (derived_eval_range, lead_transition, tail_transition) for a validated segment."""
    lead_transition = segment.spans[0].lead_transition_samples
    tail_transition = segment.spans[-1].tail_transition_samples
    eval_range = SampleRange(
        start=lead_transition,
        stop=total_samples - tail_transition,
    )
    return eval_range, lead_transition, tail_transition


def encode_derived_f64_le(matrix: NDArray[np.float64]) -> bytes:
    """Encode a 2D (channels, samples) array into channel-contiguous little-endian float64 bytes."""
    if matrix.ndim != 2:
        raise RoadSegmentError(
            "INVALID_DERIVED_MATRIX",
            f"Derived signal matrix must be 2D (channels, samples), got ndim={matrix.ndim}.",
            evidence={"ndim": matrix.ndim},
        )
    le_matrix = np.ascontiguousarray(matrix, dtype=np.dtype(DERIVED_DTYPE))
    return le_matrix.tobytes()


def read_derived_f64_le_slice(
    data_path: Path,
    manifest: DerivedSignalManifest,
    start: int,
    stop: int,
    *,
    verify_hash: bool = False,
) -> DerivedSignalSlice:
    """Read an on-demand seek-based sample window [start, stop) from a derived data.bin file."""
    if start < 0 or stop < start or stop > manifest.total_samples:
        raise RoadSegmentError(
            "INVALID_SLICE_WINDOW",
            (
                f"Derived slice window [{start}, {stop}) is out of bounds for "
                f"signal {manifest.id!r} (total_samples={manifest.total_samples})."
            ),
            evidence={
                "signal_id": manifest.id,
                "start": start,
                "stop": stop,
                "total_samples": manifest.total_samples,
            },
        )
    if not data_path.is_file():
        raise ProjectStoreError(
            "DERIVED_DATA_MISSING",
            f"Derived binary data file is missing: {manifest.data_relpath}",
            evidence={
                "signal_id": manifest.id,
                "data_relpath": manifest.data_relpath,
                "expected_sha256": manifest.sha256,
            },
        )

    expected_bytes = manifest.channel_count * manifest.total_samples * _F64_BYTES
    actual_bytes = data_path.stat().st_size
    if actual_bytes != manifest.byte_size or actual_bytes != expected_bytes:
        raise ProjectIntegrityError(
            "SOURCE_HASH_MISMATCH",
            (
                f"Derived binary {manifest.id} byte length ({actual_bytes}) does not match "
                f"committed manifest ({expected_bytes}); external modification detected."
            ),
            evidence={
                "signal_id": manifest.id,
                "expected_bytes": expected_bytes,
                "actual_bytes": actual_bytes,
            },
        )

    if verify_hash:
        actual_sha = _sha256_file(data_path)
        if actual_sha != manifest.sha256:
            raise ProjectIntegrityError(
                "SOURCE_HASH_MISMATCH",
                (
                    f"Derived signal {manifest.id} failed SHA-256 verification; "
                    "external modification detected."
                ),
                evidence={
                    "signal_id": manifest.id,
                    "expected_sha256": manifest.sha256,
                    "actual_sha256": actual_sha,
                },
            )

    n_samples = stop - start
    out = np.empty((manifest.channel_count, n_samples), dtype=np.float64)
    if n_samples > 0:
        row_bytes = n_samples * _F64_BYTES
        le_dtype = np.dtype(DERIVED_DTYPE)
        with data_path.open("rb") as fh:
            for ch_idx in range(manifest.channel_count):
                offset = (ch_idx * manifest.total_samples + start) * _F64_BYTES
                fh.seek(offset)
                raw = fh.read(row_bytes)
                if len(raw) != row_bytes:
                    raise ProjectIntegrityError(
                        "SOURCE_HASH_MISMATCH",
                        f"Unexpected EOF while reading channel {ch_idx + 1} of {manifest.id}.",
                        evidence={"signal_id": manifest.id, "channel_index": ch_idx + 1},
                    )
                out[ch_idx] = np.frombuffer(raw, dtype=le_dtype)

    out.flags.writeable = False
    return DerivedSignalSlice(
        signal_id=manifest.id,
        segment_name=manifest.segment_name,
        road_case=manifest.road_case,
        start=start,
        stop=stop,
        total_samples=manifest.total_samples,
        eval_range=manifest.eval_range,
        delta_t_s=manifest.delta_t_s,
        channels=manifest.channels,
        data=out,
    )


__all__ = [
    "compute_derived_eval_range",
    "encode_derived_f64_le",
    "read_derived_f64_le_slice",
    "validate_road_segment",
]
