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


__all__ = ["EvidenceScalar", "Rpc3DecodeError", "RpcNativeError"]
