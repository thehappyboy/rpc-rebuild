"""Frozen Pydantic v2 models for RoadSegment definitions and derived signal manifests."""

from __future__ import annotations

from typing import Final, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, model_validator

from rpc_native.errors import RoadSegmentError
from rpc_native.models import RawChannelHeader

DERIVED_DATA_FORMAT: Final = "native_f64_le_channel_major"
DERIVED_DTYPE: Final = "<f8"
DERIVED_LAYOUT: Final = "channel_contiguous"
DERIVED_SCHEMA_VERSION: Final = "1.0"


class SampleRange(BaseModel):
    """Half-open sample interval [start, stop) with strict non-negative ordering."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: int
    stop: int

    @model_validator(mode="after")
    def _validate_bounds(self) -> SampleRange:
        if self.start < 0 or self.stop <= self.start:
            raise RoadSegmentError(
                "INVALID_SEGMENT_RANGE",
                f"SampleRange must satisfy 0 <= start < stop, got [{self.start}, {self.stop}).",
                evidence={"start": self.start, "stop": self.stop},
            )
        return self

    @property
    def length(self) -> int:
        return self.stop - self.start


class SegmentSpan(BaseModel):
    """One ordered span within a RoadSegment, separating eval and padded fetch ranges."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_signal_id: str
    eval_range: SampleRange
    fetch_range: SampleRange

    @model_validator(mode="after")
    def _validate_span(self) -> SegmentSpan:
        if not self.source_signal_id or not self.source_signal_id.strip():
            raise RoadSegmentError(
                "INVALID_SOURCE_SIGNAL_ID",
                "SegmentSpan source_signal_id must be non-empty.",
            )
        if (
            self.eval_range.start < self.fetch_range.start
            or self.eval_range.stop > self.fetch_range.stop
        ):
            raise RoadSegmentError(
                "INVALID_SEGMENT_RANGE",
                (
                    f"eval_range [{self.eval_range.start}, {self.eval_range.stop}) must lie "
                    f"within fetch_range [{self.fetch_range.start}, {self.fetch_range.stop})."
                ),
                evidence={
                    "source_signal_id": self.source_signal_id,
                    "eval_start": self.eval_range.start,
                    "eval_stop": self.eval_range.stop,
                    "fetch_start": self.fetch_range.start,
                    "fetch_stop": self.fetch_range.stop,
                },
            )
        return self

    @classmethod
    def from_bounds(
        cls,
        *,
        source_signal_id: str,
        eval_start: int,
        eval_stop: int,
        fetch_start: int | None = None,
        fetch_stop: int | None = None,
    ) -> SegmentSpan:
        """Construct a SegmentSpan from explicit sample bounds (defaulting fetch to eval)."""
        f_start = eval_start if fetch_start is None else fetch_start
        f_stop = eval_stop if fetch_stop is None else fetch_stop
        return cls(
            source_signal_id=source_signal_id,
            eval_range=SampleRange(start=eval_start, stop=eval_stop),
            fetch_range=SampleRange(start=f_start, stop=f_stop),
        )

    @property
    def eval_start(self) -> int:
        return self.eval_range.start

    @property
    def eval_stop(self) -> int:
        return self.eval_range.stop

    @property
    def fetch_start(self) -> int:
        return self.fetch_range.start

    @property
    def fetch_stop(self) -> int:
        return self.fetch_range.stop

    @property
    def lead_transition_samples(self) -> int:
        return self.eval_range.start - self.fetch_range.start

    @property
    def tail_transition_samples(self) -> int:
        return self.fetch_range.stop - self.eval_range.stop

    @property
    def eval_samples(self) -> int:
        return self.eval_range.length

    @property
    def total_samples(self) -> int:
        return self.fetch_range.length


class ClockContinuityEvidence(BaseModel):
    """Explicit clock-continuity proof required before splicing across multiple raw recordings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_type: str
    reference_note: str
    verified: bool = False
    verified_by: str | None = None


class RoadSegment(BaseModel):
    """Road segment specification over ordered spans[] (extensible to multi-volume records)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    road_case: str
    spans: tuple[SegmentSpan, ...]
    clock_continuity: ClockContinuityEvidence | None = None
    notes: str = ""

    @model_validator(mode="after")
    def _validate_segment(self) -> RoadSegment:
        if not self.name or not self.name.strip():
            raise RoadSegmentError(
                "INVALID_SEGMENT_NAME",
                "RoadSegment name must be non-empty.",
            )
        if not self.road_case or not self.road_case.strip():
            raise RoadSegmentError(
                "INVALID_ROAD_CASE",
                "RoadSegment road_case must be non-empty.",
            )
        if not self.spans:
            raise RoadSegmentError(
                "EMPTY_SEGMENT_SPANS",
                "RoadSegment spans must contain at least one SegmentSpan.",
            )
        return self


