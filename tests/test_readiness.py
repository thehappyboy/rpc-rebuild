"""Synthetic tests for four-level readiness evaluator via ProjectStore seam (Ticket 04)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import make_synthetic_rpc3
from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelSourceRef,
    ChannelTransform,
    LogicalChannel,
    OperatingLimits,
    PhysicalQuantity,
    SideChannelSpec,
)
from rpc_native.errors import ProjectStoreError
from rpc_native.project import ProjectStore


def _confirmed(by: str = "engineer") -> ChannelConfirmation:
    return ChannelConfirmation(
        status="confirmed",
        confirmed_by=by,
        confirmed_at="2026-12-23T00:00:00+00:00",
        evidence_note="verified against rig sign convention",
    )


def _build_pair_channels(
    drive_signal_id: str,
    response_signal_id: str,
    *,
    confirmed: bool = True,
    with_drive_ready_metadata: bool = False,
) -> tuple[LogicalChannel, ...]:
    conf = _confirmed() if confirmed else ChannelConfirmation(status="unverified")
    channels: list[LogicalChannel] = []
    for idx in (1, 2):
        channels.append(
            LogicalChannel(
                logical_id=f"DRV_{idx}",
                display_name=f"Actuator {idx}",
                source_kind="direct",
                identification_role="drive",
                physical_quantity=PhysicalQuantity(
                    location=f"ACT_{idx}",
                    dimension="displacement",
                    coordinate_frame="vehicle_sae",
                    reference_end="ground",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=drive_signal_id,
                        raw_index=idx,
                        raw_desc=f"Drive {idx}",
                        raw_units="mm",
                    ),
                    location=f"ACT_{idx}",
                    effective_unit="mm",
                    full_scale=50.0 if with_drive_ready_metadata else None,
                    full_scale_source="rig_profile" if with_drive_ready_metadata else None,
                    operating_limits=(
                        OperatingLimits(lower=-45.0, upper=45.0, unit="mm")
                        if with_drive_ready_metadata
                        else None
                    ),
                    confirmation=conf,
                ),
            )
        )
    for idx in (1, 2):
        road_side = (
            SideChannelSpec(
                source_channel_ref=ChannelSourceRef(
                    signal_id=response_signal_id,
                    raw_index=idx,
                    raw_desc=f"Road Resp {idx}",
                    raw_units="kN",
                ),
                location=f"HUB_{idx}",
                effective_unit="kN",
                confirmation=conf,
            )
            if with_drive_ready_metadata
            else None
        )
        channels.append(
            LogicalChannel(
                logical_id=f"RSP_{idx}",
                display_name=f"Force {idx}",
                source_kind="direct",
                identification_role="response",
                physical_quantity=PhysicalQuantity(
                    location=f"HUB_{idx}",
                    dimension="force",
                    coordinate_frame="vehicle_sae",
                    reference_end="ground",
                    positive_direction_def="up_positive",
                ),
                road_side=road_side,
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=response_signal_id,
                        raw_index=idx,
                        raw_desc=f"Resp {idx}",
                        raw_units="kN",
                    ),
                    location=f"HUB_{idx}",
                    effective_unit="kN",
                    confirmation=conf,
                ),
            )
        )
    return tuple(channels)


def test_confirmed_pair_with_odd_frame_padding_reaches_model_ready_ok(tmp_path: Path) -> None:
    """Confirmed drive+response pair with zero tail padding -> model_ready=OK + info note."""
    drv_path = make_synthetic_rpc3(
        tmp_path,
        "drv.tim",
        time_type="DRIVE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        units=["mm", "mm"],
        descs=["Drive 1", "Drive 2"],
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp.tim",
        time_type="RESPONSE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        units=["kN", "kN"],
        descs=["Resp 1", "Resp 2"],
    )

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "Pair2x2",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=True),
        )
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
    assert all(d.evidence["tail_pad_samples"] == 4 for d in pad_infos)

    drive_block_codes = {
        d.code
        for d in report.diagnostics
        if d.severity == "block" and "drive_ready" in d.affected_levels
    }
    assert "MISSING_CONTROL_OBJECTIVE" in drive_block_codes
    assert "MISSING_FULL_SCALE" in drive_block_codes
    assert "MISSING_OPERATING_LIMITS" in drive_block_codes
    assert "MISSING_TARGET_RESPONSE_MAPPING" in drive_block_codes


def test_full_drive_ready_reaches_ok_with_control_objective_and_limits(tmp_path: Path) -> None:
    """Target mapping, FullScale, operating limits, and ControlObjective -> drive_ready=OK."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "FullDriveReady",
            _build_pair_channels(
                s_drv.id, s_rsp.id, confirmed=True, with_drive_ready_metadata=True
            ),
        )
        obj_id = "co_001"
        obj_path = store.root / "profiles" / "control_objectives" / f"{obj_id}.json"
        obj_path.write_text(
            json.dumps({"id": obj_id, "kind": "control_objective", "band_hz": [0.5, 50.0]}),
            encoding="utf-8",
        )
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
            control_objective_id=obj_id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "OK"
    assert report.levels.drive_ready == "OK"
    assert not any(d.severity == "block" for d in report.diagnostics)


