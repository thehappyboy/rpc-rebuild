"""Frozen Pydantic v2 models for the four-level readiness evaluator."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rpc_native.errors import EvidenceScalar
from rpc_native.models import DiagnosticSeverity

ReadinessLevel = Literal["decodable", "inspectable", "model_ready", "drive_ready"]
ReadinessStatus = Literal["OK", "WARN", "BLOCKED"]


class ReadinessDiagnostic(BaseModel):
    """Structured diagnostic with affected readiness levels and clear unblock guidance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    severity: DiagnosticSeverity
    affected_levels: tuple[ReadinessLevel, ...] = ()
    channel_indices: tuple[int, ...] = ()
    logical_ids: tuple[str, ...] = ()
    signal_id: str | None = None
    message: str
    evidence: dict[str, EvidenceScalar] = Field(default_factory=dict)
    unblock_action: str = ""


class ReadinessMatrix(BaseModel):
    """Independent four-level readiness gate verdicts (M0 contract §2.1)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decodable: ReadinessStatus
    inspectable: ReadinessStatus
    model_ready: ReadinessStatus
    drive_ready: ReadinessStatus


class ReadinessReport(BaseModel):
    """Auditable four-level readiness report for a signal or drive/response pair."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: str
    drive_signal_id: str | None = None
    response_signal_id: str | None = None
    channel_map_id: str | None = None
    control_objective_id: str | None = None
    levels: ReadinessMatrix
    diagnostics: tuple[ReadinessDiagnostic, ...] = ()


__all__ = [
    "ReadinessDiagnostic",
    "ReadinessLevel",
    "ReadinessMatrix",
    "ReadinessReport",
    "ReadinessStatus",
]
