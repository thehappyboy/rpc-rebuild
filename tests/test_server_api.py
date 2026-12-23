"""TDD tests for loopback-only authenticated FastAPI binary slice server."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import make_synthetic_rpc3
from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelSourceRef,
    LogicalChannel,
    PhysicalQuantity,
    SideChannelSpec,
)
from rpc_native.cli import main as cli_main
from rpc_native.errors import ServerConfigError
from rpc_native.project import ProjectStore
from rpc_native.pyramids import decode_waveform_frame
from rpc_native.segments import RoadSegment, SampleRange, SegmentSpan
from rpc_native.server import LOOPBACK_HOST, create_app, validate_loopback_host


def _build_fixture_project(tmp_path: Path) -> tuple[Path, str, str, str, str, list[float]]:
    """Create a populated portable project with raw, derived, and channel map entities."""
    valid_n = 2560  # 5 frames * 512, ppg=1024 -> 512 tail pad
    ch1 = [float(np.sin(i * 0.02)) for i in range(valid_n)]
    ch2 = [float(np.cos(i * 0.02)) for i in range(valid_n)]
    ch1[777] = 3333.5
    ch1[1555] = -4444.25
    poison_pad = [88888.0] * 512

    drv_file = make_synthetic_rpc3(
        tmp_path,
        "drv_odd.tim",
        data_type="FLOATING_POINT",
        time_type="DRIVE",
        frames="5",
        pts_per_frame=512,
        pts_per_group=1024,
        channels_raw=[ch1, ch2],
        scales=["1.0", "1.0"],
        units=["mm", "mm"],
        descs=["FL Disp", "FR Disp"],
        tail_pad_override={1: poison_pad, 2: poison_pad},
    )
    rsp_file = make_synthetic_rpc3(
        tmp_path,
        "rsp_odd.tim",
        data_type="FLOATING_POINT",
        time_type="RESPONSE",
        frames="5",
        pts_per_frame=512,
        pts_per_group=1024,
        channels_raw=[ch2, ch1],
        scales=["1.0", "1.0"],
        units=["kN", "kN"],
        descs=["FL Force", "FR Force"],
        tail_pad_override={1: poison_pad, 2: poison_pad},
    )

    proj_dir = tmp_path / "proj"
    with ProjectStore.init_project(proj_dir, name="slice-api-test") as store:
        drv = store.import_raw_signal(drv_file)
        rsp = store.import_raw_signal(rsp_file)
        cmap = store.save_channel_map(
            "v1_confirmed",
            channels=(
                LogicalChannel(
                    logical_id="drv_fl",
                    display_name="FL Drive",
                    source_kind="direct",
                    identification_role="drive",
                    physical_quantity=PhysicalQuantity(
                        location="FL_wheel",
                        dimension="displacement",
                        coordinate_frame="vehicle",
                        reference_end="body",
                        positive_direction_def="up",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(signal_id=drv.id, raw_index=1),
                        effective_unit="mm",
                        full_scale=100.0,
                        full_scale_source="rig_profile",
                        confirmation=ChannelConfirmation(
                            status="confirmed",
                            confirmed_by="eng",
                            confirmed_at="2026-12-23T00:00:00Z",
                        ),
                    ),
                ),
                LogicalChannel(
                    logical_id="rsp_fl",
                    display_name="FL Force",
                    source_kind="direct",
                    identification_role="response",
                    physical_quantity=PhysicalQuantity(
                        location="FL_wheel",
                        dimension="force",
                        coordinate_frame="vehicle",
                        reference_end="ground",
                        positive_direction_def="up",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(signal_id=rsp.id, raw_index=1),
                        effective_unit="kN",
                        full_scale=20.0,
                        full_scale_source="rig_profile",
                        confirmation=ChannelConfirmation(
                            status="confirmed",
                            confirmed_by="eng",
                            confirmed_at="2026-12-23T00:00:00Z",
                        ),
                    ),
                ),
            ),
        )
        derived = store.create_road_segment_slice(
            RoadSegment(
                name="pave_seg_1",
                road_case="pave",
                spans=(
                    SegmentSpan(
                        source_signal_id=drv.id,
                        eval_range=SampleRange(start=200, stop=2000),
                        fetch_range=SampleRange(start=100, stop=2100),
                    ),
                ),
            )
        )
    return proj_dir, drv.id, rsp.id, cmap.id, derived.id, ch1


def test_loopback_host_enforcement() -> None:
    """Only 127.0.0.1 is permitted; any wildcard or non-loopback host is rejected."""
    assert validate_loopback_host(LOOPBACK_HOST) == "127.0.0.1"
    for forbidden in ("0.0.0.0", "::", "localhost", "192.168.1.50", "148.150.203.10", ""):
        with pytest.raises(ServerConfigError) as exc_info:
            validate_loopback_host(forbidden)
        assert exc_info.value.code == "NON_LOOPBACK_HOST_FORBIDDEN"


def test_bearer_token_authentication_and_random_generation(tmp_path: Path) -> None:
    """Missing, wrong, or malformed Bearer token returns 401 on all API endpoints."""
    proj_dir, drv_id, rsp_id, cmap_id, derived_id, _ = _build_fixture_project(tmp_path)
    app1, token1 = create_app(proj_dir)
    _app2, token2 = create_app(proj_dir)
    assert len(token1) >= 32
    assert token1 != token2

    protected_urls = [
        "/api/v1/project",
        "/api/v1/signals/raw",
        f"/api/v1/signals/raw/{drv_id}",
        f"/api/v1/signals/raw/{drv_id}/slice?start=0&stop=100&bins=20",
        "/api/v1/signals/derived",
        f"/api/v1/signals/derived/{derived_id}",
        f"/api/v1/signals/derived/{derived_id}/slice?start=0&stop=100&bins=20",
        "/api/v1/channel-maps",
        f"/api/v1/channel-maps/{cmap_id}",
        f"/api/v1/readiness?drive_signal_id={drv_id}&response_signal_id={rsp_id}",
    ]

    with TestClient(app1) as client:
        for url in protected_urls:
            assert client.get(url).status_code == 401
            assert (
                client.get(url, headers={"Authorization": "Bearer wrong-token"}).status_code == 401
            )
            assert client.get(url, headers={"Authorization": f"Basic {token1}"}).status_code == 401

        auth = {"Authorization": f"Bearer {token1}"}
        for url in protected_urls:
            assert client.get(url, headers=auth).status_code == 200


def test_path_traversal_attempts_are_blocked(tmp_path: Path) -> None:
    """Path traversal IDs are rejected and never escape the project directory."""
    proj_dir, _drv_id, _rsp_id, _cmap_id, _derived_id, _ = _build_fixture_project(tmp_path)
    app, token = create_app(proj_dir)
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        for bad_id in ("..%2F..%2Fproject.json", "..\\project.json", "bad..id", "a/b"):
            resp_raw = client.get(f"/api/v1/signals/raw/{bad_id}", headers=auth)
            assert resp_raw.status_code in (400, 404)
            resp_der = client.get(f"/api/v1/signals/derived/{bad_id}", headers=auth)
            assert resp_der.status_code in (400, 404)
            resp_cm = client.get(f"/api/v1/channel-maps/{bad_id}", headers=auth)
            assert resp_cm.status_code in (400, 404)


def test_project_metadata_and_readiness_endpoints(tmp_path: Path) -> None:
    """All read-only project inspection endpoints return grounded structured JSON."""
    proj_dir, drv_id, rsp_id, cmap_id, derived_id, _ = _build_fixture_project(tmp_path)
    app, token = create_app(proj_dir)
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        proj = client.get("/api/v1/project", headers=auth).json()
        assert proj["name"] == "slice-api-test"
        assert proj["raw_signal_count"] == 2
        assert proj["derived_signal_count"] == 1
        assert proj["channel_map_count"] == 1

        raw_list = client.get("/api/v1/signals/raw", headers=auth).json()
        assert {item["id"] for item in raw_list} == {drv_id, rsp_id}

        raw_detail = client.get(f"/api/v1/signals/raw/{drv_id}", headers=auth).json()
        assert raw_detail["valid_samples"] == 2560
        assert raw_detail["tail_pad_samples"] == 512
        assert len(raw_detail["channels"]) == 2

        cm_detail = client.get(f"/api/v1/channel-maps/{cmap_id}", headers=auth).json()
        assert cm_detail["channel_map"]["id"] == cmap_id
        assert cm_detail["validation"]["ok"] is True
        assert cm_detail["validation"]["blocked"] is False

        readiness = client.get(
            f"/api/v1/readiness?drive_signal_id={drv_id}&response_signal_id={rsp_id}"
            f"&channel_map_id={cmap_id}",
            headers=auth,
        ).json()
        assert readiness["levels"]["decodable"] == "OK"
        # Fixture injects non-zero tail padding so NONZERO_TAIL_PADDING produces WARN.
        assert readiness["levels"]["inspectable"] == "WARN"
        assert any(d["code"] == "NONZERO_TAIL_PADDING" for d in readiness["diagnostics"])
        assert readiness["levels"]["model_ready"] in ("OK", "WARN")

        derived_list = client.get("/api/v1/signals/derived", headers=auth).json()
        assert len(derived_list) == 1
        assert derived_list[0]["id"] == derived_id
        assert derived_list[0]["road_case"] == "pave"


def test_binary_slice_endpoints_preserve_spikes_exclude_tail_pad_and_auto_switch_mode(
    tmp_path: Path,
) -> None:
    """Raw and derived binary slice endpoints auto-switch raw/pyramid and preserve spikes."""
    proj_dir, drv_id, _rsp_id, _cmap_id, derived_id, ch1 = _build_fixture_project(tmp_path)
    app, token = create_app(proj_dir)
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # 1. Low-zoom raw signal slice -> pyramid mode, spikes preserved, tail pad excluded.
        r_pyr = client.get(
            f"/api/v1/signals/raw/{drv_id}/slice?start=0&stop=2560&bins=20",
            headers=auth,
        )
        assert r_pyr.status_code == 200
        assert r_pyr.headers["content-type"] == "application/octet-stream"
        assert r_pyr.headers["x-rpc-slice-mode"] == "pyramid"
        assert r_pyr.headers["x-rpc-channel-count"] == "2"

        decoded_pyr = decode_waveform_frame(r_pyr.content)
        assert decoded_pyr.mode == "pyramid"
        c1 = decoded_pyr.channels[0]
        assert float(np.max(c1.values)) == 3333.5
        assert float(np.min(c1.values)) == -4444.25
        assert 88888.0 not in set(float(v) for v in c1.values)
        assert int(np.max(c1.sample_indices)) < 2560

        # 2. High-zoom raw signal slice -> raw mode, subset channel 1 only.
        r_raw = client.get(
            f"/api/v1/signals/raw/{drv_id}/slice?start=770&stop=790&bins=50&channels=1",
            headers=auth,
        )
        assert r_raw.status_code == 200
        assert r_raw.headers["x-rpc-slice-mode"] == "raw"
        decoded_raw = decode_waveform_frame(r_raw.content)
        assert len(decoded_raw.channels) == 1
        assert decoded_raw.channels[0].channel_index == 1
        assert np.array_equal(
            decoded_raw.channels[0].values,
            np.asarray(ch1[770:790], dtype=np.float32).astype(np.float64),
        )

        # 3. Derived signal binary slice (fetch_range [100, 2100) -> 2000 samples).
        # Original ch1[777] = 3333.5 is at derived index 677; ch1[1555] = -4444.25 is at 1455.
        r_der = client.get(
            f"/api/v1/signals/derived/{derived_id}/slice?start=0&stop=2000&bins=20",
            headers=auth,
        )
        assert r_der.status_code == 200
        decoded_der = decode_waveform_frame(r_der.content)
        assert decoded_der.mode == "pyramid"
        assert float(np.max(decoded_der.channels[0].values)) == 3333.5
        assert float(np.min(decoded_der.channels[0].values)) == -4444.25

        # 4. Error handling: out-of-range window & invalid channel param.
        r_bad_win = client.get(
            f"/api/v1/signals/raw/{drv_id}/slice?start=0&stop=3000&bins=20",
            headers=auth,
        )
        assert r_bad_win.status_code == 400
        assert r_bad_win.json()["code"] == "INVALID_SLICE_WINDOW"

        r_bad_ch = client.get(
            f"/api/v1/signals/raw/{drv_id}/slice?start=0&stop=100&bins=20&channels=abc",
            headers=auth,
        )
        assert r_bad_ch.status_code == 400
        assert r_bad_ch.json()["code"] == "INVALID_CHANNEL_SELECTION"

        r_not_found = client.get(
            "/api/v1/signals/raw/nonexistent_id",
            headers=auth,
        )
        assert r_not_found.status_code == 404
        assert r_not_found.json()["code"] == "SIGNAL_NOT_FOUND"


def test_cli_serve_rejects_non_loopback_host(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`rpc-native serve --host 0.0.0.0` fails immediately with structured error code."""
    proj_dir, *_ = _build_fixture_project(tmp_path)
    rc = cli_main(["serve", str(proj_dir), "--host", "0.0.0.0", "--json"])
    assert rc == 1
    err_out = capsys.readouterr().err
    assert "NON_LOOPBACK_HOST_FORBIDDEN" in err_out


