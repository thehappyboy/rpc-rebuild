"""TDD Slice 1: TimeHistoryImporter port protocol, binary sniffing, and registry."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from conftest import make_synthetic_rpc3
from rpc_native.errors import RpcNativeError
from rpc_native.models import (
    RawChannelHeader,
    RawSignalManifest,
    TimeHistoryData,
    TimeHistorySlice,
)
from rpc_native.ports import (
    ImporterRegistry,
    TimeHistoryImporter,
    create_default_registry,
)


class _DummyCsvImporter:
    """Minimal plug-in importer verifying callers need zero changes for new formats."""

    @property
    def format_name(self) -> str:
        return "dummy_csv"

    def can_import(self, path: Path | str) -> bool:
        p = Path(path)
        if not p.is_file():
            return False
        return p.read_bytes().startswith(b"DUMMY_CSV,")

    def read_time_history(
        self,
        path: Path | str,
        *,
        load_data: bool = True,
    ) -> TimeHistoryData:
        p = Path(path)
        manifest = RawSignalManifest(
            format_name=self.format_name,
            original_filename=p.name,
            sha256="0" * 64,
            byte_size=p.stat().st_size,
            mtime_ns=p.stat().st_mtime_ns,
            format="BINARY",
            data_type="FLOATING_POINT",
            time_type="RESPONSE",
            delta_t_raw="0.01",
            delta_t_s=0.01,
            sample_rate_hz=100.0,
            frames_raw="1",
            frames_completed=1,
            frames_planned=1,
            pts_per_frame=2,
            pts_per_group=2,
            valid_samples=2,
            tail_pad_samples=0,
            repeats=0,
            partitions=1,
            half_frames=0,
            int_full_scale=None,
            channels=(
                RawChannelHeader(
                    raw_index=1,
                    raw_map="1",
                    raw_desc="Dummy",
                    raw_units="mm",
                    scale=1.0,
                    encoding_full_scale=None,
                    raw_lower_limit=None,
                    raw_upper_limit=None,
                ),
            ),
            raw_header_snapshot={},
        )
        data: np.ndarray | None = None
        if load_data:
            data = np.array([[1.0, 2.0]], dtype=np.float64)
            data.flags.writeable = False
        return TimeHistoryData(manifest=manifest, data=data)

    def slice_time_history(
        self,
        path: Path | str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice:
        full = self.read_time_history(path, load_data=True)
        assert full.data is not None
        sub = np.ascontiguousarray(full.data[:, start:stop])
        sub.flags.writeable = False
        return TimeHistorySlice(
            format_name=self.format_name,
            start=start,
            stop=stop,
            valid_samples=full.manifest.valid_samples,
            delta_t_s=full.manifest.delta_t_s,
            channels=full.manifest.channels,
            data=sub,
            diagnostics=(),
        )


def test_default_registry_registers_rpc3_importer() -> None:
    registry = create_default_registry()
    assert registry.list_formats() == ("rpc3",)
    importer = registry.get("rpc3")
    assert isinstance(importer, TimeHistoryImporter)
    assert importer.format_name == "rpc3"


def test_rpc3_can_import_sniffs_binary_header_not_extension(tmp_path: Path) -> None:
    registry = create_default_registry()
    rpc3 = registry.get("rpc3")

    # Valid RPC III content stored under non-standard extension MUST match.
    renamed = make_synthetic_rpc3(tmp_path, filename="signal_without_tim_ext.dat")
    assert rpc3.can_import(renamed) is True
    assert registry.resolve(renamed).format_name == "rpc3"

    # Non-RPC content with .tim extension MUST NOT match.
    fake_tim = tmp_path / "not_really_rpc.tim"
    fake_tim.write_text("col1,col2\n1.0,2.0\n", encoding="utf-8")
    assert rpc3.can_import(fake_tim) is False

    # Short binary file (<512B) MUST NOT match.
    short_bin = tmp_path / "tiny.tim"
    short_bin.write_bytes(b"FORMAT\x00" + b"\x00" * 30)
    assert rpc3.can_import(short_bin) is False

    # Non-existent path and directory MUST NOT match.
    assert rpc3.can_import(tmp_path / "missing.tim") is False
    assert rpc3.can_import(tmp_path) is False


def test_registry_extensible_for_new_format_without_caller_changes(tmp_path: Path) -> None:
    registry = create_default_registry()
    dummy = _DummyCsvImporter()
    assert isinstance(dummy, TimeHistoryImporter)
    registry.register(dummy)

    assert registry.list_formats() == ("rpc3", "dummy_csv")

    csv_file = tmp_path / "custom.any"
    csv_file.write_bytes(b"DUMMY_CSV,1,2\n")

    resolved = registry.resolve(csv_file)
    assert resolved.format_name == "dummy_csv"

    result = registry.read_time_history(csv_file)
    assert result.manifest.format_name == "dummy_csv"
    assert result.data is not None
    assert result.data.flags.writeable is False
    assert np.array_equal(result.data, np.array([[1.0, 2.0]]))

    sliced = registry.slice_time_history(csv_file, 1, 2)
    assert np.array_equal(sliced.data, np.array([[2.0]]))


def test_registry_raises_structured_errors_on_unknown_and_duplicate(tmp_path: Path) -> None:
    registry = ImporterRegistry()
    unknown_file = tmp_path / "unknown.bin"
    unknown_file.write_bytes(b"random-bytes")

    with pytest.raises(RpcNativeError) as exc_info:
        registry.resolve(unknown_file)
    assert exc_info.value.code == "NO_MATCHING_IMPORTER"

    with pytest.raises(RpcNativeError) as exc_info:
        registry.get("nonexistent")
    assert exc_info.value.code == "UNKNOWN_IMPORTER"

    registry.register(_DummyCsvImporter())
    with pytest.raises(RpcNativeError) as exc_info:
        registry.register(_DummyCsvImporter())
    assert exc_info.value.code == "DUPLICATE_IMPORTER"
