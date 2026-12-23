"""Read-only RPC III (.tim/.drv/.rsp) decoder and single-open group-seek slicer."""

from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast, get_args

import numpy as np
from numpy.typing import NDArray

from rpc_native.errors import Rpc3DecodeError
from rpc_native.models import (
    Diagnostic,
    RawChannelHeader,
    RawSignalManifest,
    Rpc3DataType,
    Rpc3Format,
    TimeHistoryData,
    TimeHistorySlice,
)

_BLOCK_BYTES = 512
_RECORD_BYTES = 128
_KEY_BYTES = 32
_HASH_CHUNK_BYTES = 1024 * 1024

_SUPPORTED_FORMATS: frozenset[str] = frozenset(get_args(Rpc3Format))
_SUPPORTED_DATA_TYPES: frozenset[str] = frozenset(get_args(Rpc3DataType))

_EMBEDDED_DIRECTION_RE = re.compile(r"^(.+?)\s+([+-]\S.*)$")
_NON_CANONICAL_UNITS: dict[str, str] = {
    "kn": "kN",
    "g's": "g",
}


def _parse_record(record: bytes) -> tuple[str, str]:
    key = record[:_KEY_BYTES].split(b"\x00", 1)[0].decode("latin1").strip()
    val = record[_KEY_BYTES:].split(b"\x00", 1)[0].decode("latin1").strip()
    return key, val


def _analyze_unit_note(raw_units: str) -> str | None:
    if not raw_units:
        return "missing_unit"
    match = _EMBEDDED_DIRECTION_RE.match(raw_units)
    if match:
        base_unit, direction = match.group(1).strip(), match.group(2).strip()
        return f"embedded_direction: base_unit={base_unit!r}, direction={direction!r}"
    canonical = _NON_CANONICAL_UNITS.get(raw_units)
    if canonical is not None:
        return f"non_canonical_unit: raw={raw_units!r}, canonical_hint={canonical!r}"
    return None


def _parse_optional_limit(header: dict[str, str], key: str) -> float | None:
    raw = header.get(key)
    if raw is None or raw == "":
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _parse_int(header: dict[str, str], key: str, *, code: str = "INVALID_HEADER") -> int:
    raw = header.get(key)
    if raw is None or raw == "":
        raise Rpc3DecodeError(
            code,
            f"Missing required integer header field {key!r}",
            evidence={"key": key},
        )
    try:
        return int(raw)
    except ValueError as exc:
        raise Rpc3DecodeError(
            code,
            f"Invalid integer header field {key!r}: {raw!r}",
            evidence={"key": key, "value": raw},
        ) from exc


def _parse_frames(frames_raw: str) -> tuple[int, int, bool]:
    if not frames_raw:
        raise Rpc3DecodeError("INVALID_FRAMES", "Missing FRAMES header field")
    if ":" in frames_raw:
        parts = frames_raw.split(":")
        if len(parts) != 2:
            raise Rpc3DecodeError(
                "INVALID_FRAMES",
                f"Malformed partial FRAMES field: {frames_raw!r}",
                evidence={"frames_raw": frames_raw},
            )
        try:
            completed = int(parts[0].strip())
            planned = int(parts[1].strip())
        except ValueError as exc:
            raise Rpc3DecodeError(
                "INVALID_FRAMES",
                f"Non-integer partial FRAMES field: {frames_raw!r}",
                evidence={"frames_raw": frames_raw},
            ) from exc
        if completed < 0 or planned <= 0 or completed > planned:
            raise Rpc3DecodeError(
                "INVALID_FRAMES",
                f"Out-of-bounds partial FRAMES field: {frames_raw!r}",
                evidence={
                    "frames_raw": frames_raw,
                    "frames_completed": completed,
                    "frames_planned": planned,
                },
            )
        return completed, planned, True

    try:
        frames = int(frames_raw)
    except ValueError as exc:
        raise Rpc3DecodeError(
            "INVALID_FRAMES",
            f"Non-integer FRAMES field: {frames_raw!r}",
            evidence={"frames_raw": frames_raw},
        ) from exc
    if frames <= 0:
        raise Rpc3DecodeError(
            "INVALID_FRAMES",
            f"FRAMES must be positive, got {frames}",
            evidence={"frames_raw": frames_raw},
        )
    return frames, frames, False


