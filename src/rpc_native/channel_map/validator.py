"""Deterministic ChannelMap validator covering C01-C04 and voltage-without-sensitivity."""

from __future__ import annotations

from rpc_native.channel_map.ast_eval import ParsedExpression, resolve_computed_graph
from rpc_native.channel_map.models import (
    ChannelMap,
    ChannelMapValidationReport,
    ChannelTransform,
    IdentificationAxes,
    LogicalChannel,
    SideChannelSpec,
)
from rpc_native.channel_map.units import (
    analyze_unit_text,
    infer_engineering_dimension_from_desc,
    normalize_dimension_name,
)
from rpc_native.models import Diagnostic


def _norm_token(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().lower().split())
    return cleaned if cleaned else None


def _compute_identification_dependencies(
    channel_map: ChannelMap,
    parsed_map: dict[str, ParsedExpression],
) -> dict[str, tuple[str, ...]]:
    """Map each source channel referenced transitively by any drive/response computed channel."""
    dependents: dict[str, list[str]] = {}

    def _collect_upstream(target_id: str, current_id: str, visited: set[str]) -> None:
        parsed = parsed_map.get(current_id)
        if parsed is None:
            return
        for dep in parsed.dependencies:
            if dep in visited:
                continue
            visited.add(dep)
            bucket = dependents.setdefault(dep, [])
            if target_id not in bucket:
                bucket.append(target_id)
            if dep in parsed_map:
                _collect_upstream(target_id, dep, visited)

    for ch in channel_map.channels:
        if ch.source_kind == "computed" and ch.identification_role in ("drive", "response"):
            _collect_upstream(ch.logical_id, ch.logical_id, {ch.logical_id})

    return {src_id: tuple(targets) for src_id, targets in dependents.items()}


def extract_identification_axes(channel_map: ChannelMap) -> IdentificationAxes:
    """Extract ordered forward-identification axes and transitive dependencies (C01)."""
    parsed_map, _, _, _ = resolve_computed_graph(channel_map)
    drive_ids = tuple(
        ch.logical_id for ch in channel_map.channels if ch.identification_role == "drive"
    )
    response_ids = tuple(
        ch.logical_id for ch in channel_map.channels if ch.identification_role == "response"
    )
    monitor_ids = tuple(
        ch.logical_id for ch in channel_map.channels if ch.identification_role == "monitor"
    )
    deps = _compute_identification_dependencies(channel_map, parsed_map)
    return IdentificationAxes(
        drive_ids=drive_ids,
        response_ids=response_ids,
        monitor_ids=monitor_ids,
        identification_dependencies=deps,
    )


def _acquired_converted_direction(
    transforms: tuple[ChannelTransform, ...],
    target_positive_def: str,
) -> bool:
    target_norm = _norm_token(target_positive_def)
    for t in transforms:
        if t.target_direction_satisfied:
            return True
        if t.factor < 0.0:
            return True
        if target_norm and _norm_token(t.to_convention) == target_norm:
            return True
    return False


def _project_applies_sign_flip(transforms: tuple[ChannelTransform, ...]) -> bool:
    return any(t.factor < 0.0 for t in transforms)


def _has_engineering_calibration(side: SideChannelSpec) -> bool:
    """Return True if side applies an explicit calibration transform to a non-voltage unit."""
    all_transforms = (*side.acquired_transforms, *side.project_transforms)
    for t in all_transforms:
        if t.kind != "calibration":
            continue
        if t.target_unit:
            analyzed = analyze_unit_text(t.target_unit)
            if not analyzed.is_voltage:
                return True
        elif side.effective_unit:
            analyzed = analyze_unit_text(side.effective_unit)
            if not analyzed.is_voltage and analyzed.base_unit:
                return True
    return False


def _side_effective_unit_text(side: SideChannelSpec) -> str:
    if side.effective_unit.strip():
        return side.effective_unit
    if side.source_channel_ref and side.source_channel_ref.raw_units.strip():
        return side.source_channel_ref.raw_units
    return ""


def _side_raw_unit_text(side: SideChannelSpec) -> str:
    if side.source_channel_ref and side.source_channel_ref.raw_units.strip():
        return side.source_channel_ref.raw_units
    return side.effective_unit


def _side_raw_index_tuple(side: SideChannelSpec) -> tuple[int, ...]:
    if side.source_channel_ref and side.source_channel_ref.raw_index is not None:
        return (side.source_channel_ref.raw_index,)
    return ()