def test_drive_only_blocks_model_ready_with_no_paired_response(tmp_path: Path) -> None:
    """Drive-only -> decodable=OK, inspectable=OK, model_ready=BLOCKED(NO_PAIRED_RESPONSE)."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv_only.tim", time_type="DRIVE", units=["mm", "mm"])
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        report = store.evaluate_readiness(drive_signal_id=s_drv.id)

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    codes = {d.code for d in report.diagnostics if d.severity == "block"}
    assert "NO_PAIRED_RESPONSE" in codes
    no_resp = next(d for d in report.diagnostics if d.code == "NO_PAIRED_RESPONSE")
    assert no_resp.unblock_action


def test_response_only_blocks_model_ready_with_no_paired_drive(tmp_path: Path) -> None:
    """Response-only -> decodable=OK, inspectable=OK, model_ready=BLOCKED(NO_PAIRED_DRIVE)."""
    rsp_path = make_synthetic_rpc3(
        tmp_path, "rsp_only.tim", time_type="RESPONSE", units=["kN", "kN"]
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_rsp = store.import_raw_signal(rsp_path)
        report = store.evaluate_readiness(response_signal_id=s_rsp.id)

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    assert any(d.code == "NO_PAIRED_DRIVE" and d.severity == "block" for d in report.diagnostics)


def test_no_signals_specified_raises_structured_error(tmp_path: Path) -> None:
    with (
        ProjectStore.init_project(tmp_path / "proj") as store,
        pytest.raises(ProjectStoreError) as exc_info,
    ):
        store.evaluate_readiness()
    assert exc_info.value.code == "NO_SIGNAL_SPECIFIED"


def test_anomaly_sample_rate_and_valid_length_mismatch(tmp_path: Path) -> None:
    """SAMPLE_RATE_MISMATCH and VALID_LENGTH_MISMATCH block model_ready, keep inspectable=OK."""
    drv_path = make_synthetic_rpc3(
        tmp_path,
        "drv.tim",
        time_type="DRIVE",
        delta_t="0.0048828125",
        frames="2",
        pts_per_frame=4,
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp.tim",
        time_type="RESPONSE",
        delta_t="0.00244140625",
        frames="3",
        pts_per_frame=4,
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "Pair",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=True),
        )
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    codes = {d.code for d in report.diagnostics if d.severity == "block"}
    assert "SAMPLE_RATE_MISMATCH" in codes
    assert "VALID_LENGTH_MISMATCH" in codes


def test_anomaly_incomplete_acquisition_blocks_modeling_allows_inspection(tmp_path: Path) -> None:
    """FRAMES='3:12' -> decodable=OK, inspectable=OK, model_ready=BLOCKED."""
    drv_path = make_synthetic_rpc3(
        tmp_path, "drv.tim", time_type="DRIVE", frames="3", pts_per_frame=4, pts_per_group=4
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path, "rsp.tim", time_type="RESPONSE", frames="3:12", pts_per_frame=4, pts_per_group=4
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "Pair",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=True),
        )
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    inc = [d for d in report.diagnostics if d.code == "INCOMPLETE_ACQUISITION"]
    assert len(inc) == 1
    assert inc[0].signal_id == s_rsp.id
    assert inc[0].evidence["frames_completed"] == 3
    assert inc[0].evidence["frames_planned"] == 12


def test_anomaly_nonzero_tail_padding_warns_inspectable_and_model_ready(tmp_path: Path) -> None:
    """Non-zero tail padding emits WARN on inspectable and model_ready without blocking decode."""
    drv_path = make_synthetic_rpc3(
        tmp_path,
        "drv.tim",
        time_type="DRIVE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        tail_pad_override={2: [99]},
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp.tim",
        time_type="RESPONSE",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "Pair",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=True),
        )
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "WARN"
    assert report.levels.model_ready == "WARN"
    warn_diag = next(d for d in report.diagnostics if d.code == "NONZERO_TAIL_PADDING")
    assert warn_diag.severity == "warn"
    assert warn_diag.channel_indices == (2,)


def test_anomaly_volts_no_sensitivity_blocks_model_ready_allows_inspectable(tmp_path: Path) -> None:
    """UNIT_VOLTS_NO_SENSITIVITY blocks model_ready/drive_ready while keeping inspectable=OK."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp_v.tim",
        time_type="RESPONSE",
        units=["Volts", "Volts"],
        descs=["Vert 1 Accel", "Vert 2 Accel"],
    )
    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        # Replace RSP_1 with Volts + Accel desc without calibration transform.
        channels[2] = LogicalChannel(
            logical_id="RSP_1",
            display_name="Vert 1 Accel",
            source_kind="direct",
            identification_role="response",
            physical_quantity=PhysicalQuantity(
                location="HUB_1",
                dimension="acceleration",
                positive_direction_def="up_positive",
            ),
            rig_side=SideChannelSpec(
                source_channel_ref=ChannelSourceRef(
                    signal_id=s_rsp.id,
                    raw_index=1,
                    raw_desc="Vert 1 Accel",
                    raw_units="Volts",
                ),
                location="HUB_1",
                effective_unit="Volts",
                confirmation=_confirmed(),
            ),
        )
        cmap = store.save_channel_map("VoltsMap", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    volts = [d for d in report.diagnostics if d.code == "UNIT_VOLTS_NO_SENSITIVITY"]
    assert len(volts) == 1
    assert volts[0].logical_ids == ("RSP_1",)


def test_anomaly_unconfirmed_sign_and_double_sign_flip(tmp_path: Path) -> None:
    """UNCONFIRMED_SIGN and DOUBLE_SIGN_FLIP_RISK block model_ready & drive_ready."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)

        # Case 1: unconfirmed sign
        cmap_unconf = store.save_channel_map(
            "Unconfirmed",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=False),
        )
        rep_unconf = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap_unconf.id,
        )
        assert rep_unconf.levels.decodable == "OK"
        assert rep_unconf.levels.inspectable == "OK"
        assert rep_unconf.levels.model_ready == "BLOCKED"
        assert any(d.code == "UNCONFIRMED_SIGN" for d in rep_unconf.diagnostics)

        # Case 2: double sign flip
        channels_flip = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        assert channels_flip[2].rig_side is not None
        channels_flip[2] = channels_flip[2].model_copy(
            update={
                "rig_side": channels_flip[2].rig_side.model_copy(
                    update={
                        "acquired_transforms": (
                            ChannelTransform(
                                kind="sign",
                                factor=-1.0,
                                to_convention="up_positive",
                                target_direction_satisfied=True,
                            ),
                        ),
                        "project_transforms": (ChannelTransform(kind="sign", factor=-1.0),),
                    }
                )
            }
        )
        cmap_flip = store.save_channel_map("DoubleFlip", channels_flip)
        rep_flip = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap_flip.id,
        )
        assert rep_flip.levels.decodable == "OK"
        assert rep_flip.levels.inspectable == "OK"
        assert rep_flip.levels.model_ready == "BLOCKED"
        assert any(d.code == "DOUBLE_SIGN_FLIP_RISK" for d in rep_flip.diagnostics)


def test_anomaly_computed_channel_missing_source_blocks_model_ready(tmp_path: Path) -> None:
    """Computed response channel missing one end -> COMPUTED_MISSING_SOURCE blocks model_ready."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        channels.append(
            LogicalChannel(
                logical_id="REL_DISP",
                display_name="Wheel - Body",
                source_kind="computed",
                identification_role="response",
                expression="RSP_1 - CH_BODY_MISSING",
                physical_quantity=PhysicalQuantity(
                    location="LF_SUSP",
                    dimension="force",
                    positive_direction_def="compression_positive",
                ),
            )
        )
        cmap = store.save_channel_map("MissingEnd", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    missing = [d for d in report.diagnostics if d.code == "COMPUTED_MISSING_SOURCE"]
    assert len(missing) == 1
    assert missing[0].logical_ids == ("REL_DISP",)


def test_anomaly_external_tamper_blocks_all_four_levels(tmp_path: Path) -> None:
    """1-byte external modification triggers SOURCE_HASH_MISMATCH and blocks all 4 levels."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        cmap = store.save_channel_map(
            "Pair",
            _build_pair_channels(s_drv.id, s_rsp.id, confirmed=True),
        )
        assert s_drv.source_relpath is not None
        managed_file = store.root / Path(*s_drv.source_relpath.split("/"))
        os.chmod(managed_file, 0o644)
        raw_bytes = bytearray(managed_file.read_bytes())
        raw_bytes[-1] ^= 0x01
        managed_file.write_bytes(bytes(raw_bytes))

        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "BLOCKED"
    assert report.levels.inspectable == "BLOCKED"
    assert report.levels.model_ready == "BLOCKED"
    assert report.levels.drive_ready == "BLOCKED"
    tamper = [d for d in report.diagnostics if d.code == "SOURCE_HASH_MISMATCH"]
    assert len(tamper) == 1
    assert tamper[0].signal_id == s_drv.id


def test_pure_unconfirmed_monitor_does_not_block_model_ready(tmp_path: Path) -> None:
    """C01 purity: adding an unconfirmed pure monitor channel leaves model_ready=OK."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        channels.append(
            LogicalChannel(
                logical_id="MON_AUX_FORCE",
                display_name="Aux Force Monitor",
                source_kind="direct",
                identification_role="monitor",
                isolated_monitor=True,
                physical_quantity=PhysicalQuantity(
                    location="AUX_MOUNT",
                    dimension="force",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_rsp.id,
                        raw_index=1,
                        raw_desc="Aux Force",
                        raw_units="kN",
                    ),
                    location="AUX_MOUNT",
                    effective_unit="kN",
                    confirmation=ChannelConfirmation(status="unverified"),
                ),
            )
        )
        cmap = store.save_channel_map("WithMonitor", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "OK"


def test_r1_isolated_monitor_volts_does_not_block_model_ready(tmp_path: Path) -> None:
    """M0 §4 / Spec R1 #1: isolated monitor Volts channel must not block model_ready."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        channels.append(
            LogicalChannel(
                logical_id="MON_VOLTS_ACCEL",
                display_name="Aux Vert Accel",
                source_kind="direct",
                identification_role="monitor",
                isolated_monitor=True,
                physical_quantity=PhysicalQuantity(
                    location="AUX_HUB",
                    dimension="acceleration",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_rsp.id,
                        raw_index=2,
                        raw_desc="Aux Vert Accel",
                        raw_units="Volts",
                    ),
                    location="AUX_HUB",
                    effective_unit="Volts",
                    confirmation=ChannelConfirmation(status="unverified"),
                ),
            )
        )
        cmap = store.save_channel_map("IsolatedMonitorVolts", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.decodable == "OK"
    assert report.levels.inspectable == "OK"
    assert report.levels.model_ready == "OK"
    volts = [d for d in report.diagnostics if d.code == "UNIT_VOLTS_NO_SENSITIVITY"]
    assert len(volts) == 1
    assert volts[0].affected_levels == ()


def test_r1_drive_ready_requires_full_scale_source_and_nonempty_limits(tmp_path: Path) -> None:
    """Standards R1 #2: missing full_scale_source or empty OperatingLimits() blocks drive_ready."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(
            _build_pair_channels(
                s_drv.id, s_rsp.id, confirmed=True, with_drive_ready_metadata=True
            )
        )
        assert channels[0].rig_side is not None
        channels[0] = channels[0].model_copy(
            update={
                "rig_side": channels[0].rig_side.model_copy(
                    update={
                        "full_scale_source": None,
                        "operating_limits": OperatingLimits(lower=None, upper=None, unit="mm"),
                    }
                )
            }
        )
        cmap = store.save_channel_map("PartialDriveMeta", channels)
        obj_id = "co_001"
        obj_path = store.root / "profiles" / "control_objectives" / f"{obj_id}.json"
        obj_path.write_text(json.dumps({"id": obj_id}), encoding="utf-8")

        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
            control_objective_id=obj_id,
        )

    assert report.levels.model_ready == "OK"
    assert report.levels.drive_ready == "BLOCKED"
    codes = {d.code for d in report.diagnostics if "drive_ready" in d.affected_levels}
    assert "MISSING_FULL_SCALE" in codes
    assert "MISSING_OPERATING_LIMITS" in codes