@dataclass(frozen=True, slots=True)
class _Rpc3Layout:
    header: dict[str, str]
    header_bytes: int
    byte_size: int
    mtime_ns: int
    format: Rpc3Format
    data_type: Rpc3DataType
    time_type: str
    delta_t_raw: str
    delta_t_s: float
    n_channels: int
    frames_raw: str
    frames_completed: int
    frames_planned: int
    is_incomplete: bool
    pts_per_frame: int
    pts_per_group: int
    repeats: int
    partitions: int
    half_frames: int
    int_full_scale: int | None
    channels: tuple[RawChannelHeader, ...]
    scale_vec: NDArray[np.float64]
    item_bytes: int
    total_groups: int
    valid_samples: int
    tail_pad_samples: int

    @property
    def group_bytes(self) -> int:
        return self.pts_per_group * self.n_channels * self.item_bytes

    def to_manifest(
        self,
        *,
        path: Path,
        sha256: str,
        diagnostics: tuple[Diagnostic, ...],
    ) -> RawSignalManifest:
        return RawSignalManifest(
            format_name="rpc3",
            original_filename=path.name,
            sha256=sha256,
            byte_size=self.byte_size,
            mtime_ns=self.mtime_ns,
            format=self.format,
            data_type=self.data_type,
            time_type=self.time_type,
            delta_t_raw=self.delta_t_raw,
            delta_t_s=self.delta_t_s,
            sample_rate_hz=1.0 / self.delta_t_s,
            frames_raw=self.frames_raw,
            frames_completed=self.frames_completed,
            frames_planned=self.frames_planned,
            pts_per_frame=self.pts_per_frame,
            pts_per_group=self.pts_per_group,
            valid_samples=self.valid_samples,
            tail_pad_samples=self.tail_pad_samples,
            repeats=self.repeats,
            partitions=self.partitions,
            half_frames=self.half_frames,
            int_full_scale=self.int_full_scale,
            channels=self.channels,
            raw_header_snapshot=dict(self.header),
            diagnostics=diagnostics,
        )


