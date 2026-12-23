"""Real-case integration tests for ProjectStore against read-only reference/ data.

Skips cleanly when neither RPC_NATIVE_REFERENCE_DIR nor REPO_ROOT/reference exists.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from rpc_native.project import INDEX_FILENAME, ProjectStore

_CASE_ROOT = Path("RPC Technology/1_Tools/8_Case Signals")
_EDM_ROOT = Path("RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1")

_REAR_BRK_DRV_SHA = "6be1a33900ef91cd842df325937fee3b9816226d943514257b5fd860e25c8dcd"
_REAR_BRK_RSP_SHA = "b4cbb6b21c23da3f3c5a5705ce9511c659cd84074b227be6f1b1bb4f695303d3"


def test_real_cases_import_relocate_rebuild_and_tamper(
    reference_dir: Path,
    tmp_path: Path,
) -> None:
    drv_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_DRV.tim"
    rsp_path = reference_dir / _CASE_ROOT / "case5/Rear_Brk_FRFX_1_RSP.tim"
    edm_path = reference_dir / _EDM_ROOT / "right_mount_z/Uniaxial_Z_SISO_DRV_5mm_rsp.tim"
    assert drv_path.is_file()
    assert rsp_path.is_file()
    assert edm_path.is_file()

    origin_proj = tmp_path / "real_origin"
    with ProjectStore.init_project(origin_proj, name="RealCaseM1a02") as store:
        r_drv = store.import_raw_signal(drv_path, source_mode="managed_copy")
        r_rsp = store.import_raw_signal(rsp_path, source_mode="managed_copy", parent_id=r_drv.id)
        r_edm = store.import_raw_signal(edm_path, source_mode="external_ref")

        assert r_drv.sha256 == _REAR_BRK_DRV_SHA
        assert r_drv.valid_samples == 82944
        assert r_drv.tail_pad_samples == 1024
        assert r_rsp.sha256 == _REAR_BRK_RSP_SHA
        assert any(d.code == "INCOMPLETE_ACQUISITION" for d in r_edm.diagnostics)
        assert r_edm.frames_raw == "3:12"

        verify_ok = store.verify_integrity()
        assert verify_ok.ok
        assert not verify_ok.blocked
        assert verify_ok.checked_signals == 3

        before_summaries = store.list_raw_signals()
        before_lineage = store.get_lineage()

    # Whole-directory relocation copy preserves all managed signals and manifests.
    relocated_proj = tmp_path / "copied_location" / "real_relocated"
    shutil.copytree(origin_proj, relocated_proj)

    # Delete project.sqlite in relocated copy and rebuild from committed manifests.
    (relocated_proj / INDEX_FILENAME).unlink()
    with ProjectStore.open(relocated_proj, require_writer=True) as relocated:
        assert relocated.recovery_report.index_rebuilt
        assert relocated.list_raw_signals() == before_summaries
        assert relocated.get_lineage() == before_lineage

        # Slicing managed Rear_Brk_DRV excludes tail padding.
        sl = relocated.read_raw_signal_slice(r_drv.id, 82940, 82944)
        assert sl.data.shape == (8, 4)

        # Modify 1 byte of managed copy -> SOURCE_HASH_MISMATCH blocks.
        assert r_drv.source_relpath is not None
        managed_drv = relocated_proj / r_drv.source_relpath
        managed_drv.chmod(0o600)
        raw = bytearray(managed_drv.read_bytes())
        raw[1024] ^= 0x80
        managed_drv.write_bytes(bytes(raw))

        tamper_report = relocated.verify_integrity()
        assert not tamper_report.ok
        assert tamper_report.blocked
        assert any(
            i.code == "SOURCE_HASH_MISMATCH" and i.signal_id == r_drv.id
            for i in tamper_report.issues
        )
