"""Real-case readiness regression tests against read-only reference/ data (Ticket 04).

Skips cleanly when neither RPC_NATIVE_REFERENCE_DIR nor REPO_ROOT/reference exists.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelSourceRef,
    LogicalChannel,
    PhysicalQuantity,
    SideChannelSpec,
    analyze_unit_text,
)
from rpc_native.cli import main
from rpc_native.project import ProjectStore

_CASE_ROOT = Path("RPC Technology/1_Tools/8_Case Signals")
_EDM_ROOT = Path("RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1")


def _confirmed() -> ChannelConfirmation:
    return ChannelConfirmation(
        status="confirmed",
        confirmed_by="engineer",
        confirmed_at="2026-12-23T00:00:00Z",
        evidence_note="verified against rig sign convention",
    )


def test_real_case5_rear_brk_c08_model_ready_ok_with_1024_pad_info(
    reference_dir: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC2 & C08: case5/Rear_Brk + confirmed 8x8 ChannelMap -> model_ready=OK + 1024 pad info."""
    drv_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    rsp_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_RSP.tim"
    assert drv_path.is_file()
    assert rsp_path.is_file()

    proj_dir = tmp_path / "proj_rear_brk"
    with ProjectStore.init_project(proj_dir, name="RearBrkReadiness") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        assert s_drv.tail_pad_samples == 1024
        assert s_rsp.tail_pad_samples == 1024

        channels: list[LogicalChannel] = []
        for ch in s_drv.channels:
            dim = analyze_unit_text(ch.raw_units).dimension or "displacement"
            channels.append(
                LogicalChannel(
                    logical_id=f"DRV_{ch.raw_index}",
                    display_name=ch.raw_desc,
                    source_kind="direct",
                    identification_role="drive",
                    physical_quantity=PhysicalQuantity(
                        location=f"ACT_{ch.raw_index}",
                        dimension=dim,
                        positive_direction_def="rig_positive",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(
                            signal_id=s_drv.id,
                            raw_index=ch.raw_index,
                            raw_desc=ch.raw_desc,
                            raw_units=ch.raw_units,
                        ),
                        location=f"ACT_{ch.raw_index}",
                        effective_unit=ch.raw_units,
                        confirmation=_confirmed(),
                    ),
                )
            )
        for ch in s_rsp.channels:
            dim = analyze_unit_text(ch.raw_units).dimension or "force"
            channels.append(
                LogicalChannel(
                    logical_id=f"RSP_{ch.raw_index}",
                    display_name=ch.raw_desc,
                    source_kind="direct",
                    identification_role="response",
                    physical_quantity=PhysicalQuantity(
                        location=f"SENS_{ch.raw_index}",
                        dimension=dim,
                        positive_direction_def="up_positive",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(
                            signal_id=s_rsp.id,
                            raw_index=ch.raw_index,
                            raw_desc=ch.raw_desc,
                            raw_units=ch.raw_units,
                        ),
                        location=f"SENS_{ch.raw_index}",
                        effective_unit=ch.raw_units,
                        confirmation=_confirmed(),
                    ),
                )
            )
        cmap = store.save_channel_map("RearBrk_8x8_Confirmed", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "OK"
    assert report.levels.drive_ready == "BLOCKED"

    pad_infos = [d for d in report.diagnostics if d.code == "TAIL_PADDING_EXCLUDED"]
    assert len(pad_infos) == 2
    assert all(d.severity == "info" for d in pad_infos)
    assert all(d.evidence["tail_pad_samples"] == 1024 for d in pad_infos)
    assert all(d.evidence["valid_samples"] == 82944 for d in pad_infos)

    # Verify CLI check-readiness --json agrees on the same project.
    rc = main(
        [
            "check-readiness",
            str(proj_dir),
            "--drive-signal",
            s_drv.id,
            "--response-signal",
            s_rsp.id,
            "--channel-map",
            cmap.id,
            "--json",
        ]
    )
    assert rc == 0
    cli_payload = json.loads(capsys.readouterr().out)
    assert cli_payload["levels"]["model_ready"] == "OK"
    assert any(
        d["code"] == "TAIL_PADDING_EXCLUDED" and d["evidence"]["tail_pad_samples"] == 1024
        for d in cli_payload["diagnostics"]
    )


def test_real_case4_drive_only_blocks_model_ready_no_paired_response(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """AC3: case4/BRAKES_8CHAN_14_DRV.tim alone -> inspectable=OK, model_ready=BLOCKED."""
    case4_path = reference_dir / _CASE_ROOT / "case4/BRAKES_8CHAN_14_DRV.tim"
    assert case4_path.is_file()

    with ProjectStore.init_project(tmp_path / "proj_case4") as store:
        s_drv = store.import_raw_signal(case4_path)
        report = store.evaluate_readiness(drive_signal_id=s_drv.id)

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    assert any(d.code == "NO_PAIRED_RESPONSE" and d.severity == "block" for d in report.diagnostics)


def test_real_case6_volts_and_edm_incomplete_and_tamper(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """AC4 real cases: case6 Volts, EDM FRAMES='3:12', and 1-byte managed file tamper."""
    case6_path = reference_dir / _CASE_ROOT / "case6/simult_L0_rsp_2ch_ext.tim"
    edm_path = reference_dir / _EDM_ROOT / "right_mount_z/Uniaxial_Z_SISO_DRV_5mm_rsp.tim"
    drv_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    assert case6_path.is_file()
    assert edm_path.is_file()
    assert drv_path.is_file()

    with ProjectStore.init_project(tmp_path / "proj_anomalies") as store:
        s_case6 = store.import_raw_signal(case6_path)
        s_edm = store.import_raw_signal(edm_path)
        s_drv = store.import_raw_signal(drv_path)

        # 1. case6 Volts without sensitivity: inspectable=OK, model_ready=BLOCKED.
        volts_channels = tuple(
            LogicalChannel(
                logical_id=f"VERT_{ch.raw_index}_ACCEL",
                display_name=ch.raw_desc,
                source_kind="direct",
                identification_role="response",
                physical_quantity=PhysicalQuantity(
                    location=f"VERT_{ch.raw_index}",
                    dimension="acceleration",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_case6.id,
                        raw_index=ch.raw_index,
                        raw_desc=ch.raw_desc,
                        raw_units=ch.raw_units,
                    ),
                    location=f"VERT_{ch.raw_index}",
                    effective_unit=ch.raw_units,
                    confirmation=_confirmed(),
                ),
            )
            for ch in s_case6.channels
        )
        cmap_v = store.save_channel_map("Case6_Volts", volts_channels)
        rep_v = store.evaluate_readiness(response_signal_id=s_case6.id, channel_map_id=cmap_v.id)
        assert rep_v.levels.decodable == "OK"
        assert rep_v.levels.inspectable == "OK"
        assert rep_v.levels.model_ready == "BLOCKED"
        assert any(d.code == "UNIT_VOLTS_NO_SENSITIVITY" for d in rep_v.diagnostics)

        # 2. EDM FRAMES='3:12': inspectable=OK, model_ready=BLOCKED(INCOMPLETE_ACQUISITION).
        rep_edm = store.evaluate_readiness(response_signal_id=s_edm.id)
        assert rep_edm.levels.decodable == "OK"
        assert rep_edm.levels.inspectable == "OK"
        assert rep_edm.levels.model_ready == "BLOCKED"
        assert any(d.code == "INCOMPLETE_ACQUISITION" for d in rep_edm.diagnostics)

        # 3. 1-byte external tamper on managed copy -> SOURCE_HASH_MISMATCH blocks all 4 levels.
        assert s_drv.source_relpath is not None
        managed = store.root / Path(*s_drv.source_relpath.split("/"))
        os.chmod(managed, 0o644)
        buf = bytearray(managed.read_bytes())
        buf[-1] ^= 0xFF
        managed.write_bytes(bytes(buf))

        rep_tamper = store.evaluate_readiness(drive_signal_id=s_drv.id)
        assert rep_tamper.levels.decodable == "BLOCKED"
        assert rep_tamper.levels.inspectable == "BLOCKED"
        assert rep_tamper.levels.model_ready == "BLOCKED"
        assert rep_tamper.levels.drive_ready == "BLOCKED"
        assert any(d.code == "SOURCE_HASH_MISMATCH" for d in rep_tamper.diagnostics)
