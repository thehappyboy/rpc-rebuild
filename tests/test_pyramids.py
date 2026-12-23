"""TDD tests for multi-resolution Min/Max pyramids, cache rebuild, and binary wire frame."""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from conftest import make_synthetic_rpc3
from rpc_native.errors import PyramidError
from rpc_native.project import ProjectStore
from rpc_native.pyramids import (
    PYRAMID_ALGO_VERSION,
    PyramidCache,
    build_channel_level0,
    build_channel_pyramid_levels,
    decode_waveform_frame,
    encode_waveform_frame,
    query_pyramid_buckets_for_window,
)
from rpc_native.segments import RoadSegment, SampleRange, SegmentSpan


def test_pyramid_exact_bucket_extrema_and_single_point_spike_preservation() -> None:
    """Every bucket across all levels matches exact raw min/max and never drops 1-sample spikes."""
    rng = np.random.default_rng(20261223)
    n_samples = 4096 + 37  # non-multiple of 64 to exercise tail partial bucket
    series = rng.normal(loc=0.0, scale=1.0, size=n_samples).astype(np.float64)
    # Inject extreme positive and negative single-sample spikes at arbitrary offsets.
    pos_spike_idx = 1337
    neg_spike_idx = 2999
    tail_spike_idx = n_samples - 3
    series[pos_spike_idx] = 9876.5
    series[neg_spike_idx] = -8765.25
    series[tail_spike_idx] = 5555.75

    levels = build_channel_pyramid_levels(series, base_bucket_size=64, factor=4)
    assert len(levels) == 4
    assert [bsize for bsize, _ in levels] == [64, 256, 1024, 4096]

    for bucket_size, buckets in levels:
        expected_count = (n_samples + bucket_size - 1) // bucket_size
        assert len(buckets) == expected_count
        for k in range(expected_count):
            lo = k * bucket_size
            hi = min(lo + bucket_size, n_samples)
            window = series[lo:hi]
            exp_min = float(np.min(window))
            exp_max = float(np.max(window))
            b = buckets[k]
            assert float(b["min_val"]) == exp_min
            assert float(b["max_val"]) == exp_max
            min_idx = int(b["min_idx"])
            max_idx = int(b["max_idx"])
            assert lo <= min_idx < hi
            assert lo <= max_idx < hi
            assert float(series[min_idx]) == exp_min
            assert float(series[max_idx]) == exp_max

        # Verify injected single-point spikes survive in every level.
        assert float(np.max(buckets["max_val"])) == 9876.5
        assert pos_spike_idx in set(int(x) for x in buckets["max_idx"])
        assert float(np.min(buckets["min_val"])) == -8765.25
        assert neg_spike_idx in set(int(x) for x in buckets["min_idx"])
        last_bucket = buckets[-1]
        assert float(last_bucket["max_val"]) == 5555.75
        assert int(last_bucket["max_idx"]) == tail_spike_idx


def test_pyramid_level0_handles_nan_buckets_safely() -> None:
    """Partial-NaN buckets preserve finite extrema; all-NaN buckets yield NaN without crash."""
    series = np.full(128, np.nan, dtype=np.float64)
    series[10] = -4.5
    series[50] = 7.25
    # Second bucket [64, 128) remains all-NaN.
    buckets = build_channel_level0(series, bucket_size=64)
    assert len(buckets) == 2
    assert float(buckets[0]["min_val"]) == -4.5
    assert int(buckets[0]["min_idx"]) == 10
    assert float(buckets[0]["max_val"]) == 7.25
    assert int(buckets[0]["max_idx"]) == 50
    assert np.isnan(float(buckets[1]["min_val"]))
    assert np.isnan(float(buckets[1]["max_val"]))