def test_r1_extra_signal_timebase_mismatch_and_invalid_id_not_swallowed(tmp_path: Path) -> None:
    """Standards R1 #1 & Spec R1 #2: extra signal timebase mismatch & corrupt/invalid ID error."""
    drv_path = make_synthetic_rpc3(
        tmp_path, "drv.tim", time_type="DRIVE", delta_t="0.0048828125", frames="2", pts_per_frame=4
    )
    rsp_path = make_synthetic_rpc3(
        tmp_path,
        "rsp.tim",
        time_type="RESPONSE",
        delta_t="0.0048828125",
        frames="2",
        pts_per_frame=4,
    )
    aux_path = make_synthetic_rpc3(
        tmp_path,
        "aux.tim",
        time_type="RESPONSE",
        delta_t="0.00244140625",
        frames="3",
        pts_per_frame=4,
    )

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        s_aux = store.import_raw_signal(aux_path)

        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        channels.append(
            LogicalChannel(
                logical_id="RSP_AUX",
                source_kind="direct",
                identification_role="response",
                physical_quantity=PhysicalQuantity(
                    location="HUB_3",
                    dimension="force",
                    positive_direction_def="up_positive",
                ),
                rig_side=SideChannelSpec(
                    source_channel_ref=ChannelSourceRef(
                        signal_id=s_aux.id, raw_index=1, raw_units="kN"
                    ),
                    location="HUB_3",
                    effective_unit="kN",
                    confirmation=_confirmed(),
                ),
            )
        )
        cmap = store.save_channel_map("ExtraTimebaseMismatch", channels)
        rep = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )
        assert rep.levels.model_ready == "BLOCKED"
        codes = {d.code for d in rep.diagnostics}
        assert "SAMPLE_RATE_MISMATCH" in codes
        assert "VALID_LENGTH_MISMATCH" in codes

        # Corrupt extra signal ID (path traversal) must raise, not be swallowed as NOT_FOUND.
        bad_channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        assert bad_channels[2].rig_side is not None
        bad_channels[2] = bad_channels[2].model_copy(
            update={
                "rig_side": bad_channels[2].rig_side.model_copy(
                    update={
                        "source_channel_ref": ChannelSourceRef(
                            signal_id="../escape", raw_index=1, raw_units="kN"
                        )
                    }
                )
            }
        )
        cmap_bad = store.save_channel_map("BadExtraId", bad_channels)
        with pytest.raises(ProjectStoreError) as exc_info:
            store.evaluate_readiness(
                drive_signal_id=s_drv.id,
                response_signal_id=s_rsp.id,
                channel_map_id=cmap_bad.id,
            )
        assert exc_info.value.code == "INVALID_SIGNAL_ID"


