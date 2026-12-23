"""Real-case regression tests for RoadSegment multi-segment slicing (Ticket 05).

Skips cleanly when neither RPC_NATIVE_REFERENCE_DIR nor REPO_ROOT/reference exists.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

from rpc_native.errors import RoadSegmentError
from rpc_native.ports import create_default_registry
from rpc_native.project import INDEX_FILENAME, ProjectStore
from rpc_native.project.atomic import make_writable_if_exists, sha256_file
from rpc_native.segments import RoadSegment, SampleRange, SegmentSpan

_CASE_ROOT = Path("RPC Technology/1_Tools/8_Case Signals")


def test_real_case5_rear_brk_multi_segment_exact_pointwise_and_no_tail_pad(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    drv_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    assert drv_path.is_file()
    orig_sha = sha256_file(drv_path)

    # Independent reference decode directly from read-only source
    registry = create_default_registry()
    decoded = registry.read_time_history(drv_path, load_data=True)
    assert decoded.data is not None
    assert decoded.manifest.valid_samples == 82944
    assert decoded.manifest.tail_pad_samples == 1024
    assert decoded.data.shape == (8, 82944)

    proj_dir = tmp_path / "rear_brk_proj"
    with ProjectStore.init_project(proj_dir, name="RearBrkSegments") as store:
        raw = store.import_raw_signal(drv_path, source_mode="managed_copy")

        # Segment 1: early brake event with leading/trailing transition buffers
        seg_1 = RoadSegment(
            name="rear_brk_event_1",
            road_case="brake_low_mu",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=10_000,
                    eval_stop=25_000,
                    fetch_start=9_500,
                    fetch_stop=25_500,
                ),
            ),
        )
        # Segment 2: ends right on valid_samples boundary (82,944), strictly excluding 1024 tail pad
        seg_2 = RoadSegment(
            name="rear_brk_event_2",
            road_case="brake_high_mu",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=70_000,
                    eval_stop=82_000,
                    fetch_start=69_000,
                    fetch_stop=82_944,
                ),
            ),
        )
        d1 = store.create_road_segment_slice(seg_1)
        d2 = store.create_road_segment_slice(seg_2)

        # Attempting to cross into 1024-sample odd-frame tail padding must be rejected
        seg_pad = RoadSegment(
            name="into_tail_pad",
            road_case="illegal",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=80_000,
                    eval_stop=82_944,
                    fetch_start=79_500,
                    fetch_stop=82_945,
                ),
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_pad:
            store.create_road_segment_slice(seg_pad)
        assert exc_pad.value.code == "SEGMENT_OUT_OF_VALID_RANGE"

        # Exact pointwise equality across all 8 channels
        sl1 = store.read_derived_signal_slice(d1.id, 0, d1.total_samples, verify_hash=True)
        assert sl1.eval_range == SampleRange(start=500, stop=15_500)
        assert np.array_equal(sl1.data, decoded.data[:, 9_500:25_500])

        sl2 = store.read_derived_signal_slice(d2.id, 0, d2.total_samples, verify_hash=True)
        assert sl2.eval_range == SampleRange(start=1_000, stop=13_000)
        assert np.array_equal(sl2.data, decoded.data[:, 69_000:82_944])

        # Window sub-slice inside eval region matches exact raw samples
        eval_sub = store.read_derived_signal_slice(d1.id, 500, 15_500)
        assert np.array_equal(eval_sub.data, decoded.data[:, 10_000:25_000])

        assert store.verify_integrity().ok is True

    # Relocate & delete sqlite -> rebuild & verify intact
    moved_dir = tmp_path / "relocated" / "rear_brk_proj"
    shutil.copytree(proj_dir, moved_dir)
    (moved_dir / INDEX_FILENAME).unlink()

    with ProjectStore.open(moved_dir) as moved:
        assert moved.recovery_report.index_rebuilt is True
        assert moved.verify_integrity().ok is True
        sl1_moved = moved.read_derived_signal_slice(d1.id, 0, 1000, verify_hash=True)
        assert np.array_equal(sl1_moved.data, decoded.data[:, 9_500:10_500])

        # 1-byte tamper of derived data.bin in relocated copy triggers SOURCE_HASH_MISMATCH
        d1_bin = moved.root / Path(*d1.data_relpath.split("/"))
        make_writable_if_exists(d1_bin)
        buf = bytearray(d1_bin.read_bytes())
        buf[64] ^= 0x01
        d1_bin.write_bytes(bytes(buf))

        tampered = moved.verify_integrity()
        assert tampered.blocked is True
        assert any(
            i.code == "SOURCE_HASH_MISMATCH"
            and i.scope == "derived_signal"
            and i.signal_id == d1.id
            for i in tampered.issues
        )

    # Read-only reference source file is completely untouched
    assert sha256_file(drv_path) == orig_sha


def test_real_case1_fig8_11ch_and_cross_file_block(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    fig8_path = reference_dir / _CASE_ROOT / "case1/Fig8_11ch_BigStr_kN_204p8_edt.tim"
    rear_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    assert fig8_path.is_file()
    assert rear_path.is_file()
    orig_fig8_sha = sha256_file(fig8_path)

    registry = create_default_registry()
    decoded = registry.read_time_history(fig8_path, load_data=True)
    assert decoded.data is not None
    n_ch, n_valid = decoded.data.shape
    assert n_ch == 11
    assert n_valid > 2000

    with ProjectStore.init_project(tmp_path / "fig8_proj", name="Fig8Segments") as store:
        raw_fig8 = store.import_raw_signal(fig8_path, source_mode="managed_copy")
        raw_rear = store.import_raw_signal(rear_path, source_mode="managed_copy")

        d_fig8 = store.create_road_segment_slice(
            RoadSegment(
                name="fig8_left_turn",
                road_case="figure_eight",
                spans=(
                    SegmentSpan.from_bounds(
                        source_signal_id=raw_fig8.id,
                        eval_start=256,
                        eval_stop=1536,
                        fetch_start=128,
                        fetch_stop=1664,
                    ),
                ),
            )
        )
        assert d_fig8.channel_count == 11
        assert d_fig8.total_samples == 1536
        sl = store.read_derived_signal_slice(d_fig8.id, 0, d_fig8.total_samples, verify_hash=True)
        assert np.array_equal(sl.data, decoded.data[:, 128:1664])

        # Cross-file segment without clock continuity is explicitly rejected
        with pytest.raises(RoadSegmentError) as exc_cc:
            store.create_road_segment_slice(
                RoadSegment(
                    name="illegal_cross_file",
                    road_case="mixed",
                    spans=(
                        SegmentSpan.from_bounds(
                            source_signal_id=raw_fig8.id,
                            eval_start=0,
                            eval_stop=512,
                            fetch_start=0,
                            fetch_stop=512,
                        ),
                        SegmentSpan.from_bounds(
                            source_signal_id=raw_rear.id,
                            eval_start=0,
                            eval_stop=512,
                            fetch_start=0,
                            fetch_stop=512,
                        ),
                    ),
                )
            )
        assert exc_cc.value.code == "MISSING_CLOCK_CONTINUITY"

    assert sha256_file(fig8_path) == orig_fig8_sha
