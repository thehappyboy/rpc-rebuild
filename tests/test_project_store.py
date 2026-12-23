"""TDD tests at the ProjectStore public seam (M1a-02)."""

from __future__ import annotations

import hashlib
import json
import shutil
import stat
from pathlib import Path

import pytest

from conftest import make_synthetic_rpc3
from rpc_native.errors import ProjectLockError, ProjectStoreError
from rpc_native.models import RawChannelHeader, RawSignalManifest, TimeHistoryData, TimeHistorySlice
from rpc_native.ports import ImporterRegistry
from rpc_native.project import (
    INDEX_FILENAME,
    ORPHAN_QUARANTINE_DIR,
    WRITER_LOCK_FILENAME,
    ProjectStore,
    read_writer_lock,
)


class _StubImporter:
    """Minimal pluggable importer to prove ProjectStore routes through TimeHistoryImporter."""

    format_name = "stub_fmt"

    def can_import(self, path: Path | str) -> bool:
        return Path(path).suffix.lower() == ".stub"

    def read_time_history(
        self,
        path: Path | str,
        *,
        load_data: bool = True,
    ) -> TimeHistoryData:
        p = Path(path)
        raw = p.read_bytes()
        st = p.stat()
        manifest = RawSignalManifest(
            format_name=self.format_name,
            original_filename=p.name,
            sha256=hashlib.sha256(raw).hexdigest(),
            byte_size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            format="BINARY_IEEE_LITTLE_END",
            data_type="SHORT_INTEGER",
            time_type="RESPONSE",
            delta_t_raw="0.01",
            delta_t_s=0.01,
            sample_rate_hz=100.0,
            frames_raw="1",
            frames_completed=1,
            frames_planned=1,
            pts_per_frame=4,
            pts_per_group=4,
            valid_samples=4,
            tail_pad_samples=0,
            repeats=0,
            partitions=1,
            half_frames=0,
            int_full_scale=32752,
            channels=(
                RawChannelHeader(
                    raw_index=1,
                    raw_map="1",
                    raw_desc="Stub Ch 1",
                    raw_units="mm",
                    scale=0.01,
                    encoding_full_scale=327.52,
                    raw_lower_limit=-1.0,
                    raw_upper_limit=1.0,
                ),
            ),
            raw_header_snapshot={"FORMAT": "STUB"},
            diagnostics=(),
        )
        return TimeHistoryData(manifest=manifest, data=None)

    def slice_time_history(
        self,
        path: Path | str,
        start: int,
        stop: int,
    ) -> TimeHistorySlice:
        raise NotImplementedError


def test_init_import_managed_copy_posix_paths_and_relocate(tmp_path: Path) -> None:
    incoming_dir = tmp_path / "incoming"
    incoming_dir.mkdir()
    src_file = make_synthetic_rpc3(
        incoming_dir,
        filename="rear_brk_drv.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        channels_raw=[[100] * 12, [-200] * 12],
        scales=["0.1", "0.1"],
        units=["kN +Aft", "mm"],
    )
    expected_sha = hashlib.sha256(src_file.read_bytes()).hexdigest()

    proj_dir = tmp_path / "proj_origin"
    with ProjectStore.init_project(proj_dir, name="测试项目 A", created_by="tester") as store:
        assert not store.is_read_only
        assert (proj_dir / "project.json").is_file()
        assert (proj_dir / "project.sqlite").is_file()

        record = store.import_raw_signal(src_file, created_by="tester")
        assert record.source_mode == "managed_copy"
        assert record.source_relpath is not None
        assert "\\" not in record.source_relpath
        assert not Path(record.source_relpath).is_absolute()
        assert record.source_relpath.startswith(f"signals/raw/{record.id}/")
        assert record.sha256 == expected_sha
        assert record.original_filename == "rear_brk_drv.tim"
        assert record.valid_samples == 12
        assert record.tail_pad_samples == 4

        managed_path = proj_dir / record.source_relpath
        assert managed_path.is_file()
        assert hashlib.sha256(managed_path.read_bytes()).hexdigest() == expected_sha

        # Manifest JSON on disk is UTF-8 and contains only POSIX relative paths.
        manifest_path = proj_dir / "signals" / "raw" / record.id / "manifest.json"
        raw_text = manifest_path.read_text(encoding="utf-8")
        manifest_json = json.loads(raw_text)
        assert manifest_json["source_relpath"] == record.source_relpath
        assert "\\" not in manifest_json["source_relpath"]

    # Delete original source file and copy entire project directory to a brand-new location.
    src_file.unlink()
    relocated_dir = tmp_path / "搬迁目录" / "proj_relocated"
    shutil.copytree(proj_dir, relocated_dir)

    with ProjectStore.open(relocated_dir) as reopened:
        signals = reopened.list_raw_signals()
        assert len(signals) == 1
        assert signals[0].id == record.id
        assert signals[0].sha256 == expected_sha

        loaded = reopened.get_raw_signal(record.id)
        assert loaded.source_relpath == record.source_relpath
        assert loaded.valid_samples == 12

        sliced = reopened.read_raw_signal_slice(record.id, 0, 4)
        assert sliced.data.shape == (2, 4)
        assert sliced.data[0, 0] == pytest.approx(10.0, abs=1e-12)


