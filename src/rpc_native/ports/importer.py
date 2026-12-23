"""Pluggable TimeHistoryImporter port protocol and importer registry."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from rpc_native.errors import RpcNativeError
from rpc_native.models import TimeHistoryData, TimeHistorySlice


@runtime_checkable
class TimeHistoryImporter(Protocol):
    """Port protocol decoupling core storage and CLI from file format decoders."""

    @property
    def format_name(self) -> str: ...

    def can_import(self, path: Path | str) -> bool: ...

    def read_time_history(
        self,
        path: Path | str,
        *,
        load_data: bool = True,
    ) -> TimeHistoryData: ...

    def slice_time_history(
        self,
        path: Path | str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice: ...


class ImporterRegistry:
    """Registry routing files to pluggable TimeHistoryImporter implementations."""

    def __init__(self) -> None:
        self._importers: dict[str, TimeHistoryImporter] = {}

    def register(self, importer: TimeHistoryImporter, *, replace: bool = False) -> None:
        name = importer.format_name
        if not replace and name in self._importers:
            raise RpcNativeError(
                "DUPLICATE_IMPORTER",
                f"Importer already registered for format {name!r}",
                evidence={"format_name": name},
            )
        self._importers[name] = importer

    def list_formats(self) -> tuple[str, ...]:
        return tuple(self._importers.keys())

    def get(self, format_name: str) -> TimeHistoryImporter:
        try:
            return self._importers[format_name]
        except KeyError as exc:
            raise RpcNativeError(
                "UNKNOWN_IMPORTER",
                f"No importer registered for format {format_name!r}",
                evidence={"format_name": format_name},
            ) from exc

    def resolve(self, path: Path | str) -> TimeHistoryImporter:
        candidate = Path(path)
        for importer in self._importers.values():
            if importer.can_import(candidate):
                return importer
        raise RpcNativeError(
            "NO_MATCHING_IMPORTER",
            f"No registered importer recognized file content: {candidate.name}",
            evidence={"filename": candidate.name},
        )

    def read_time_history(
        self,
        path: Path | str,
        *,
        load_data: bool = True,
    ) -> TimeHistoryData:
        importer = self.resolve(path)
        return importer.read_time_history(path, load_data=load_data)

    def slice_time_history(
        self,
        path: Path | str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice:
        importer = self.resolve(path)
        return importer.slice_time_history(path, start, stop)


def create_default_registry() -> ImporterRegistry:
    """Create an ImporterRegistry pre-populated with the built-in RPC III importer."""
    from rpc_native.io.rpc3 import Rpc3TimeHistoryImporter

    registry = ImporterRegistry()
    registry.register(Rpc3TimeHistoryImporter())
    return registry


__all__ = [
    "ImporterRegistry",
    "TimeHistoryImporter",
    "create_default_registry",
]
