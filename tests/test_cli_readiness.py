"""CLI tests for `rpc-native check-readiness` (human text & --json)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import make_synthetic_rpc3
from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelSourceRef,
    LogicalChannel,
    PhysicalQuantity,
    SideChannelSpec,
)
from rpc_native.cli import main
from rpc_native.project import ProjectStore


def _make_confirmed_pair_project(tmp_path: Path) -> tuple[Path, str, str, str]:
    drv_path = make_synthetic_rpc3(
        tmp_path,
        "drv.tim",
        time_type="DRIVE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        units=["mm", "mm"],
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp.tim",
        time_type="RESPONSE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        units=["kN", "kN"],
    )
    proj_dir = tmp_path / "proj"
    conf = ChannelConfirmation(status="confirmed", confirmed_by="engineer")
    with ProjectStore.init_project(proj_dir, name="CliReadiness") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = (
            LogicalChannel(
                logical_id="DRV_1",
                source_kind="direct",
                identification_role="drive",
                physical_quantity=PhysicalQuantity(
                    location="ACT_1",
                    dimension="displacement",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_drv.id, raw_index=1, raw_units="mm"
                    ),
                    location="ACT_1",
                    effective_unit="mm",
                    confirmation=conf,
                ),
            ),
            LogicalChannel(
                logical_id="RSP_1",
                source_kind="direct",
                identification_role="response",
                physical_quantity=PhysicalQuantity(
                    location="HUB_1",
                    dimension="force",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_rsp.id, raw_index=1, raw_units="kN"
                    ),
                    location="HUB_1",
                    effective_unit="kN",
                    confirmation=conf,
                ),
            ),
        )
        cmap = store.save_channel_map("Pair1x1", channels)
        return proj_dir, s_drv.id, s_rsp.id, cmap.id


def test_cli_check_readiness_json_and_human_for_confirmed_pair(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proj_dir, drv_id, rsp_id, cmap_id = _make_confirmed_pair_project(tmp_path)

    rc_json = main(
        [
            "check-readiness",
            str(proj_dir),
            "--drive-signal",
            drv_id,
            "--response-signal",
            rsp_id,
            "--channel-map",
            cmap_id,
            "--json",
        ]
    )
    assert rc_json == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["levels"] == {
        "decodable": "OK",
        "inspectable": "OK",
        "model_ready": "OK",
        "drive_ready": "BLOCKED",
    }
    diag_codes = {d["code"] for d in payload["diagnostics"]}
    assert "TAIL_PADDING_EXCLUDED" in diag_codes
    assert "MISSING_CONTROL_OBJECTIVE" in diag_codes

    rc_text = main(
        [
            "check-readiness",
            str(proj_dir),
            "--drive-signal",
            drv_id,
            "--response-signal",
            rsp_id,
            "--channel-map",
            cmap_id,
        ]
    )
    assert rc_text == 0
    human_out = capsys.readouterr().out
    assert "decodable:" in human_out
    assert "model_ready:" in human_out
    assert "OK" in human_out
    assert "TAIL_PADDING_EXCLUDED" in human_out


def test_cli_check_readiness_drive_only_reports_no_paired_response(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proj_dir, drv_id, _, _ = _make_confirmed_pair_project(tmp_path)
    rc = main(["check-readiness", str(proj_dir), "--drive-signal", drv_id, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["levels"]["decodable"] == "OK"
    assert payload["levels"]["inspectable"] == "OK"
    assert payload["levels"]["model_ready"] == "BLOCKED"
    assert payload["levels"]["drive_ready"] == "BLOCKED"
    assert any(d["code"] == "NO_PAIRED_RESPONSE" for d in payload["diagnostics"])


def test_cli_check_readiness_error_when_no_signal_or_unknown_id(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    proj_dir, _, _, _ = _make_confirmed_pair_project(tmp_path)

    rc_missing = main(["check-readiness", str(proj_dir), "--json"])
    assert rc_missing == 1
    err_payload = json.loads(capsys.readouterr().err)
    assert err_payload["code"] == "NO_SIGNAL_SPECIFIED"

    rc_unknown = main(
        ["check-readiness", str(proj_dir), "--drive-signal", "nonexistent-id", "--json"]
    )
    assert rc_unknown == 1
    err_payload2 = json.loads(capsys.readouterr().err)
    assert err_payload2["code"] == "SIGNAL_NOT_FOUND"
