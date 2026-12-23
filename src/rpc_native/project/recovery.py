"""Crash recovery, orphan quarantine, and full SHA-256 integrity verification."""

from __future__ import annotations

import shutil
from pathlib import Path, PurePosixPath

from pydantic import ValidationError

from rpc_native.channel_map.models import ChannelMap
from rpc_native.errors import EvidenceScalar, ProjectStoreError
from rpc_native.models import DiagnosticSeverity
from rpc_native.project.atomic import (
    make_tree_writable,
    new_txid,
    resolve_safe_relpath,
    sha256_file,
    to_posix_relpath,
    utc_now_iso,
)
from rpc_native.project.index import INDEX_FILENAME, check_index_health
from rpc_native.project.models import (
    IntegrityIssue,
    IntegrityReport,
    QuarantinedArtifact,
    StoredRawSignalManifest,
)
from rpc_native.segments.models import DerivedSignalManifest

ORPHAN_QUARANTINE_DIR = "orphaned_uncommitted"

_BLOCKING_ORPHAN_REASONS: frozenset[str] = frozenset(
    {
        "ORPHAN_DIR_CORRUPT_MANIFEST",
        "ORPHAN_DERIVED_DIR_CORRUPT_MANIFEST",
        "ORPHAN_CHANNEL_MAP_CORRUPT_MANIFEST",
    }
)


def load_derived_manifest_file(manifest_path: Path, expected_id: str) -> DerivedSignalManifest:
    """Parse a committed DerivedSignalManifest JSON file and verify its ID matches directory."""
    manifest = DerivedSignalManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    if manifest.id != expected_id:
        raise ValueError(f"Derived id {manifest.id!r} != dir name {expected_id!r}")
    return manifest


def _is_temp_artifact_name(name: str) -> bool:
    return ".tmp." in name


