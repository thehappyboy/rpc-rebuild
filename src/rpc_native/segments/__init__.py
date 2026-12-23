"""Road segment models, validation, and derived native float64 slicing."""

from __future__ import annotations

from rpc_native.segments.models import (
    DERIVED_DATA_FORMAT,
    DERIVED_DTYPE,
    DERIVED_LAYOUT,
    DERIVED_SCHEMA_VERSION,
    ClockContinuityEvidence,
    DerivedSignalManifest,
    DerivedSignalSlice,
    DerivedSignalSummary,
    DerivedSpanLineage,
    RoadSegment,
    SampleRange,
    SegmentSpan,
)
from rpc_native.segments.slicer import (
    read_derived_f64_le_slice,
    validate_road_segment,
    write_derived_f64_le_atomic,
)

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
    "read_derived_f64_le_slice",
    "validate_road_segment",
    "write_derived_f64_le_atomic",
]
