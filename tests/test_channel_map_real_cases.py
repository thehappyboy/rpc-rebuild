"""Real-case regression tests for ChannelMap, units, and computed channels against reference/.

Skips cleanly when neither RPC_NATIVE_REFERENCE_DIR nor REPO_ROOT/reference exists.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelSourceRef,
    ChannelTransform,
    LogicalChannel,
    PhysicalQuantity,
    SideChannelSpec,
    analyze_unit_text,
    extract_identification_axes,
)
from rpc_native.project import INDEX_FILENAME, ProjectStore

_CASE_ROOT = Path("RPC Technology/1_Tools/8_Case Signals")


def test_real_case6_volts_accel_blocks_engineering_eval_but_allows_raw_voltage(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """case6/simult_L0_rsp_2ch_ext.tim has Accel desc + Volts unit -> UNIT_VOLTS_NO_SENSITIVITY."""
    case6_path = reference_dir / _CASE_ROOT / "case6/simult_L0_rsp_2ch_ext.tim"
    assert case6_path.is_file()

    proj_dir = tmp_path / "proj_case6"
    with ProjectStore.init_project(proj_dir, name="Case6Volts") as store:
        raw_sig = store.import_raw_signal(case6_path)
        assert len(raw_sig.channels) == 2
        assert raw_sig.channels[0].raw_units == "Volts"
        assert "Accel" in raw_sig.channels[0].raw_desc

        channels = tuple(
            LogicalChannel(
                logical_id=f"VERT_{ch.raw_index}_ACCEL",
                display_name=ch.raw_desc,
                source_kind="direct",
                identification_role="response",
                physical_quantity=PhysicalQuantity(
                    location=f"VERT_{ch.raw_index}",
                    dimension="acceleration",
                    coordinate_frame="vehicle_sae",
                    reference_end="ground",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=raw_sig.id,
                        raw_index=ch.raw_index,
                        raw_map=ch.raw_map,
                        raw_desc=ch.raw_desc,
                        raw_units=ch.raw_units,
                    ),
                    effective_unit=ch.raw_units,
                ),
            )
            for ch in raw_sig.channels
        )
        cmap = store.save_channel_map("Case6_Uncalibrated", channels)
        report = store.validate_channel_map(cmap.id)

        assert report.blocked
        assert report.engineering_evaluation_blocked
        assert set(report.raw_voltage_inspectable_channels) == {"VERT_1_ACCEL", "VERT_2_ACCEL"}
        volts_diags = [d for d in report.diagnostics if d.code == "UNIT_VOLTS_NO_SENSITIVITY"]
        assert len(volts_diags) == 2
        # Raw voltage browsing still works without error.
        sl = store.read_raw_signal_slice(raw_sig.id, 0, 16)
        assert sl.data.shape == (2, 16)


def test_real_case1_fig8_preserves_embedded_direction_units(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """case1/Fig8_11ch preserves kN +Aft / kNm +About_Aft / DEGREES +Right_Turn verbatim."""
    fig8_path = reference_dir / _CASE_ROOT / "case1/Fig8_11ch_BigStr_kN_204p8_edt.tim"
    assert fig8_path.is_file()

    proj_dir = tmp_path / "proj_fig8"
    with ProjectStore.init_project(proj_dir, name="Case1Fig8") as store:
        raw_sig = store.import_raw_signal(fig8_path)
        assert raw_sig.channels[0].raw_units == "kN +Aft"
        assert raw_sig.channels[3].raw_units == "kNm +About_Aft"
        assert raw_sig.channels[10].raw_units == "DEGREES +Right_Turn"

        u_fx = analyze_unit_text(raw_sig.channels[0].raw_units)
        assert u_fx.raw_units == "kN +Aft"
        assert u_fx.base_unit == "kN"
        assert u_fx.embedded_direction == "+Aft"
        assert u_fx.dimension == "force"

        u_mx = analyze_unit_text(raw_sig.channels[3].raw_units)
        assert u_mx.raw_units == "kNm +About_Aft"
        assert u_mx.dimension == "moment"

        u_ang = analyze_unit_text(raw_sig.channels[10].raw_units)
        assert u_ang.raw_units == "DEGREES +Right_Turn"
        assert u_ang.dimension == "angle"

        ch_fx = LogicalChannel(
            logical_id="LF_FX",
            display_name=raw_sig.channels[0].raw_desc,
            source_kind="direct",
            identification_role="response",
            physical_quantity=PhysicalQuantity(
                location="LF_HUB",
                dimension="force",
                coordinate_frame="vehicle_sae",
                reference_end="ground",
                positive_direction_def="aft_positive",
            ),
            road_side=SideChannelSpec(
                source_channel_ref=ChannelSourceRef(
                    signal_id=raw_sig.id,
                    raw_index=1,
                    raw_map=raw_sig.channels[0].raw_map,
                    raw_desc=raw_sig.channels[0].raw_desc,
                    raw_units=raw_sig.channels[0].raw_units,
                ),
                location="LF_HUB",
                effective_unit=raw_sig.channels[0].raw_units,
                confirmation=ChannelConfirmation(status="confirmed", confirmed_by="engineer"),
            ),
        )
        cmap = store.save_channel_map("Fig8_LF_FX", (ch_fx,))
        loaded = store.get_channel_map(cmap.id)
        assert loaded.channels[0].road_side is not None
        assert loaded.channels[0].road_side.source_channel_ref is not None
        assert loaded.channels[0].road_side.source_channel_ref.raw_units == "kN +Aft"
        rep = store.validate_channel_map(cmap.id)
        assert rep.ok
        assert not rep.blocked


def test_real_case5_rear_brk_channel_map_computed_and_relocation(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    """case5/Rear_Brk 8x8 ChannelMap + computed channel + relocation + sqlite rebuild."""
    drv_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    rsp_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_RSP.tim"
    assert drv_path.is_file()
    assert rsp_path.is_file()

    origin = tmp_path / "rear_brk_origin"
    with ProjectStore.init_project(origin, name="RearBrkMap") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)

        channels: list[LogicalChannel] = []
        for ch in s_drv.channels:
            drv_dim = analyze_unit_text(ch.raw_units).dimension or "displacement"
            channels.append(
                LogicalChannel(
                    logical_id=f"DRV_{ch.raw_index}",
                    display_name=ch.raw_desc,
                    source_kind="direct",
                    identification_role="drive",
                    physical_quantity=PhysicalQuantity(
                        location=f"ACT_{ch.raw_index}",
                        dimension=drv_dim,
                        positive_direction_def="rig_positive",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(
                            signal_id=s_drv.id,
                            raw_index=ch.raw_index,
                            raw_desc=ch.raw_desc,
                            raw_units=ch.raw_units,
                        ),
                        effective_unit=ch.raw_units,
                    ),
                )
            )
        for ch in s_rsp.channels:
            rsp_dim = analyze_unit_text(ch.raw_units).dimension or "force"
            channels.append(
                LogicalChannel(
                    logical_id=f"RSP_{ch.raw_index}",
                    display_name=ch.raw_desc,
                    source_kind="direct",
                    identification_role="response",
                    physical_quantity=PhysicalQuantity(
                        location=f"SENS_{ch.raw_index}",
                        dimension=rsp_dim,
                        positive_direction_def="up_positive",
                    ),
                    rig_side=SideChannelSpec(
                        source_channel_ref=ChannelSourceRef(
                            signal_id=s_rsp.id,
                            raw_index=ch.raw_index,
                            raw_desc=ch.raw_desc,
                            raw_units=ch.raw_units,
                        ),
                        effective_unit=ch.raw_units,
                    ),
                )
            )
        # Add a computed difference channel between RSP_1 and RSP_2.
        channels.append(
            LogicalChannel(
                logical_id="RSP_DIFF_1_2",
                display_name="RSP1 - RSP2",
                source_kind="computed",
                identification_role="monitor",
                expression="RSP_1 - RSP_2",
                physical_quantity=PhysicalQuantity(
                    location="DIFF_1_2",
                    dimension="force",
                    positive_direction_def="ch1_minus_ch2",
                ),
            )
        )

        v1 = store.save_channel_map("RearBrk_8x8", channels)
        axes = extract_identification_axes(v1)
        assert len(axes.drive_ids) == 8
        assert len(axes.response_ids) == 8
        assert axes.monitor_ids == ("RSP_DIFF_1_2",)

        # Evaluate computed channel over first 128 valid samples and compare against direct slice.
        eval_res = store.evaluate_channel_map_computed(v1.id, start=0, stop=128)
        assert not eval_res.blocked_channels
        raw_slice = store.read_raw_signal_slice(s_rsp.id, 0, 128)
        expected_diff = raw_slice.data[0] - raw_slice.data[1]
        np.testing.assert_allclose(eval_res.values["RSP_DIFF_1_2"], expected_diff, atol=1e-12)

        # Save v2 with a project transform on one channel (parent_id=v1.id).
        v2_channels = list(channels)
        v2_channels[0] = v2_channels[0].model_copy(
            update={
                "rig_side": v2_channels[0].rig_side.model_copy(  # type: ignore[union-attr]
                    update={"project_transforms": (ChannelTransform(kind="scale", factor=1.0),)}
                )
            }
        )
        v2 = store.save_channel_map("RearBrk_8x8_v2", v2_channels, parent_id=v1.id)
        before_cmaps = store.list_channel_maps()

    # Relocate project, delete project.sqlite, reopen -> auto-rebuilds ChannelMaps cleanly.
    relocated = tmp_path / "rear_brk_relocated"
    shutil.copytree(origin, relocated)
    (relocated / INDEX_FILENAME).unlink()
    with ProjectStore.open(relocated, require_writer=True) as rel_store:
        assert rel_store.recovery_report.index_rebuilt
        assert rel_store.recovery_report.index_rebuild_report is not None
        assert rel_store.recovery_report.index_rebuild_report.channel_map_count == 2
        assert rel_store.list_channel_maps() == before_cmaps
        assert rel_store.get_channel_map(v1.id) == v1
        assert rel_store.get_channel_map(v2.id) == v2
