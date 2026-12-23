"""Deterministic four-level readiness state machine (M0 contract §2.1)."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path

from rpc_native.channel_map.models import ChannelMap, LogicalChannel, SideChannelSpec
from rpc_native.channel_map.validator import validate_channel_map
from rpc_native.errors import ProjectStoreError
from rpc_native.project.atomic import resolve_safe_relpath, validate_signal_id
from rpc_native.project.models import StoredRawSignalManifest
from rpc_native.project.recovery import verify_signal_source
from rpc_native.readiness.models import (
    ReadinessDiagnostic,
    ReadinessLevel,
    ReadinessMatrix,
    ReadinessReport,
    ReadinessStatus,
)

_ALL_LEVELS: tuple[ReadinessLevel, ...] = (
    "decodable",
    "inspectable",
    "model_ready",
    "drive_ready",
)
_INSPECT_UP: tuple[ReadinessLevel, ...] = ("inspectable", "model_ready", "drive_ready")
_MODEL_UP: tuple[ReadinessLevel, ...] = ("model_ready", "drive_ready")
_DRIVE_ONLY: tuple[ReadinessLevel, ...] = ("drive_ready",)

_SOURCE_INTEGRITY_UNBLOCK_ACTIONS: dict[str, str] = {
    "SOURCE_HASH_MISMATCH": (
        "Restore the original unmodified file or re-import it as a new signal version."
    ),
    "MANAGED_SOURCE_MISSING": "Restore the missing managed file or re-import as a new signal.",
    "EXTERNAL_SOURCE_MISSING": (
        "Relocate the external source file or pack/re-import it as managed_copy."
    ),
    "INVALID_RELATIVE_PATH": (
        "Repair the signal manifest so source_relpath is a valid POSIX relative path inside the "
        "project."
    ),
    "PATH_TRAVERSAL_REJECTED": (
        "Quarantine and re-import the signal; paths escaping the project root are forbidden."
    ),
}

_CHANNEL_MAP_UNBLOCK_ACTIONS: dict[str, str] = {
    "UNIT_VOLTS_NO_SENSITIVITY": (
        "Provide sensor calibration sensitivity (calibration transform to engineering unit) "
        "before modeling; raw voltage inspection remains allowed."
    ),
    "DOUBLE_SIGN_FLIP_RISK": (
        "Remove the redundant sign flip in project_transforms or verify acquisition-stage "
        "direction conversion; auto-flipping is forbidden."
    ),
    "COMPUTED_MISSING_SOURCE": (
        "Bind all missing source channels referenced by the computed expression; "
        "zero-filling is forbidden."
    ),
    "COMPUTED_CYCLE_DETECTED": (
        "Break the circular dependency between computed channel expressions."
    ),
    "UNSAFE_EXPRESSION": (
        "Rewrite the computed expression using only whitelisted arithmetic and abs/sqrt/sin/cos."
    ),
    "LOCATION_MISMATCH": (
        "Align road_side, rig_side, and physical_quantity locations; "
        "do not use a sign factor to mask location mismatch."
    ),
    "UNIT_DIMENSION_INCOMPATIBLE": (
        "Fix incompatible unit dimensions between road_side, rig_side, and physical_quantity."
    ),
    "REFERENCE_END_REVERSED": (
        "Correct the reversed relative-displacement reference_end/moving_end definition."
    ),
    "MONITOR_IS_IDENTIFICATION_DEPENDENCY": (
        "Set isolated_monitor=False on channels referenced by computed drive/response channels."
    ),
}


def _side_raw_index_tuple(side: SideChannelSpec | None) -> tuple[int, ...]:
    if side is not None and side.source_channel_ref is not None:
        raw_idx = side.source_channel_ref.raw_index
        if raw_idx is not None:
            return (raw_idx,)
    return ()


def _verify_control_objective(
    project_root: Path,
    control_objective_id: str | None,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if control_objective_id is None:
        emit(
            ReadinessDiagnostic(
                code="MISSING_CONTROL_OBJECTIVE",
                severity="block",
                affected_levels=_DRIVE_ONLY,
                message=(
                    "No ControlObjective specified; drive generation requires explicit "
                    "frequency bands, weights, constraints, and acceptance criteria."
                ),
                unblock_action=(
                    "Define and attach a ControlObjective under profiles/control_objectives/."
                ),
            )
        )
        return

    try:
        validate_signal_id(control_objective_id)
        obj_path = resolve_safe_relpath(
            project_root, f"profiles/control_objectives/{control_objective_id}.json"
        )
    except ProjectStoreError as exc:
        emit(
            ReadinessDiagnostic(
                code="CONTROL_OBJECTIVE_INVALID",
                severity="block",
                affected_levels=_DRIVE_ONLY,
                message=(
                    f"Invalid ControlObjective identifier {control_objective_id!r}: {exc.message}"
                ),
                evidence={"control_objective_id": control_objective_id},
                unblock_action="Provide a valid ControlObjective identifier inside the project.",
            )
        )
        return

    if not obj_path.is_file():
        emit(
            ReadinessDiagnostic(
                code="CONTROL_OBJECTIVE_NOT_FOUND",
                severity="block",
                affected_levels=_DRIVE_ONLY,
                message=f"ControlObjective not found: {control_objective_id}",
                evidence={"control_objective_id": control_objective_id},
                unblock_action=(
                    "Save the ControlObjective JSON under profiles/control_objectives/ "
                    "or specify an existing ID."
                ),
            )
        )
        return

    try:
        parsed = json.loads(obj_path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("ControlObjective JSON root must be an object")
    except (OSError, ValueError) as exc:
        emit(
            ReadinessDiagnostic(
                code="CONTROL_OBJECTIVE_INVALID",
                severity="block",
                affected_levels=_DRIVE_ONLY,
                message=f"ControlObjective {control_objective_id!r} is corrupt: {exc}",
                evidence={"control_objective_id": control_objective_id},
                unblock_action="Repair or replace the corrupt ControlObjective JSON file.",
            )
        )


def _check_signal_integrity_and_metadata(
    project_root: Path,
    sig: StoredRawSignalManifest,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    manifest_relpath = f"signals/raw/{sig.id}/manifest.json"
    issue = verify_signal_source(project_root, sig, manifest_relpath)
    if issue is not None:
        unblock = _SOURCE_INTEGRITY_UNBLOCK_ACTIONS.get(
            issue.code,
            "Verify the signal manifest and backing source file integrity.",
        )
        emit(
            ReadinessDiagnostic(
                code=issue.code,
                severity="block",
                affected_levels=_ALL_LEVELS,
                signal_id=sig.id,
                message=issue.message,
                evidence=dict(issue.evidence),
                unblock_action=unblock,
            )
        )

    if sig.tail_pad_samples > 0:
        emit(
            ReadinessDiagnostic(
                code="TAIL_PADDING_EXCLUDED",
                severity="info",
                affected_levels=(),
                signal_id=sig.id,
                message=(
                    f"Signal {sig.original_filename!r}: {sig.tail_pad_samples} trailing "
                    f"group-padding sample(s) excluded from valid samples ({sig.valid_samples})."
                ),
                evidence={
                    "tail_pad_samples": sig.tail_pad_samples,
                    "valid_samples": sig.valid_samples,
                    "pts_per_frame": sig.pts_per_frame,
                    "pts_per_group": sig.pts_per_group,
                },
            )
        )

    if sig.valid_samples <= 0:
        emit(
            ReadinessDiagnostic(
                code="NO_VALID_SAMPLES",
                severity="block",
                affected_levels=_INSPECT_UP,
                signal_id=sig.id,
                message=f"Signal {sig.original_filename!r} contains 0 valid samples.",
                evidence={"valid_samples": sig.valid_samples, "frames_raw": sig.frames_raw},
                unblock_action=(
                    "Import a signal with at least one completed frame of valid samples."
                ),
            )
        )

    seen_incomplete = False
    for diag in sig.diagnostics:
        if diag.code == "INCOMPLETE_ACQUISITION":
            seen_incomplete = True
            emit(
                ReadinessDiagnostic(
                    code="INCOMPLETE_ACQUISITION",
                    severity="block",
                    affected_levels=_MODEL_UP,
                    channel_indices=diag.channel_indices,
                    signal_id=sig.id,
                    message=diag.message,
                    evidence=dict(diag.evidence),
                    unblock_action=(
                        "Re-acquire a complete recording or extract a verified valid segment "
                        "before modeling."
                    ),
                )
            )
        elif diag.code == "NONZERO_TAIL_PADDING":
            emit(
                ReadinessDiagnostic(
                    code="NONZERO_TAIL_PADDING",
                    severity="warn",
                    affected_levels=_INSPECT_UP,
                    channel_indices=diag.channel_indices,
                    signal_id=sig.id,
                    message=diag.message,
                    evidence=dict(diag.evidence),
                    unblock_action=(
                        "Inspect the flagged channels; trailing padding samples are excluded "
                        "from valid samples."
                    ),
                )
            )
        else:
            levels = _MODEL_UP if diag.severity in ("block", "warn") else ()
            unblock = (
                "Inspect and resolve this signal diagnostic before modeling."
                if diag.severity in ("block", "warn")
                else ""
            )
            emit(
                ReadinessDiagnostic(
                    code=diag.code,
                    severity=diag.severity,
                    affected_levels=levels,
                    channel_indices=diag.channel_indices,
                    signal_id=sig.id,
                    message=diag.message,
                    evidence=dict(diag.evidence),
                    unblock_action=unblock,
                )
            )

    if not seen_incomplete and sig.frames_completed < sig.frames_planned:
        emit(
            ReadinessDiagnostic(
                code="INCOMPLETE_ACQUISITION",
                severity="block",
                affected_levels=_MODEL_UP,
                signal_id=sig.id,
                message=(
                    f"Signal {sig.original_filename!r} is an incomplete acquisition "
                    f"(FRAMES={sig.frames_raw!r}: {sig.frames_completed}/{sig.frames_planned})."
                ),
                evidence={
                    "frames_raw": sig.frames_raw,
                    "frames_completed": sig.frames_completed,
                    "frames_planned": sig.frames_planned,
                },
                unblock_action=(
                    "Re-acquire a complete recording or extract a verified valid segment "
                    "before modeling."
                ),
            )
        )


def _check_timebase_alignment(
    ref_signal: StoredRawSignalManifest,
    other_signal: StoredRawSignalManifest,
    *,
    ref_label: str,
    other_label: str,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if not math.isclose(
        ref_signal.delta_t_s,
        other_signal.delta_t_s,
        rel_tol=1e-9,
        abs_tol=1e-12,
    ):
        emit(
            ReadinessDiagnostic(
                code="SAMPLE_RATE_MISMATCH",
                severity="block",
                affected_levels=_MODEL_UP,
                signal_id=other_signal.id,
                message=(
                    f"{ref_label} sample rate ({ref_signal.sample_rate_hz:.6g} Hz) does not match "
                    f"{other_label} sample rate ({other_signal.sample_rate_hz:.6g} Hz)."
                ),
                evidence={
                    "drive_signal_id": ref_signal.id,
                    "response_signal_id": other_signal.id,
                    "drive_delta_t_s": ref_signal.delta_t_s,
                    "response_delta_t_s": other_signal.delta_t_s,
                    "drive_sample_rate_hz": ref_signal.sample_rate_hz,
                    "response_sample_rate_hz": other_signal.sample_rate_hz,
                },
                unblock_action=(
                    "Pair signals acquired at identical sample rates (DELTA_T)."
                ),
            )
        )

    if ref_signal.valid_samples != other_signal.valid_samples:
        emit(
            ReadinessDiagnostic(
                code="VALID_LENGTH_MISMATCH",
                severity="block",
                affected_levels=_MODEL_UP,
                signal_id=other_signal.id,
                message=(
                    f"{ref_label} valid sample count ({ref_signal.valid_samples}) does not match "
                    f"{other_label} valid sample count ({other_signal.valid_samples})."
                ),
                evidence={
                    "drive_signal_id": ref_signal.id,
                    "response_signal_id": other_signal.id,
                    "drive_valid_samples": ref_signal.valid_samples,
                    "response_valid_samples": other_signal.valid_samples,
                },
                unblock_action=(
                    "Pair signals with equal valid sample counts or extract synchronized segments."
                ),
            )
        )


def _check_pairing_and_timebase(
    drive_signal: StoredRawSignalManifest | None,
    response_signal: StoredRawSignalManifest | None,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if drive_signal is None:
        emit(
            ReadinessDiagnostic(
                code="NO_PAIRED_DRIVE",
                severity="block",
                affected_levels=_MODEL_UP,
                message=(
                    "No drive signal paired; forward FRF identification requires both "
                    "drive and response."
                ),
                unblock_action="Import and specify a paired drive signal (--drive-signal).",
            )
        )
    if response_signal is None:
        emit(
            ReadinessDiagnostic(
                code="NO_PAIRED_RESPONSE",
                severity="block",
                affected_levels=_MODEL_UP,
                message=(
                    "No response signal paired; raw drive inspection is allowed, "
                    "but forward FRF identification requires a paired response signal."
                ),
                unblock_action="Import and specify a paired response signal (--response-signal).",
            )
        )

    if drive_signal is not None and response_signal is not None:
        _check_timebase_alignment(
            drive_signal,
            response_signal,
            ref_label="Drive",
            other_label="response",
            emit=emit,
        )


def _check_channel_binding(
    ch: LogicalChannel,
    known_signals: dict[str, StoredRawSignalManifest],
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if ch.source_kind != "direct":
        return
    if ch.rig_side is None or ch.rig_side.source_channel_ref is None:
        emit(
            ReadinessDiagnostic(
                code="MISSING_RIG_CHANNEL_BINDING",
                severity="block",
                affected_levels=_MODEL_UP,
                logical_ids=(ch.logical_id,),
                message=(
                    f"Participating direct channel {ch.logical_id!r} has no rig_side "
                    "source_channel_ref binding."
                ),
                evidence={"logical_id": ch.logical_id, "role": ch.identification_role},
                unblock_action="Bind rig_side.source_channel_ref to an imported signal channel.",
            )
        )
        return

    ref = ch.rig_side.source_channel_ref
    if ref.signal_id is None or ref.raw_index is None:
        emit(
            ReadinessDiagnostic(
                code="UNBOUND_SIGNAL_CHANNEL",
                severity="block",
                affected_levels=_MODEL_UP,
                logical_ids=(ch.logical_id,),
                message=(
                    f"Participating direct channel {ch.logical_id!r} is missing signal_id or "
                    "raw_index in rig_side.source_channel_ref."
                ),
                evidence={"logical_id": ch.logical_id, "role": ch.identification_role},
                unblock_action="Specify both signal_id and 1-based raw_index for rig_side.",
            )
        )
        return

    sig = known_signals.get(ref.signal_id)
    if sig is None:
        emit(
            ReadinessDiagnostic(
                code="CHANNEL_SIGNAL_NOT_FOUND",
                severity="block",
                affected_levels=_MODEL_UP,
                channel_indices=(ref.raw_index,),
                logical_ids=(ch.logical_id,),
                signal_id=ref.signal_id,
                message=(
                    f"Channel {ch.logical_id!r} references signal {ref.signal_id!r}, "
                    "which is not present in the project."
                ),
                evidence={"logical_id": ch.logical_id, "signal_id": ref.signal_id},
                unblock_action="Import the referenced signal or update the ChannelMap binding.",
            )
        )
        return

    if ref.raw_index < 1 or ref.raw_index > len(sig.channels):
        emit(
            ReadinessDiagnostic(
                code="CHANNEL_INDEX_OUT_OF_RANGE",
                severity="block",
                affected_levels=_MODEL_UP,
                channel_indices=(ref.raw_index,),
                logical_ids=(ch.logical_id,),
                signal_id=sig.id,
                message=(
                    f"Channel {ch.logical_id!r} binds 1-based raw_index={ref.raw_index}, "
                    f"but signal {sig.id!r} only has {len(sig.channels)} channel(s)."
                ),
                evidence={
                    "logical_id": ch.logical_id,
                    "raw_index": ref.raw_index,
                    "signal_channel_count": len(sig.channels),
                },
                unblock_action="Fix raw_index in ChannelMap to match the signal channel count.",
            )
        )


def _check_channel_confirmation(
    ch: LogicalChannel,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if ch.rig_side is not None:
        status = ch.rig_side.confirmation.status
        if status == "conflict":
            emit(
                ReadinessDiagnostic(
                    code="SIGN_CONFLICT",
                    severity="block",
                    affected_levels=_MODEL_UP,
                    channel_indices=_side_raw_index_tuple(ch.rig_side),
                    logical_ids=(ch.logical_id,),
                    message=(
                        f"Channel {ch.logical_id!r} (rig_side) has an unresolved "
                        "direction/polarity conflict."
                    ),
                    evidence={"logical_id": ch.logical_id, "side": "rig_side", "status": status},
                    unblock_action=(
                        "Resolve the sign/direction conflict and set "
                        "confirmation.status='confirmed'."
                    ),
                )
            )
        elif status != "confirmed":
            emit(
                ReadinessDiagnostic(
                    code="UNCONFIRMED_SIGN",
                    severity="block",
                    affected_levels=_MODEL_UP,
                    channel_indices=_side_raw_index_tuple(ch.rig_side),
                    logical_ids=(ch.logical_id,),
                    message=(
                        f"Channel {ch.logical_id!r} (rig_side) positive direction and polarity "
                        "have not been confirmed by an engineer."
                    ),
                    evidence={"logical_id": ch.logical_id, "side": "rig_side", "status": status},
                    unblock_action=(
                        "Verify physical positive direction and set rig_side "
                        "confirmation.status='confirmed'."
                    ),
                )
            )

    if ch.road_side is not None and ch.road_side.confirmation.status == "conflict":
        emit(
            ReadinessDiagnostic(
                code="SIGN_CONFLICT",
                severity="block",
                affected_levels=_MODEL_UP,
                channel_indices=_side_raw_index_tuple(ch.road_side),
                logical_ids=(ch.logical_id,),
                message=(
                    f"Channel {ch.logical_id!r} (road_side) has an unresolved direction/polarity "
                    "conflict."
                ),
                evidence={"logical_id": ch.logical_id, "side": "road_side", "status": "conflict"},
                unblock_action="Resolve the road_side sign/direction conflict and re-confirm.",
            )
        )


def _check_channel_map(
    *,
    project_root: Path,
    channel_map: ChannelMap | None,
    primary_signals: dict[str, StoredRawSignalManifest],
    known_signals: dict[str, StoredRawSignalManifest],
    reference_signal: StoredRawSignalManifest | None,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    if channel_map is None:
        emit(
            ReadinessDiagnostic(
                code="MISSING_CHANNEL_MAP",
                severity="block",
                affected_levels=_MODEL_UP,
                message=(
                    "No ChannelMap version specified; modeling requires a confirmed "
                    "three-column ChannelMap in this project."
                ),
                unblock_action=(
                    "Save and confirm a ChannelMap in this project "
                    "(no legacy RPC Setup or .mtx required)."
                ),
            )
        )
        return

    cm_report = validate_channel_map(channel_map)
    participating_ids = (
        set(cm_report.axes.drive_ids)
        | set(cm_report.axes.response_ids)
        | set(cm_report.axes.identification_dependencies.keys())
    )
    pure_monitor_ids = set(cm_report.axes.monitor_ids) - participating_ids

    for diag in cm_report.diagnostics:
        lid = diag.evidence.get("logical_id")
        logical_ids = (lid,) if isinstance(lid, str) else ()
        is_isolated_monitor_diag = isinstance(lid, str) and lid in pure_monitor_ids
        affected = (
            ()
            if is_isolated_monitor_diag or diag.severity not in ("block", "warn")
            else _MODEL_UP
        )
        emit(
            ReadinessDiagnostic(
                code=diag.code,
                severity=diag.severity,
                affected_levels=affected,
                channel_indices=diag.channel_indices,
                logical_ids=logical_ids,
                message=diag.message,
                evidence=dict(diag.evidence),
                unblock_action=_CHANNEL_MAP_UNBLOCK_ACTIONS.get(
                    diag.code,
                    "Fix the ChannelMap validation issue and save a new ChannelMap version.",
                ),
            )
        )

    if not cm_report.axes.drive_ids:
        emit(
            ReadinessDiagnostic(
                code="NO_DRIVE_CHANNELS_MAPPED",
                severity="block",
                affected_levels=_MODEL_UP,
                message="ChannelMap contains no drive channels (identification_role='drive').",
                unblock_action="Map at least one drive channel in ChannelMap.",
            )
        )
    if not cm_report.axes.response_ids:
        emit(
            ReadinessDiagnostic(
                code="NO_RESPONSE_CHANNELS_MAPPED",
                severity="block",
                affected_levels=_MODEL_UP,
                message=(
                    "ChannelMap contains no response channels (identification_role='response')."
                ),
                unblock_action="Map at least one response channel in ChannelMap.",
            )
        )

    checked_extra_ids: set[str] = set(primary_signals.keys())
    for ch in channel_map.channels:
        if ch.logical_id not in participating_ids:
            continue
        _check_channel_binding(ch, known_signals, emit)
        _check_channel_confirmation(ch, emit)
        if (
            ch.source_kind == "direct"
            and ch.rig_side is not None
            and ch.rig_side.source_channel_ref is not None
            and ch.rig_side.source_channel_ref.signal_id is not None
        ):
            ref_sid = ch.rig_side.source_channel_ref.signal_id
            if ref_sid not in checked_extra_ids and ref_sid in known_signals:
                checked_extra_ids.add(ref_sid)
                extra_sig = known_signals[ref_sid]
                _check_signal_integrity_and_metadata(project_root, extra_sig, emit)
                if reference_signal is not None:
                    _check_timebase_alignment(
                        reference_signal,
                        extra_sig,
                        ref_label="Reference signal",
                        other_label=f"channel signal {extra_sig.original_filename!r}",
                        emit=emit,
                    )


def _check_drive_ready_gates(
    project_root: Path,
    channel_map: ChannelMap | None,
    control_objective_id: str | None,
    emit: Callable[[ReadinessDiagnostic], None],
) -> None:
    _verify_control_objective(project_root, control_objective_id, emit)
    if channel_map is None:
        return

    for ch in channel_map.channels:
        if ch.identification_role == "drive":
            if (
                ch.rig_side is None
                or ch.rig_side.full_scale is None
                or ch.rig_side.full_scale_source is None
            ):
                emit(
                    ReadinessDiagnostic(
                        code="MISSING_FULL_SCALE",
                        severity="block",
                        affected_levels=_DRIVE_ONLY,
                        channel_indices=_side_raw_index_tuple(ch.rig_side),
                        logical_ids=(ch.logical_id,),
                        message=(
                            f"Drive channel {ch.logical_id!r} is missing "
                            "engineering full_scale or full_scale_source."
                        ),
                        evidence={"logical_id": ch.logical_id},
                        unblock_action=(
                            "Specify rig_side.full_scale and full_scale_source for each drive."
                        ),
                    )
                )
            limits = ch.rig_side.operating_limits if ch.rig_side is not None else None
            if limits is None or (limits.lower is None and limits.upper is None):
                emit(
                    ReadinessDiagnostic(
                        code="MISSING_OPERATING_LIMITS",
                        severity="block",
                        affected_levels=_DRIVE_ONLY,
                        channel_indices=_side_raw_index_tuple(ch.rig_side),
                        logical_ids=(ch.logical_id,),
                        message=(
                            f"Drive channel {ch.logical_id!r} is missing operating_limits."
                        ),
                        evidence={"logical_id": ch.logical_id},
                        unblock_action=(
                            "Specify rig_side.operating_limits (lower/upper) for each drive."
                        ),
                    )
                )
        elif ch.identification_role == "response":
            if ch.road_side is None:
                emit(
                    ReadinessDiagnostic(
                        code="MISSING_TARGET_RESPONSE_MAPPING",
                        severity="block",
                        affected_levels=_DRIVE_ONLY,
                        logical_ids=(ch.logical_id,),
                        message=(
                            f"Response channel {ch.logical_id!r} has no road_side target "
                            "response mapping."
                        ),
                        evidence={"logical_id": ch.logical_id},
                        unblock_action=(
                            "Map and confirm road_side target response before drive generation."
                        ),
                    )
                )
            elif ch.road_side.confirmation.status == "unverified":
                emit(
                    ReadinessDiagnostic(
                        code="UNCONFIRMED_TARGET_SIGN",
                        severity="block",
                        affected_levels=_DRIVE_ONLY,
                        channel_indices=_side_raw_index_tuple(ch.road_side),
                        logical_ids=(ch.logical_id,),
                        message=(
                            f"Response channel {ch.logical_id!r} (road_side) target direction "
                            "has not been confirmed by an engineer."
                        ),
                        evidence={
                            "logical_id": ch.logical_id,
                            "side": "road_side",
                            "status": ch.road_side.confirmation.status,
                        },
                        unblock_action=(
                            "Verify and confirm road_side target positive direction "
                            "(confirmation.status='confirmed')."
                        ),
                    )
                )


def evaluate_readiness(
    *,
    project_id: str,
    project_root: Path,
    drive_signal: StoredRawSignalManifest | None = None,
    response_signal: StoredRawSignalManifest | None = None,
    channel_map: ChannelMap | None = None,
    control_objective_id: str | None = None,
    extra_signals: dict[str, StoredRawSignalManifest] | None = None,
) -> ReadinessReport:
    """Evaluate independent four-level readiness for a signal or drive/response pair."""
    if drive_signal is None and response_signal is None:
        raise ProjectStoreError(
            "NO_SIGNAL_SPECIFIED",
            "At least one of drive_signal or response_signal must be provided.",
        )

    statuses: dict[ReadinessLevel, ReadinessStatus] = {
        "decodable": "OK",
        "inspectable": "OK",
        "model_ready": "OK",
        "drive_ready": "OK",
    }
    diagnostics: list[ReadinessDiagnostic] = []

    def _emit(diag: ReadinessDiagnostic) -> None:
        diagnostics.append(diag)
        if diag.severity == "block":
            for level in diag.affected_levels:
                statuses[level] = "BLOCKED"
        elif diag.severity == "warn":
            for level in diag.affected_levels:
                if statuses[level] == "OK":
                    statuses[level] = "WARN"

    primary_signals: dict[str, StoredRawSignalManifest] = {}
    for sig in (drive_signal, response_signal):
        if sig is not None and sig.id not in primary_signals:
            primary_signals[sig.id] = sig

    known_signals: dict[str, StoredRawSignalManifest] = dict(primary_signals)
    if extra_signals:
        for sid, sig in extra_signals.items():
            known_signals.setdefault(sid, sig)

    for sig in primary_signals.values():
        _check_signal_integrity_and_metadata(project_root, sig, _emit)

    _check_pairing_and_timebase(drive_signal, response_signal, _emit)
    _check_channel_map(
        project_root=project_root,
        channel_map=channel_map,
        primary_signals=primary_signals,
        known_signals=known_signals,
        reference_signal=drive_signal or response_signal,
        emit=_emit,
    )
    _check_drive_ready_gates(project_root, channel_map, control_objective_id, _emit)

    if statuses["decodable"] == "BLOCKED":
        statuses["inspectable"] = "BLOCKED"
        statuses["model_ready"] = "BLOCKED"
        statuses["drive_ready"] = "BLOCKED"
    elif statuses["inspectable"] == "BLOCKED":
        statuses["model_ready"] = "BLOCKED"
        statuses["drive_ready"] = "BLOCKED"
    elif statuses["model_ready"] == "BLOCKED":
        statuses["drive_ready"] = "BLOCKED"

    return ReadinessReport(
        project_id=project_id,
        drive_signal_id=drive_signal.id if drive_signal is not None else None,
        response_signal_id=response_signal.id if response_signal is not None else None,
        channel_map_id=channel_map.id if channel_map is not None else None,
        control_objective_id=control_objective_id,
        levels=ReadinessMatrix(
            decodable=statuses["decodable"],
            inspectable=statuses["inspectable"],
            model_ready=statuses["model_ready"],
            drive_ready=statuses["drive_ready"],
        ),
        diagnostics=tuple(diagnostics),
    )


__all__ = ["evaluate_readiness"]
