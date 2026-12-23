"""Tests for Ticket 03: three-column ChannelMap, sign conventions, and safe AST computed engine."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from conftest import make_synthetic_rpc3
from rpc_native.channel_map import (
    ChannelConfirmation,
    ChannelMap,
    ChannelSourceRef,
    ChannelTransform,
    LogicalChannel,
    PhysicalQuantity,
    SideChannelSpec,
    analyze_unit_text,
    evaluate_computed_channels,
    extract_identification_axes,
    infer_engineering_dimension_from_desc,
    validate_channel_map,
    validate_expression_ast,
)
from rpc_native.errors import ComputedExpressionError, ProjectLockError, ProjectStoreError
from rpc_native.project import INDEX_FILENAME, ProjectStore


def _make_direct_channel(
    logical_id: str,
    *,
    role: str = "response",
    location: str = "LF_WHEEL",
    dimension: str = "displacement",
    raw_units: str = "mm",
    raw_desc: str = "Wheel Vert Disp",
    raw_index: int = 1,
    signal_id: str = "sig-001",
    isolated_monitor: bool = False,
) -> LogicalChannel:
    return LogicalChannel(
        logical_id=logical_id,
        display_name=logical_id,
        source_kind="direct",
        identification_role=role,  # type: ignore[arg-type]
        isolated_monitor=isolated_monitor,
        physical_quantity=PhysicalQuantity(
            location=location,
            dimension=dimension,
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="up_positive",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id=signal_id,
                raw_index=raw_index,
                raw_desc=raw_desc,
                raw_units=raw_units,
            ),
            effective_unit=raw_units,
            confirmation=ChannelConfirmation(status="confirmed", confirmed_by="engineer"),
        ),
    )


# ---------------------------------------------------------------------------
# Slice 1: Safe AST whitelist computed channel engine (AC 3 / C02)
# ---------------------------------------------------------------------------


def test_ast_eval_relative_displacement_and_six_dof_linear_combination() -> None:
    """C02 positive: CH_W - CH_B and 6-DOF linear combination match hand calculation."""
    ch_w = _make_direct_channel("CH_W", raw_index=1)
    ch_b = _make_direct_channel("CH_B", raw_index=2, location="LF_BODY")
    ch_rel = LogicalChannel(
        logical_id="REL_DISP_LF",
        display_name="LF Wheel-Body Relative Disp",
        source_kind="computed",
        identification_role="response",
        expression="CH_W - CH_B",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            positive_direction_def="wheel_up_relative_to_body",
        ),
    )
    # 6-DOF channels + linear combination + math functions (abs, sqrt, sin, cos, unary -)
    dof_ids = ("FX", "FY", "FZ", "MX", "MY", "MZ")
    dof_channels = [
        _make_direct_channel(name, raw_index=10 + i, dimension="force", raw_units="kN")
        for i, name in enumerate(dof_ids)
    ]
    ch_six_dof = LogicalChannel(
        logical_id="COMBINED_LOAD",
        display_name="6-DOF Linear Combination",
        source_kind="computed",
        identification_role="response",
        expression="0.5 * FX - 0.25 * FY + 1.2 * FZ + 0.1 * MX - 0.05 * MY + 0.02 * MZ",
        physical_quantity=PhysicalQuantity(
            location="LF_HUB",
            dimension="force",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="up_positive",
        ),
    )
    ch_funcs = LogicalChannel(
        logical_id="NORM_AND_TRIG",
        display_name="Norm and Trig",
        source_kind="computed",
        identification_role="monitor",
        expression="sqrt(abs(-CH_W) + abs(CH_B)) + sin(0.0) + cos(0.0)",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="dimensionless",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="positive",
        ),
    )

    cmap = ChannelMap(
        id="cmap-001",
        name="AstTestMap",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_w, ch_b, ch_rel, *dof_channels, ch_six_dof, ch_funcs),
    )

    inputs = {
        "CH_W": np.array([8.0, 10.0, 3.0, -4.0], dtype=np.float64),
        "CH_B": np.array([3.0, 10.0, 5.0, -4.0], dtype=np.float64),
        "FX": np.array([2.0, -4.0, 0.0, 10.0], dtype=np.float64),
        "FY": np.array([4.0, 8.0, -4.0, 0.0], dtype=np.float64),
        "FZ": np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float64),
        "MX": np.array([10.0, 0.0, -10.0, 5.0], dtype=np.float64),
        "MY": np.array([20.0, 40.0, 0.0, -20.0], dtype=np.float64),
        "MZ": np.array([50.0, -50.0, 100.0, 0.0], dtype=np.float64),
    }

    result = evaluate_computed_channels(cmap, inputs)
    assert not result.blocked_channels
    assert not result.diagnostics

    # Hand-calculated: [8-3, 10-10, 3-5, -4-(-4)] = [5, 0, -2, 0]
    np.testing.assert_allclose(
        result.values["REL_DISP_LF"], [5.0, 0.0, -2.0, 0.0], rtol=0, atol=1e-12
    )
    assert not result.values["REL_DISP_LF"].flags.writeable

    # Hand-calculated 6-DOF linear combination:
    # i=0: 0.5*2 - 0.25*4 + 1.2*1 + 0.1*10 - 0.05*20 + 0.02*50 = 1 - 1 + 1.2 + 1 - 1 + 1 = 2.2
    # i=1: 0.5*(-4) - 0.25*8 + 1.2*2 + 0 - 0.05*40 + 0.02*(-50) = -2 - 2 + 2.4 + 0 - 2 - 1 = -4.6
    # i=2: 0 - 0.25*(-4) + 1.2*3 + 0.1*(-10) - 0 + 0.02*100 = 0 + 1 + 3.6 - 1 + 2 = 5.6
    # i=3: 0.5*10 - 0 + 1.2*4 + 0.1*5 - 0.05*(-20) + 0 = 5 + 4.8 + 0.5 + 1 = 11.3
    np.testing.assert_allclose(
        result.values["COMBINED_LOAD"],
        [2.2, -4.6, 5.6, 11.3],
        rtol=0,
        atol=1e-12,
    )

    # Hand-calculated NORM_AND_TRIG: sqrt(|-CH_W| + |CH_B|) + 0 + 1
    expected_trig = [
        math.sqrt(8.0 + 3.0) + 1.0,
        math.sqrt(10.0 + 10.0) + 1.0,
        math.sqrt(3.0 + 5.0) + 1.0,
        math.sqrt(4.0 + 4.0) + 1.0,
    ]
    np.testing.assert_allclose(result.values["NORM_AND_TRIG"], expected_trig, rtol=0, atol=1e-12)


@pytest.mark.parametrize(
    "unsafe_expr",
    [
        "__import__('os').system('echo pwned')",
        "eval('1 + 1')",
        "CH_W.__class__",
        "CH_W[0]",
        "pow(CH_W, 2)",
        "CH_W ** 2",
        "(lambda x: x)(CH_W)",
        "abs(CH_W, CH_B)",
        "abs(x=CH_W)",
        "True + CH_W",
        "'hello'",
        "open('/etc/passwd')",
    ],
)
def test_ast_whitelist_rejects_unsafe_expressions(unsafe_expr: str) -> None:
    """Unsafe AST constructs (eval, attribute access, subscript, arbitrary call) are rejected."""
    with pytest.raises(ComputedExpressionError) as exc_info:
        validate_expression_ast(unsafe_expr)
    assert exc_info.value.code == "UNSAFE_EXPRESSION"


def test_ast_detects_cyclic_computed_dependencies() -> None:
    """Static cycle detection blocks self-referential and mutually cyclic computed channels."""
    ch_a = LogicalChannel(
        logical_id="COMP_A",
        display_name="Comp A",
        source_kind="computed",
        identification_role="response",
        expression="COMP_B + 1.0",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            positive_direction_def="up_positive",
        ),
    )
    ch_b = LogicalChannel(
        logical_id="COMP_B",
        display_name="Comp B",
        source_kind="computed",
        identification_role="response",
        expression="COMP_A - 1.0",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            positive_direction_def="up_positive",
        ),
    )
    cmap = ChannelMap(
        id="cmap-cycle",
        name="CycleMap",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_a, ch_b),
    )
    report = validate_channel_map(cmap)
    assert report.blocked
    assert any(d.code == "COMPUTED_CYCLE_DETECTED" for d in report.diagnostics)


def test_c02_missing_source_channel_blocks_without_zero_fill() -> None:
    """C02: Missing one endpoint blocks the computed channel and never silently zero-fills."""
    ch_w = _make_direct_channel("CH_W", raw_index=1)
    ch_rel = LogicalChannel(
        logical_id="REL_DISP_LF",
        display_name="LF Relative Disp",
        source_kind="computed",
        identification_role="response",
        expression="CH_W - CH_B",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            positive_direction_def="wheel_up_relative_to_body",
        ),
    )
    cmap = ChannelMap(
        id="cmap-missing",
        name="MissingSourceMap",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_w, ch_rel),
    )

    # Static validation blocks because CH_B is not defined in ChannelMap.
    report = validate_channel_map(cmap)
    assert report.blocked
    assert any(
        d.code == "COMPUTED_MISSING_SOURCE" and d.evidence.get("logical_id") == "REL_DISP_LF"
        for d in report.diagnostics
    )

    # Runtime evaluation also blocks when CH_B is absent from provided arrays — never zero-fills!
    ch_b = _make_direct_channel("CH_B", raw_index=2, location="LF_BODY")
    cmap_defined = cmap.model_copy(update={"channels": (ch_w, ch_b, ch_rel)})
    eval_res = evaluate_computed_channels(
        cmap_defined,
        {"CH_W": np.array([8.0, 10.0], dtype=np.float64)},
    )
    assert "REL_DISP_LF" in eval_res.blocked_channels
    assert "REL_DISP_LF" not in eval_res.values
    assert any(d.code == "COMPUTED_MISSING_SOURCE" for d in eval_res.diagnostics)


def test_ast_eval_blocks_domain_errors_without_nan() -> None:
    """sqrt of negative or divide-by-zero blocks the computed channel instead of leaking NaN/Inf."""
    ch_x = _make_direct_channel("CH_X", raw_index=1)
    ch_bad_sqrt = LogicalChannel(
        logical_id="BAD_SQRT",
        display_name="Bad Sqrt",
        source_kind="computed",
        identification_role="monitor",
        expression="sqrt(CH_X)",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="dimensionless",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="positive",
        ),
    )
    ch_bad_div = LogicalChannel(
        logical_id="BAD_DIV",
        display_name="Bad Div",
        source_kind="computed",
        identification_role="monitor",
        expression="1.0 / CH_X",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="dimensionless",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="positive",
        ),
    )
    cmap = ChannelMap(
        id="cmap-domain",
        name="DomainMap",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_x, ch_bad_sqrt, ch_bad_div),
    )
    res = evaluate_computed_channels(cmap, {"CH_X": np.array([4.0, -1.0, 0.0], dtype=np.float64)})
    assert "BAD_SQRT" in res.blocked_channels
    assert "BAD_DIV" in res.blocked_channels
    assert "BAD_SQRT" not in res.values
    assert "BAD_DIV" not in res.values
    assert any(d.code == "COMPUTED_DOMAIN_ERROR" for d in res.diagnostics)


# ---------------------------------------------------------------------------
# Slice 2: C01 orthogonal roles, C03 double sign flip, C04 three mismatches, AC6 units
# ---------------------------------------------------------------------------


def test_c01_pure_monitor_changes_do_not_alter_identification_axes() -> None:
    """C01: Adding, modifying, or deleting pure Monitor leaves Drive & Response axes identical."""
    drv1 = _make_direct_channel("DRV_LF", role="drive", raw_index=1)
    drv2 = _make_direct_channel("DRV_RF", role="drive", location="RF_WHEEL", raw_index=2)
    rsp1 = _make_direct_channel(
        "RSP_LF_ACC", role="response", dimension="acceleration", raw_units="g", raw_index=3
    )
    mon_temp = _make_direct_channel(
        "MON_OIL_TEMP",
        role="monitor",
        location="HPU",
        dimension="temperature",
        raw_units="C",
        raw_desc="Oil Temperature",
        raw_index=4,
        isolated_monitor=True,
    )

    base_map = ChannelMap(
        id="cmap-c01-base",
        name="Base",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(drv1, drv2, rsp1),
    )
    with_mon = base_map.model_copy(
        update={"id": "cmap-c01-add", "channels": (drv1, mon_temp, drv2, rsp1)}
    )
    modified_mon = base_map.model_copy(
        update={
            "id": "cmap-c01-mod",
            "channels": (
                drv1,
                mon_temp.model_copy(update={"display_name": "Oil Temp Updated"}),
                drv2,
                rsp1,
            ),
        }
    )

    axes_base = extract_identification_axes(base_map)
    axes_add = extract_identification_axes(with_mon)
    axes_mod = extract_identification_axes(modified_mon)

    assert axes_base.drive_ids == ("DRV_LF", "DRV_RF")
    assert axes_base.response_ids == ("RSP_LF_ACC",)
    assert axes_add.drive_ids == axes_base.drive_ids
    assert axes_add.response_ids == axes_base.response_ids
    assert axes_mod.drive_ids == axes_base.drive_ids
    assert axes_mod.response_ids == axes_base.response_ids
    assert axes_add.monitor_ids == ("MON_OIL_TEMP",)
    assert "MON_OIL_TEMP" not in axes_add.identification_dependencies


def test_c01_raw_channel_referenced_by_computed_response_cannot_be_isolated_monitor() -> None:
    """C01: Raw source referenced by a computed Response is marked as identification dependency."""
    ch_w = _make_direct_channel("CH_W", role="monitor", raw_index=1, isolated_monitor=True)
    ch_b = _make_direct_channel("CH_B", role="monitor", location="LF_BODY", raw_index=2)
    ch_rel = LogicalChannel(
        logical_id="REL_DISP_LF",
        display_name="LF Relative Disp",
        source_kind="computed",
        identification_role="response",
        expression="CH_W - CH_B",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            positive_direction_def="wheel_up_relative_to_body",
        ),
    )
    cmap = ChannelMap(
        id="cmap-c01-dep",
        name="ComputedDepMap",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_w, ch_b, ch_rel),
    )

    axes = extract_identification_axes(cmap)
    assert axes.response_ids == ("REL_DISP_LF",)
    assert axes.identification_dependencies["CH_W"] == ("REL_DISP_LF",)
    assert axes.identification_dependencies["CH_B"] == ("REL_DISP_LF",)

    report = validate_channel_map(cmap)
    assert report.blocked
    assert any(
        d.code == "MONITOR_IS_IDENTIFICATION_DEPENDENCY"
        and d.evidence.get("logical_id") == "CH_W"
        for d in report.diagnostics
    )


def test_c03_double_sign_flip_risk_detected_and_never_auto_mutated() -> None:
    """C03: Acquired sign conversion + project sign flip triggers DOUBLE_SIGN_FLIP_RISK."""
    ch_double = LogicalChannel(
        logical_id="LF_REL_DISP",
        display_name="LF Relative Disp",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            moving_end="wheel",
            positive_direction_def="wheel_up_relative_to_body",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="sig-1",
                raw_index=1,
                raw_desc="LF String Pot",
                raw_units="mm",
            ),
            location="LF_WHEEL",
            reference_end="body",
            moving_end="wheel",
            acquired_transforms=(
                ChannelTransform(
                    kind="sign",
                    factor=-1.0,
                    from_convention="extension_positive",
                    to_convention="wheel_up_relative_to_body",
                    target_direction_satisfied=True,
                    note="Converted at DAQ acquisition stage",
                ),
            ),
            project_transforms=(
                ChannelTransform(
                    kind="sign",
                    factor=-1.0,
                    note="Accidental second sign flip in project",
                ),
            ),
            effective_unit="mm",
            confirmation=ChannelConfirmation(status="confirmed", confirmed_by="engineer"),
        ),
    )
    cmap = ChannelMap(
        id="cmap-c03",
        name="DoubleSignFlip",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_double,),
    )
    report = validate_channel_map(cmap)
    assert report.blocked
    diag = next(d for d in report.diagnostics if d.code == "DOUBLE_SIGN_FLIP_RISK")
    assert diag.severity == "block"
    assert diag.evidence["logical_id"] == "LF_REL_DISP"
    assert diag.evidence["side"] == "rig_side"
    # Never auto-mutates the transforms!
    assert ch_double.rig_side is not None
    assert ch_double.rig_side.project_transforms[0].factor == -1.0


def test_c04_three_distinct_mismatch_codes_not_masked_by_sign_factor() -> None:
    """C04: Location mismatch, unit dimension mismatch, and reversed reference end emit 3 codes."""
    ch_loc = LogicalChannel(
        logical_id="CH_LOC_MISMATCH",
        display_name="Location Mismatch",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="force",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="up_positive",
        ),
        road_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="road-1", raw_index=1, raw_desc="LF Fz", raw_units="kN +Up"
            ),
            location="LF_WHEEL",
            effective_unit="kN",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="rig-1", raw_index=1, raw_desc="RF Fz", raw_units="kN"
            ),
            location="RF_WHEEL",
            project_transforms=(ChannelTransform(kind="sign", factor=-1.0),),
            effective_unit="kN",
        ),
    )

    ch_unit = LogicalChannel(
        logical_id="CH_UNIT_MISMATCH",
        display_name="Unit Dimension Mismatch",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="force",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="up_positive",
        ),
        road_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="road-1", raw_index=2, raw_desc="LF Fz", raw_units="kN"
            ),
            location="LF_WHEEL",
            effective_unit="kN",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="rig-1", raw_index=2, raw_desc="LF Disp", raw_units="mm"
            ),
            location="LF_WHEEL",
            project_transforms=(ChannelTransform(kind="sign", factor=-1.0),),
            effective_unit="mm",
        ),
    )

    ch_ref = LogicalChannel(
        logical_id="CH_REF_REVERSED",
        display_name="Reference End Reversed",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            coordinate_frame="vehicle_sae",
            reference_end="body",
            moving_end="wheel",
            positive_direction_def="wheel_up_relative_to_body",
        ),
        road_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="road-1", raw_index=3, raw_desc="Wheel-Body Disp", raw_units="mm"
            ),
            location="LF_WHEEL",
            moving_end="wheel",
            reference_end="body",
            effective_unit="mm",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="rig-1", raw_index=3, raw_desc="Body-Wheel Disp", raw_units="mm"
            ),
            location="LF_WHEEL",
            moving_end="body",
            reference_end="wheel",
            project_transforms=(ChannelTransform(kind="sign", factor=-1.0),),
            effective_unit="mm",
        ),
    )

    cmap = ChannelMap(
        id="cmap-c04",
        name="C04ThreeMismatches",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_loc, ch_unit, ch_ref),
    )
    report = validate_channel_map(cmap)
    assert report.blocked
    codes = {d.code for d in report.diagnostics}
    assert "LOCATION_MISMATCH" in codes
    assert "UNIT_DIMENSION_INCOMPATIBLE" in codes
    assert "REFERENCE_END_REVERSED" in codes


def test_ac6_preserve_raw_units_and_block_volts_without_sensitivity() -> None:
    """AC6: Preserve raw unit text (kn/kN/kN +Aft) and block Volts accel/load sans sensitivity."""
    u_lower = analyze_unit_text("kn")
    assert u_lower.raw_units == "kn"
    assert u_lower.canonical_unit == "kN"
    assert u_lower.dimension == "force"

    u_dir = analyze_unit_text("kN +Aft")
    assert u_dir.raw_units == "kN +Aft"
    assert u_dir.base_unit == "kN"
    assert u_dir.embedded_direction == "+Aft"
    assert u_dir.dimension == "force"

    u_volts = analyze_unit_text("Volts")
    assert u_volts.raw_units == "Volts"
    assert u_volts.is_voltage is True
    assert u_volts.dimension == "voltage"

    ch_volts_uncal = LogicalChannel(
        logical_id="VERT_1_ACCEL",
        display_name="Vert 1 Accel",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="VERT_1",
            dimension="acceleration",
            coordinate_frame="vehicle_sae",
            reference_end="ground",
            positive_direction_def="up_positive",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="sig-case6",
                raw_index=1,
                raw_desc="Vert 1 Accel",
                raw_units="Volts",
            ),
            effective_unit="Volts",
        ),
    )
    cmap_uncal = ChannelMap(
        id="cmap-volts-uncal",
        name="VoltsUncal",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_volts_uncal,),
    )
    rep_uncal = validate_channel_map(cmap_uncal)
    assert rep_uncal.blocked
    assert rep_uncal.engineering_evaluation_blocked
    assert "VERT_1_ACCEL" in rep_uncal.raw_voltage_inspectable_channels
    assert any(
        d.code == "UNIT_VOLTS_NO_SENSITIVITY" and d.evidence.get("raw_units") == "Volts"
        for d in rep_uncal.diagnostics
    )

    # Adding explicit calibration sensitivity resolves the block.
    ch_volts_cal = ch_volts_uncal.model_copy(
        update={
            "rig_side": ch_volts_uncal.rig_side.model_copy(  # type: ignore[union-attr]
                update={
                    "project_transforms": (
                        ChannelTransform(
                            kind="calibration",
                            factor=10.0,
                            target_unit="g",
                            note="10 g/V calibrated sensitivity",
                        ),
                    ),
                    "effective_unit": "g",
                }
            )
        }
    )
    cmap_cal = cmap_uncal.model_copy(update={"id": "cmap-volts-cal", "channels": (ch_volts_cal,)})
    rep_cal = validate_channel_map(cmap_cal)
    assert not any(d.code == "UNIT_VOLTS_NO_SENSITIVITY" for d in rep_cal.diagnostics)
    assert not rep_cal.blocked


# ---------------------------------------------------------------------------
# Slice 3: ProjectStore immutable versioning, stable logical_id rebinding & index rebuild (AC 1)
# ---------------------------------------------------------------------------


def test_ac1_immutable_versioned_channel_map_and_rebuild_index(tmp_path: Path) -> None:
    """AC1: Saving modified ChannelMap creates new version with parent_id; old stays intact."""
    proj_dir = tmp_path / "proj_cmap"
    with ProjectStore.init_project(proj_dir, name="CMapVersioning") as store:
        ch_w = _make_direct_channel("CH_W", raw_index=1)
        ch_b = _make_direct_channel("CH_B", raw_index=2, location="LF_BODY")
        v1 = store.save_channel_map("BaselineMap", (ch_w, ch_b), created_by="alice")
        assert v1.parent_id is None
        assert v1.immutable is True

        ch_rel = LogicalChannel(
            logical_id="REL_DISP_LF",
            display_name="LF Relative Disp",
            source_kind="computed",
            identification_role="response",
            expression="CH_W - CH_B",
            physical_quantity=PhysicalQuantity(
                location="LF_WHEEL",
                dimension="displacement",
                coordinate_frame="vehicle_sae",
                reference_end="body",
                positive_direction_def="wheel_up_relative_to_body",
            ),
        )
        v2 = store.save_channel_map(
            "BaselineMap_v2",
            (ch_w, ch_b, ch_rel),
            parent_id=v1.id,
            created_by="bob",
        )
        assert v2.id != v1.id
        assert v2.parent_id == v1.id

        # Old version v1 is completely preserved and unmodified.
        loaded_v1 = store.get_channel_map(v1.id)
        loaded_v2 = store.get_channel_map(v2.id)
        assert loaded_v1 == v1
        assert len(loaded_v1.channels) == 2
        assert loaded_v2 == v2
        assert len(loaded_v2.channels) == 3

        summaries_before = store.list_channel_maps()
        assert len(summaries_before) == 2
        assert (v2.id, v1.id, "channel_map_parent") in store.get_lineage()

        # Path traversal in get_channel_map is rejected.
        with pytest.raises(ProjectStoreError) as exc_info:
            store.get_channel_map("../project")
        assert exc_info.value.code == "INVALID_SIGNAL_ID"

        # Delete project.sqlite and rebuild deterministically.
        (proj_dir / INDEX_FILENAME).unlink()
        rebuild_rep = store.rebuild_index()
        assert rebuild_rep.channel_map_count == 2
        assert store.list_channel_maps() == summaries_before
        assert store.get_channel_map(v1.id) == v1
        assert store.get_channel_map(v2.id) == v2

        verify_rep = store.verify_integrity()
        assert verify_rep.ok
        assert not verify_rep.blocked


def test_ac1_stable_logical_id_binding_across_column_reorder_and_rename(tmp_path: Path) -> None:
    """AC1: Reordering raw columns or renaming display names preserves logical_id binding."""
    # File 1: col 1 = wheel [8, 10, 3, -4], col 2 = body [3, 10, 5, -4] (scale=1.0 -> exact counts)
    f1 = make_synthetic_rpc3(
        tmp_path,
        "run_v1.tim",
        frames="1",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[[8, 10, 3, -4], [3, 10, 5, -4]],
        scales=["1.0", "1.0"],
        units=["mm", "mm"],
        descs=["LF Wheel Vert", "LF Body Vert"],
    )
    # File 2: columns SWAPPED and display names RENAMED!
    # col 1 = body [3, 10, 5, -4], col 2 = wheel [8, 10, 3, -4]
    f2 = make_synthetic_rpc3(
        tmp_path,
        "run_v2_reordered.tim",
        frames="1",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[[3, 10, 5, -4], [8, 10, 3, -4]],
        scales=["1.0", "1.0"],
        units=["mm", "mm"],
        descs=["Body_Vert_Renamed", "Wheel_Vert_Renamed"],
    )

    proj_dir = tmp_path / "proj_rebind"
    with ProjectStore.init_project(proj_dir, name="RebindTest") as store:
        s1 = store.import_raw_signal(f1)
        s2 = store.import_raw_signal(f2)

        ch_rel = LogicalChannel(
            logical_id="REL_DISP_LF",
            display_name="LF Relative Disp",
            source_kind="computed",
            identification_role="response",
            expression="CH_W - CH_B",
            physical_quantity=PhysicalQuantity(
                location="LF_WHEEL",
                dimension="displacement",
                coordinate_frame="vehicle_sae",
                reference_end="body",
                positive_direction_def="wheel_up_relative_to_body",
            ),
        )

        # v1 bound to f1 (CH_W -> col 1, CH_B -> col 2)
        v1 = store.save_channel_map(
            "Map_v1",
            (
                _make_direct_channel(
                    "CH_W", signal_id=s1.id, raw_index=1, raw_desc="LF Wheel Vert"
                ),
                _make_direct_channel(
                    "CH_B",
                    signal_id=s1.id,
                    raw_index=2,
                    location="LF_BODY",
                    raw_desc="LF Body Vert",
                ),
                ch_rel,
            ),
        )
        # v2 bound to f2 (columns swapped: CH_W -> col 2, CH_B -> col 1, names changed)
        v2 = store.save_channel_map(
            "Map_v2_reordered",
            (
                _make_direct_channel(
                    "CH_W", signal_id=s2.id, raw_index=2, raw_desc="Wheel_Vert_Renamed"
                ),
                _make_direct_channel(
                    "CH_B",
                    signal_id=s2.id,
                    raw_index=1,
                    location="LF_BODY",
                    raw_desc="Body_Vert_Renamed",
                ),
                ch_rel,
            ),
            parent_id=v1.id,
        )

        res1 = store.evaluate_channel_map_computed(v1.id)
        res2 = store.evaluate_channel_map_computed(v2.id)

        assert not res1.blocked_channels
        assert not res2.blocked_channels
        np.testing.assert_allclose(res1.values["REL_DISP_LF"], [5.0, 0.0, -2.0, 0.0], atol=1e-12)
        np.testing.assert_allclose(res2.values["REL_DISP_LF"], [5.0, 0.0, -2.0, 0.0], atol=1e-12)

        # Read-only store cannot save a ChannelMap.
        with ProjectStore.open(proj_dir, read_only=True) as ro_store:
            assert ro_store.get_channel_map(v2.id) == v2
            with pytest.raises(ProjectLockError) as lock_exc:
                ro_store.save_channel_map("ShouldFail", (ch_rel,))
            assert lock_exc.value.code == "PROJECT_READ_ONLY"


# ---------------------------------------------------------------------------
# R1 Review Regressions: regex order, C03 2-stage, AST underflow/huge-int,
# non-zero trig, non-unit transform, disk fallback ID check & eval gating
# ---------------------------------------------------------------------------


def test_r1_chinese_moment_desc_classified_as_moment_not_force() -> None:
    """R1 regression: '力矩'/'扭矩' must match moment before '力' matches force."""
    assert infer_engineering_dimension_from_desc("左前轮力矩") == "moment"
    assert infer_engineering_dimension_from_desc("转向扭矩") == "moment"
    assert infer_engineering_dimension_from_desc("左前轮垂向力") == "force"


def test_r1_c03_two_stage_sign_conversion_with_intermediate_convention_not_false_positive() -> None:
    """R1 regression: acquired negative factor to intermediate convention != double sign flip."""
    ch = LogicalChannel(
        logical_id="LF_TWO_STAGE",
        display_name="Two Stage Conversion",
        source_kind="direct",
        identification_role="response",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="displacement",
            positive_direction_def="up_positive",
        ),
        rig_side=SideChannelSpec(
            source_channel_ref=ChannelSourceRef(
                signal_id="sig-1", raw_index=1, raw_desc="Disp", raw_units="mm"
            ),
            location="LF_WHEEL",
            acquired_transforms=(
                ChannelTransform(
                    kind="sign",
                    factor=-1.0,
                    from_convention="raw_sensor",
                    to_convention="down_positive",
                    target_direction_satisfied=False,
                ),
            ),
            project_transforms=(
                ChannelTransform(
                    kind="sign",
                    factor=-1.0,
                    from_convention="down_positive",
                    to_convention="up_positive",
                ),
            ),
            effective_unit="mm",
        ),
    )
    cmap = ChannelMap(
        id="cmap-two-stage",
        name="TwoStage",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch,),
    )
    rep = validate_channel_map(cmap)
    assert not any(d.code == "DOUBLE_SIGN_FLIP_RISK" for d in rep.diagnostics)


def test_r1_ast_huge_int_literal_and_benign_underflow_and_nonzero_trig() -> None:
    """R1 regression: huge int literal raises UNSAFE_EXPRESSION; underflow & trig work cleanly."""
    huge_int = "1" + "0" * 400
    with pytest.raises(ComputedExpressionError) as exc_info:
        validate_expression_ast(f"CH_W + {huge_int}")
    assert exc_info.value.code == "UNSAFE_EXPRESSION"

    ch_x = _make_direct_channel("CH_X", raw_index=1)
    ch_underflow = LogicalChannel(
        logical_id="UNDERFLOW_OK",
        source_kind="computed",
        identification_role="monitor",
        expression="1e-200 * 1e-200 + CH_X",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="dimensionless",
            positive_direction_def="positive",
        ),
    )
    ch_trig = LogicalChannel(
        logical_id="TRIG_NONZERO",
        source_kind="computed",
        identification_role="monitor",
        expression="sin(CH_X) + cos(CH_X)",
        physical_quantity=PhysicalQuantity(
            location="LF_WHEEL",
            dimension="dimensionless",
            positive_direction_def="positive",
        ),
    )
    cmap = ChannelMap(
        id="cmap-r1-math",
        name="MathEdge",
        created_at="2026-12-23T00:00:00Z",
        created_by="engineer",
        channels=(ch_x, ch_underflow, ch_trig),
    )
    angles = np.array([0.0, math.pi / 2.0, math.pi], dtype=np.float64)
    res = evaluate_computed_channels(cmap, {"CH_X": angles})
    assert not res.blocked_channels
    np.testing.assert_allclose(res.values["UNDERFLOW_OK"], angles, atol=1e-12)
    np.testing.assert_allclose(res.values["TRIG_NONZERO"], [1.0, 1.0, -1.0], atol=1e-12)


def test_r1_store_disk_fallback_id_mismatch_and_non_unit_transform_and_volts_gate(
    tmp_path: Path,
) -> None:
    """R1 regression: disk fallback checks id; non-unit transform applies; Volts blocks."""
    f1 = make_synthetic_rpc3(
        tmp_path,
        "r1_sig.tim",
        frames="1",
        pts_per_frame=4,
        pts_per_group=4,
        channels_raw=[[2, 4, 6, 8], [1, 1, 1, 1]],
        scales=["1.0", "1.0"],
        units=["mm", "Volts"],
        descs=["LF Disp", "Vert 1 Accel"],
    )
    proj_dir = tmp_path / "proj_r1"
    with ProjectStore.init_project(proj_dir, name="R1Regression") as store:
        s1 = store.import_raw_signal(f1)

        ch_scaled = LogicalChannel(
            logical_id="CH_SCALED",
            source_kind="direct",
            identification_role="response",
            physical_quantity=PhysicalQuantity(
                location="LF_WHEEL",
                dimension="displacement",
                positive_direction_def="up_positive",
            ),
            rig_side=SideChannelSpec(
                source_channel_ref=ChannelSourceRef(
                    signal_id=s1.id, raw_index=1, raw_desc="LF Disp", raw_units="mm"
                ),
                project_transforms=(ChannelTransform(kind="scale", factor=2.5),),
                effective_unit="mm",
            ),
        )
        ch_volts = LogicalChannel(
            logical_id="CH_VOLTS_ACC",
            source_kind="direct",
            identification_role="response",
            physical_quantity=PhysicalQuantity(
                location="VERT_1",
                dimension="acceleration",
                positive_direction_def="up_positive",
            ),
            rig_side=SideChannelSpec(
                source_channel_ref=ChannelSourceRef(
                    signal_id=s1.id, raw_index=2, raw_desc="Vert 1 Accel", raw_units="Volts"
                ),
                effective_unit="Volts",
            ),
        )
        ch_comp_ok = LogicalChannel(
            logical_id="COMP_OK",
            source_kind="computed",
            identification_role="response",
            expression="CH_SCALED + 1.0",
            physical_quantity=PhysicalQuantity(
                location="LF_WHEEL",
                dimension="displacement",
                positive_direction_def="up_positive",
            ),
        )
        ch_comp_volts = LogicalChannel(
            logical_id="COMP_BAD_VOLTS",
            source_kind="computed",
            identification_role="response",
            expression="CH_VOLTS_ACC * 2.0",
            physical_quantity=PhysicalQuantity(
                location="VERT_1",
                dimension="acceleration",
                positive_direction_def="up_positive",
            ),
        )

        cmap = store.save_channel_map(
            "R1EvalMap", (ch_scaled, ch_volts, ch_comp_ok, ch_comp_volts)
        )
        res = store.evaluate_channel_map_computed(cmap.id)
        # Non-unit transform factor=2.5 applied: [2,4,6,8]*2.5 + 1 = [6, 11, 16, 21]
        np.testing.assert_allclose(res.values["COMP_OK"], [6.0, 11.0, 16.0, 21.0], atol=1e-12)
        # Uncalibrated Volts channel is gated out and blocks dependent computed channel!
        assert "COMP_BAD_VOLTS" in res.blocked_channels
        assert "COMP_BAD_VOLTS" not in res.values
        assert any(d.code == "UNIT_VOLTS_NO_SENSITIVITY" for d in res.diagnostics)

        # Corrupt disk fallback where file stem != JSON id -> CHANNEL_MAP_MANIFEST_CORRUPT.
        bad_path = proj_dir / "profiles" / "channel_maps" / "wrong-stem-id.json"
        bad_path.write_text(cmap.model_dump_json(), encoding="utf-8")
        with pytest.raises(ProjectStoreError) as err_info:
            store.get_channel_map("wrong-stem-id")
        assert err_info.value.code == "CHANNEL_MAP_MANIFEST_CORRUPT"