def test_raw_signal_pyramid_excludes_nonzero_tail_padding_and_rebuilds_deterministically(
    tmp_path: Path,
) -> None:
    """Odd-frame tail padding (even non-zero) never enters pyramids or slices; cache rebuilds."""
    # 5 frames * 512 = 2560 valid samples; pts_per_group = 1024 -> 3 groups = 3072 -> 512 tail pad!
    valid_n = 2560
    ch1 = [float((i % 200) - 100) for i in range(valid_n)]
    ch2 = [float(-((i % 100) - 50)) for i in range(valid_n)]
    ch1[1001] = 2000.0
    ch1[1002] = -2000.0
    # Inject huge non-zero values in tail padding to prove they are strictly excluded.
    tail_pad_poison = [99999.0] * 512

    src_file = make_synthetic_rpc3(
        tmp_path,
        "odd_padded.tim",
        data_type="FLOATING_POINT",
        frames="5",
        pts_per_frame=512,
        pts_per_group=1024,
        channels_raw=[ch1, ch2],
        scales=["1.0", "1.0"],
        tail_pad_override={1: tail_pad_poison, 2: tail_pad_poison},
    )

    proj_dir = tmp_path / "proj"
    with ProjectStore.init_project(proj_dir) as store:
        raw = store.import_raw_signal(src_file)
        assert raw.valid_samples == valid_n
        assert raw.tail_pad_samples == 512

        cache = PyramidCache(store.root)
        # Low-zoom request: 2560 samples into 20 bins -> pyramid mode.
        res_pyr = cache.slice_raw_signal(store, raw.id, start=0, stop=valid_n, bins=20)
        assert res_pyr.mode == "pyramid"
        assert res_pyr.valid_samples == valid_n
        assert len(res_pyr.channels) == 2

        c1 = res_pyr.channels[0]
        assert int(c1.sample_indices[-1]) < valid_n
        # Indices strictly increasing (ordered by original sample position).
        assert np.all(np.diff(c1.sample_indices.astype(np.int64)) > 0)
        # Spikes preserved, tail pad poison (99999.0) completely absent!
        assert float(np.max(c1.values)) == 2000.0
        assert float(np.min(c1.values)) == -2000.0
        assert 1001 in set(int(x) for x in c1.sample_indices)
        assert 1002 in set(int(x) for x in c1.sample_indices)

        # Verify cache key layout includes algo_version, sha256, channel_index, level.
        cache_dir = store.root / "cache" / "pyramids" / PYRAMID_ALGO_VERSION / raw.sha256
        cached_files = sorted(cache_dir.glob("ch*_L*_b*.bin"))
        assert len(cached_files) >= 2
        snapshot_before = {p.name: p.read_bytes() for p in cached_files}

        # Delete cache/pyramids/ completely and verify deterministic on-demand rebuild.
        shutil.rmtree(store.root / "cache" / "pyramids")
        assert not (store.root / "cache" / "pyramids").exists()

        res_rebuilt = cache.slice_raw_signal(store, raw.id, start=0, stop=valid_n, bins=20)
        cached_files_after = sorted(cache_dir.glob("ch*_L*_b*.bin"))
        snapshot_after = {p.name: p.read_bytes() for p in cached_files_after}
        assert snapshot_after == snapshot_before
        assert np.array_equal(res_rebuilt.channels[0].sample_indices, c1.sample_indices)
        assert np.array_equal(res_rebuilt.channels[0].values, c1.values)

        # High-zoom request: 80 samples into 100 bins -> raw mode exact points.
        res_raw = cache.slice_raw_signal(store, raw.id, start=980, stop=1060, bins=100)
        assert res_raw.mode == "raw"
        assert res_raw.bucket_size == 1
        assert len(res_raw.channels[0].values) == 80
        assert np.array_equal(
            res_raw.channels[0].sample_indices,
            np.arange(980, 1060, dtype=np.uint64),
        )
        assert np.array_equal(
            res_raw.channels[0].values,
            np.asarray(ch1[980:1060], dtype=np.float64),
        )


def test_non_aligned_window_pyramid_slice_stays_within_bounds_and_keeps_edge_spikes(
    tmp_path: Path,
) -> None:
    """Non-bucket-aligned [start, stop) never leaks out-of-window indices and preserves spikes."""
    n_samples = 4096
    ch1 = [0.0] * n_samples
    # Place spikes right inside unaligned boundaries and outside boundaries.
    ch1[15] = 7777.0  # outside [30, 3900)
    ch1[35] = 1234.0  # inside left partial bucket [30, 64)
    ch1[3895] = -4321.0  # inside right partial bucket [3840, 3900)
    ch1[3920] = -8888.0  # outside [30, 3900)

    src_file = make_synthetic_rpc3(
        tmp_path,
        "unaligned.tim",
        data_type="FLOATING_POINT",
        frames="4",
        pts_per_frame=1024,
        pts_per_group=1024,
        channels_raw=[ch1],
        scales=["1.0"],
    )

    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src_file)
        cache = PyramidCache(store.root)
        res = cache.slice_raw_signal(store, raw.id, start=30, stop=3900, bins=30)
        assert res.mode == "pyramid"
        c = res.channels[0]
        assert int(np.min(c.sample_indices)) >= 30
        assert int(np.max(c.sample_indices)) < 3900
        assert float(np.max(c.values)) == 1234.0
        assert float(np.min(c.values)) == -4321.0
        assert 7777.0 not in set(float(v) for v in c.values)
        assert -8888.0 not in set(float(v) for v in c.values)


