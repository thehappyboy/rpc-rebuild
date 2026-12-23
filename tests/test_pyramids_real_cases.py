"""Real-case regression tests for pyramids & loopback FastAPI slice API on reference/ data."""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from rpc_native.project import ProjectStore
from rpc_native.pyramids import PYRAMID_ALGO_VERSION, decode_waveform_frame
from rpc_native.server import create_app


def test_case5_simult_rsp_28ch_pyramid_extrema_rebuild_and_raw_zoom(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """Verify 28-channel case5/simult_rsp.tim (647,168 valid samples) via FastAPI TestClient."""
    src = (
        reference_dir
        / "RPC Technology"
        / "1_Tools"
        / "8_Case Signals"
        / "case5"
        / "simult_rsp.tim"
    )
    assert src.is_file()

    proj_dir = tmp_path / "proj_simult_rsp"
    with ProjectStore.init_project(proj_dir, name="case5-simult-rsp") as store:
        raw = store.import_raw_signal(src, source_mode="external_ref")
        assert len(raw.channels) == 28
        assert raw.valid_samples == 647_168
        full_raw = store.read_raw_signal_slice(raw.id, 0, raw.valid_samples).data
        expected_mins = np.min(full_raw, axis=1)
        expected_maxs = np.max(full_raw, axis=1)
        expected_zoom = full_raw[:, 100_000:100_256].copy()

    app, token = create_app(proj_dir)
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # Cold pyramid build across all 28 channels.
        resp_cold = client.get(
            f"/api/v1/signals/raw/{raw.id}/slice?start=0&stop={raw.valid_samples}&bins=512",
            headers=auth,
        )
        assert resp_cold.status_code == 200
        assert resp_cold.headers["x-rpc-slice-mode"] == "pyramid"
        assert resp_cold.headers["x-rpc-channel-count"] == "28"
        decoded_cold = decode_waveform_frame(resp_cold.content)
        assert len(decoded_cold.channels) == 28

        # Every channel's global extrema across pyramid output must match raw signal exactly.
        for idx, ch_data in enumerate(decoded_cold.channels):
            assert ch_data.channel_index == idx + 1
            assert float(np.min(ch_data.values)) == float(expected_mins[idx])
            assert float(np.max(ch_data.values)) == float(expected_maxs[idx])
            assert np.all(np.diff(ch_data.sample_indices.astype(np.int64)) > 0)
            assert int(ch_data.sample_indices[-1]) < raw.valid_samples

        # Delete cache/pyramids/ and verify deterministic rebuild produces byte-identical frame.
        cache_dir = proj_dir / "cache" / "pyramids" / PYRAMID_ALGO_VERSION / raw.sha256
        assert any(cache_dir.glob("ch*_L*_b*.bin"))
        shutil.rmtree(proj_dir / "cache" / "pyramids")
        assert not (proj_dir / "cache" / "pyramids").exists()

        resp_rebuilt = client.get(
            f"/api/v1/signals/raw/{raw.id}/slice?start=0&stop={raw.valid_samples}&bins=512",
            headers=auth,
        )
        assert resp_rebuilt.status_code == 200
        assert resp_rebuilt.content == resp_cold.content

        # High-zoom window falls back to exact raw valid samples.
        resp_zoom = client.get(
            f"/api/v1/signals/raw/{raw.id}/slice?start=100000&stop=100256&bins=512",
            headers=auth,
        )
        assert resp_zoom.status_code == 200
        assert resp_zoom.headers["x-rpc-slice-mode"] == "raw"
        decoded_zoom = decode_waveform_frame(resp_zoom.content)
        for idx, ch_data in enumerate(decoded_zoom.channels):
            assert np.array_equal(ch_data.values, expected_zoom[idx])


def test_case5_rear_brk_odd_frame_excludes_1024_tail_padding_via_api(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """Odd-frame case5/Rear_Brk (81 frames, 1024 zero tail pad) never leaks pad into API slices."""
    src = (
        reference_dir
        / "RPC Technology"
        / "1_Tools"
        / "8_Case Signals"
        / "case5"
        / "Rear_Brk_FRFX_1_DRV.tim"
    )
    assert src.is_file()

    proj_dir = tmp_path / "proj_rear_brk"
    with ProjectStore.init_project(proj_dir, name="case5-rear-brk") as store:
        raw = store.import_raw_signal(src, source_mode="external_ref")
        assert raw.valid_samples == 82_944
        assert raw.tail_pad_samples == 1024

    app, token = create_app(proj_dir)
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # Valid range full-span slice succeeds and never emits index >= 82944.
        r_ok = client.get(
            f"/api/v1/signals/raw/{raw.id}/slice?start=0&stop=82944&bins=256",
            headers=auth,
        )
        assert r_ok.status_code == 200
        decoded = decode_waveform_frame(r_ok.content)
        for ch_data in decoded.channels:
            assert int(ch_data.sample_indices[-1]) < 82_944

        # Requesting into the 1024-sample tail pad is explicitly rejected with 400.
        r_pad = client.get(
            f"/api/v1/signals/raw/{raw.id}/slice?start=0&stop=83968&bins=256",
            headers=auth,
        )
        assert r_pad.status_code == 400
        assert r_pad.json()["code"] == "INVALID_SLICE_WINDOW"