def _read_layout(fp: BinaryIO) -> tuple[_Rpc3Layout, bytes]:
    st = os.fstat(fp.fileno())
    byte_size = st.st_size
    mtime_ns = st.st_mtime_ns

    first_block = fp.read(_BLOCK_BYTES)
    if len(first_block) < _BLOCK_BYTES:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"File too small for RPC III header ({len(first_block)} < {_BLOCK_BYTES} bytes)",
            evidence={"byte_size": byte_size},
        )

    key0, _ = _parse_record(first_block[0:_RECORD_BYTES])
    key1, val1 = _parse_record(first_block[_RECORD_BYTES : 2 * _RECORD_BYTES])
    if key0 != "FORMAT" or key1 != "NUM_HEADER_BLOCKS":
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"Missing RPC III header sentinels (got {key0!r}, {key1!r})",
            evidence={"key0": key0, "key1": key1},
        )
    try:
        num_header_blocks = int(val1)
    except ValueError as exc:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"Invalid NUM_HEADER_BLOCKS: {val1!r}",
            evidence={"value": val1},
        ) from exc
    if num_header_blocks < 1:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"NUM_HEADER_BLOCKS must be >= 1, got {num_header_blocks}",
            evidence={"num_header_blocks": num_header_blocks},
        )

    header_bytes = num_header_blocks * _BLOCK_BYTES
    if header_bytes > byte_size:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"Header spans {header_bytes} bytes but file is only {byte_size} bytes",
            evidence={"header_bytes": header_bytes, "byte_size": byte_size},
        )

    rest_header = fp.read(header_bytes - _BLOCK_BYTES)
    if len(rest_header) != header_bytes - _BLOCK_BYTES:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            "Truncated RPC III header block stream",
            evidence={"header_bytes": header_bytes, "byte_size": byte_size},
        )
    header_raw = first_block + rest_header

    header: dict[str, str] = {}
    for offset in range(0, header_bytes, _RECORD_BYTES):
        key, val = _parse_record(header_raw[offset : offset + _RECORD_BYTES])
        if not key:
            continue
        if key in header:
            raise Rpc3DecodeError(
                "DUPLICATE_HEADER_KEY",
                f"Duplicate RPC III header key {key!r}",
                evidence={"key": key},
            )
        header[key] = val

    fmt_raw = header.get("FORMAT", "")
    if fmt_raw not in _SUPPORTED_FORMATS:
        raise Rpc3DecodeError(
            "UNSUPPORTED_FORMAT",
            f"Unsupported RPC III FORMAT {fmt_raw!r}",
            evidence={"format": fmt_raw},
        )
    fmt = cast(Rpc3Format, fmt_raw)

    file_type = header.get("FILE_TYPE")
    if file_type != "TIME_HISTORY":
        raise Rpc3DecodeError(
            "UNSUPPORTED_FILE_TYPE",
            f"Expected FILE_TYPE='TIME_HISTORY', got {file_type!r}",
            evidence={"file_type": file_type},
        )

    data_type_raw = header.get("DATA_TYPE", "")
    if data_type_raw not in _SUPPORTED_DATA_TYPES:
        raise Rpc3DecodeError(
            "UNSUPPORTED_DATA_TYPE",
            f"Unsupported RPC III DATA_TYPE {data_type_raw!r}",
            evidence={"data_type": data_type_raw},
        )
    data_type = cast(Rpc3DataType, data_type_raw)

    partitions = (
        _parse_int(header, "PARTITIONS", code="UNSUPPORTED_PARTITIONS")
        if "PARTITIONS" in header
        else 1
    )
    if partitions != 1:
        raise Rpc3DecodeError(
            "UNSUPPORTED_PARTITIONS",
            f"Only PARTITIONS=1 is supported, got {partitions}",
            evidence={"partitions": partitions},
        )

    half_frames = (
        _parse_int(header, "HALF_FRAMES", code="UNSUPPORTED_HALF_FRAMES")
        if "HALF_FRAMES" in header
        else 0
    )
    if half_frames != 0:
        raise Rpc3DecodeError(
            "UNSUPPORTED_HALF_FRAMES",
            f"Only HALF_FRAMES=0 is supported, got {half_frames}",
            evidence={"half_frames": half_frames},
        )

    n_channels = _parse_int(header, "CHANNELS")
    if n_channels <= 0:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"CHANNELS must be positive, got {n_channels}",
            evidence={"channels": n_channels},
        )

    delta_t_raw = header.get("DELTA_T", "")
    try:
        delta_t_s = float(delta_t_raw)
    except ValueError as exc:
        raise Rpc3DecodeError(
            "INVALID_DELTA_T",
            f"Invalid DELTA_T: {delta_t_raw!r}",
            evidence={"delta_t": delta_t_raw},
        ) from exc
    if not math.isfinite(delta_t_s) or delta_t_s <= 0.0:
        raise Rpc3DecodeError(
            "INVALID_DELTA_T",
            f"DELTA_T must be finite and positive, got {delta_t_raw!r}",
            evidence={"delta_t": delta_t_raw},
        )

    pts_per_frame = _parse_int(header, "PTS_PER_FRAME", code="INVALID_GEOMETRY")
    pts_per_group = (
        _parse_int(header, "PTS_PER_GROUP", code="INVALID_GEOMETRY")
        if "PTS_PER_GROUP" in header
        else pts_per_frame
    )
    if pts_per_frame <= 0 or pts_per_group < pts_per_frame or pts_per_group % pts_per_frame != 0:
        raise Rpc3DecodeError(
            "INVALID_GEOMETRY",
            f"Invalid frame/group geometry: ppf={pts_per_frame}, ppg={pts_per_group}",
            evidence={"pts_per_frame": pts_per_frame, "pts_per_group": pts_per_group},
        )

    repeats = _parse_int(header, "REPEATS") if "REPEATS" in header else 0
    if repeats < 0:
        raise Rpc3DecodeError(
            "INVALID_HEADER",
            f"REPEATS must be non-negative, got {repeats}",
            evidence={"repeats": repeats},
        )

    frames_raw = header.get("FRAMES", "")
    frames_completed, frames_planned, is_incomplete = _parse_frames(frames_raw)

    int_full_scale: int | None = None
    if "INT_FULL_SCALE" in header and header["INT_FULL_SCALE"] != "":
        int_full_scale = _parse_int(header, "INT_FULL_SCALE", code="INVALID_INT_FULL_SCALE")
        if int_full_scale <= 0:
            raise Rpc3DecodeError(
                "INVALID_INT_FULL_SCALE",
                f"INT_FULL_SCALE must be positive, got {int_full_scale}",
                evidence={"int_full_scale": int_full_scale},
            )

    channels: list[RawChannelHeader] = []
    scales: list[float] = []
    for c in range(1, n_channels + 1):
        scale_key = f"SCALE.CHAN_{c}"
        scale_raw = header.get(scale_key)
        if scale_raw is None or scale_raw == "":
            if data_type == "SHORT_INTEGER":
                raise Rpc3DecodeError(
                    "INVALID_SCALE",
                    f"Missing required {scale_key} for SHORT_INTEGER data",
                    evidence={"key": scale_key},
                    channel_indices=(c,),
                )
            scale_val = 1.0
        else:
            try:
                scale_val = float(scale_raw)
            except ValueError as exc:
                raise Rpc3DecodeError(
                    "INVALID_SCALE",
                    f"Non-numeric {scale_key}: {scale_raw!r}",
                    evidence={"key": scale_key, "value": scale_raw},
                    channel_indices=(c,),
                ) from exc
            if not math.isfinite(scale_val):
                raise Rpc3DecodeError(
                    "INVALID_SCALE",
                    f"Non-finite {scale_key}: {scale_raw!r}",
                    evidence={"key": scale_key, "value": scale_raw},
                    channel_indices=(c,),
                )
        scales.append(scale_val)
        raw_units = header.get(f"UNITS.CHAN_{c}", "")
        encoding_fs = (
            scale_val * int_full_scale
            if data_type == "SHORT_INTEGER" and int_full_scale is not None
            else None
        )
        channels.append(
            RawChannelHeader(
                raw_index=c,
                raw_map=header.get(f"MAP.CHAN_{c}", ""),
                raw_desc=header.get(f"DESC.CHAN_{c}", ""),
                raw_units=raw_units,
                scale=scale_val,
                encoding_full_scale=encoding_fs,
                raw_lower_limit=_parse_optional_limit(header, f"LOWER_LIMIT.CHAN_{c}"),
                raw_upper_limit=_parse_optional_limit(header, f"UPPER_LIMIT.CHAN_{c}"),
                unit_parse_note=_analyze_unit_note(raw_units),
            )
        )

    item_bytes = 2 if data_type == "SHORT_INTEGER" else 4
    planned_samples = frames_planned * pts_per_frame
    total_groups = (planned_samples + pts_per_group - 1) // pts_per_group
    tail_pad_samples = total_groups * pts_per_group - planned_samples
    valid_samples = frames_completed * pts_per_frame

    expected_payload_bytes = total_groups * pts_per_group * n_channels * item_bytes
    actual_payload_bytes = byte_size - header_bytes
    if actual_payload_bytes != expected_payload_bytes:
        raise Rpc3DecodeError(
            "PAYLOAD_SIZE_MISMATCH",
            (
                f"Expected payload of {expected_payload_bytes} bytes, "
                f"got {actual_payload_bytes} bytes"
            ),
            evidence={
                "expected_payload_bytes": expected_payload_bytes,
                "actual_payload_bytes": actual_payload_bytes,
            },
        )

    scale_vec = np.asarray(scales, dtype=np.float64).reshape(1, n_channels, 1)
    layout = _Rpc3Layout(
        header=header,
        header_bytes=header_bytes,
        byte_size=byte_size,
        mtime_ns=mtime_ns,
        format=fmt,
        data_type=data_type,
        time_type=header.get("TIME_TYPE", ""),
        delta_t_raw=delta_t_raw,
        delta_t_s=delta_t_s,
        n_channels=n_channels,
        frames_raw=frames_raw,
        frames_completed=frames_completed,
        frames_planned=frames_planned,
        is_incomplete=is_incomplete,
        pts_per_frame=pts_per_frame,
        pts_per_group=pts_per_group,
        repeats=repeats,
        partitions=partitions,
        half_frames=half_frames,
        int_full_scale=int_full_scale,
        channels=tuple(channels),
        scale_vec=scale_vec,
        item_bytes=item_bytes,
        total_groups=total_groups,
        valid_samples=valid_samples,
        tail_pad_samples=tail_pad_samples,
    )
    return layout, header_raw