def _move_or_merge(target: Path, dest: Path) -> None:
    """Move file or directory into quarantine without double-nesting if dest already exists."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    make_tree_writable(target)
    if target.is_dir() and dest.exists() and dest.is_dir():
        for child in list(target.iterdir()):
            _move_or_merge(child, dest / child.name)
        target.rmdir()
        return
    shutil.move(str(target), str(dest))


def scan_and_quarantine(root: Path, *, mutate: bool) -> list[QuarantinedArtifact]:
    """Identify leftover *.tmp.* files and orphan asset directories without valid manifest."""
    quarantined: list[QuarantinedArtifact] = []
    batch_dir_name = f"{utc_now_iso().replace(':', '-').replace('.', '-')}_{new_txid()}"
    quarantine_base = root / ORPHAN_QUARANTINE_DIR / batch_dir_name

    def _quarantine_path(target: Path, reason: str) -> None:
        orig_rel = to_posix_relpath(root, target)
        if not mutate:
            quarantined.append(
                QuarantinedArtifact(
                    original_relpath=orig_rel,
                    quarantine_relpath=None,
                    reason=reason,
                )
            )
            return

        dest = quarantine_base / Path(*orig_rel.split("/"))
        _move_or_merge(target, dest)
        quarantined.append(
            QuarantinedArtifact(
                original_relpath=orig_rel,
                quarantine_relpath=to_posix_relpath(root, dest),
                reason=reason,
            )
        )

    # 1. Scan for leftover *.tmp.* files anywhere outside orphaned_uncommitted/.
    for candidate in sorted(root.rglob("*")):
        if not candidate.exists():
            continue
        rel_parts = candidate.relative_to(root).parts
        if rel_parts and rel_parts[0] == ORPHAN_QUARANTINE_DIR:
            continue
        if candidate.is_file() and _is_temp_artifact_name(candidate.name):
            _quarantine_path(candidate, "UNCOMMITTED_TEMP_FILE")

    # 2. Scan signals/raw/ for orphan files or directories without a valid manifest.json.
    raw_root = root / "signals" / "raw"
    if raw_root.is_dir():
        for entry in sorted(raw_root.iterdir()):
            if not entry.exists():
                continue
            if entry.is_file():
                _quarantine_path(entry, "ORPHAN_FILE_IN_RAW_ROOT")
                continue
            if entry.is_dir():
                manifest_file = entry / "manifest.json"
                if not manifest_file.is_file():
                    _quarantine_path(entry, "ORPHAN_DIR_MISSING_MANIFEST")
                    continue
                try:
                    parsed = StoredRawSignalManifest.model_validate_json(
                        manifest_file.read_text(encoding="utf-8")
                    )
                except (OSError, ValidationError, ValueError):
                    _quarantine_path(entry, "ORPHAN_DIR_CORRUPT_MANIFEST")
                    continue
                expected_files = {"manifest.json"}
                if parsed.source_mode == "managed_copy" and parsed.source_relpath:
                    expected_files.add(PurePosixPath(parsed.source_relpath).name)
                for child in sorted(entry.iterdir()):
                    if child.name not in expected_files:
                        _quarantine_path(child, "ORPHAN_UNREFERENCED_FILE")

    # 3. Scan signals/derived/ for orphan files or directories without a valid manifest.json.
    derived_root = root / "signals" / "derived"
    if derived_root.is_dir():
        for entry in sorted(derived_root.iterdir()):
            if not entry.exists():
                continue
            if entry.is_file():
                _quarantine_path(entry, "ORPHAN_FILE_IN_DERIVED_ROOT")
                continue
            if entry.is_dir():
                manifest_file = entry / "manifest.json"
                if not manifest_file.is_file():
                    _quarantine_path(entry, "ORPHAN_DERIVED_DIR_MISSING_MANIFEST")
                    continue
                try:
                    parsed_derived = load_derived_manifest_file(manifest_file, entry.name)
                except (OSError, ValidationError, ValueError):
                    _quarantine_path(entry, "ORPHAN_DERIVED_DIR_CORRUPT_MANIFEST")
                    continue
                expected_derived = {
                    "manifest.json",
                    PurePosixPath(parsed_derived.data_relpath).name,
                }
                for child in sorted(entry.iterdir()):
                    if child.name not in expected_derived:
                        _quarantine_path(child, "ORPHAN_UNREFERENCED_FILE")

    # 4. Scan profiles/channel_maps/ for invalid or corrupt ChannelMap JSON files.
    cmap_root = root / "profiles" / "channel_maps"
    if cmap_root.is_dir():
        for entry in sorted(cmap_root.iterdir()):
            if not entry.exists():
                continue
            if entry.is_dir():
                _quarantine_path(entry, "ORPHAN_DIR_IN_CHANNEL_MAPS")
                continue
            if entry.suffix != ".json":
                _quarantine_path(entry, "ORPHAN_FILE_IN_CHANNEL_MAPS")
                continue
            try:
                parsed_cm = ChannelMap.model_validate_json(entry.read_text(encoding="utf-8"))
                if parsed_cm.id != entry.stem:
                    raise ValueError(f"ChannelMap id {parsed_cm.id!r} != filename {entry.stem!r}")
            except (OSError, ValidationError, ValueError):
                _quarantine_path(entry, "ORPHAN_CHANNEL_MAP_CORRUPT_MANIFEST")

    return quarantined


def load_committed_channel_maps(root: Path) -> list[tuple[ChannelMap, str]]:
    """Read all valid committed ChannelMap manifests directly from disk."""
    cmap_root = root / "profiles" / "channel_maps"
    if not cmap_root.is_dir():
        return []
    results: list[tuple[ChannelMap, str]] = []
    for entry in sorted(cmap_root.iterdir()):
        if not entry.is_file() or entry.suffix != ".json":
            continue
        try:
            cmap = ChannelMap.model_validate_json(entry.read_text(encoding="utf-8"))
        except (OSError, ValidationError, ValueError):
            continue
        if cmap.id != entry.stem:
            continue
        results.append((cmap, to_posix_relpath(root, entry)))
    return results


def load_committed_raw_manifests(root: Path) -> list[tuple[StoredRawSignalManifest, str]]:
    """Read all valid committed raw signal manifests directly from disk."""
    raw_root = root / "signals" / "raw"
    if not raw_root.is_dir():
        return []
    results: list[tuple[StoredRawSignalManifest, str]] = []
    for entry in sorted(raw_root.iterdir()):
        if not entry.is_dir():
            continue
        manifest_file = entry / "manifest.json"
        if not manifest_file.is_file():
            continue
        try:
            manifest = StoredRawSignalManifest.model_validate_json(
                manifest_file.read_text(encoding="utf-8")
            )
        except (OSError, ValidationError, ValueError):
            continue
        results.append((manifest, to_posix_relpath(root, manifest_file)))
    return results


def verify_signal_source(
    root: Path,
    manifest: StoredRawSignalManifest,
    manifest_relpath: str,
) -> IntegrityIssue | None:
    """Verify backing file presence and full SHA-256 for either managed_copy or external_ref."""
    is_managed = manifest.source_mode == "managed_copy"
    missing_code = "MANAGED_SOURCE_MISSING" if is_managed else "EXTERNAL_SOURCE_MISSING"
    recorded_path = manifest.source_relpath if is_managed else manifest.external_source_path

    if not recorded_path:
        msg = (
            f"Managed signal {manifest.id} has no source_relpath."
            if is_managed
            else (
                f"External signal {manifest.id} has no recorded path; "
                "relocate or pack as managed_copy (请重定位原文件或打包入库)."
            )
        )
        return IntegrityIssue(
            code=missing_code,
            severity="block",
            scope="raw_signal",
            signal_id=manifest.id,
            relpath=manifest_relpath,
            message=msg,
            evidence={"signal_id": manifest.id, "expected_sha256": manifest.sha256},
        )

    if is_managed:
        try:
            data_path = resolve_safe_relpath(root, recorded_path)
        except ProjectStoreError as err:
            return IntegrityIssue(
                code=err.code,
                severity="block",
                scope="raw_signal",
                signal_id=manifest.id,
                relpath=recorded_path,
                message=err.message,
                evidence=err.evidence,
            )
    else:
        data_path = Path(recorded_path)

    if not data_path.is_file():
        msg = (
            f"Managed raw file is missing: {recorded_path}"
            if is_managed
            else (
                f"External raw signal file missing: {recorded_path}. "
                "Relocate the original file or pack it into the project "
                "(请重定位原文件或打包入库)."
            )
        )
        evidence: dict[str, EvidenceScalar] = {
            "signal_id": manifest.id,
            "original_filename": manifest.original_filename,
            "expected_sha256": manifest.sha256,
        }
        if is_managed:
            evidence["source_relpath"] = recorded_path
        else:
            evidence["external_source_path"] = recorded_path
        return IntegrityIssue(
            code=missing_code,
            severity="block",
            scope="raw_signal",
            signal_id=manifest.id,
            relpath=recorded_path,
            message=msg,
            evidence=evidence,
        )

    actual_sha = sha256_file(data_path)
    if actual_sha != manifest.sha256:
        mode_label = "Managed" if is_managed else "External"
        return IntegrityIssue(
            code="SOURCE_HASH_MISMATCH",
            severity="block",
            scope="raw_signal",
            signal_id=manifest.id,
            relpath=recorded_path,
            message=(
                f"{mode_label} raw signal {manifest.id} ({manifest.original_filename}) "
                "failed SHA-256 verification; external modification detected."
            ),
            evidence={
                "signal_id": manifest.id,
                "source_mode": manifest.source_mode,
                "expected_sha256": manifest.sha256,
                "actual_sha256": actual_sha,
            },
        )
    return None


def load_committed_derived_manifests(root: Path) -> list[tuple[DerivedSignalManifest, str]]:
    """Read all valid committed derived signal manifests directly from disk."""
    derived_root = root / "signals" / "derived"
    if not derived_root.is_dir():
        return []
    results: list[tuple[DerivedSignalManifest, str]] = []
    for entry in sorted(derived_root.iterdir()):
        if not entry.is_dir():
            continue
        manifest_file = entry / "manifest.json"
        if not manifest_file.is_file():
            continue
        try:
            manifest = load_derived_manifest_file(manifest_file, entry.name)
        except (OSError, ValidationError, ValueError):
            continue
        results.append((manifest, to_posix_relpath(root, manifest_file)))
    return results


def verify_derived_signal(
    root: Path,
    manifest: DerivedSignalManifest,
    manifest_relpath: str,
) -> IntegrityIssue | None:
    """Verify backing binary presence, size, and full SHA-256 for a derived signal."""
    try:
        data_path = resolve_safe_relpath(root, manifest.data_relpath)
    except ProjectStoreError as err:
        return IntegrityIssue(
            code=err.code,
            severity="block",
            scope="derived_signal",
            signal_id=manifest.id,
            relpath=manifest.data_relpath,
            message=err.message,
            evidence=err.evidence,
        )

    if not data_path.is_file():
        return IntegrityIssue(
            code="DERIVED_DATA_MISSING",
            severity="block",
            scope="derived_signal",
            signal_id=manifest.id,
            relpath=manifest.data_relpath,
            message=f"Derived binary data file is missing: {manifest.data_relpath}",
            evidence={
                "signal_id": manifest.id,
                "data_relpath": manifest.data_relpath,
                "expected_sha256": manifest.sha256,
            },
        )

    actual_sha = sha256_file(data_path)
    expected_bytes = manifest.channel_count * manifest.total_samples * 8
    actual_bytes = data_path.stat().st_size
    if (
        actual_sha != manifest.sha256
        or actual_bytes != manifest.byte_size
        or actual_bytes != expected_bytes
    ):
        return IntegrityIssue(
            code="SOURCE_HASH_MISMATCH",
            severity="block",
            scope="derived_signal",
            signal_id=manifest.id,
            relpath=manifest.data_relpath,
            message=(
                f"Derived signal {manifest.id} ({manifest.segment_name}) "
                "failed SHA-256/size verification; external modification detected."
            ),
            evidence={
                "signal_id": manifest.id,
                "manifest_relpath": manifest_relpath,
                "expected_sha256": manifest.sha256,
                "actual_sha256": actual_sha,
                "expected_bytes": expected_bytes,
                "actual_bytes": actual_bytes,
            },
        )
    return None


def verify_project_integrity(
    root: Path,
    *,
    project_id: str,
    index_path: Path,
) -> IntegrityReport:
    """Run full SHA-256 verification across committed raw/derived signals, manifests, and index."""
    issues: list[IntegrityIssue] = []

    uncommitted = scan_and_quarantine(root, mutate=False)
    for item in uncommitted:
        severity: DiagnosticSeverity = (
            "block" if item.reason in _BLOCKING_ORPHAN_REASONS else "warn"
        )
        issues.append(
            IntegrityIssue(
                code=item.reason,
                severity=severity,
                scope="orphan",
                relpath=item.original_relpath,
                message=f"Uncommitted or orphaned artifact detected: {item.original_relpath}",
                evidence={"original_relpath": item.original_relpath},
            )
        )

    committed = load_committed_raw_manifests(root)
    committed_ids = {m.id for m, _ in committed}
    committed_cmaps = load_committed_channel_maps(root)
    committed_cmap_ids = {cm.id for cm, _ in committed_cmaps}
    committed_derived = load_committed_derived_manifests(root)
    committed_derived_ids = {d.id for d, _ in committed_derived}

    for manifest, manifest_relpath in committed:
        issue = verify_signal_source(root, manifest, manifest_relpath)
        if issue is not None:
            issues.append(issue)

    for derived, derived_relpath in committed_derived:
        derived_issue = verify_derived_signal(root, derived, derived_relpath)
        if derived_issue is not None:
            issues.append(derived_issue)

    healthy, index_code = check_index_health(
        index_path,
        expected_project_id=project_id,
        committed_ids=committed_ids,
        committed_channel_map_ids=committed_cmap_ids,
        committed_derived_ids=committed_derived_ids,
    )
    if not healthy and index_code is not None:
        issues.append(
            IntegrityIssue(
                code=index_code,
                severity="warn",
                scope="index",
                relpath=INDEX_FILENAME,
                message=(
                    f"Index {INDEX_FILENAME} check failed ({index_code}); "
                    "run rebuild-index to deterministically restore."
                ),
                evidence={"index_code": index_code},
            )
        )

    blocked = any(i.severity == "block" for i in issues)
    return IntegrityReport(
        project_id=project_id,
        ok=not blocked and len(issues) == 0,
        blocked=blocked,
        checked_signals=len(committed) + len(committed_derived),
        issues=tuple(issues),
    )


__all__ = [
    "ORPHAN_QUARANTINE_DIR",
    "load_committed_channel_maps",
    "load_committed_derived_manifests",
    "load_committed_raw_manifests",
    "load_derived_manifest_file",
    "scan_and_quarantine",
    "verify_derived_signal",
    "verify_project_integrity",
    "verify_signal_source",
]
