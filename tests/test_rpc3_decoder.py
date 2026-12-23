"""Synthetic TDD tests for RPC III read-only decoder and group-seek slicer."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from conftest import make_synthetic_rpc3
from rpc_native.ports import create_default_registry


def test_decode_short_integer_little_endian_manifest_and_immutability(tmp_path: Path) -> None:
    ch1_counts = [100, -200, 300, -400, 500, -600, 700, -800]
    ch2_counts = [10, 20, 30, 40, -10, -20, -30, -40]
    path = make_synthetic_rpc3(
        tmp_path,
        filename="short_int.tim",
        fmt="BINARY_IEEE_LITTLE_END",
        data_type="SHORT_INTEGER",
        time_type="DRIVE",
        delta_t="4.8828125E-003",
        frames="2",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[ch1_counts, ch2_counts],
        scales=["0.0025", "0.5"],
        units=["mm", "kN"],
        descs=["Left Rear Vert", "Rear Lat Force"],
        maps=["9", "10"],
        lower_limits=["-1", "-0.95"],
        upper_limits=["1", "0.95"],
        int_full_scale="32752",
        repeats="2",
    )
    expected_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    st = path.stat()

    registry = create_default_registry()
    result = registry.read_time_history(path, load_data=True)
    m = result.manifest

    assert m.format_name == "rpc3"
    assert m.original_filename == "short_int.tim"
    assert m.sha256 == expected_sha256
    assert m.byte_size == st.st_size
    assert m.mtime_ns == st.st_mtime_ns
    assert m.format == "BINARY_IEEE_LITTLE_END"
    assert m.data_type == "SHORT_INTEGER"
    assert m.time_type == "DRIVE"
    assert m.delta_t_raw == "4.8828125E-003"
    assert m.delta_t_s == pytest.approx(0.0048828125, rel=0.0, abs=1e-15)
    assert m.sample_rate_hz == pytest.approx(204.8, rel=0.0, abs=1e-12)
    assert m.frames_raw == "2"
    assert m.frames_completed == 2
    assert m.frames_planned == 2
    assert m.pts_per_frame == 4
    assert m.pts_per_group == 4
    assert m.valid_samples == 8
    assert m.tail_pad_samples == 0
    assert m.repeats == 2
    assert m.partitions == 1
    assert m.half_frames == 0
    assert m.int_full_scale == 32752
    assert m.diagnostics == ()
    assert m.raw_header_snapshot["REPEATS"] == "2"
    assert m.raw_header_snapshot["LOWER_LIMIT.CHAN_2"] == "-0.95"

    assert len(m.channels) == 2
    assert m.channels[0].raw_index == 1
    assert m.channels[0].raw_map == "9"
    assert m.channels[0].raw_desc == "Left Rear Vert"
    assert m.channels[0].raw_units == "mm"
    assert m.channels[0].scale == pytest.approx(0.0025)
    assert m.channels[0].encoding_full_scale == pytest.approx(0.0025 * 32752)
    assert m.channels[0].raw_lower_limit == pytest.approx(-1.0)
    assert m.channels[0].raw_upper_limit == pytest.approx(1.0)
    assert m.channels[0].unit_parse_note is None

    assert m.channels[1].raw_index == 2
    assert m.channels[1].encoding_full_scale == pytest.approx(0.5 * 32752)
    assert m.channels[1].raw_lower_limit == pytest.approx(-0.95)
    assert m.channels[1].raw_upper_limit == pytest.approx(0.95)

    assert result.data is not None
    assert result.data.dtype == np.float64
    assert result.data.shape == (2, 8)
    expected = np.array(
        [
            [c * 0.0025 for c in ch1_counts],
            [c * 0.5 for c in ch2_counts],
        ],
        dtype=np.float64,
    )
    np.testing.assert_allclose(result.data, expected, rtol=0.0, atol=1e-15)

    # Read-only ndarray and frozen Pydantic models.
    assert result.data.flags.writeable is False
    with pytest.raises(ValueError, match="read-only"):
        result.data[0, 0] = 999.0
    with pytest.raises(ValidationError):
        m.valid_samples = 0
    with pytest.raises(ValidationError):
        m.channels[0].raw_units = "N"

    # load_data=False produces identical manifest and data=None.
    meta_only = registry.read_time_history(path, load_data=False)
    assert meta_only.data is None
    assert meta_only.manifest == m


def test_decode_binary_format_and_unit_parse_notes(tmp_path: Path) -> None:
    path = make_synthetic_rpc3(
        tmp_path,
        filename="fig8_like.tim",
        fmt="BINARY",
        data_type="SHORT_INTEGER",
        frames="1",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[
            [10, 20, 30, 40],
            [1, 2, 3, 4],
            [5, 6, 7, 8],
            [9, 10, 11, 12],
            [13, 14, 15, 16],
        ],
        scales=["0.1", "0.1", "0.1", "0.1", "0.1"],
        units=["kN +Aft", "kNm +About_Aft", "DEGREES +Right_Turn", "kn", "g's"],
    )

    result = create_default_registry().read_time_history(path, load_data=True)
    ch = result.manifest.channels

    assert result.manifest.format == "BINARY"
    assert ch[0].raw_units == "kN +Aft"
    assert ch[0].unit_parse_note is not None and "+Aft" in ch[0].unit_parse_note
    assert ch[1].raw_units == "kNm +About_Aft"
    assert ch[1].unit_parse_note is not None and "+About_Aft" in ch[1].unit_parse_note
    assert ch[2].raw_units == "DEGREES +Right_Turn"
    assert ch[2].unit_parse_note is not None and "+Right_Turn" in ch[2].unit_parse_note
    assert ch[3].raw_units == "kn"
    assert ch[3].unit_parse_note is not None and "kn" in ch[3].unit_parse_note
    assert ch[4].raw_units == "g's"
    assert ch[4].unit_parse_note is not None and "g's" in ch[4].unit_parse_note


def test_decode_floating_point_passthrough_ignores_non_unit_scale(tmp_path: Path) -> None:
    ch1_vals = [0.25, -1.5, 3.75, 12.125]
    ch2_vals = [-100.5, 0.0, 42.25, 999.5]
    path = make_synthetic_rpc3(
        tmp_path,
        filename="float_edm.tim",
        fmt="BINARY_IEEE_LITTLE_END",
        data_type="FLOATING_POINT",
        frames="1",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[ch1_vals, ch2_vals],
        scales=["9.159745970e-004", "0.763312164"],
        units=["mm", "N"],
        int_full_scale="32752",
    )

    result = create_default_registry().read_time_history(path, load_data=True)
    m = result.manifest
    assert m.data_type == "FLOATING_POINT"
    assert m.channels[0].scale == pytest.approx(9.159745970e-4)
    assert m.channels[1].scale == pytest.approx(0.763312164)
    assert m.channels[0].encoding_full_scale is None
    assert m.channels[1].encoding_full_scale is None

    assert result.data is not None
    expected = np.array([ch1_vals, ch2_vals], dtype=np.float32).astype(np.float64)
    # Exact 0.0 tolerance passthrough — must NOT be multiplied by SCALE.CHAN_n!
    np.testing.assert_array_equal(result.data, expected)


def test_odd_frame_tail_padding_excluded_and_nonzero_tail_diagnosed(tmp_path: Path) -> None:
    # FRAMES=3, ppf=4, ppg=8 -> 2 groups (16 stored samples), 12 valid + 4 tail pad.
    ch1 = [10] * 12
    ch2 = [20] * 12
    ch3 = [30] * 12

    clean_path = make_synthetic_rpc3(
        tmp_path,
        filename="odd_clean.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        channels_raw=[ch1, ch2, ch3],
        scales=["0.5", "0.5", "0.5"],
    )
    registry = create_default_registry()
    clean_res = registry.read_time_history(clean_path, load_data=True)
    assert clean_res.manifest.valid_samples == 12
    assert clean_res.manifest.tail_pad_samples == 4
    assert clean_res.manifest.diagnostics == ()
    assert clean_res.data is not None
    assert clean_res.data.shape == (3, 12)
    # Mean and RMS must reflect ONLY valid samples (5.0, 10.0, 15.0), NOT diluted by 4 zeros!
    np.testing.assert_allclose(clean_res.data.mean(axis=1), [5.0, 10.0, 15.0], atol=1e-15)
    np.testing.assert_allclose(
        np.sqrt(np.mean(clean_res.data**2, axis=1)),
        [5.0, 10.0, 15.0],
        atol=1e-15,
    )

    # Inject non-zero tail padding into 1-based channels 2 and 3.
    dirty_path = make_synthetic_rpc3(
        tmp_path,
        filename="odd_dirty_tail.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        channels_raw=[ch1, ch2, ch3],
        scales=["0.5", "0.5", "0.5"],
        tail_pad_override={2: [0, 7, 0, 0], 3: [0, 0, 0, -3]},
    )
    for load_flag in (True, False):
        dirty_res = registry.read_time_history(dirty_path, load_data=load_flag)
        assert dirty_res.manifest.valid_samples == 12
        assert dirty_res.manifest.tail_pad_samples == 4
        diags = [d for d in dirty_res.manifest.diagnostics if d.code == "NONZERO_TAIL_PADDING"]
        assert len(diags) == 1
        assert diags[0].severity == "warn"
        assert diags[0].channel_indices == (2, 3)
        if load_flag:
            assert dirty_res.data is not None
            assert dirty_res.data.shape == (3, 12)
            # Tail garbage still strictly excluded from decoded data.
            np.testing.assert_allclose(dirty_res.data.mean(axis=1), [5.0, 10.0, 15.0], atol=1e-15)


def test_slice_time_history_single_open_group_seek_without_hashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    from rpc_native.errors import Rpc3DecodeError

    # FRAMES=3, ppf=4, ppg=8 -> 2 groups (0..7, 8..11 valid, 12..15 tail pad).
    ch1 = list(range(100, 112))
    ch2 = list(range(-100, -112, -1))
    path = make_synthetic_rpc3(
        tmp_path,
        filename="sliceable.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        channels_raw=[ch1, ch2],
        scales=["0.1", "0.2"],
    )
    registry = create_default_registry()
    importer = registry.get("rpc3")
    full = importer.read_time_history(path, load_data=True)
    assert full.data is not None

    # Forbid hashing and count file open() calls during slice_time_history.
    def _forbid_sha256(*args: object, **kwargs: object) -> object:
        raise AssertionError("slice_time_history must NOT hash the file")

    open_count = 0
    real_open = builtins.open

    def _counting_open(*args: object, **kwargs: object) -> object:
        nonlocal open_count
        open_count += 1
        return real_open(*args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(hashlib, "sha256", _forbid_sha256)
    monkeypatch.setattr(builtins, "open", _counting_open)

    # Cross-group slice [5, 11) spanning group 0 (5..7) and group 1 (8..10).
    sl = importer.slice_time_history(path, 5, 11)
    assert open_count == 1
    assert sl.start == 5
    assert sl.stop == 11
    assert sl.valid_samples == 12
    assert sl.data.shape == (2, 6)
    assert sl.data.flags.writeable is False
    np.testing.assert_array_equal(sl.data, full.data[:, 5:11])

    # Empty slice [4, 4) succeeds cleanly.
    empty = importer.slice_time_history(path, 4, 4)
    assert empty.data.shape == (2, 0)
    assert empty.data.flags.writeable is False

    # Slicing into tail padding (stop=13 > valid_samples=12) MUST be rejected.
    with pytest.raises(Rpc3DecodeError) as exc_info:
        importer.slice_time_history(path, 10, 13)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"

    with pytest.raises(Rpc3DecodeError) as exc_info:
        importer.slice_time_history(path, -1, 4)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"

    with pytest.raises(Rpc3DecodeError) as exc_info:
        importer.slice_time_history(path, 6, 4)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"


@pytest.mark.parametrize(
    ("frames", "ppf", "ppg", "expected_completed", "expected_planned", "expected_tail_pad"),
    [
        ("2:5", 4, 4, 2, 5, 0),
        ("0:3", 4, 8, 0, 3, 4),
        ("1:3", 4, 8, 1, 3, 4),
        ("3:3", 4, 4, 3, 3, 0),
    ],
)
def test_partial_acquisition_frames_a_colon_b(
    tmp_path: Path,
    frames: str,
    ppf: int,
    ppg: int,
    expected_completed: int,
    expected_planned: int,
    expected_tail_pad: int,
) -> None:
    from rpc_native.errors import Rpc3DecodeError

    planned_n = expected_planned * ppf
    completed_n = expected_completed * ppf
    # Put distinct values in completed region and non-zero sentinels in unacquired frames
    # to prove unacquired planned frames are never leaked into valid data or slices.
    ch1 = [float(i + 1) if i < completed_n else -999.0 for i in range(planned_n)]
    ch2 = [float(-(i + 1)) if i < completed_n else 999.0 for i in range(planned_n)]
    path = make_synthetic_rpc3(
        tmp_path,
        filename=f"partial_{frames.replace(':', '_')}.tim",
        data_type="FLOATING_POINT",
        frames=frames,
        pts_per_frame=ppf,
        pts_per_group=ppg,
        channels_raw=[ch1, ch2],
        scales=["0.5", "0.25"],
    )

    registry = create_default_registry()
    res = registry.read_time_history(path, load_data=True)
    m = res.manifest

    assert m.frames_raw == frames
    assert m.frames_completed == expected_completed
    assert m.frames_planned == expected_planned
    assert m.valid_samples == completed_n
    assert m.tail_pad_samples == expected_tail_pad

    inc_diags = [d for d in m.diagnostics if d.code == "INCOMPLETE_ACQUISITION"]
    assert len(inc_diags) == 1
    assert inc_diags[0].severity == "block"

    assert res.data is not None
    assert res.data.shape == (2, completed_n)
    if completed_n > 0:
        np.testing.assert_array_equal(res.data[0], np.arange(1, completed_n + 1, dtype=np.float64))
        sl = registry.slice_time_history(path, 0, completed_n)
        np.testing.assert_array_equal(sl.data, res.data)
        assert any(d.code == "INCOMPLETE_ACQUISITION" for d in sl.diagnostics)
    else:
        sl_empty = registry.slice_time_history(path, 0, 0)
        assert sl_empty.data.shape == (2, 0)

    # Slicing past frames_completed * ppf MUST be rejected even when planned frames exist.
    with pytest.raises(Rpc3DecodeError) as exc_info:
        registry.slice_time_history(path, 0, completed_n + 1)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"


@pytest.mark.parametrize(
    ("label", "kwargs", "expected_code"),
    [
        ("big_endian", {"fmt": "BINARY_IEEE_BIG_END"}, "UNSUPPORTED_FORMAT"),
        ("ascii_format", {"fmt": "ASCII"}, "UNSUPPORTED_FORMAT"),
        ("missing_file_type", {"file_type": None}, "UNSUPPORTED_FILE_TYPE"),
        ("matrix_file_type", {"file_type": "MATRIX"}, "UNSUPPORTED_FILE_TYPE"),
        ("unsupported_data_type", {"data_type": "LONG_INTEGER"}, "UNSUPPORTED_DATA_TYPE"),
        ("missing_data_type", {"data_type": None}, "UNSUPPORTED_DATA_TYPE"),
        ("multi_partition", {"partitions": "2"}, "UNSUPPORTED_PARTITIONS"),
        ("half_frames", {"half_frames": "1"}, "UNSUPPORTED_HALF_FRAMES"),
        ("nan_delta_t", {"delta_t": "NaN"}, "INVALID_DELTA_T"),
        ("inf_delta_t", {"delta_t": "inf"}, "INVALID_DELTA_T"),
        ("zero_delta_t", {"delta_t": "0"}, "INVALID_DELTA_T"),
        ("neg_delta_t", {"delta_t": "-0.005"}, "INVALID_DELTA_T"),
        ("nan_scale_int", {"scales": ["NaN", "0.01"]}, "INVALID_SCALE"),
        ("inf_scale_int", {"scales": ["0.01", "-inf"]}, "INVALID_SCALE"),
        ("missing_scale_int", {"scales": ["__OMIT__", "0.01"]}, "INVALID_SCALE"),
        (
            "nan_scale_float",
            {"data_type": "FLOATING_POINT", "scales": ["NaN", "1.0"]},
            "INVALID_SCALE",
        ),
        ("zero_int_full_scale", {"int_full_scale": "0"}, "INVALID_INT_FULL_SCALE"),
        ("neg_int_full_scale", {"int_full_scale": "-32752"}, "INVALID_INT_FULL_SCALE"),
        ("bad_int_full_scale", {"int_full_scale": "bad"}, "INVALID_INT_FULL_SCALE"),
        (
            "duplicate_key",
            {"extra_header_pairs": [("DELTA_T", "0.0048828125")]},
            "DUPLICATE_HEADER_KEY",
        ),
        ("zero_frames", {"frames": "0"}, "INVALID_FRAMES"),
        ("neg_frames", {"frames": "-2"}, "INVALID_FRAMES"),
        ("reversed_partial_frames", {"frames": "5:3"}, "INVALID_FRAMES"),
        ("zero_planned_partial", {"frames": "0:0"}, "INVALID_FRAMES"),
        ("ppg_lt_ppf", {"pts_per_frame": 8, "pts_per_group": 4}, "INVALID_GEOMETRY"),
        ("ppg_not_multiple_ppf", {"pts_per_frame": 4, "pts_per_group": 6}, "INVALID_GEOMETRY"),
        ("truncated_payload", {"truncate_payload_bytes": 2}, "PAYLOAD_SIZE_MISMATCH"),
        ("trailing_payload", {"extra_payload_bytes": b"\x00\x00"}, "PAYLOAD_SIZE_MISMATCH"),
    ],
)
def test_rejects_unverified_or_malformed_rpc3_before_hashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    kwargs: dict[str, object],
    expected_code: str,
) -> None:
    from rpc_native.errors import Rpc3DecodeError
    from rpc_native.io import read_rpc3_time_history

    path = make_synthetic_rpc3(tmp_path, filename=f"{label}.tim", **kwargs)  # type: ignore[arg-type]

    def _forbid_sha256(*args: object, **kwargs_inner: object) -> object:
        raise AssertionError("Header/payload validation must run BEFORE hashing")

    monkeypatch.setattr(hashlib, "sha256", _forbid_sha256)

    with pytest.raises(Rpc3DecodeError) as exc_info:
        read_rpc3_time_history(path, load_data=True)
    assert exc_info.value.code == expected_code


def test_rejects_short_or_corrupt_header_files(tmp_path: Path) -> None:
    from conftest import build_rpc3_bytes
    from rpc_native.errors import Rpc3DecodeError
    from rpc_native.io import read_rpc3_time_history

    tiny = tmp_path / "tiny.tim"
    tiny.write_bytes(b"short")
    with pytest.raises(Rpc3DecodeError) as exc_info:
        read_rpc3_time_history(tiny)
    assert exc_info.value.code == "INVALID_HEADER"

    bad_blocks = tmp_path / "bad_blocks.tim"
    bad_blocks.write_bytes(
        build_rpc3_bytes(
            header_pairs=[("FORMAT", "BINARY"), ("NUM_HEADER_BLOCKS", "5")],
            payload=b"",
            header_blocks_override=1,
        )
    )
    with pytest.raises(Rpc3DecodeError) as exc_info:
        read_rpc3_time_history(bad_blocks)
    assert exc_info.value.code == "INVALID_HEADER"
