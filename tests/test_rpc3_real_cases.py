"""Real-sample regression tests against read-only reference/ dataset.

Skips cleanly when neither RPC_NATIVE_REFERENCE_DIR nor REPO_ROOT/reference exists.
All expected SHA-256 digests, geometry, and loopback metrics come independently from
research/evidence/raw_time_history_audit.md and channel_alignment_review.md.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rpc_native.errors import Rpc3DecodeError
from rpc_native.ports import create_default_registry

_CASE_ROOT = Path("RPC Technology/1_Tools/8_Case Signals")

# (rel_path, format, data_type, time_type, ch, frames, ppf, ppg, valid_n, tail_pad, repeats, sha256)
_CASE_23_GROUND_TRUTH: tuple[
    tuple[str, str, str, str, int, int, int, int, int, int, int, str],
    ...,
] = (
    (
        "case1/4Chan Desired Accel.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        4,
        70,
        2048,
        2048,
        143360,
        0,
        0,
        "2f8d942ad130b968c71f6571e83fc53035503f80708c569b8351920a3549251f",
    ),
    (
        "case1/4Chan Vert System Displacement.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        4,
        70,
        2048,
        2048,
        143360,
        0,
        0,
        "98feeca6db47e478fbb28aea82dbb5377b5513f789cd1514c172cd9bcf5f94d6",
    ),
    (
        "case1/Fig8_11ch_BigStr_kN_204p8_edt.tim",
        "BINARY",
        "SHORT_INTEGER",
        "RESPONSE",
        11,
        12,
        1024,
        2048,
        12288,
        0,
        0,
        "9493ec795c6758e130c01cfba3dbc303ad59488b8a74fe62f4fb1df219bb017a",
    ),
    (
        "case2/10 Chan Rsp.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        10,
        72,
        2048,
        8192,
        147456,
        0,
        0,
        "85e0f96649fa421ae2ccc797af333adc0c56ab6453d314783f1d9678bb3efefa",
    ),
    (
        "case3/simult_drv.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        20,
        301,
        1024,
        1024,
        308224,
        0,
        2,
        "194c1ee47d4ae88a5ee6426bd9e20eaa9c2a9f6f62d7937595ecb1aed279f0fd",
    ),
    (
        "case3/simult_rsp_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        20,
        301,
        1024,
        1024,
        308224,
        0,
        2,
        "607ccc5d4854d43eb3ff2408239b784b19bde89252037c8002be969bbcf6c071",
    ),
    (
        "case4/BRAKES_8CHAN_14_DRV.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        8,
        34,
        1024,
        2048,
        34816,
        0,
        0,
        "ec1e83371b89299ffd6a326a2920f1cf6df5867b3ceb0ae9e26eeea71eafda37",
    ),
    (
        "case5/Rear_Brk_FRFX_1_DRV.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        8,
        81,
        1024,
        2048,
        82944,
        1024,
        0,
        "6be1a33900ef91cd842df325937fee3b9816226d943514257b5fd860e25c8dcd",
    ),
    (
        "case5/Rear_Brk_FRFX_1_RSP.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        8,
        81,
        1024,
        2048,
        82944,
        1024,
        0,
        "b4cbb6b21c23da3f3c5a5705ce9511c659cd84074b227be6f1b1bb4f695303d3",
    ),
    (
        "case5/simult_drv.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        21,
        316,
        2048,
        2048,
        647168,
        0,
        2,
        "eeabf651b88af3f5fc6e702fa3ef3d0c7d7153367798467e1bf4263469d4fbfb",
    ),
    (
        "case5/simult_loopback_DRV.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        4,
        61,
        1024,
        1024,
        62464,
        0,
        2,
        "4e3ae13fd684d7982bb24538e5d867cef64aa3de4d725ca568eea01ef3d736b6",
    ),
    (
        "case5/simult_loopback_RSP.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        4,
        61,
        1024,
        1024,
        62464,
        0,
        2,
        "e0f4f39dc848265bae9e9ec213346a9cb21b6ccdc4dd7c7f59d659347da49e4d",
    ),
    (
        "case5/simult_rsp.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        28,
        316,
        2048,
        2048,
        647168,
        0,
        2,
        "11cfbb46972f0fd2dce9a6034e1d5c0189b5fb4bcb58849c95873ff2d8a1707b",
    ),
    (
        "case6/simult_L0_drv_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "0948c66267ffc5acbd92ad38528d2f7e04b168e2b33d36344fda8a3c85ad0a39",
    ),
    (
        "case6/simult_L0_rsp_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "1d04c3621ee32a0570a38e114f72c35b26c5c3fe1e9f67732a0c99adfeb51975",
    ),
    (
        "case6/simult_L100_drv_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "53a0f26b54f4c7299f6b451265bcffa9a2d9461ade005713e7b8d9b448d855b8",
    ),
    (
        "case6/simult_L100_rsp_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "256369b4e3bb84e5c38a57725ea690c17bbc8b724ebbd01198cfba29bfbc58de",
    ),
    (
        "case6/simult_L150_drv_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "0948c66267ffc5acbd92ad38528d2f7e04b168e2b33d36344fda8a3c85ad0a39",
    ),
    (
        "case6/simult_L150_rsp_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "631c5b985e55445e1cbcd92abb8d4721c3a808106f2eb31e7399497d5ac6c232",
    ),
    (
        "case6/simult_L50_drv_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "0948c66267ffc5acbd92ad38528d2f7e04b168e2b33d36344fda8a3c85ad0a39",
    ),
    (
        "case6/simult_L50_rsp_2ch_ext.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        2,
        37,
        1024,
        1024,
        37888,
        0,
        1,
        "65a1b1ce2279500554a0d0273dd41ca90fd15b1539ac2d43bbc59c76b2082d54",
    ),
    (
        "case6/simult_eri_16chan_rsp.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "RESPONSE",
        16,
        193,
        2048,
        2048,
        395264,
        0,
        2,
        "580fd8339010ebcc1823166e9a853503314eac6b742c94ecfe515d2a5d998192",
    ),
    (
        "case6/simult_eri_drv.tim",
        "BINARY_IEEE_LITTLE_END",
        "SHORT_INTEGER",
        "DRIVE",
        16,
        193,
        2048,
        2048,
        395264,
        0,
        2,
        "5789f43081ce280e3b4a5cd6035844055bb2ea32726a2814ed9e06e21533e520",
    ),
)

_EDM_ROOT = Path("RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1")

# (rel_path, byte_size, frames_raw, completed, planned)
_EDM_16_GROUND_TRUTH: tuple[tuple[str, int, str, int, int], ...] = (
    ("left_mount_y/Sinestep1_10_4mm_rsp.tim", 118784, "9:9", 9, 9),
    ("left_mount_z/Sinestep1_10_4mm_rsp.tim", 118784, "8:9", 8, 9),
    ("left_x/Sinestep1_10_4mm_rsp.tim", 118784, "9:9", 9, 9),
    ("rear_mount_x/Sinestep1_10_4mm_rsp.tim", 118784, "9:9", 9, 9),
    ("rear_mount_y/Sinestep1_10_3mm_rsp.tim", 118784, "9:9", 9, 9),
    ("rear_mount_y/noise_0to35hz2n_2_rsp.tim", 266240, "2:21", 2, 21),
    ("rear_mount_z/Sinestep1_10_4mm_rsp.tim", 118784, "8:9", 8, 9),
    ("right_mount_y/Sinestep1_12_4mm_rsp.tim", 131072, "9:10", 9, 10),
    ("right_mount_y/Sinestep1_15_4mm_rsp.tim", 131072, "8:10", 8, 10),
    ("right_mount_y/Uniaxial_Z_SISO_DRV_5mm_rsp_2.tim", 155648, "2:12", 2, 12),
    ("right_mount_z/Sinestep1_15_4mm_rsp.tim", 131072, "10:10", 10, 10),
    ("right_mount_z/Sinestep1_20_4mm_rsp.tim", 143360, "9:11", 9, 11),
    ("right_mount_z/Sinestep1_30_4mm_rsp.tim", 155648, "9:12", 9, 12),
    ("right_mount_z/Sinestep1_30_5mm_rsp.tim", 155648, "1:12", 1, 12),
    ("right_mount_z/Sinesweep1_30_10mm_rsp.tim", 155648, "1:12", 1, 12),
    ("right_mount_z/Uniaxial_Z_SISO_DRV_5mm_rsp.tim", 155648, "3:12", 3, 12),
)


@pytest.mark.parametrize(
    (
        "rel_path",
        "expected_fmt",
        "expected_dtype",
        "expected_time_type",
        "expected_ch",
        "expected_frames",
        "expected_ppf",
        "expected_ppg",
        "expected_valid",
        "expected_tail_pad",
        "expected_repeats",
        "expected_sha256",
    ),
    _CASE_23_GROUND_TRUTH,
    ids=[row[0] for row in _CASE_23_GROUND_TRUTH],
)
def test_real_case_23_full_decode_and_sha256(
    reference_dir: Path,
    rel_path: str,
    expected_fmt: str,
    expected_dtype: str,
    expected_time_type: str,
    expected_ch: int,
    expected_frames: int,
    expected_ppf: int,
    expected_ppg: int,
    expected_valid: int,
    expected_tail_pad: int,
    expected_repeats: int,
    expected_sha256: str,
) -> None:
    file_path = reference_dir / _CASE_ROOT / rel_path
    assert file_path.is_file(), f"Missing expected reference file: {file_path}"

    registry = create_default_registry()
    decoded = registry.read_time_history(file_path, load_data=True)
    m = decoded.manifest

    assert m.sha256 == expected_sha256
    assert m.format == expected_fmt
    assert m.data_type == expected_dtype
    assert m.time_type == expected_time_type
    assert len(m.channels) == expected_ch
    assert m.frames_completed == expected_frames
    assert m.frames_planned == expected_frames
    assert m.pts_per_frame == expected_ppf
    assert m.pts_per_group == expected_ppg
    assert m.valid_samples == expected_valid
    assert m.tail_pad_samples == expected_tail_pad
    assert m.repeats == expected_repeats
    assert m.diagnostics == ()

    assert decoded.data is not None
    assert decoded.data.shape == (expected_ch, expected_valid)
    assert decoded.data.flags.writeable is False
    assert bool(np.all(np.isfinite(decoded.data)))


def test_real_case1_fig8_binary_format_and_embedded_directions(reference_dir: Path) -> None:
    file_path = reference_dir / _CASE_ROOT / "case1/Fig8_11ch_BigStr_kN_204p8_edt.tim"
    decoded = create_default_registry().read_time_history(file_path, load_data=True)
    m = decoded.manifest

    assert m.format == "BINARY"
    expected_units = (
        "kN +Aft",
        "kN +Right",
        "kN +Up",
        "kNm +About_Aft",
        "kNm +About_Up",
        "kN +Aft",
        "kN +Right",
        "kN +Up",
        "kNm +About_Aft",
        "kNm +About_Up",
        "DEGREES +Right_Turn",
    )
    assert tuple(ch.raw_units for ch in m.channels) == expected_units
    for ch in m.channels:
        assert ch.unit_parse_note is not None
        assert "embedded_direction" in ch.unit_parse_note
        direction_token = ch.raw_units.split()[1]
        assert direction_token in ch.unit_parse_note


@pytest.mark.parametrize("suffix", ["DRV", "RSP"])
def test_real_case5_rear_brk_odd_frame_slicing_and_tail_exclusion(
    reference_dir: Path,
    suffix: str,
) -> None:
    file_path = reference_dir / _CASE_ROOT / f"case5/Rear_Brk_FRFX_1_{suffix}.tim"
    registry = create_default_registry()
    decoded = registry.read_time_history(file_path, load_data=True)
    assert decoded.data is not None
    assert decoded.manifest.valid_samples == 82944
    assert decoded.manifest.tail_pad_samples == 1024
    assert decoded.manifest.diagnostics == ()

    # Cross-group slice spanning group 0 and group 1.
    mid = registry.slice_time_history(file_path, 1500, 3500)
    assert mid.data.shape == (8, 2000)
    assert mid.data.flags.writeable is False
    np.testing.assert_array_equal(mid.data, decoded.data[:, 1500:3500])

    # Final valid frame [81920, 82944) stops strictly before 1024 zero-pad points.
    tail_valid = registry.slice_time_history(file_path, 81920, 82944)
    assert tail_valid.data.shape == (8, 1024)
    np.testing.assert_array_equal(tail_valid.data, decoded.data[:, 81920:82944])

    # Attempting to slice into tail padding MUST fail.
    with pytest.raises(Rpc3DecodeError) as exc_info:
        registry.slice_time_history(file_path, 82940, 82945)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"


def test_real_case5_loopback_independent_correlation_and_rms(reference_dir: Path) -> None:
    registry = create_default_registry()
    drv = registry.read_time_history(
        reference_dir / _CASE_ROOT / "case5/simult_loopback_DRV.tim",
        load_data=True,
    )
    rsp = registry.read_time_history(
        reference_dir / _CASE_ROOT / "case5/simult_loopback_RSP.tim",
        load_data=True,
    )
    assert drv.data is not None and rsp.data is not None

    # Independent ground truth from research/evidence/channel_alignment_review.md §3.
    expected_metrics = (
        (0.990103, 0.140820, 1.984003),
        (0.999907, 0.022378, 1.999838),
        (0.999995, 0.010998, 1.999492),
        (0.999995, 0.008368, 2.001150),
    )
    for ch_idx, (exp_r, exp_err, exp_flipped) in enumerate(expected_metrics):
        x = drv.data[ch_idx]
        y = rsp.data[ch_idx]
        r = float(np.corrcoef(x, y)[0, 1])
        norm_x = float(np.linalg.norm(x))
        rel_err = float(np.linalg.norm(x - y)) / norm_x
        rel_flipped = float(np.linalg.norm(x + y)) / norm_x
        assert r == pytest.approx(exp_r, abs=1e-5)
        assert rel_err == pytest.approx(exp_err, abs=1e-5)
        assert rel_flipped == pytest.approx(exp_flipped, abs=1e-5)


@pytest.mark.parametrize(
    ("rel_path", "expected_size", "expected_frames_raw", "expected_completed", "expected_planned"),
    _EDM_16_GROUND_TRUTH,
    ids=[row[0] for row in _EDM_16_GROUND_TRUTH],
)
def test_real_edm_16_incomplete_acquisition_files(
    reference_dir: Path,
    rel_path: str,
    expected_size: int,
    expected_frames_raw: str,
    expected_completed: int,
    expected_planned: int,
) -> None:
    file_path = reference_dir / _EDM_ROOT / rel_path
    assert file_path.is_file(), f"Missing expected EDM file: {file_path}"

    registry = create_default_registry()
    decoded = registry.read_time_history(file_path, load_data=True)
    m = decoded.manifest

    assert m.byte_size == expected_size
    assert m.data_type == "FLOATING_POINT"
    assert m.frames_raw == expected_frames_raw
    assert m.frames_completed == expected_completed
    assert m.frames_planned == expected_planned
    assert m.valid_samples == expected_completed * m.pts_per_frame
    assert len(m.channels) == 3

    inc_diags = [d for d in m.diagnostics if d.code == "INCOMPLETE_ACQUISITION"]
    assert len(inc_diags) == 1
    assert inc_diags[0].severity == "block"

    assert decoded.data is not None
    assert decoded.data.shape == (3, m.valid_samples)
    assert decoded.data.flags.writeable is False
    assert bool(np.all(np.isfinite(decoded.data)))

    # Verify FLOATING_POINT values are raw float32 passthrough (not multiplied by SCALE.CHAN_1).
    header_bytes = int(m.raw_header_snapshot["NUM_HEADER_BLOCKS"]) * 512
    with open(file_path, "rb") as fp:
        fp.seek(header_bytes)
        raw_ch1_group0 = np.frombuffer(fp.read(m.pts_per_group * 4), dtype="<f4").astype(np.float64)
    np.testing.assert_array_equal(decoded.data[0, : m.pts_per_group], raw_ch1_group0)

    # Slicing within valid range matches; slicing past frames_completed*ppf is blocked.
    sl = registry.slice_time_history(file_path, 0, min(512, m.valid_samples))
    np.testing.assert_array_equal(sl.data, decoded.data[:, : sl.data.shape[1]])

    with pytest.raises(Rpc3DecodeError) as exc_info:
        registry.slice_time_history(file_path, 0, m.valid_samples + 1)
    assert exc_info.value.code == "SLICE_OUT_OF_RANGE"
