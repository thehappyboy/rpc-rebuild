"""Compact 8-byte-aligned little-endian binary frame codec for zero-copy waveform slicing."""

from __future__ import annotations

import itertools
import struct

import numpy as np

from rpc_native.errors import PyramidError
from rpc_native.pyramids.models import (
    ChannelSliceData,
    SignalKind,
    WaveformSliceMode,
    WaveformSliceResult,
)

WIRE_MAGIC = b"RPCWAV01"
WIRE_VERSION = 1

# 56-byte fixed header (multiple of 8 for Float64Array / BigUint64Array zero-copy views):
#   magic(8s), version(<H), mode(<B), flags(<B), channel_count(<I),
#   window_start(<Q), window_stop(<Q), valid_samples(<Q), delta_t_s(<d),
#   bucket_size(<I), requested_bins(<I)
_HEADER_STRUCT = struct.Struct("<8sHBBIQQQdII")
# 24-byte per-channel directory entry (multiple of 8):
#   channel_index(<I), point_count(<I), indices_offset(<Q), values_offset(<Q)
_CHAN_DIR_STRUCT = struct.Struct("<IIQQ")

_MODE_TO_BYTE: dict[WaveformSliceMode, int] = {"raw": 0, "pyramid": 1}
_BYTE_TO_MODE: dict[int, WaveformSliceMode] = {0: "raw", 1: "pyramid"}


def encode_waveform_frame(result: WaveformSliceResult) -> bytes:
    """Encode a WaveformSliceResult into a compact 8-byte-aligned little-endian binary frame."""
    ch_count = len(result.channels)
    header_size = _HEADER_STRUCT.size + ch_count * _CHAN_DIR_STRUCT.size

    # Pre-convert arrays to canonical little-endian buffers.
    ch_buffers: list[tuple[int, int, bytes, bytes]] = []
    total_payload = 0
    for ch in result.channels:
        idx_arr = np.ascontiguousarray(ch.sample_indices, dtype="<u8")
        val_arr = np.ascontiguousarray(ch.values, dtype="<f8")
        if idx_arr.ndim != 1 or val_arr.ndim != 1 or idx_arr.shape[0] != val_arr.shape[0]:
            raise PyramidError(
                "WIRE_ENCODE_MISMATCH",
                f"Channel {ch.channel_index} indices/values shape mismatch during frame encoding.",
                channel_indices=(ch.channel_index,),
            )
        idx_bytes = idx_arr.tobytes()
        val_bytes = val_arr.tobytes()
        ch_buffers.append((ch.channel_index, int(idx_arr.shape[0]), idx_bytes, val_bytes))
        total_payload += len(idx_bytes) + len(val_bytes)

    buf = bytearray(header_size + total_payload)
    _HEADER_STRUCT.pack_into(
        buf,
        0,
        WIRE_MAGIC,
        WIRE_VERSION,
        _MODE_TO_BYTE[result.mode],
        0,
        ch_count,
        result.start,
        result.stop,
        result.valid_samples,
        result.delta_t_s,
        result.bucket_size,
        result.requested_bins,
    )

    dir_pos = _HEADER_STRUCT.size
    data_pos = header_size
    for ch_index, pt_count, idx_bytes, val_bytes in ch_buffers:
        idx_off = data_pos
        val_off = data_pos + len(idx_bytes)
        _CHAN_DIR_STRUCT.pack_into(buf, dir_pos, ch_index, pt_count, idx_off, val_off)
        buf[idx_off:val_off] = idx_bytes
        buf[val_off : val_off + len(val_bytes)] = val_bytes
        dir_pos += _CHAN_DIR_STRUCT.size
        data_pos = val_off + len(val_bytes)

    return bytes(buf)


