"""Multi-resolution Min/Max pyramid builder, cache, and binary wire frame codec."""

from __future__ import annotations

from rpc_native.pyramids.builder import (
    build_channel_level0,
    build_channel_pyramid_levels,
    downsample_pyramid_level,
    emit_ordered_points,
    planned_bucket_sizes,
    query_pyramid_buckets_for_window,
)
from rpc_native.pyramids.cache import PyramidCache
from rpc_native.pyramids.models import (
    DEFAULT_BASE_BUCKET_SIZE,
    DEFAULT_LEVEL_FACTOR,
    PYRAMID_ALGO_VERSION,
    PYRAMID_BUCKET_DTYPE,
    RAW_THRESHOLD_MULTIPLIER,
    ChannelSliceData,
    SignalKind,
    WaveformSliceMode,
    WaveformSliceResult,
)
from rpc_native.pyramids.wire import (
    WIRE_MAGIC,
    WIRE_VERSION,
    build_wire_response_headers,
    decode_waveform_frame,
    encode_waveform_frame,
)

__all__ = [
    "DEFAULT_BASE_BUCKET_SIZE",
    "DEFAULT_LEVEL_FACTOR",
    "PYRAMID_ALGO_VERSION",
    "PYRAMID_BUCKET_DTYPE",
    "RAW_THRESHOLD_MULTIPLIER",
    "WIRE_MAGIC",
    "WIRE_VERSION",
    "ChannelSliceData",
    "PyramidCache",
    "SignalKind",
    "WaveformSliceMode",
    "WaveformSliceResult",
    "build_channel_level0",
    "build_channel_pyramid_levels",
    "build_wire_response_headers",
    "decode_waveform_frame",
    "downsample_pyramid_level",
    "emit_ordered_points",
    "encode_waveform_frame",
    "planned_bucket_sizes",
    "query_pyramid_buckets_for_window",
]
