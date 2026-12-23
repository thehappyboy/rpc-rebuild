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
    compute_derived_eval_range,
    encode_derived_f64_le,
    read_derived_f64_le_slice,
    validate_road_segment,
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
    "compute_derived_eval_range",
    "encode_derived_f64_le",
    "read_derived_f64_le_slice",
    "validate_road_segment",
]