def test_r1_control_objective_errors_and_sign_conflict_and_unconfirmed_target(
    tmp_path: Path,
) -> None:
    """Spec R1 #5: cover CONTROL_OBJECTIVE_NOT_FOUND/INVALID, SIGN_CONFLICT, UNCONFIRMED_TARGET."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(
            _build_pair_channels(
                s_drv.id, s_rsp.id, confirmed=True, with_drive_ready_metadata=True
            )
        )
        assert channels[2].road_side is not None
        channels[2] = channels[2].model_copy(
            update={
                "road_side": channels[2].road_side.model_copy(
                    update={"confirmation": ChannelConfirmation(status="unverified")}
                )
            }
        )
        cmap = store.save_channel_map("UnconfirmedTarget", channels)

        rep_missing_co = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
            control_objective_id="co_missing",
        )
        assert rep_missing_co.levels.model_ready == "OK"
        assert rep_missing_co.levels.drive_ready == "BLOCKED"
        codes_1 = {d.code for d in rep_missing_co.diagnostics}
        assert "CONTROL_OBJECTIVE_NOT_FOUND" in codes_1
        assert "UNCONFIRMED_TARGET_SIGN" in codes_1

        bad_co_path = store.root / "profiles" / "control_objectives" / "co_bad.json"
        bad_co_path.write_text("{not-json", encoding="utf-8")
        rep_bad_co = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
            control_objective_id="co_bad",
        )
        assert any(d.code == "CONTROL_OBJECTIVE_INVALID" for d in rep_bad_co.diagnostics)

        # SIGN_CONFLICT blocks model_ready & drive_ready.
        assert channels[0].rig_side is not None
        channels[0] = channels[0].model_copy(
            update={
                "rig_side": channels[0].rig_side.model_copy(
                    update={"confirmation": ChannelConfirmation(status="conflict")}
                )
            }
        )
        cmap_conflict = store.save_channel_map("SignConflict", channels)
        rep_conflict = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap_conflict.id,
        )
        assert rep_conflict.levels.model_ready == "BLOCKED"
        assert any(d.code == "SIGN_CONFLICT" for d in rep_conflict.diagnostics)


def test_computed_cycle_unblock_action_matches_diagnostic_code(tmp_path: Path) -> None:
    """Regression: COMPUTED_CYCLE_DETECTED must emit its dedicated unblock_action."""
    drv_path = make_synthetic_rpc3(tmp_path, "drv.tim", time_type="DRIVE", units=["mm", "mm"])
    rsp_path = make_synthetic_rpc3(tmp_path, "rsp.tim", time_type="RESPONSE", units=["kN", "kN"])

    with ProjectStore.init_project(tmp_path / "proj") as store:
        s_drv = store.import_raw_signal(drv_path)
        s_rsp = store.import_raw_signal(rsp_path)
        channels = list(_build_pair_channels(s_drv.id, s_rsp.id, confirmed=True))
        channels.extend(
            [
                LogicalChannel(
                    logical_id="CYC_A",
                    source_kind="computed",
                    identification_role="response",
                    expression="CYC_B + 1",
                    physical_quantity=PhysicalQuantity(
                        location="LF_SUSP",
                        dimension="force",
                        positive_direction_def="up_positive",
                    ),
                ),
                LogicalChannel(
                    logical_id="CYC_B",
                    source_kind="computed",
                    identification_role="response",
                    expression="CYC_A + 1",
                    physical_quantity=PhysicalQuantity(
                        location="LF_SUSP",
                        dimension="force",
                        positive_direction_def="up_positive",
                    ),
                ),
            ]
        )
        cmap = store.save_channel_map("CycleMap", channels)
        report = store.evaluate_readiness(
            drive_signal_id=s_drv.id,
            response_signal_id=s_rsp.id,
            channel_map_id=cmap.id,
        )

    assert report.levels.model_ready == "BLOCKED"
    cycle_diags = [d for d in report.diagnostics if d.code == "COMPUTED_CYCLE_DETECTED"]
    assert len(cycle_diags) >= 1
    assert "circular dependency" in cycle_diags[0].unblock_action.lower()