def _decode_groups(
    raw_bytes: bytes,
    n_groups: int,
    layout: _Rpc3Layout,
    *,
    start_offset: int,
    count: int,
) -> NDArray[np.float64]:
    if count == 0 or n_groups == 0:
        empty = np.empty((layout.n_channels, 0), dtype=np.float64)
        empty.flags.writeable = False
        return empty

    dtype = np.dtype("<i2") if layout.data_type == "SHORT_INTEGER" else np.dtype("<f4")
    grouped = (
        np.frombuffer(raw_bytes, dtype=dtype)
        .reshape(n_groups, layout.n_channels, layout.pts_per_group)
        .astype(np.float64)
    )
    if layout.data_type == "SHORT_INTEGER":
        grouped *= layout.scale_vec

    flat = grouped.transpose(1, 0, 2).reshape(layout.n_channels, n_groups * layout.pts_per_group)
    out = np.ascontiguousarray(flat[:, start_offset : start_offset + count])
    out.flags.writeable = False
    return out


def _build_header_diagnostics(layout: _Rpc3Layout) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    if layout.is_incomplete:
        diagnostics.append(
            Diagnostic(
                code="INCOMPLETE_ACQUISITION",
                severity="block",
                channel_indices=(),
                message=(
                    f"Partial acquisition FRAMES={layout.frames_raw!r}: "
                    f"{layout.frames_completed} of {layout.frames_planned} frames completed"
                ),
                evidence={
                    "frames_raw": layout.frames_raw,
                    "frames_completed": layout.frames_completed,
                    "frames_planned": layout.frames_planned,
                },
            )
        )
    return diagnostics