def test_import_uses_pluggable_importer_port(tmp_path: Path) -> None:
    stub_dir = tmp_path / "stub_src"
    stub_dir.mkdir()
    stub_file = stub_dir / "demo.stub"
    stub_file.write_bytes(b"STUB_BINARY_PAYLOAD_1234")

    registry = ImporterRegistry()
    registry.register(_StubImporter())

    proj_dir = tmp_path / "proj_stub"
    with ProjectStore.init_project(proj_dir, name="StubProj", importer_registry=registry) as store:
        rec = store.import_raw_signal(stub_file)
        assert rec.format_name == "stub_fmt"
        assert rec.source_mode == "managed_copy"
        assert rec.sha256 == hashlib.sha256(b"STUB_BINARY_PAYLOAD_1234").hexdigest()


def test_import_external_ref_and_missing_source_guidance(tmp_path: Path) -> None:
    ext_dir = tmp_path / "external_data"
    ext_dir.mkdir()
    ext_file = make_synthetic_rpc3(ext_dir, filename="huge_road.tim", frames="2")
    expected_sha = hashlib.sha256(ext_file.read_bytes()).hexdigest()

    proj_dir = tmp_path / "proj_ext"
    with ProjectStore.init_project(proj_dir, name="ExtProj") as store:
        rec = store.import_raw_signal(ext_file, source_mode="external_ref")
        assert rec.source_mode == "external_ref"
        assert rec.source_relpath is None
        assert rec.external_source_path is not None
        assert rec.sha256 == expected_sha
        # No managed copy created in project directory.
        signal_dir = proj_dir / "signals" / "raw" / rec.id
        assert list(signal_dir.iterdir()) == [signal_dir / "manifest.json"]

        # Readable while external file exists.
        sliced = store.read_raw_signal_slice(rec.id, 0, 4)
        assert sliced.data.shape == (2, 4)

        # Simulate moving/deleting external file -> structured error with relocate/pack guidance.
        ext_file.unlink()
        with pytest.raises(ProjectStoreError) as exc_info:
            store.resolve_signal_source(rec.id)
        err = exc_info.value
        assert err.code == "EXTERNAL_SOURCE_MISSING"
        assert "relocate" in err.message.lower() or "重定位" in err.message
        assert err.evidence["signal_id"] == rec.id
        assert err.evidence["sha256"] == expected_sha


