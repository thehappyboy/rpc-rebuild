"""Frozen Pydantic v2 domain models for raw time-history inspection and slicing."""

from __future__ import annotations

from typing import Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from rpc_native.errors import EvidenceScalar

Rpc3Format = Literal["BINARY_IEEE_LITTLE_END", "BINARY"]
Rpc3DataType = Literal["SHORT_INTEGER", "FLOATING_POINT"]
DiagnosticSeverity = Literal["info", "warn", "block"]
SourceMode = Literal["managed_copy", "external_ref"]


class Diagnostic(BaseModel):
    """Structured diagnostic emitted during decoding or inspection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: DiagnosticSeverity
    channel_indices: tuple[int, ...] = ()
    message: str
    evidence: dict[str, EvidenceScalar] = Field(default_factory=dict)


class RawChannelHeader(BaseModel):
    """Immutable per-channel header metadata (1-based raw_index)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_index: int
    raw_map: str
    raw_desc: str
    raw_units: str
    scale: float
    encoding_full_scale: float | None
    raw_lower_limit: float | None
    raw_upper_limit: float | None
    unit_parse_note: str | None = None


class RawSignalManifest(BaseModel):
    """Immutable manifest for a decoded raw time-history file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_name: str = "rpc3"
    source_mode: SourceMode | None = None
    source_relpath: str | None = None
    original_filename: str
    sha256: str
    byte_size: int
    mtime_ns: int
    format: Rpc3Format
    data_type: Rpc3DataType
    time_type: str
    delta_t_raw: str
    delta_t_s: float
    sample_rate_hz: float
    frames_raw: str
    frames_completed: int
    frames_planned: int
    pts_per_frame: int
    pts_per_group: int
    valid_samples: int
    tail_pad_samples: int
    repeats: int
    partitions: int
    half_frames: int
    int_full_scale: int | None
    channels: tuple[RawChannelHeader, ...]
    raw_header_snapshot: dict[str, str]
    diagnostics: tuple[Diagnostic, ...] = ()


class TimeHistoryData(BaseModel):
    """Immutable decode result pairing manifest with optional read-only sample matrix."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    manifest: RawSignalManifest
    data: NDArray[np.float64] | None = None


class TimeHistorySlice(BaseModel):
    """Immutable sample-window slice without full-file hashing."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    format_name: str
    start: int
    stop: int
    valid_samples: int
    delta_t_s: float
    channels: tuple[RawChannelHeader, ...]
    data: NDArray[np.float64]
    diagnostics: tuple[Diagnostic, ...] = ()


class ChannelStats(BaseModel):
    """Basic per-channel summary computed strictly over valid samples."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_index: int
    valid_samples: int
    mean: float | None
    rms: float | None
    min_value: float | None
    max_value: float | None


class InspectReport(BaseModel):
    """Complete CLI inspection payload (manifest + valid-sample statistics)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    manifest: RawSignalManifest
    channel_stats: tuple[ChannelStats, ...]


__all__ = [
    "ChannelStats",
    "Diagnostic",
    "DiagnosticSeverity",
    "InspectReport",
    "RawChannelHeader",
    "RawSignalManifest",
    "Rpc3DataType",
    "Rpc3Format",
    "SourceMode",
    "TimeHistoryData",
    "TimeHistorySlice",
]
