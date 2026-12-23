"""Data models and binary layout constants for Min/Max pyramids and waveform slices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray

PYRAMID_ALGO_VERSION = "minmax-v1"
DEFAULT_BASE_BUCKET_SIZE = 64
DEFAULT_LEVEL_FACTOR = 4
RAW_THRESHOLD_MULTIPLIER = 2

PYRAMID_BUCKET_DTYPE = np.dtype(
    [
        ("min_val", "<f8"),
        ("max_val", "<f8"),
        ("min_idx", "<u8"),
        ("max_idx", "<u8"),
    ]
)

WaveformSliceMode = Literal["raw", "pyramid"]
SignalKind = Literal["raw", "derived"]


@dataclass(frozen=True)
class ChannelSliceData:
    """Single-channel waveform slice ordered by ascending original sample index."""

    channel_index: int
    mode: WaveformSliceMode
    sample_indices: NDArray[np.uint64]
    values: NDArray[np.float64]
    bucket_size: int


@dataclass(frozen=True)
class WaveformSliceResult:
    """Multi-channel waveform slice returned by PyramidCache or decoded from wire bytes."""

    signal_kind: SignalKind
    signal_id: str
    source_sha256: str
    mode: WaveformSliceMode
    start: int
    stop: int
    valid_samples: int
    delta_t_s: float
    sample_rate_hz: float
    requested_bins: int
    bucket_size: int
    channels: tuple[ChannelSliceData, ...]


__all__ = [
    "DEFAULT_BASE_BUCKET_SIZE",
    "DEFAULT_LEVEL_FACTOR",
    "PYRAMID_ALGO_VERSION",
    "PYRAMID_BUCKET_DTYPE",
    "RAW_THRESHOLD_MULTIPLIER",
    "ChannelSliceData",
    "SignalKind",
    "WaveformSliceMode",
    "WaveformSliceResult",
]