def test_cli_serve_emits_ready_handshake_with_random_token_and_serves_loopback(
    tmp_path: Path,
) -> None:
    """Real `rpc-native serve --json` prints ready handshake token and enforces 401/200 over TCP."""
    proj_dir, drv_id, *_ = _build_fixture_project(tmp_path)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "rpc_native.cli",
            "serve",
            str(proj_dir),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--json",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        assert ready_line, f"Server exited early: {proc.stderr.read() if proc.stderr else ''}"
        info = json.loads(ready_line)
        assert info["host"] == "127.0.0.1"
        assert info["port"] == port
        token = info["bearer_token"]
        assert isinstance(token, str) and len(token) >= 32

        base_url = f"http://127.0.0.1:{port}"
        r_unauth = httpx.get(f"{base_url}/api/v1/project", timeout=5.0)
        assert r_unauth.status_code == 401

        r_ok = httpx.get(
            f"{base_url}/api/v1/signals/raw/{drv_id}/slice?start=30&stop=2500&bins=20",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5.0,
        )
        assert r_ok.status_code == 200
        decoded = decode_waveform_frame(r_ok.content)
        assert int(np.min(decoded.channels[0].sample_indices)) >= 30
        assert int(np.max(decoded.channels[0].sample_indices)) < 2500
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5.0)