def _check_double_sign_flip(
    ch: LogicalChannel,
    side_name: str,
    side: SideChannelSpec,
    diagnostics: list[Diagnostic],
) -> None:
    if _acquired_converted_direction(
        side.acquired_transforms, ch.physical_quantity.positive_direction_def
    ) and _project_applies_sign_flip(side.project_transforms):
        acquired_summary = "; ".join(
            f"{t.kind}(factor={t.factor}, to={t.to_convention or ''})"
            for t in side.acquired_transforms
        )
        project_summary = "; ".join(
            f"{t.kind}(factor={t.factor}, note={t.note})" for t in side.project_transforms
        )
        diagnostics.append(
            Diagnostic(
                code="DOUBLE_SIGN_FLIP_RISK",
                severity="block",
                channel_indices=_side_raw_index_tuple(side),
                message=(
                    f"Channel {ch.logical_id!r} ({side_name}): acquisition stage already "
                    "converted direction to target convention, but project_transforms applies "
                    "another sign flip. Auto-flipping is forbidden."
                ),
                evidence={
                    "logical_id": ch.logical_id,
                    "side": side_name,
                    "positive_direction_def": ch.physical_quantity.positive_direction_def,
                    "acquired_transforms": acquired_summary,
                    "project_transforms": project_summary,
                },
            )
        )


def _check_volts_no_sensitivity(
    ch: LogicalChannel,
    side_name: str,
    side: SideChannelSpec,
    diagnostics: list[Diagnostic],
    raw_voltage_inspectable: list[str],
) -> bool:
    """Return True if this side triggered UNIT_VOLTS_NO_SENSITIVITY."""
    raw_unit_text = _side_raw_unit_text(side)
    raw_analysis = analyze_unit_text(raw_unit_text)
    if not raw_analysis.is_voltage:
        return False

    raw_desc = side.source_channel_ref.raw_desc if side.source_channel_ref else ""
    implied_dim = infer_engineering_dimension_from_desc(raw_desc, ch.physical_quantity.dimension)
    if implied_dim is None:
        return False

    if _has_engineering_calibration(side):
        return False

    if ch.logical_id not in raw_voltage_inspectable:
        raw_voltage_inspectable.append(ch.logical_id)

    diagnostics.append(
        Diagnostic(
            code="UNIT_VOLTS_NO_SENSITIVITY",
            severity="block",
            channel_indices=_side_raw_index_tuple(side),
            message=(
                f"Channel {ch.logical_id!r} ({side_name}) describes {implied_dim} "
                f"({raw_desc or ch.display_name!r}) but raw unit is {raw_unit_text!r} "
                "without calibration sensitivity; engineering evaluation is blocked "
                "(raw voltage inspection remains allowed)."
            ),
            evidence={
                "logical_id": ch.logical_id,
                "side": side_name,
                "raw_units": raw_unit_text,
                "raw_desc": raw_desc,
                "implied_dimension": implied_dim,
                "allow_raw_voltage_inspection": True,
                "engineering_evaluation_blocked": True,
            },
        )
    )
    return True


def _check_location_mismatch(
    ch: LogicalChannel,
    diagnostics: list[Diagnostic],
) -> None:
    pq_loc = _norm_token(ch.physical_quantity.location)
    road_loc = _norm_token(ch.road_side.location) if ch.road_side else None
    rig_loc = _norm_token(ch.rig_side.location) if ch.rig_side else None

    if road_loc and rig_loc and road_loc != rig_loc:
        diagnostics.append(
            Diagnostic(
                code="LOCATION_MISMATCH",
                severity="block",
                message=(
                    f"Channel {ch.logical_id!r}: road_side location {ch.road_side.location!r} "  # type: ignore[union-attr]
                    f"does not match rig_side location {ch.rig_side.location!r}. "  # type: ignore[union-attr]
                    "A sign factor cannot mask a location mismatch."
                ),
                evidence={
                    "logical_id": ch.logical_id,
                    "physical_location": ch.physical_quantity.location,
                    "road_location": ch.road_side.location if ch.road_side else None,
                    "rig_location": ch.rig_side.location if ch.rig_side else None,
                },
            )
        )
        return

    for side_name, side, side_loc in (
        ("road_side", ch.road_side, road_loc),
        ("rig_side", ch.rig_side, rig_loc),
    ):
        if side is not None and side_loc and pq_loc and side_loc != pq_loc:
            diagnostics.append(
                Diagnostic(
                    code="LOCATION_MISMATCH",
                    severity="block",
                    channel_indices=_side_raw_index_tuple(side),
                    message=(
                        f"Channel {ch.logical_id!r}: {side_name} location {side.location!r} "
                        "does not match physical_quantity location "
                        f"{ch.physical_quantity.location!r}."
                    ),
                    evidence={
                        "logical_id": ch.logical_id,
                        "side": side_name,
                        "physical_location": ch.physical_quantity.location,
                        "side_location": side.location,
                    },
                )
            )


