"""Seam tests for RoadSegment models, multi-segment derived slicing, and recovery (Ticket 05)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rpc_native.errors import ProjectIntegrityError, ProjectStoreError, RoadSegmentError
from rpc_native.project import ProjectStore
from rpc_native.segments import (
    ClockContinuityEvidence,
    RoadSegment,
    SampleRange,
    SegmentSpan,
    validate_road_segment,
)


def test_segment_span_distinguishes_eval_and_fetch_ranges() -> None:
    span = SegmentSpan.from_bounds(
        source_signal_id="sig-001",
        eval_start=100,
        eval_stop=500,
        fetch_start=80,
        fetch_stop=530,
    )
    assert span.eval_range == SampleRange(start=100, stop=500)
    assert span.fetch_range == SampleRange(start=80, stop=530)
    assert span.lead_transition_samples == 20
    assert span.tail_transition_samples == 30
    assert span.eval_samples == 400
    assert span.total_samples == 450


def test_segment_span_rejects_invalid_interval_ordering() -> None:
    with pytest.raises(RoadSegmentError) as exc_empty_eval:
        SegmentSpan.from_bounds(
            source_signal_id="sig-001",
            eval_start=100,
            eval_stop=100,
            fetch_start=90,
            fetch_stop=110,
        )
    assert exc_empty_eval.value.code == "INVALID_SEGMENT_RANGE"

    with pytest.raises(RoadSegmentError) as exc_eval_outside_fetch:
        SegmentSpan.from_bounds(
            source_signal_id="sig-001",
            eval_start=70,
            eval_stop=200,
            fetch_start=80,
            fetch_stop=210,
        )
    assert exc_eval_outside_fetch.value.code == "INVALID_SEGMENT_RANGE"

    with pytest.raises(RoadSegmentError) as exc_negative:
        SegmentSpan.from_bounds(
            source_signal_id="sig-001",
            eval_start=0,
            eval_stop=10,
            fetch_start=-5,
            fetch_stop=15,
        )
    assert exc_negative.value.code == "INVALID_SEGMENT_RANGE"


def test_validate_road_segment_rejects_crossing_into_odd_frame_tail_padding(
    tmp_path: Path,
) -> None:
    from conftest import make_synthetic_rpc3

    # 3 frames * 4 pts/frame = 12 valid; pts_per_group=8 => 16 stored (4 tail pad)
    src = make_synthetic_rpc3(
        tmp_path,
        "odd_frame.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src)
        assert raw.valid_samples == 12
        assert raw.tail_pad_samples == 4

        ok_seg = RoadSegment(
            name="valid_end",
            road_case="cobblestone",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=2,
                    eval_stop=10,
                    fetch_start=0,
                    fetch_stop=12,
                ),
            ),
        )
        validate_road_segment(ok_seg, {raw.id: raw})

        bad_seg = RoadSegment(
            name="into_tail_pad",
            road_case="cobblestone",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=2,
                    eval_stop=10,
                    fetch_start=0,
                    fetch_stop=13,
                ),
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_info:
            validate_road_segment(bad_seg, {raw.id: raw})
        assert exc_info.value.code == "SEGMENT_OUT_OF_VALID_RANGE"
        assert exc_info.value.evidence["valid_samples"] == 12
        assert exc_info.value.evidence["fetch_stop"] == 13


def test_validate_road_segment_rejects_multi_source_without_clock_continuity(
    tmp_path: Path,
) -> None:
    from conftest import make_synthetic_rpc3

    src_a = make_synthetic_rpc3(
        tmp_path, "part_a.tim", frames="2", pts_per_frame=8, pts_per_group=8
    )
    src_b = make_synthetic_rpc3(
        tmp_path, "part_b.tim", frames="2", pts_per_frame=8, pts_per_group=8
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw_a = store.import_raw_signal(src_a)
        raw_b = store.import_raw_signal(src_b)

        seg_no_evidence = RoadSegment(
            name="cross_file_no_clock",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=4,
                    eval_stop=16,
                    fetch_start=0,
                    fetch_stop=16,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_b.id,
                    eval_start=0,
                    eval_stop=12,
                    fetch_start=0,
                    fetch_stop=16,
                ),
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_none:
            validate_road_segment(seg_no_evidence, {raw_a.id: raw_a, raw_b.id: raw_b})
        assert exc_none.value.code == "MISSING_CLOCK_CONTINUITY"

        seg_unverified = seg_no_evidence.model_copy(
            update={
                "clock_continuity": ClockContinuityEvidence(
                    evidence_type="irig_b",
                    reference_note="unverified draft",
                    verified=False,
                )
            }
        )
        with pytest.raises(RoadSegmentError) as exc_unverified:
            validate_road_segment(seg_unverified, {raw_a.id: raw_a, raw_b.id: raw_b})
        assert exc_unverified.value.code == "MISSING_CLOCK_CONTINUITY"


def test_multi_segment_slicing_creates_immutable_f64_le_derived_signals(
    tmp_path: Path,
) -> None:
    from conftest import make_synthetic_rpc3
    from rpc_native.project.atomic import sha256_file

    # 3 channels, 5 frames * 10 pts/frame = 50 valid samples, pts_per_group = 20 => 10 tail pad
    ch1 = [float(i * 10 + 1) for i in range(50)]
    ch2 = [float(-(i * 3 + 2)) for i in range(50)]
    ch3 = [float((i % 7) * 5 - 10) for i in range(50)]
    src = make_synthetic_rpc3(
        tmp_path,
        "long_road.tim",
        data_type="FLOATING_POINT",
        frames="5",
        pts_per_frame=10,
        pts_per_group=20,
        channels_raw=[ch1, ch2, ch3],
        units=["mm", "kN", "g"],
        descs=["FL Disp", "FL Force", "Body Accel"],
    )
    orig_sha = sha256_file(src)

    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src)
        assert raw.valid_samples == 50
        assert raw.tail_pad_samples == 10

        seg_cobble = RoadSegment(
            name="cobblestone_pass_1",
            road_case="cobblestone",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=5,
                    eval_stop=20,
                    fetch_start=2,
                    fetch_stop=24,
                ),
            ),
            notes="first cobblestone pass",
        )
        seg_pothole = RoadSegment(
            name="pothole_pass_1",
            road_case="pothole",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=32,
                    eval_stop=48,
                    fetch_start=30,
                    fetch_stop=50,
                ),
            ),
        )

        d1 = store.create_road_segment_slice(seg_cobble, created_by="tester")
        d2 = store.create_road_segment_slice(seg_pothole, created_by="tester")

        # Verify source file untouched
        assert sha256_file(src) == orig_sha

        # Verify d1 metadata & lineage
        assert d1.segment_name == "cobblestone_pass_1"
        assert d1.road_case == "cobblestone"
        assert d1.channel_count == 3
        assert d1.total_samples == 22  # 24 - 2
        assert d1.eval_range == SampleRange(start=3, stop=18)  # [5-2, 20-2)
        assert d1.lead_transition_samples == 3
        assert d1.tail_transition_samples == 4
        assert d1.byte_size == 3 * 22 * 8
        assert d1.dtype == "<f8"
        assert d1.layout == "channel_contiguous"
        assert len(d1.spans) == 1
        assert d1.spans[0].source_signal_id == raw.id
        assert d1.spans[0].source_sha256 == raw.sha256
        assert d1.spans[0].fetch_range == SampleRange(start=2, stop=24)
        assert d1.spans[0].eval_range == SampleRange(start=5, stop=20)

        # Verify binary file layout independently (little-endian float64, channel-contiguous)
        data_path_1 = store.root / Path(*d1.data_relpath.split("/"))
        assert data_path_1.is_file()
        assert sha256_file(data_path_1) == d1.sha256
        raw_bin = np.frombuffer(data_path_1.read_bytes(), dtype="<f8").reshape(3, 22)
        expected_1 = np.asarray(
            [ch1[2:24], ch2[2:24], ch3[2:24]], dtype=np.float64
        )
        assert np.array_equal(raw_bin, expected_1)

        # Verify d2 matches exact valid samples up to valid_samples=50 (no tail padding)
        sl2 = store.read_derived_signal_slice(d2.id, 0, d2.total_samples)
        assert sl2.data.flags.writeable is False
        expected_2 = np.asarray(
            [ch1[30:50], ch2[30:50], ch3[30:50]], dtype=np.float64
        )
        assert np.array_equal(sl2.data, expected_2)

        # Verify on-demand sub-window slice
        sub = store.read_derived_signal_slice(d1.id, 3, 18)
        assert sub.start == 3
        assert sub.stop == 18
        assert sub.data.shape == (3, 15)
        assert sub.data.flags.writeable is False
        assert np.array_equal(sub.data, expected_1[:, 3:18])

        # Verify invalid slice window rejected
        with pytest.raises(RoadSegmentError) as exc_win:
            store.read_derived_signal_slice(d1.id, 0, d1.total_samples + 1)
        assert exc_win.value.code == "INVALID_SLICE_WINDOW"

        # Verify list & get & lineage
        listed = store.list_derived_signals()
        assert {item.id for item in listed} == {d1.id, d2.id}
        assert all(not item.suspected_external_change for item in listed)
        assert store.get_derived_signal(d1.id) == d1
        lineage = store.get_lineage()
        assert (d1.id, raw.id, "derived_from_raw") in lineage
        assert (d2.id, raw.id, "derived_from_raw") in lineage


def test_create_road_segment_slice_blocks_on_tampered_raw_source(tmp_path: Path) -> None:
    from conftest import make_synthetic_rpc3
    from rpc_native.project.atomic import make_writable_if_exists

    src = make_synthetic_rpc3(
        tmp_path, "tamper_raw.tim", frames="2", pts_per_frame=8, pts_per_group=8
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src)
        managed_path = store.resolve_signal_source(raw.id)
        make_writable_if_exists(managed_path)
        blob = bytearray(managed_path.read_bytes())
        blob[-1] ^= 0xFF
        managed_path.write_bytes(bytes(blob))

        seg = RoadSegment(
            name="blocked_by_tamper",
            road_case="rough",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=2,
                    eval_stop=10,
                    fetch_start=0,
                    fetch_stop=12,
                ),
            ),
        )
        with pytest.raises(ProjectIntegrityError) as exc_info:
            store.create_road_segment_slice(seg)
        assert exc_info.value.code == "SOURCE_HASH_MISMATCH"
        assert store.list_derived_signals() == ()


def test_create_road_segment_slice_rejects_read_only_store(tmp_path: Path) -> None:
    from conftest import make_synthetic_rpc3

    src = make_synthetic_rpc3(tmp_path, "ro.tim", frames="2", pts_per_frame=8, pts_per_group=8)
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src)

    with ProjectStore.open(tmp_path / "proj", read_only=True) as ro_store:
        seg = RoadSegment(
            name="ro_attempt",
            road_case="rough",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=2,
                    eval_stop=10,
                    fetch_start=0,
                    fetch_stop=12,
                ),
            ),
        )
        with pytest.raises(ProjectStoreError) as exc_info:
            ro_store.create_road_segment_slice(seg)
        assert exc_info.value.code == "PROJECT_READ_ONLY"


def test_derived_signal_1byte_tamper_detected_by_verify_and_slice(tmp_path: Path) -> None:
    from conftest import make_synthetic_rpc3
    from rpc_native.project.atomic import make_writable_if_exists

    src = make_synthetic_rpc3(
        tmp_path, "tamper_derived.tim", frames="3", pts_per_frame=8, pts_per_group=8
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src)
        seg = RoadSegment(
            name="seg_a",
            road_case="cobble",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw.id,
                    eval_start=4,
                    eval_stop=16,
                    fetch_start=2,
                    fetch_stop=20,
                ),
            ),
        )
        derived = store.create_road_segment_slice(seg)
        assert store.verify_integrity().ok is True

        data_path = store.root / Path(*derived.data_relpath.split("/"))
        make_writable_if_exists(data_path)
        blob = bytearray(data_path.read_bytes())
        blob[0] ^= 0x01
        data_path.write_bytes(bytes(blob))

        integrity = store.verify_integrity()
        assert integrity.ok is False
        assert integrity.blocked is True
        tamper_issues = [
            i for i in integrity.issues if i.code == "SOURCE_HASH_MISMATCH"
        ]
        assert len(tamper_issues) == 1
        assert tamper_issues[0].scope == "derived_signal"
        assert tamper_issues[0].signal_id == derived.id
        assert tamper_issues[0].severity == "block"

        with pytest.raises(ProjectIntegrityError) as exc_slice:
            store.read_derived_signal_slice(derived.id, 0, 5, verify_hash=True)
        assert exc_slice.value.code == "SOURCE_HASH_MISMATCH"


def test_derived_signal_survives_sqlite_delete_rebuild_and_directory_relocation(
    tmp_path: Path,
) -> None:
    import shutil

    from conftest import make_synthetic_rpc3

    ch1 = [float(i * 2 + 0.5) for i in range(32)]
    ch2 = [float(-i * 1.25) for i in range(32)]
    src = make_synthetic_rpc3(
        tmp_path,
        "portable_long.tim",
        data_type="FLOATING_POINT",
        frames="4",
        pts_per_frame=8,
        pts_per_group=8,
        channels_raw=[ch1, ch2],
    )
    proj_dir = tmp_path / "proj_orig"
    with ProjectStore.init_project(proj_dir) as store:
        raw = store.import_raw_signal(src)
        d1 = store.create_road_segment_slice(
            RoadSegment(
                name="pass_1",
                road_case="belgian_block",
                spans=(
                    SegmentSpan.from_bounds(
                        source_signal_id=raw.id,
                        eval_start=2,
                        eval_stop=14,
                        fetch_start=0,
                        fetch_stop=16,
                    ),
                ),
            )
        )
        d2 = store.create_road_segment_slice(
            RoadSegment(
                name="pass_2",
                road_case="washboard",
                spans=(
                    SegmentSpan.from_bounds(
                        source_signal_id=raw.id,
                        eval_start=18,
                        eval_stop=30,
                        fetch_start=16,
                        fetch_stop=32,
                    ),
                ),
            )
        )
        pre_list = store.list_derived_signals()
        pre_lineage = store.get_lineage()
        pre_rebuild = store.rebuild_index()
        assert pre_rebuild.derived_signal_count == 2

        # Delete project.sqlite and rebuild deterministically
        store.index_path.unlink()
        rebuilt = store.rebuild_index()
        assert rebuilt.derived_signal_count == 2
        assert rebuilt.index_sha256 == pre_rebuild.index_sha256
        assert store.list_derived_signals() == pre_list
        assert store.get_lineage() == pre_lineage
        assert store.get_derived_signal(d1.id) == d1
        assert store.get_derived_signal(d2.id) == d2

    # Relocate entire project directory to a brand-new path with special chars (# and %)
    relocated_dir = tmp_path / "relocated#dir%20" / "proj_moved"
    shutil.copytree(proj_dir, relocated_dir)
    # Delete sqlite in relocated copy too, to prove open() auto-rebuilds cleanly
    (relocated_dir / "project.sqlite").unlink()

    with ProjectStore.open(relocated_dir) as moved:
        assert moved.recovery_report.index_rebuilt is True
        assert moved.recovery_report.index_rebuild_report is not None
        assert moved.recovery_report.index_rebuild_report.derived_signal_count == 2
        assert moved.verify_integrity().ok is True
        assert moved.list_derived_signals() == pre_list
        sl = moved.read_derived_signal_slice(d1.id, 2, 14, verify_hash=True)
        expected = np.asarray([ch1[2:14], ch2[2:14]], dtype=np.float64)
        assert np.array_equal(sl.data, expected)


def test_store_blocks_cross_file_segment_without_clock_continuity_and_leaves_no_artifacts(
    tmp_path: Path,
) -> None:
    from conftest import make_synthetic_rpc3

    src_a = make_synthetic_rpc3(
        tmp_path, "rec_a.tim", frames="2", pts_per_frame=8, pts_per_group=8
    )
    src_b = make_synthetic_rpc3(
        tmp_path, "rec_b.tim", frames="2", pts_per_frame=8, pts_per_group=8
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw_a = store.import_raw_signal(src_a)
        raw_b = store.import_raw_signal(src_b)
        seg = RoadSegment(
            name="illegal_concat",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=0,
                    eval_stop=16,
                    fetch_start=0,
                    fetch_stop=16,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_b.id,
                    eval_start=0,
                    eval_stop=16,
                    fetch_start=0,
                    fetch_stop=16,
                ),
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_info:
            store.create_road_segment_slice(seg)
        assert exc_info.value.code == "MISSING_CLOCK_CONTINUITY"
        assert store.list_derived_signals() == ()
        derived_root = store.root / "signals" / "derived"
        assert list(derived_root.iterdir()) == []
        assert store.verify_integrity().ok is True


def test_cli_slice_segment_json_and_out_of_range_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    from conftest import make_synthetic_rpc3
    from rpc_native.cli import main

    src = make_synthetic_rpc3(
        tmp_path, "cli_road.tim", frames="3", pts_per_frame=8, pts_per_group=16
    )
    proj = tmp_path / "cli_proj"
    assert main(["init", str(proj), "--json"]) == 0
    capsys.readouterr()

    assert main(["import", str(proj), str(src), "--json"]) == 0
    raw_payload = json.loads(capsys.readouterr().out)
    raw_id = raw_payload["id"]
    assert raw_payload["valid_samples"] == 24

    rc = main(
        [
            "slice-segment",
            str(proj),
            "--signal",
            raw_id,
            "--name",
            "cli_cobble",
            "--road-case",
            "cobblestone",
            "--eval-start",
            "4",
            "--eval-stop",
            "20",
            "--fetch-start",
            "2",
            "--fetch-stop",
            "24",
            "--json",
        ]
    )
    assert rc == 0
    derived_payload = json.loads(capsys.readouterr().out)
    assert derived_payload["segment_name"] == "cli_cobble"
    assert derived_payload["road_case"] == "cobblestone"
    assert derived_payload["total_samples"] == 22
    assert derived_payload["eval_range"] == {"start": 2, "stop": 18}

    # Attempting to cross into tail padding via CLI fails cleanly with structured JSON error
    rc_bad = main(
        [
            "slice-segment",
            str(proj),
            "--signal",
            raw_id,
            "--name",
            "cli_bad",
            "--road-case",
            "cobblestone",
            "--eval-start",
            "4",
            "--eval-stop",
            "20",
            "--fetch-start",
            "2",
            "--fetch-stop",
            "25",
            "--json",
        ]
    )
    assert rc_bad == 1
    err_payload = json.loads(capsys.readouterr().err)
    assert err_payload["code"] == "SEGMENT_OUT_OF_VALID_RANGE"


def test_standalone_import_rpc_native_segments_has_no_circular_import() -> None:
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-c", "import rpc_native.segments; print('OK')"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Circular import failed: {proc.stderr}"
    assert proc.stdout.strip() == "OK"


def test_multi_span_verified_concat_and_interior_transition_rejection(tmp_path: Path) -> None:
    from conftest import make_synthetic_rpc3

    ch1_a = [float(i + 1) for i in range(16)]
    ch2_a = [float(-(i + 1)) for i in range(16)]
    ch1_b = [float(100 + i) for i in range(16)]
    ch2_b = [float(-(100 + i)) for i in range(16)]

    src_a = make_synthetic_rpc3(
        tmp_path,
        "vol_a.tim",
        data_type="FLOATING_POINT",
        frames="2",
        pts_per_frame=8,
        pts_per_group=8,
        channels_raw=[ch1_a, ch2_a],
        units=["mm", "kN"],
    )
    src_b = make_synthetic_rpc3(
        tmp_path,
        "vol_b.tim",
        data_type="FLOATING_POINT",
        frames="2",
        pts_per_frame=8,
        pts_per_group=8,
        channels_raw=[ch1_b, ch2_b],
        units=["mm", "kN"],
    )
    src_bad_unit = make_synthetic_rpc3(
        tmp_path,
        "vol_bad_unit.tim",
        data_type="FLOATING_POINT",
        frames="2",
        pts_per_frame=8,
        pts_per_group=8,
        channels_raw=[ch1_b, ch2_b],
        units=["mm", "N"],
    )

    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw_a = store.import_raw_signal(src_a)
        raw_b = store.import_raw_signal(src_b)
        raw_bad_unit = store.import_raw_signal(src_bad_unit)

        verified_cc = ClockContinuityEvidence(
            evidence_type="irig_b",
            reference_note="IRIG-B locked across split files",
            verified=True,
            verified_by="lead_engineer",
        )

        # 1. Verified multi-source without verified_by is still rejected
        seg_no_verifier = RoadSegment(
            name="missing_verifier",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=4,
                    eval_stop=16,
                    fetch_start=2,
                    fetch_stop=16,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_b.id,
                    eval_start=0,
                    eval_stop=12,
                    fetch_start=0,
                    fetch_stop=14,
                ),
            ),
            clock_continuity=ClockContinuityEvidence(
                evidence_type="irig_b",
                reference_note="missing verified_by",
                verified=True,
                verified_by=None,
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_no_ver:
            store.create_road_segment_slice(seg_no_verifier)
        assert exc_no_ver.value.code == "MISSING_CLOCK_CONTINUITY"

        # 2. Interior transition buffer on multi-span is rejected
        seg_interior_pad = RoadSegment(
            name="interior_pad",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=4,
                    eval_stop=14,
                    fetch_start=2,
                    fetch_stop=16,  # 2 interior tail transition samples!
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_b.id,
                    eval_start=0,
                    eval_stop=12,
                    fetch_start=0,
                    fetch_stop=14,
                ),
            ),
            clock_continuity=verified_cc,
        )
        with pytest.raises(RoadSegmentError) as exc_int:
            store.create_road_segment_slice(seg_interior_pad)
        assert exc_int.value.code == "INTERIOR_SPAN_TRANSITION_NOT_ALLOWED"

        # 3. Overlapping / unordered same-source spans are rejected
        seg_overlap = RoadSegment(
            name="overlap_same_src",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=2,
                    eval_stop=10,
                    fetch_start=0,
                    fetch_stop=10,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=8,
                    eval_stop=14,
                    fetch_start=8,
                    fetch_stop=16,
                ),
            ),
        )
        with pytest.raises(RoadSegmentError) as exc_ov:
            store.create_road_segment_slice(seg_overlap)
        assert exc_ov.value.code == "OVERLAPPING_OR_UNORDERED_SPANS"

        # 4. Channel unit mismatch across spans is rejected
        seg_unit_mismatch = RoadSegment(
            name="unit_mismatch",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=4,
                    eval_stop=16,
                    fetch_start=2,
                    fetch_stop=16,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_bad_unit.id,
                    eval_start=0,
                    eval_stop=12,
                    fetch_start=0,
                    fetch_stop=14,
                ),
            ),
            clock_continuity=verified_cc,
        )
        with pytest.raises(RoadSegmentError) as exc_um:
            store.create_road_segment_slice(seg_unit_mismatch)
        assert exc_um.value.code == "SPAN_CHANNEL_METADATA_MISMATCH"

        # 5. Valid verified multi-source 2-span concat succeeds with exact eval_range & lineage
        seg_ok = RoadSegment(
            name="verified_split_highway",
            road_case="highway",
            spans=(
                SegmentSpan.from_bounds(
                    source_signal_id=raw_a.id,
                    eval_start=4,
                    eval_stop=16,
                    fetch_start=2,
                    fetch_stop=16,
                ),
                SegmentSpan.from_bounds(
                    source_signal_id=raw_b.id,
                    eval_start=0,
                    eval_stop=12,
                    fetch_start=0,
                    fetch_stop=14,
                ),
            ),
            clock_continuity=verified_cc,
        )
        derived = store.create_road_segment_slice(seg_ok)
        assert derived.total_samples == 28  # 14 + 14
        assert derived.eval_range == SampleRange(start=2, stop=26)  # lead=2, tail=2
        assert derived.lead_transition_samples == 2
        assert derived.tail_transition_samples == 2
        assert len(derived.spans) == 2
        sl = store.read_derived_signal_slice(derived.id, 0, 28, verify_hash=True)
        expected = np.asarray(
            [ch1_a[2:16] + ch1_b[0:14], ch2_a[2:16] + ch2_b[0:14]],
            dtype=np.float64,
        )
        assert np.array_equal(sl.data, expected)
        lineage = store.get_lineage()
        assert (derived.id, raw_a.id, "derived_from_raw") in lineage
        assert (derived.id, raw_b.id, "derived_from_raw") in lineage


def test_orphan_and_corrupt_derived_dirs_are_quarantined_on_open(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj_orphan"
    with ProjectStore.init_project(proj_dir) as store:
        # Simulate crash leaving a derived dir without manifest.json and one with corrupt manifest
        no_manifest_dir = store.root / "signals" / "derived" / "orphan-no-manifest"
        no_manifest_dir.mkdir(parents=True)
        (no_manifest_dir / "data.bin").write_bytes(b"\x00" * 64)

        corrupt_dir = store.root / "signals" / "derived" / "orphan-corrupt"
        corrupt_dir.mkdir(parents=True)
        (corrupt_dir / "manifest.json").write_text("{not valid json", encoding="utf-8")

    with ProjectStore.open(proj_dir) as reopened:
        reasons = {q.reason for q in reopened.recovery_report.quarantined}
        assert "ORPHAN_DERIVED_DIR_MISSING_MANIFEST" in reasons
        assert "ORPHAN_DERIVED_DIR_CORRUPT_MANIFEST" in reasons
        assert reopened.list_derived_signals() == ()
        assert reopened.verify_integrity().ok is True