def test_single_writer_lock_downgrade_reject_release_and_stale_lock(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = make_synthetic_rpc3(src_dir, filename="lock_test.tim", frames="2")
    proj_dir = tmp_path / "proj_lock"

    with ProjectStore.init_project(proj_dir, name="LockProj") as writer1:
        assert not writer1.is_read_only
        lock_info = read_writer_lock(proj_dir)
        assert lock_info is not None
        assert lock_info.pid > 0
        assert lock_info.hostname
        assert lock_info.started_at.endswith("Z")

        # Second instance defaults to read-only downgrade and exposes writer metadata.
        with ProjectStore.open(proj_dir) as reader2:
            assert reader2.is_read_only
            assert reader2.lock_holder is not None
            assert reader2.lock_holder.pid == lock_info.pid
            assert reader2.lock_holder.hostname == lock_info.hostname
            assert reader2.lock_holder.started_at == lock_info.started_at
            with pytest.raises(ProjectLockError) as ro_exc:
                reader2.import_raw_signal(src_file)
            assert ro_exc.value.code == "PROJECT_READ_ONLY"
            assert ro_exc.value.evidence["holder_pid"] == lock_info.pid

        # Strict writer open rejects with WRITER_LOCK_HELD.
        with pytest.raises(ProjectLockError) as strict_exc:
            ProjectStore.open(proj_dir, require_writer=True)
        assert strict_exc.value.code == "WRITER_LOCK_HELD"
        assert strict_exc.value.evidence["holder_pid"] == lock_info.pid

    # Normal close releases lock file.
    assert not (proj_dir / WRITER_LOCK_FILENAME).exists()

    # Simulate stale lock from crashed process (dead PID): MUST NOT silently steal!
    stale_payload = {
        "pid": 999999,
        "hostname": "crashed-host",
        "started_at": "2025-01-01T00:00:00Z",
        "lock_id": "stale1234567",
    }
    (proj_dir / WRITER_LOCK_FILENAME).write_text(
        json.dumps(stale_payload, indent=2),
        encoding="utf-8",
    )

    with ProjectStore.open(proj_dir) as reader_stale:
        assert reader_stale.is_read_only
        assert reader_stale.lock_holder is not None
        assert reader_stale.lock_holder.pid == 999999
        assert reader_stale.lock_holder.hostname == "crashed-host"

    with pytest.raises(ProjectLockError) as stale_strict:
        ProjectStore.open(proj_dir, require_writer=True)
    assert stale_strict.value.code == "WRITER_LOCK_HELD"

    # Unconfirmed takeover is rejected.
    with pytest.raises(ProjectLockError) as unconfirmed:
        ProjectStore.takeover_stale_lock(proj_dir, confirm=False)
    assert unconfirmed.value.code == "LOCK_TAKEOVER_NOT_CONFIRMED"

    # Explicit confirmed takeover releases stale lock, then writer can acquire normally.
    released = ProjectStore.takeover_stale_lock(
        proj_dir,
        confirm=True,
        expected_lock_id="stale1234567",
    )
    assert released is not None
    assert released.pid == 999999
    with ProjectStore.open(proj_dir, require_writer=True) as writer_after:
        assert not writer_after.is_read_only


def test_crash_recovery_quarantines_tmp_and_orphan_files(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    valid_src = make_synthetic_rpc3(src_dir, filename="good.tim", frames="2")
    proj_dir = tmp_path / "proj_crash"

    with ProjectStore.init_project(proj_dir, name="CrashProj") as store:
        good_rec = store.import_raw_signal(valid_src)

    # Inject simulated crash artifacts:
    # 1. Leftover root tmp file
    (proj_dir / "project.json.tmp.deadbeef").write_text("{partial", encoding="utf-8")
    # 2. Orphan signal dir with data file but no manifest.json
    orphan_no_manifest = proj_dir / "signals" / "raw" / "orphan-no-manifest"
    orphan_no_manifest.mkdir(parents=True)
    (orphan_no_manifest / "source.tim").write_bytes(b"HALF_WRITTEN_BINARY")
    # 3. Orphan signal dir with corrupt manifest.json
    orphan_bad_manifest = proj_dir / "signals" / "raw" / "orphan-bad-manifest"
    orphan_bad_manifest.mkdir(parents=True)
    (orphan_bad_manifest / "manifest.json").write_text("{corrupt json", encoding="utf-8")
    # 4. Leftover tmp file inside valid signal dir
    valid_dir = proj_dir / "signals" / "raw" / good_rec.id
    (valid_dir / "manifest.json.tmp.12345678").write_text("partial", encoding="utf-8")

    # Read-only open reports uncommitted artifacts without mutating disk, and never indexes them.
    with ProjectStore.open(proj_dir, read_only=True) as ro_store:
        reasons = {item.reason for item in ro_store.recovery_report.quarantined}
        assert "UNCOMMITTED_TEMP_FILE" in reasons
        assert "ORPHAN_DIR_MISSING_MANIFEST" in reasons
        assert "ORPHAN_DIR_CORRUPT_MANIFEST" in reasons
        assert all(item.quarantine_relpath is None for item in ro_store.recovery_report.quarantined)
        assert [s.id for s in ro_store.list_raw_signals()] == [good_rec.id]

    # Write-mode open quarantines all temp & orphan artifacts and keeps valid index clean.
    with ProjectStore.open(proj_dir, require_writer=True) as rw_store:
        assert len(rw_store.recovery_report.quarantined) == 4
        for item in rw_store.recovery_report.quarantined:
            assert item.quarantine_relpath is not None
            assert item.quarantine_relpath.startswith(f"{ORPHAN_QUARANTINE_DIR}/")
            assert (proj_dir / item.quarantine_relpath).exists()
        assert not (proj_dir / "project.json.tmp.deadbeef").exists()
        assert not orphan_no_manifest.exists()
        assert not orphan_bad_manifest.exists()
        assert not (valid_dir / "manifest.json.tmp.12345678").exists()
        assert [s.id for s in rw_store.list_raw_signals()] == [good_rec.id]
        integrity = rw_store.verify_integrity()
        assert integrity.ok
        assert not integrity.blocked


def test_tamper_detection_managed_and_external_and_sqlite_rebuild(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    f1 = make_synthetic_rpc3(
        src_dir,
        filename="base_v1.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        tail_pad_override={1: [7, 0, 0, 0]},
    )
    f2 = make_synthetic_rpc3(src_dir, filename="base_v2.tim", frames="2")
    f_ext = make_synthetic_rpc3(src_dir, filename="ext_sig.tim", frames="2")

    proj_dir = tmp_path / "proj_integrity"
    with ProjectStore.init_project(proj_dir, name="IntegrityProj") as store:
        r1 = store.import_raw_signal(f1, source_mode="managed_copy", created_by="alice")
        r2 = store.import_raw_signal(
            f2,
            source_mode="managed_copy",
            created_by="bob",
            parent_id=r1.id,
        )
        r_ext = store.import_raw_signal(f_ext, source_mode="external_ref", created_by="alice")

        # Baseline integrity passes.
        ok_report = store.verify_integrity()
        assert ok_report.ok
        assert not ok_report.blocked
        assert ok_report.checked_signals == 3

        # Snapshot indexed state before deleting project.sqlite.
        before_list = store.list_raw_signals()
        before_manifests = {sid: store.get_raw_signal(sid) for sid in (r1.id, r2.id, r_ext.id)}
        before_lineage = store.get_lineage()
        assert before_lineage == ((r2.id, r1.id, "version_parent"),)

        # Delete project.sqlite and rebuild deterministically.
        (proj_dir / INDEX_FILENAME).unlink()
        rebuild_report = store.rebuild_index()
        assert rebuild_report.signal_count == 3
        assert rebuild_report.lineage_count == 1
        assert rebuild_report.diagnostic_count == len(r1.diagnostics)

        after_list = store.list_raw_signals()
        after_manifests = {sid: store.get_raw_signal(sid) for sid in (r1.id, r2.id, r_ext.id)}
        after_lineage = store.get_lineage()
        assert after_list == before_list
        assert after_manifests == before_manifests
        assert after_lineage == before_lineage

        # Tamper 1 byte of managed_copy file -> SOURCE_HASH_MISMATCH blocks!
        assert r1.source_relpath is not None
        managed_path = proj_dir / r1.source_relpath
        managed_path.chmod(0o600)
        raw_bytes = bytearray(managed_path.read_bytes())
        raw_bytes[-1] ^= 0x01
        managed_path.write_bytes(bytes(raw_bytes))

        # Tamper 1 byte of external_ref file -> SOURCE_HASH_MISMATCH blocks!
        ext_bytes = bytearray(f_ext.read_bytes())
        ext_bytes[-1] ^= 0x01
        f_ext.write_bytes(bytes(ext_bytes))

        tamper_report = store.verify_integrity()
        assert not tamper_report.ok
        assert tamper_report.blocked
        mismatch_ids = {
            issue.signal_id
            for issue in tamper_report.issues
            if issue.code == "SOURCE_HASH_MISMATCH" and issue.severity == "block"
        }
        assert mismatch_ids == {r1.id, r_ext.id}

    # Deleting project.sqlite before reopening auto-rebuilds on write open.
    (proj_dir / INDEX_FILENAME).unlink()
    with ProjectStore.open(proj_dir, require_writer=True) as reopened:
        assert reopened.recovery_report.index_rebuilt
        auto_rep = reopened.recovery_report.index_rebuild_report
        assert auto_rep is not None
        assert auto_rep.signal_count == 3
        assert auto_rep.elapsed_ms >= 0.0
        assert len(auto_rep.index_sha256) == 64
        assert len(reopened.list_raw_signals()) == 3
        assert reopened.get_lineage() == ((r2.id, r1.id, "version_parent"),)


def test_corrupt_sqlite_auto_rebuild_and_external_missing_verify(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    managed_src = make_synthetic_rpc3(src_dir, filename="managed.tim", frames="2")
    ext_src = make_synthetic_rpc3(src_dir, filename="ext_missing.tim", frames="2")

    proj_dir = tmp_path / "proj_corrupt_idx"
    with ProjectStore.init_project(proj_dir, name="CorruptIdx") as store:
        m_rec = store.import_raw_signal(managed_src, source_mode="managed_copy")
        e_rec = store.import_raw_signal(ext_src, source_mode="external_ref")

        # Managed copy is stored read-only (no owner write bit).
        assert m_rec.source_relpath is not None
        managed_file = proj_dir / m_rec.source_relpath
        assert (managed_file.stat().st_mode & stat.S_IWUSR) == 0

        # Initially neither signal has suspected_external_change.
        assert all(not s.suspected_external_change for s in store.list_raw_signals())

    # Corrupt project.sqlite with garbage bytes + drop orphan dir in signals/derived/.
    (proj_dir / INDEX_FILENAME).write_bytes(b"CORRUPT_SQLITE_HEADER_BYTES")
    derived_orphan = proj_dir / "signals" / "derived" / "orphan_derived"
    derived_orphan.mkdir(parents=True)
    (derived_orphan / "data.bin").write_bytes(b"\x00" * 16)

    # Remove external file before verify.
    ext_src.unlink()

    with ProjectStore.open(proj_dir, require_writer=True) as reopened:
        assert reopened.recovery_report.index_rebuilt
        assert any(
            q.reason == "ORPHAN_DERIVED_DIR_MISSING_MANIFEST"
            for q in reopened.recovery_report.quarantined
        )
        summaries = {s.id: s for s in reopened.list_raw_signals()}
        assert summaries[m_rec.id].suspected_external_change is False
        assert summaries[e_rec.id].suspected_external_change is True

        report = reopened.verify_integrity()
        assert not report.ok
        assert report.blocked
        ext_issues = [
            i
            for i in report.issues
            if i.code == "EXTERNAL_SOURCE_MISSING" and i.signal_id == e_rec.id
        ]
        assert len(ext_issues) == 1
        assert ext_issues[0].severity == "block"
        assert "relocate" in ext_issues[0].message.lower() or "重定位" in ext_issues[0].message


def test_signal_id_path_traversal_rejected(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = make_synthetic_rpc3(src_dir, filename="trav.tim", frames="2")
    proj_dir = tmp_path / "proj_trav"

    with ProjectStore.init_project(proj_dir, name="TravProj") as store:
        for bad_id in ("../escape", "../../outside", "a/b", "a\\b", ".", "..", ""):
            with pytest.raises(ProjectStoreError) as exc_info:
                store.get_raw_signal(bad_id)
            assert exc_info.value.code == "INVALID_SIGNAL_ID"

        with pytest.raises(ProjectStoreError) as parent_exc:
            store.import_raw_signal(src_file, parent_id="../outside")
        assert parent_exc.value.code == "INVALID_SIGNAL_ID"


def test_portable_relocation_with_uri_special_chars_hash_and_percent(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = make_synthetic_rpc3(src_dir, filename="special_path.tim", frames="2")
    origin = tmp_path / "origin_proj"

    with ProjectStore.init_project(origin, name="SpecialPath") as store:
        rec = store.import_raw_signal(src_file)

    special_dir = tmp_path / "Test #1 100% Load" / "proj"
    shutil.copytree(origin, special_dir)

    with ProjectStore.open(special_dir, require_writer=True) as reopened:
        # Index must be recognized as healthy without spurious rebuild.
        assert reopened.recovery_report.index_rebuilt is False
        assert [s.id for s in reopened.list_raw_signals()] == [rec.id]
        assert reopened.get_raw_signal(rec.id).sha256 == rec.sha256
        report = reopened.verify_integrity()
        assert report.ok
        assert not report.blocked


def test_init_project_does_not_create_subdirs_when_locked(tmp_path: Path) -> None:
    locked_dir = tmp_path / "prelocked"
    locked_dir.mkdir()
    (locked_dir / WRITER_LOCK_FILENAME).write_text(
        json.dumps(
            {
                "pid": 999999,
                "hostname": "other-host",
                "started_at": "2026-01-01T00:00:00Z",
                "lock_id": "locked123",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ProjectLockError) as exc_info:
        ProjectStore.init_project(locked_dir, name="ShouldNotInit")
    assert exc_info.value.code == "WRITER_LOCK_HELD"
    assert not (locked_dir / "signals").exists()
    assert not (locked_dir / "profiles").exists()


def test_incremental_index_failure_exposes_index_needs_rebuild(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = make_synthetic_rpc3(src_dir, filename="idx_fail.tim", frames="2")
    proj_dir = tmp_path / "proj_idx_fail"

    with ProjectStore.init_project(proj_dir, name="IdxFail") as store:
        assert store.index_needs_rebuild is False
        # Corrupt project.sqlite while store is open so Step 4 incremental upsert fails.
        (proj_dir / INDEX_FILENAME).write_bytes(b"NOT_A_VALID_SQLITE_DB")

        rec = store.import_raw_signal(src_file)
        # Committed truth on disk succeeds, and caller is explicitly notified index needs rebuild.
        assert (proj_dir / "signals" / "raw" / rec.id / "manifest.json").is_file()
        assert store.index_needs_rebuild is True
        # Listing must reflect committed truth even while index_needs_rebuild is True.
        assert [s.id for s in store.list_raw_signals()] == [rec.id]

        # Rebuilding restores healthy index and clears flag.
        store.rebuild_index()
        assert store.index_needs_rebuild is False
        assert [s.id for s in store.list_raw_signals()] == [rec.id]


def test_deterministic_rebuild_index_sha256_identical(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = make_synthetic_rpc3(src_dir, filename="det.tim", frames="2")
    proj_dir = tmp_path / "proj_det"

    with ProjectStore.init_project(proj_dir, name="DetProj") as store:
        store.import_raw_signal(src_file)
        r1 = store.rebuild_index()
        r2 = store.rebuild_index()
        assert r1.index_sha256 == r2.index_sha256


def test_quarantine_no_double_nesting_and_corrupt_manifest_blocks_verify(tmp_path: Path) -> None:
    proj_dir = tmp_path / "proj_nest"
    with ProjectStore.init_project(proj_dir, name="NestProj"):
        pass

    # Place both a .tmp.* file and a data file inside an orphan dir lacking manifest.json.
    orphan_dir = proj_dir / "signals" / "raw" / "orphan_both"
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "source.tim.tmp.deadbeef").write_bytes(b"tmp")
    (orphan_dir / "source.tim").write_bytes(b"half")

    # Also place an orphan dir with corrupt manifest.json and verify read-only verify blocks.
    corrupt_dir = proj_dir / "signals" / "raw" / "corrupt_sig"
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "manifest.json").write_text("{broken", encoding="utf-8")

    with ProjectStore.open(proj_dir, read_only=True) as ro_store:
        report = ro_store.verify_integrity()
        assert not report.ok
        assert report.blocked
        assert any(
            i.code == "ORPHAN_DIR_CORRUPT_MANIFEST" and i.severity == "block"
            for i in report.issues
        )

    with ProjectStore.open(proj_dir, require_writer=True) as rw_store:
        # Ensure no double-nested orphan_both/orphan_both inside orphaned_uncommitted/.
        q_root = proj_dir / ORPHAN_QUARANTINE_DIR
        nested = list(q_root.rglob("orphan_both/orphan_both"))
        assert nested == []
        assert not orphan_dir.exists()
        assert not corrupt_dir.exists()
        assert rw_store.verify_integrity().ok


def test_commit_staged_file_retries_transient_winerror5(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows transient WinError 5 on os.replace retries briefly and succeeds."""
    import os
    import time

    from rpc_native.project.atomic import commit_staged_file

    src = tmp_path / "data.tmp.abc"
    dst = tmp_path / "data.bin"
    src.write_bytes(b"ok")

    real_replace = os.replace
    calls = 0

    def _flaky_replace(a: os.PathLike[str] | str, b: os.PathLike[str] | str) -> None:
        nonlocal calls
        calls += 1
        if calls < 3:
            err = PermissionError("transient lock")
            err.winerror = 5
            raise err
        real_replace(a, b)

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(os, "replace", _flaky_replace)
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    commit_staged_file(src, dst)
    assert calls == 3
    assert dst.read_bytes() == b"ok"