class DerivedSpanLineage(BaseModel):
    """Immutable provenance record for one source span baked into a derived signal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_signal_id: str
    source_sha256: str
    source_original_filename: str
    source_valid_samples: int
    eval_range: SampleRange
    fetch_range: SampleRange
    derived_offset_start: int
    derived_offset_stop: int


class DerivedSignalManifest(BaseModel):
    """Immutable manifest for a derived native float64 signal under signals/derived/<id>/."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = DERIVED_SCHEMA_VERSION
    id: str
    kind: Literal["derived_signal"] = "derived_signal"
    created_at: str
    created_by: str
    immutable: Literal[True] = True
    parent_id: str | None = None

    derivation_kind: Literal["road_segment_slice"] = "road_segment_slice"
    segment_name: str
    road_case: str
    notes: str = ""
    spans: tuple[DerivedSpanLineage, ...]
    clock_continuity: ClockContinuityEvidence | None = None
    processing_chain: tuple[str, ...] = ("road_segment_slice",)

    data_relpath: str
    data_format: Literal["native_f64_le_channel_major"] = DERIVED_DATA_FORMAT
    dtype: Literal["<f8"] = DERIVED_DTYPE
    layout: Literal["channel_contiguous"] = DERIVED_LAYOUT
    sha256: str
    byte_size: int
    mtime_ns: int

    delta_t_s: float
    sample_rate_hz: float
    channel_count: int
    total_samples: int
    eval_range: SampleRange
    lead_transition_samples: int
    tail_transition_samples: int
    channels: tuple[RawChannelHeader, ...]

    def to_summary(self, *, suspected_external_change: bool = False) -> DerivedSignalSummary:
        """Build a compact indexed summary from this committed manifest."""
        return DerivedSignalSummary(
            id=self.id,
            parent_id=self.parent_id,
            derivation_kind=self.derivation_kind,
            segment_name=self.segment_name,
            road_case=self.road_case,
            source_signal_ids=tuple(dict.fromkeys(s.source_signal_id for s in self.spans)),
            data_relpath=self.data_relpath,
            sha256=self.sha256,
            byte_size=self.byte_size,
            mtime_ns=self.mtime_ns,
            channel_count=self.channel_count,
            total_samples=self.total_samples,
            eval_start=self.eval_range.start,
            eval_stop=self.eval_range.stop,
            lead_transition_samples=self.lead_transition_samples,
            tail_transition_samples=self.tail_transition_samples,
            sample_rate_hz=self.sample_rate_hz,
            created_at=self.created_at,
            created_by=self.created_by,
            suspected_external_change=suspected_external_change,
        )


class DerivedSignalSummary(BaseModel):
    """Compact indexed summary returned when listing derived signals."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    parent_id: str | None
    derivation_kind: str
    segment_name: str
    road_case: str
    source_signal_ids: tuple[str, ...]
    data_relpath: str
    sha256: str
    byte_size: int
    mtime_ns: int
    channel_count: int
    total_samples: int
    eval_start: int
    eval_stop: int
    lead_transition_samples: int
    tail_transition_samples: int
    sample_rate_hz: float
    created_at: str
    created_by: str
    suspected_external_change: bool = False


class DerivedSignalSlice(BaseModel):
    """Immutable on-demand window slice read from a derived native float64 binary file."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    signal_id: str
    segment_name: str
    road_case: str
    start: int
    stop: int
    total_samples: int
    eval_range: SampleRange
    delta_t_s: float
    channels: tuple[RawChannelHeader, ...]
    data: NDArray[np.float64] = Field(...)


__all__ = [
    "DERIVED_DATA_FORMAT",
    "DERIVED_DTYPE",
    "DERIVED_LAYOUT",
    "DERIVED_SCHEMA_VERSION",
    "ClockContinuityEvidence",
    "DerivedSignalManifest",
    "DerivedSignalSlice",
    "DerivedSignalSummary",
    "DerivedSpanLineage",
    "RoadSegment",
    "SampleRange",
    "SegmentSpan",
]