def test_derived_signal_pyramid_and_binary_wire_frame_roundtrip(tmp_path: Path) -> None:
    """Derived signals support both pyramid and raw slicing, and binary wire frame is lossless."""
    n_samples = 4096
    ch1 = [float(np.sin(i * 0.05)) for i in range(n_samples)]
    ch2 = [float(np.cos(i * 0.05)) for i in range(n_samples)]
    ch2[1500] = 42.5

    src_file = make_synthetic_rpc3(
        tmp_path,
        "for_derived.tim",
        data_type="FLOATING_POINT",
        frames="4",
        pts_per_frame=1024,
        pts_per_group=1024,
        channels_raw=[ch1, ch2],
        scales=["1.0", "1.0"],
    )

    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src_file)
        seg = RoadSegment(
            name="cobble_pass",
            road_case="cobble",
            spans=(
                SegmentSpan(
                    source_signal_id=raw.id,
                    eval_range=SampleRange(start=100, stop=3100),
                    fetch_range=SampleRange(start=0, stop=3200),
                ),
            ),
        )
        derived = store.create_road_segment_slice(seg)
        cache = PyramidCache(store.root)

        res = cache.slice_derived_signal(store, derived.id, start=0, stop=3200, bins=25)
        assert res.signal_kind == "derived"
        assert res.mode == "pyramid"
        assert float(np.max(res.channels[1].values)) == 42.5

        # Binary frame encode & decode roundtrip.
        frame_bytes = encode_waveform_frame(res)
        decoded = decode_waveform_frame(frame_bytes)
        assert decoded.mode == res.mode
        assert decoded.start == 0
        assert decoded.stop == 3200
        assert decoded.valid_samples == 3200
        assert decoded.requested_bins == 25
        assert decoded.bucket_size == res.bucket_size
        assert decoded.delta_t_s == pytest.approx(res.delta_t_s)
        assert len(decoded.channels) == 2
        for orig_c, dec_c in zip(res.channels, decoded.channels, strict=True):
            assert dec_c.channel_index == orig_c.channel_index
            assert np.array_equal(dec_c.sample_indices, orig_c.sample_indices)
            assert np.array_equal(dec_c.values, orig_c.values)


def test_pyramid_invalid_window_and_channels_raise_structured_error(tmp_path: Path) -> None:
    """Out-of-bounds window, non-positive bins, or bad channel indices raise PyramidError."""
    src_file = make_synthetic_rpc3(
        tmp_path,
        "bounds.tim",
        data_type="FLOATING_POINT",
        frames="2",
        pts_per_frame=128,
        pts_per_group=128,
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src_file)
        cache = PyramidCache(store.root)
        with pytest.raises(PyramidError) as exc_win:
            cache.slice_raw_signal(store, raw.id, start=0, stop=raw.valid_samples + 1, bins=10)
        assert exc_win.value.code == "INVALID_SLICE_WINDOW"

        with pytest.raises(PyramidError) as exc_bins:
            cache.slice_raw_signal(store, raw.id, start=0, stop=100, bins=0)
        assert exc_bins.value.code == "INVALID_BINS"

        with pytest.raises(PyramidError) as exc_ch:
            cache.slice_raw_signal(store, raw.id, start=0, stop=100, bins=10, channels=(99,))
        assert exc_ch.value.code == "INVALID_CHANNEL_SELECTION"


def test_pyramid_cache_blocks_path_traversal_keys(tmp_path: Path) -> None:
    """Malicious algo_version or sha256 cannot escape cache/pyramids/."""
    with pytest.raises(PyramidError) as exc_algo:
        PyramidCache(tmp_path, algo_version="../escape")
    assert exc_algo.value.code == "PYRAMID_PATH_TRAVERSAL"

    cache = PyramidCache(tmp_path)
    with pytest.raises(PyramidError) as exc_sha:
        cache.level_file_path(sha256="../../outside", channel_index=1, level=0, bucket_size=64)
    assert exc_sha.value.code == "PYRAMID_PATH_TRAVERSAL"


def test_pyramid_readonly_store_never_writes_to_disk_and_concurrent_cold_build_is_safe(
    tmp_path: Path,
) -> None:
    """Read-only ProjectStore must not write to cache/pyramids/; concurrent builds stay exact."""
    n_samples = 4096
    ch1 = [float(np.sin(i * 0.03)) for i in range(n_samples)]
    ch1[1234] = 4321.0
    src_file = make_synthetic_rpc3(
        tmp_path,
        "ro_concurrent.tim",
        data_type="FLOATING_POINT",
        frames="4",
        pts_per_frame=1024,
        pts_per_group=1024,
        channels_raw=[ch1],
        scales=["1.0"],
    )
    proj_dir = tmp_path / "proj"
    with ProjectStore.init_project(proj_dir) as rw_store:
        raw = rw_store.import_raw_signal(src_file)

    # Open strictly read-only: cache/pyramids must remain completely empty after slicing.
    with ProjectStore.open(proj_dir, read_only=True) as ro_store:
        cache = PyramidCache(ro_store.root)

        def _worker(_: int) -> float:
            res = cache.slice_raw_signal(ro_store, raw.id, start=0, stop=n_samples, bins=20)
            assert res.mode == "pyramid"
            return float(np.max(res.channels[0].values))

        with ThreadPoolExecutor(max_workers=6) as pool:
            maxes = list(pool.map(_worker, range(12)))
        assert all(m == 4321.0 for m in maxes)
        assert list((proj_dir / "cache" / "pyramids").rglob("*.bin")) == []