def _check_unit_dimension_compatibility(
    ch: LogicalChannel,
    *,
    volts_blocked_sides: set[str],
    diagnostics: list[Diagnostic],
) -> None:
    pq_dim = normalize_dimension_name(ch.physical_quantity.dimension)
    road_unit = _side_effective_unit_text(ch.road_side) if ch.road_side else ""
    rig_unit = _side_effective_unit_text(ch.rig_side) if ch.rig_side else ""
    road_dim = (
        analyze_unit_text(road_unit).dimension
        if ch.road_side and "road_side" not in volts_blocked_sides and road_unit
        else None
    )
    rig_dim = (
        analyze_unit_text(rig_unit).dimension
        if ch.rig_side and "rig_side" not in volts_blocked_sides and rig_unit
        else None
    )

    if road_dim and rig_dim and road_dim != rig_dim:
        diagnostics.append(
            Diagnostic(
                code="UNIT_DIMENSION_INCOMPATIBLE",
                severity="block",
                message=(
                    f"Channel {ch.logical_id!r}: road_side unit {road_unit!r} ({road_dim}) "
                    f"is dimensionally incompatible with rig_side unit {rig_unit!r} ({rig_dim}). "
                    "A sign factor cannot mask incompatible unit dimensions."
                ),
                evidence={
                    "logical_id": ch.logical_id,
                    "road_unit": road_unit,
                    "road_dimension": road_dim,
                    "rig_unit": rig_unit,
                    "rig_dimension": rig_dim,
                },
            )
        )
        return

    for side_name, side, unit_text, side_dim in (
        ("road_side", ch.road_side, road_unit, road_dim),
        ("rig_side", ch.rig_side, rig_unit, rig_dim),
    ):
        if side is not None and side_dim and pq_dim and side_dim != pq_dim:
            diagnostics.append(
                Diagnostic(
                    code="UNIT_DIMENSION_INCOMPATIBLE",
                    severity="block",
                    channel_indices=_side_raw_index_tuple(side),
                    message=(
                        f"Channel {ch.logical_id!r}: {side_name} unit {unit_text!r} ({side_dim}) "
                        f"is incompatible with declared physical dimension {pq_dim!r}."
                    ),
                    evidence={
                        "logical_id": ch.logical_id,
                        "side": side_name,
                        "unit": unit_text,
                        "unit_dimension": side_dim,
                        "declared_dimension": pq_dim,
                    },
                )
            )


