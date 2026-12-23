"""Validation, native little-endian float64 writing, and on-demand slicing for RoadSegments."""

from __future__ import annotations

import hashlib
import math
import os
from collections.abc import Mapping
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from rpc_native.errors import ProjectIntegrityError, ProjectStoreError, RoadSegmentError
from rpc_native.project.atomic import commit_staged_file, sha256_file, staged_temp_file
from rpc_native.project.models import StoredRawSignalManifest
from rpc_native.segments.models import (
    DERIVED_DTYPE,
    DerivedSignalManifest,
    DerivedSignalSlice,
    RoadSegment,
)

_F64_BYTES = 8


def validate_road_segment(
    segment: RoadSegment,
    source_manifests: Mapping[str, StoredRawSignalManifest],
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

    baseline_delta_t: float | None = None
    baseline_channels: int | None = None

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
                    f"{src.id!r} valid_samples ({src.valid_samples}; "
                    f"tail_pad_samples={src.tail_pad_samples}). "
                    "Segments must never cross into tail padding."
                ),
                evidence={
                    "span_index": idx,
                    "source_signal_id": src.id,
                    "fetch_start": span.fetch_start,
                    "fetch_stop": span.fetch_stop,
                    "valid_samples": src.valid_samples,
                    "tail_pad_samples": src.tail_pad_samples,
                },
            )

        if baseline_delta_t is None:
            baseline_delta_t = src.delta_t_s
            baseline_channels = len(src.channels)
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
                        "source_signal_id": src.id,
                        "delta_t_s": src.delta_t_s,
                        "expected_delta_t_s": baseline_delta_t,
                    },
                )
            if len(src.channels) != baseline_channels:
                raise RoadSegmentError(
                    "SPAN_CHANNEL_COUNT_MISMATCH",
                    (
                        f"Span {idx} channel_count ({len(src.channels)}) does not match "
                        f"span 0 channel_count ({baseline_channels})."
                    ),
                    evidence={
                        "span_index": idx,
                        "source_signal_id": src.id,
                        "channel_count": len(src.channels),
                        "expected_channel_count": baseline_channels,
                    },
                )


def write_derived_f64_le_atomic(
    target: Path,
    matrix: NDArray[np.float64],
    *,
    txid: str | None = None,
) -> tuple[str, int, int]:
    """Atomically write channel-contiguous little-endian float64 binary data (read-only).

    Returns (sha256, byte_size, mtime_ns).
    """
    if matrix.ndim != 2:
        raise RoadSegmentError(
            "INVALID_DERIVED_MATRIX",
            f"Derived signal matrix must be 2D (channels, samples), got ndim={matrix.ndim}.",
            evidence={"ndim": matrix.ndim},
        )
    le_matrix = np.ascontiguousarray(matrix, dtype=np.dtype(DERIVED_DTYPE))
    payload = le_matrix.tobytes()
    expected_sha = hashlib.sha256(payload).hexdigest()

    with staged_temp_file(target, txid=txid) as tmp_path:
        with tmp_path.open("wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())

        actual_size = tmp_path.stat().st_size
        if actual_size != len(payload):
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_SIZE_MISMATCH",
                f"Temp derived binary size mismatch for {target.name}",
                evidence={"expected_bytes": len(payload), "actual_bytes": actual_size},
            )
        actual_sha = sha256_file(tmp_path)
        if actual_sha != expected_sha:
            raise ProjectIntegrityError(
                "ATOMIC_WRITE_HASH_MISMATCH",
                f"Temp derived binary SHA-256 mismatch for {target.name}",
                evidence={"expected_sha256": expected_sha, "actual_sha256": actual_sha},
            )
        commit_staged_file(tmp_path, target, read_only=True)

    st = target.stat()
    return actual_sha, st.st_size, st.st_mtime_ns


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
        actual_sha = sha256_file(data_path)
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
    "read_derived_f64_le_slice",
    "validate_road_segment",
    "write_derived_f64_le_atomic",
]