def test_corrupted_equal_length_cache_file_is_detected_and_rebuilt(tmp_path: Path) -> None:
    """Flipping bytes in an on-disk pyramid cache file triggers CRC detection and rebuild."""
    n_samples = 2048
    ch1 = [float(i) for i in range(n_samples)]
    ch1[500] = 9999.0
    src_file = make_synthetic_rpc3(
        tmp_path,
        "crc_test.tim",
        data_type="FLOATING_POINT",
        frames="2",
        pts_per_frame=1024,
        pts_per_group=1024,
        channels_raw=[ch1],
        scales=["1.0"],
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        raw = store.import_raw_signal(src_file)
        cache = PyramidCache(store.root)
        res1 = cache.slice_raw_signal(store, raw.id, start=0, stop=n_samples, bins=16)
        assert float(np.max(res1.channels[0].values)) == 9999.0

        # Corrupt payload bytes of all cached .bin files while preserving exact file length.
        bin_files = list((store.root / "cache" / "pyramids").rglob("*.bin"))
        assert bin_files
        for bf in bin_files:
            raw_bytes = bytearray(bf.read_bytes())
            raw_bytes[40] ^= 0xFF
            bf.write_bytes(bytes(raw_bytes))

        res2 = cache.slice_raw_signal(store, raw.id, start=0, stop=n_samples, bins=16)
        assert float(np.max(res2.channels[0].values)) == 9999.0
        assert np.array_equal(res2.channels[0].values, res1.channels[0].values)


def test_wire_decode_rejects_unaligned_and_overlapping_offsets(tmp_path: Path) -> None:
    """Wire decoder rejects truncated, bad-magic, unaligned, and overlapping channel buffers."""
    with pytest.raises(PyramidError) as exc_short:
        decode_waveform_frame(b"RPC")
    assert exc_short.value.code == "WIRE_FRAME_TRUNCATED"

    with pytest.raises(PyramidError) as exc_magic:
        decode_waveform_frame(b"BADMAGIC" + b"\x00" * 48)
    assert exc_magic.value.code == "WIRE_FRAME_BAD_MAGIC"

    # Build a valid 1-channel frame then tamper offsets: unaligned (+4) and overlapping (same off).
    header = struct.pack("<8sHBBIQQQdII", b"RPCWAV01", 1, 0, 0, 1, 0, 2, 2, 0.01, 1, 10)
    # Overlapping idx_off == val_off == 80 (56 + 24 = 80)
    dir_overlap = struct.pack("<IIQQ", 1, 2, 80, 80)
    payload = b"\x00" * 32
    with pytest.raises(PyramidError) as exc_overlap:
        decode_waveform_frame(header + dir_overlap + payload)
    assert exc_overlap.value.code == "WIRE_FRAME_OVERLAPPING_BUFFERS"

    # Unaligned idx_off == 84 (not divisible by 8)
    dir_unaligned = struct.pack("<IIQQ", 1, 1, 84, 96)
    with pytest.raises(PyramidError) as exc_align:
        decode_waveform_frame(header + dir_unaligned + payload)
    assert exc_align.value.code == "WIRE_FRAME_UNALIGNED_OFFSET"


def test_unaligned_query_without_raw_reader_raises_instead_of_leaking_out_of_window() -> None:
    """query_pyramid_buckets_for_window raises if edge extrema leak and raw reader is None."""
    series = np.zeros(256, dtype=np.float64)
    series[5] = 100.0  # outside [20, 256)
    buckets = build_channel_level0(series, bucket_size=64)
    with pytest.raises(PyramidError) as exc_info:
        query_pyramid_buckets_for_window(
            buckets,
            bucket_size=64,
            valid_samples=256,
            start=20,
            stop=256,
            target_bins=4,
            raw_fallback_reader=None,
        )
    assert exc_info.value.code == "UNALIGNED_EDGE_REQUIRES_RAW_READER"


def test_isolated_subprocess_imports_have_no_circular_import() -> None:
    """Fresh Python process imports rpc_native.pyramids and rpc_native.server cleanly."""
    for mod in ("rpc_native.pyramids", "rpc_native.server"):
        proc = subprocess.run(
            [sys.executable, "-c", f"import {mod}"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Failed importing {mod}: {proc.stderr}"