def decode_waveform_frame(
    payload: bytes | memoryview,
    *,
    signal_kind: SignalKind = "raw",
    signal_id: str = "",
    source_sha256: str = "",
) -> WaveformSliceResult:
    """Decode a compact little-endian waveform binary frame."""
    view = memoryview(payload)
    total_len = len(view)
    if total_len < _HEADER_STRUCT.size:
        raise PyramidError(
            "WIRE_FRAME_TRUNCATED",
            f"Binary waveform frame too short ({total_len} bytes).",
        )

    (
        magic,
        version,
        mode_byte,
        _flags,
        ch_count,
        start,
        stop,
        valid_samples,
        delta_t_s,
        bucket_size,
        requested_bins,
    ) = _HEADER_STRUCT.unpack_from(view, 0)

    if magic != WIRE_MAGIC:
        raise PyramidError(
            "WIRE_FRAME_BAD_MAGIC",
            f"Unexpected binary waveform frame magic: {magic!r}.",
        )
    if version != WIRE_VERSION:
        raise PyramidError(
            "WIRE_FRAME_UNSUPPORTED_VERSION",
            f"Unsupported binary waveform frame version: {version}.",
        )
    mode = _BYTE_TO_MODE.get(mode_byte)
    if mode is None:
        raise PyramidError(
            "WIRE_FRAME_INVALID_MODE",
            f"Unknown waveform slice mode byte: {mode_byte}.",
        )

    dir_end = _HEADER_STRUCT.size + ch_count * _CHAN_DIR_STRUCT.size
    if total_len < dir_end:
        raise PyramidError(
            "WIRE_FRAME_TRUNCATED",
            f"Binary waveform frame truncated inside channel directory ({total_len} < {dir_end}).",
        )

    channels: list[ChannelSliceData] = []
    claimed_spans: list[tuple[int, int]] = []
    dir_pos = _HEADER_STRUCT.size
    for _ in range(ch_count):
        ch_index, pt_count, idx_off, val_off = _CHAN_DIR_STRUCT.unpack_from(view, dir_pos)
        dir_pos += _CHAN_DIR_STRUCT.size
        byte_span = pt_count * 8
        if idx_off < dir_end or val_off < dir_end:
            raise PyramidError(
                "WIRE_FRAME_INVALID_OFFSET",
                f"Channel {ch_index} data offset overlaps frame header.",
            )
        if (idx_off % 8) != 0 or (val_off % 8) != 0:
            raise PyramidError(
                "WIRE_FRAME_UNALIGNED_OFFSET",
                f"Channel {ch_index} buffer offsets ({idx_off}, {val_off}) must be 8-byte aligned.",
                channel_indices=(ch_index,),
            )
        if idx_off + byte_span > total_len or val_off + byte_span > total_len:
            raise PyramidError(
                "WIRE_FRAME_TRUNCATED",
                f"Channel {ch_index} data extends past end of binary frame.",
            )
        if byte_span > 0:
            claimed_spans.append((idx_off, idx_off + byte_span))
            claimed_spans.append((val_off, val_off + byte_span))
        idx_arr = np.frombuffer(view[idx_off : idx_off + byte_span], dtype="<u8").copy()
        val_arr = np.frombuffer(view[val_off : val_off + byte_span], dtype="<f8").copy()
        idx_arr.setflags(write=False)
        val_arr.setflags(write=False)
        channels.append(
            ChannelSliceData(
                channel_index=ch_index,
                mode=mode,
                sample_indices=idx_arr,
                values=val_arr,
                bucket_size=bucket_size,
            )
        )

    if len(claimed_spans) > 1:
        claimed_spans.sort()
        for prev_span, cur_span in itertools.pairwise(claimed_spans):
            if cur_span[0] < prev_span[1]:
                raise PyramidError(
                    "WIRE_FRAME_OVERLAPPING_BUFFERS",
                    "Binary waveform frame contains overlapping channel buffer spans.",
                )

    sample_rate_hz = (1.0 / delta_t_s) if delta_t_s > 0 else 0.0
    return WaveformSliceResult(
        signal_kind=signal_kind,
        signal_id=signal_id,
        source_sha256=source_sha256,
        mode=mode,
        start=start,
        stop=stop,
        valid_samples=valid_samples,
        delta_t_s=delta_t_s,
        sample_rate_hz=sample_rate_hz,
        requested_bins=requested_bins,
        bucket_size=bucket_size,
        channels=tuple(channels),
    )


def build_wire_response_headers(result: WaveformSliceResult) -> dict[str, str]:
    """Build lightweight HTTP response metadata headers accompanying a binary waveform frame."""
    return {
        "X-RPC-Wire-Version": str(WIRE_VERSION),
        "X-RPC-Slice-Mode": result.mode,
        "X-RPC-Signal-Kind": result.signal_kind,
        "X-RPC-Signal-Id": result.signal_id,
        "X-RPC-Channel-Count": str(len(result.channels)),
        "X-RPC-Window-Start": str(result.start),
        "X-RPC-Window-Stop": str(result.stop),
        "X-RPC-Valid-Samples": str(result.valid_samples),
        "X-RPC-Bucket-Size": str(result.bucket_size),
        "X-RPC-Requested-Bins": str(result.requested_bins),
        "X-RPC-Delta-T": repr(result.delta_t_s),
    }


__all__ = [
    "WIRE_MAGIC",
    "WIRE_VERSION",
    "build_wire_response_headers",
    "decode_waveform_frame",
    "encode_waveform_frame",
]