def _check_nonzero_tail_padding(
    fp: BinaryIO,
    layout: _Rpc3Layout,
) -> Diagnostic | None:
    if layout.tail_pad_samples <= 0 or layout.total_groups <= 0:
        return None
    last_group_offset = layout.header_bytes + (layout.total_groups - 1) * layout.group_bytes
    fp.seek(last_group_offset)
    raw_last = fp.read(layout.group_bytes)
    if len(raw_last) != layout.group_bytes:
        raise Rpc3DecodeError(
            "PAYLOAD_SIZE_MISMATCH",
            "Unexpected EOF while inspecting RPC III tail padding",
        )
    dtype = np.dtype("<i2") if layout.data_type == "SHORT_INTEGER" else np.dtype("<f4")
    last_group = np.frombuffer(raw_last, dtype=dtype).reshape(
        layout.n_channels, layout.pts_per_group
    )
    tail_start = layout.pts_per_group - layout.tail_pad_samples
    tail_region = last_group[:, tail_start:]
    nonzero_channels = tuple(
        ch_idx + 1
        for ch_idx in range(layout.n_channels)
        if bool(np.any(tail_region[ch_idx] != 0))
    )
    if not nonzero_channels:
        return None
    return Diagnostic(
        code="NONZERO_TAIL_PADDING",
        severity="warn",
        channel_indices=nonzero_channels,
        message=(
            f"Detected non-zero values in {layout.tail_pad_samples} tail-padding samples "
            f"for 1-based channels {list(nonzero_channels)}"
        ),
        evidence={
            "tail_pad_samples": layout.tail_pad_samples,
            "group_index": layout.total_groups - 1,
        },
    )


def can_import_rpc3(path: Path | str) -> bool:
    """Sniff binary header content to detect an RPC III file (extension-agnostic)."""
    candidate = Path(path)
    if not candidate.is_file():
        return False
    try:
        with open(candidate, "rb") as fp:
            first_block = fp.read(_BLOCK_BYTES)
    except OSError:
        return False
    if len(first_block) < _BLOCK_BYTES:
        return False
    key0, val0 = _parse_record(first_block[0:_RECORD_BYTES])
    key1, val1 = _parse_record(first_block[_RECORD_BYTES : 2 * _RECORD_BYTES])
    if key0 != "FORMAT" or not val0 or key1 != "NUM_HEADER_BLOCKS":
        return False
    try:
        return int(val1) >= 1
    except ValueError:
        return False


