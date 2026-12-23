"""Structured domain errors for rpc_native."""

from __future__ import annotations

from collections.abc import Mapping

type EvidenceScalar = str | int | float | bool | None


class RpcNativeError(Exception):
    """Base structured error with machine-readable code and diagnostic evidence."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        evidence: Mapping[str, EvidenceScalar] | None = None,
        channel_indices: tuple[int, ...] = (),
    ) -> None:
        super().__init__(f"[{code}] {message}")
        self.code: str = code
        self.message: str = message
        self.evidence: dict[str, EvidenceScalar] = dict(evidence) if evidence else {}
        self.channel_indices: tuple[int, ...] = channel_indices

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "channel_indices": list(self.channel_indices),
            "evidence": dict(self.evidence),
        }


class Rpc3DecodeError(RpcNativeError):
    """Structured error raised when an RPC III file violates format or slicing rules."""


class ProjectStoreError(RpcNativeError):
    """Structured error raised for portable project storage operations."""


class ProjectLockError(ProjectStoreError):
    """Structured error raised when single-writer lock prevents a write operation."""


class ProjectIntegrityError(ProjectStoreError):
    """Structured error raised when hash or manifest integrity checks fail."""


class ChannelMapError(RpcNativeError):
    """Structured error raised for invalid channel map definitions or operations."""


class ComputedExpressionError(ChannelMapError):
    """Structured error raised when a computed channel expression violates AST or runtime rules."""


class RoadSegmentError(RpcNativeError):
    """Structured error raised when road segment definitions or slicing violate domain rules."""


class PyramidError(RpcNativeError):
    """Structured error raised when pyramid building, caching, or waveform slicing fails."""


class ServerConfigError(RpcNativeError):
    """Structured error raised when loopback server configuration violates security guardrails."""


__all__ = [
    "ChannelMapError",
    "ComputedExpressionError",
    "EvidenceScalar",
    "ProjectIntegrityError",
    "ProjectLockError",
    "ProjectStoreError",
    "PyramidError",
    "RoadSegmentError",
    "Rpc3DecodeError",
    "RpcNativeError",
    "ServerConfigError",
]
