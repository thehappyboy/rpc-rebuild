"""Frozen Pydantic v2 models for three-column ChannelMap, transforms, and validation."""

from __future__ import annotations

import math
import re
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rpc_native.models import Diagnostic

CHANNEL_MAP_SCHEMA_VERSION = "1.0"

ChannelSourceKind = Literal["direct", "computed"]
IdentificationRole = Literal["drive", "response", "monitor"]
TransformKind = Literal[
    "sign",
    "scale",
    "unit_conversion",
    "coordinate_transform",
    "calibration",
]
FullScaleSource = Literal["rig_profile", "encoding_full_scale", "user_override"]
ConfirmationStatus = Literal["unverified", "confirmed", "conflict"]

_LOGICAL_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PhysicalQuantity(BaseModel):
    """Column 2: Engineer-defined physical quantity and positive direction convention."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    location: str
    dimension: str
    coordinate_frame: str = "vehicle_sae"
    reference_end: str = "ground"
    moving_end: str | None = None
    positive_direction_def: str


class ChannelSourceRef(BaseModel):
    """Binding to a raw signal file channel or physical rig channel."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_id: str | None = None
    raw_index: int | None = None
    rig_channel_id: str | None = None
    raw_map: str = ""
    raw_desc: str = ""
    raw_units: str = ""

    @field_validator("raw_index")
    @classmethod
    def _validate_raw_index(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("raw_index must be >= 1 (1-based)")
        return value


class ChannelTransform(BaseModel):
    """Explicit transform step applied either at acquisition time or in this project."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: TransformKind
    factor: float = 1.0
    from_convention: str | None = None
    to_convention: str | None = None
    target_direction_satisfied: bool = False
    target_unit: str | None = None
    note: str = ""

    @field_validator("factor")
    @classmethod
    def _validate_finite_factor(cls, value: float) -> float:
        if not math.isfinite(value) or value == 0.0:
            raise ValueError("transform factor must be a finite non-zero float")
        return value


class OperatingLimits(BaseModel):
    """Operating limits stored independently from engineering FullScale."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lower: float | None = None
    upper: float | None = None
    unit: str = ""


class ChannelConfirmation(BaseModel):
    """Engineer confirmation record for a road-side or rig-side channel definition."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: ConfirmationStatus = "unverified"
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    evidence_note: str = ""


class SideChannelSpec(BaseModel):
    """Column 1 (road_side) or Column 3 (rig_side) independent channel specification."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_channel_ref: ChannelSourceRef | None = None
    location: str | None = None
    reference_end: str | None = None
    moving_end: str | None = None
    acquired_transforms: tuple[ChannelTransform, ...] = ()
    project_transforms: tuple[ChannelTransform, ...] = ()
    effective_unit: str = ""
    full_scale: float | None = None
    full_scale_source: FullScaleSource | None = None
    operating_limits: OperatingLimits | None = None
    confirmation: ChannelConfirmation = Field(default_factory=ChannelConfirmation)

    @field_validator("full_scale")
    @classmethod
    def _validate_full_scale(cls, value: float | None) -> float | None:
        if value is not None and (not math.isfinite(value) or value <= 0.0):
            raise ValueError("full_scale must be a finite positive float")
        return value


class LogicalChannel(BaseModel):
    """Stable logical channel separating source_kind and identification_role (ADR-0009)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    logical_id: str
    display_name: str = ""
    source_kind: ChannelSourceKind
    identification_role: IdentificationRole
    isolated_monitor: bool = False
    physical_quantity: PhysicalQuantity
    road_side: SideChannelSpec | None = None
    rig_side: SideChannelSpec | None = None
    expression: str | None = None

    @field_validator("logical_id")
    @classmethod
    def _validate_logical_id(cls, value: str) -> str:
        if not _LOGICAL_ID_RE.match(value):
            raise ValueError(
                f"logical_id must be a valid ASCII identifier matching [A-Za-z_][A-Za-z0-9_]*: "
                f"{value!r}"
            )
        return value

    @model_validator(mode="after")
    def _validate_source_kind_fields(self) -> LogicalChannel:
        if self.source_kind == "computed" and (
            self.expression is None or not self.expression.strip()
        ):
            raise ValueError("computed channel requires a non-empty expression")
        if self.source_kind == "direct" and self.expression is not None:
            raise ValueError("direct channel must not define a computed expression")
        if self.isolated_monitor and self.identification_role != "monitor":
            raise ValueError(
                "isolated_monitor=True is only valid when identification_role='monitor'"
            )
        return self


class ChannelMap(BaseModel):
    """Immutable versioned three-column ChannelMap (profiles/channel_maps/<id>.json)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = CHANNEL_MAP_SCHEMA_VERSION
    id: str
    kind: Literal["channel_map"] = "channel_map"
    name: str
    created_at: str
    created_by: str
    immutable: Literal[True] = True
    parent_id: str | None = None
    channels: tuple[LogicalChannel, ...] = ()

    @model_validator(mode="after")
    def _validate_unique_logical_ids(self) -> ChannelMap:
        seen: set[str] = set()
        for ch in self.channels:
            if ch.logical_id in seen:
                raise ValueError(f"Duplicate logical_id in ChannelMap: {ch.logical_id!r}")
            seen.add(ch.logical_id)
        return self

    def channel_by_id(self, logical_id: str) -> LogicalChannel | None:
        for ch in self.channels:
            if ch.logical_id == logical_id:
                return ch
        return None

    def to_summary(self) -> ChannelMapSummary:
        """Build a compact ChannelMapSummary with role and computed channel counts."""
        return ChannelMapSummary(
            id=self.id,
            parent_id=self.parent_id,
            name=self.name,
            channel_count=len(self.channels),
            drive_count=sum(1 for ch in self.channels if ch.identification_role == "drive"),
            response_count=sum(1 for ch in self.channels if ch.identification_role == "response"),
            monitor_count=sum(1 for ch in self.channels if ch.identification_role == "monitor"),
            computed_count=sum(1 for ch in self.channels if ch.source_kind == "computed"),
            created_at=self.created_at,
            created_by=self.created_by,
        )


class ChannelMapSummary(BaseModel):
    """Compact indexed summary returned when listing ChannelMap versions."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    parent_id: str | None
    name: str
    channel_count: int
    drive_count: int
    response_count: int
    monitor_count: int
    computed_count: int
    created_at: str
    created_by: str


class IdentificationAxes(BaseModel):
    """Ordered forward-identification axes and transitive dependencies (C01)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    drive_ids: tuple[str, ...]
    response_ids: tuple[str, ...]
    monitor_ids: tuple[str, ...]
    identification_dependencies: dict[str, tuple[str, ...]] = Field(default_factory=dict)


class UnitAnalysis(BaseModel):
    """Structured analysis of a raw unit string preserving original text verbatim."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_units: str
    base_unit: str
    embedded_direction: str | None = None
    canonical_unit: str | None = None
    dimension: str | None = None
    is_voltage: bool = False


class ChannelMapValidationReport(BaseModel):
    """Structured validation outcome for a ChannelMap."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    channel_map_id: str
    ok: bool
    blocked: bool
    engineering_evaluation_blocked: bool
    raw_voltage_inspectable_channels: tuple[str, ...] = ()
    axes: IdentificationAxes
    diagnostics: tuple[Diagnostic, ...] = ()


class ComputedEvaluationResult(BaseModel):
    """Result of evaluating all computed channels in a ChannelMap."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    values: dict[str, NDArray[np.float64]] = Field(default_factory=dict)
    blocked_channels: tuple[str, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


__all__ = [
    "CHANNEL_MAP_SCHEMA_VERSION",
    "ChannelConfirmation",
    "ChannelMap",
    "ChannelMapSummary",
    "ChannelMapValidationReport",
    "ChannelSourceKind",
    "ChannelSourceRef",
    "ChannelTransform",
    "ComputedEvaluationResult",
    "ConfirmationStatus",
    "FullScaleSource",
    "IdentificationAxes",
    "IdentificationRole",
    "LogicalChannel",
    "OperatingLimits",
    "PhysicalQuantity",
    "SideChannelSpec",
    "TransformKind",
    "UnitAnalysis",
]