def read_rpc3_time_history(
    path: Path | str,
    *,
    load_data: bool = True,
) -> TimeHistoryData:
    """Read and validate an RPC III time history in read-only mode."""
    resolved = Path(path)
    with open(resolved, "rb") as fp:
        layout, header_raw = _read_layout(fp)

        hasher = hashlib.sha256(header_raw)
        valid_groups = (
            (layout.valid_samples + layout.pts_per_group - 1) // layout.pts_per_group
            if layout.valid_samples > 0
            else 0
        )

        data: NDArray[np.float64] | None = None
        if load_data:
            valid_bytes_len = valid_groups * layout.group_bytes
            raw_valid = fp.read(valid_bytes_len) if valid_bytes_len > 0 else b""
            if len(raw_valid) != valid_bytes_len:
                raise Rpc3DecodeError(
                    "PAYLOAD_SIZE_MISMATCH",
                    "Unexpected EOF while reading valid RPC III payload groups",
                )
            hasher.update(raw_valid)
            data = _decode_groups(
                raw_valid,
                valid_groups,
                layout,
                start_offset=0,
                count=layout.valid_samples,
            )

        while True:
            chunk = fp.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            hasher.update(chunk)

        diagnostics = _build_header_diagnostics(layout)
        tail_diag = _check_nonzero_tail_padding(fp, layout)
        if tail_diag is not None:
            diagnostics.append(tail_diag)
        manifest = layout.to_manifest(
            path=resolved,
            sha256=hasher.hexdigest(),
            diagnostics=tuple(diagnostics),
        )
        return TimeHistoryData(manifest=manifest, data=data)


def slice_rpc3_time_history(
    path: Path | str,
    start: int,
    stop: int,
) -> TimeHistorySlice:
    """Slice [start, stop) valid samples in a single file open without full-file hashing."""
    resolved = Path(path)
    with open(resolved, "rb") as fp:
        layout, _ = _read_layout(fp)
        if start < 0 or stop < start or stop > layout.valid_samples:
            raise Rpc3DecodeError(
                "SLICE_OUT_OF_RANGE",
                (
                    f"Slice [{start}, {stop}) is outside valid sample range "
                    f"[0, {layout.valid_samples})"
                ),
                evidence={
                    "start": start,
                    "stop": stop,
                    "valid_samples": layout.valid_samples,
                },
            )
        count = stop - start
        if count == 0:
            data = np.empty((layout.n_channels, 0), dtype=np.float64)
            data.flags.writeable = False
        else:
            first_group = start // layout.pts_per_group
            last_group = (stop - 1) // layout.pts_per_group
            n_groups = last_group - first_group + 1
            seek_pos = layout.header_bytes + first_group * layout.group_bytes
            fp.seek(seek_pos)
            needed_bytes = n_groups * layout.group_bytes
            raw_slice = fp.read(needed_bytes)
            if len(raw_slice) != needed_bytes:
                raise Rpc3DecodeError(
                    "PAYLOAD_SIZE_MISMATCH",
                    "Unexpected EOF while reading RPC III slice groups",
                    evidence={"expected_bytes": needed_bytes, "actual_bytes": len(raw_slice)},
                )
            start_offset = start - first_group * layout.pts_per_group
            data = _decode_groups(
                raw_slice,
                n_groups,
                layout,
                start_offset=start_offset,
                count=count,
            )

        diagnostics = tuple(_build_header_diagnostics(layout))
        return TimeHistorySlice(
            format_name="rpc3",
            start=start,
            stop=stop,
            valid_samples=layout.valid_samples,
            delta_t_s=layout.delta_t_s,
            channels=layout.channels,
            data=data,
            diagnostics=diagnostics,
        )


class Rpc3TimeHistoryImporter:
    """TimeHistoryImporter implementation for read-only RPC III time histories."""

    @property
    def format_name(self) -> str:
        return "rpc3"

    def can_import(self, path: Path | str) -> bool:
        return can_import_rpc3(path)

    def read_time_history(
        self,
        path: Path | str,
        *,
        load_data: bool = True,
    ) -> TimeHistoryData:
        return read_rpc3_time_history(path, load_data=load_data)

    def slice_time_history(
        self,
        path: Path | str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice:
        return slice_rpc3_time_history(path, start, stop)


__all__ = [
    "Rpc3TimeHistoryImporter",
    "can_import_rpc3",
    "read_rpc3_time_history",
    "slice_rpc3_time_history",
]