def _check_reference_end_reversed(
    ch: LogicalChannel,
    diagnostics: list[Diagnostic],
) -> None:
    pq_ref = _norm_token(ch.physical_quantity.reference_end)
    pq_mov = _norm_token(ch.physical_quantity.moving_end)

    road_ref = _norm_token(ch.road_side.reference_end) if ch.road_side else None
    road_mov = _norm_token(ch.road_side.moving_end) if ch.road_side else None
    rig_ref = _norm_token(ch.rig_side.reference_end) if ch.rig_side else None
    rig_mov = _norm_token(ch.rig_side.moving_end) if ch.rig_side else None

    if road_ref and rig_ref and road_ref != rig_ref:
        diagnostics.append(
            Diagnostic(
                code="REFERENCE_END_REVERSED",
                severity="block",
                message=(
                    f"Channel {ch.logical_id!r}: road_side reference_end "
                    f"{ch.road_side.reference_end!r} conflicts with rig_side reference_end "  # type: ignore[union-attr]
                    f"{ch.rig_side.reference_end!r}. "  # type: ignore[union-attr]
                    "A sign factor cannot mask reversed relative-displacement reference ends."
                ),
                evidence={
                    "logical_id": ch.logical_id,
                    "physical_reference_end": ch.physical_quantity.reference_end,
                    "physical_moving_end": ch.physical_quantity.moving_end,
                    "road_reference_end": ch.road_side.reference_end if ch.road_side else None,
                    "road_moving_end": ch.road_side.moving_end if ch.road_side else None,
                    "rig_reference_end": ch.rig_side.reference_end if ch.rig_side else None,
                    "rig_moving_end": ch.rig_side.moving_end if ch.rig_side else None,
                },
            )
        )
        return

    for side_name, side, side_ref, side_mov in (
        ("road_side", ch.road_side, road_ref, road_mov),
        ("rig_side", ch.rig_side, rig_ref, rig_mov),
    ):
        if side is None or side_ref is None or pq_ref is None:
            continue
        endpoints_swapped = bool(
            pq_mov and side_mov and side_mov == pq_ref and side_ref == pq_mov
        )
        if side_ref != pq_ref or endpoints_swapped:
            diagnostics.append(
                Diagnostic(
                    code="REFERENCE_END_REVERSED",
                    severity="block",
                    channel_indices=_side_raw_index_tuple(side),
                    message=(
                        f"Channel {ch.logical_id!r}: {side_name} reference_end "
                        f"{side.reference_end!r} conflicts with physical_quantity reference_end "
                        f"{ch.physical_quantity.reference_end!r}."
                    ),
                    evidence={
                        "logical_id": ch.logical_id,
                        "side": side_name,
                        "physical_reference_end": ch.physical_quantity.reference_end,
                        "side_reference_end": side.reference_end,
                    },
                )
            )


def validate_channel_map(channel_map: ChannelMap) -> ChannelMapValidationReport:
    """Run full deterministic static validation on a ChannelMap (C01-C04 & AC6)."""
    parsed_map, _, diagnostics, _ = resolve_computed_graph(channel_map)
    axes = IdentificationAxes(
        drive_ids=tuple(
            ch.logical_id for ch in channel_map.channels if ch.identification_role == "drive"
        ),
        response_ids=tuple(
            ch.logical_id for ch in channel_map.channels if ch.identification_role == "response"
        ),
        monitor_ids=tuple(
            ch.logical_id for ch in channel_map.channels if ch.identification_role == "monitor"
        ),
        identification_dependencies=_compute_identification_dependencies(channel_map, parsed_map),
    )

    raw_voltage_inspectable: list[str] = []

    for ch in channel_map.channels:
        # C01: Monitor channel referenced by a computed drive/response cannot be isolated_monitor.
        if ch.isolated_monitor and ch.logical_id in axes.identification_dependencies:
            dep_targets = axes.identification_dependencies[ch.logical_id]
            diagnostics.append(
                Diagnostic(
                    code="MONITOR_IS_IDENTIFICATION_DEPENDENCY",
                    severity="block",
                    message=(
                        f"Channel {ch.logical_id!r} is referenced by computed identification "
                        f"channel(s) {', '.join(dep_targets)} and cannot be marked as "
                        "isolated_monitor=True."
                    ),
                    evidence={
                        "logical_id": ch.logical_id,
                        "dependent_channels": ",".join(dep_targets),
                    },
                )
            )

        volts_blocked_sides: set[str] = set()
        for side_name, side in (("road_side", ch.road_side), ("rig_side", ch.rig_side)):
            if side is None:
                continue
            # C03: Double sign flip detection.
            _check_double_sign_flip(ch, side_name, side, diagnostics)
            # AC6: Volts without calibration sensitivity.
            if _check_volts_no_sensitivity(
                ch, side_name, side, diagnostics, raw_voltage_inspectable
            ):
                volts_blocked_sides.add(side_name)

        # C04: Three independent mismatch checks (location, unit dimension, reference end).
        _check_location_mismatch(ch, diagnostics)
        _check_unit_dimension_compatibility(
            ch,
            volts_blocked_sides=volts_blocked_sides,
            diagnostics=diagnostics,
        )
        _check_reference_end_reversed(ch, diagnostics)

    blocked = any(d.severity == "block" for d in diagnostics)
    return ChannelMapValidationReport(
        channel_map_id=channel_map.id,
        ok=not diagnostics,
        blocked=blocked,
        engineering_evaluation_blocked=blocked,
        raw_voltage_inspectable_channels=tuple(raw_voltage_inspectable),
        axes=axes,
        diagnostics=tuple(diagnostics),
    )


__all__ = [
    "extract_identification_axes",
    "validate_channel_map",
]
