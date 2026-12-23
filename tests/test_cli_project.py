"""TDD Slice 5: rpc-native init / import / verify / rebuild-index CLI tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from conftest import make_synthetic_rpc3
from rpc_native.cli import main
from rpc_native.project import INDEX_FILENAME, ProjectStore


def test_cli_init_import_verify_rebuild_json_roundtrip(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    sig1_path = make_synthetic_rpc3(
        src_dir,
        filename="drv_01.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        tail_pad_override={1: [3, 0, 0, 0]},
    )
    sig2_path = make_synthetic_rpc3(src_dir, filename="rsp_01.tim", frames="2")
    expected_sha1 = hashlib.sha256(sig1_path.read_bytes()).hexdigest()

    proj_dir = tmp_path / "cli_proj"

    # 1. init
    rc_init = main(
        ["init", str(proj_dir), "--name", "CLI台架项目", "--created-by", "eng", "--json"]
    )
    assert rc_init == 0
    init_payload = json.loads(capsys.readouterr().out)
    assert init_payload["name"] == "CLI台架项目"
    assert init_payload["kind"] == "project"

    # 2. import (default managed_copy)
    rc_imp1 = main(["import", str(proj_dir), str(sig1_path), "--created-by", "eng", "--json"])
    assert rc_imp1 == 0
    imp1_payload = json.loads(capsys.readouterr().out)
    assert imp1_payload["source_mode"] == "managed_copy"
    assert imp1_payload["sha256"] == expected_sha1
    assert "\\" not in imp1_payload["source_relpath"]
    sig1_id = imp1_payload["id"]

    # 3. import (external_ref with parent_id)
    rc_imp2 = main(
        [
            "import",
            str(proj_dir),
            str(sig2_path),
            "--mode",
            "external_ref",
            "--parent-id",
            sig1_id,
            "--json",
        ]
    )
    assert rc_imp2 == 0
    imp2_payload = json.loads(capsys.readouterr().out)
    assert imp2_payload["source_mode"] == "external_ref"
    assert imp2_payload["parent_id"] == sig1_id

    # 4. verify (clean)
    rc_ver = main(["verify", str(proj_dir), "--json"])
    assert rc_ver == 0
    ver_payload = json.loads(capsys.readouterr().out)
    assert ver_payload["ok"] is True
    assert ver_payload["blocked"] is False
    assert ver_payload["checked_signals"] == 2

    # 5. delete project.sqlite and rebuild-index
    (proj_dir / INDEX_FILENAME).unlink()
    rc_reb = main(["rebuild-index", str(proj_dir), "--json"])
    assert rc_reb == 0
    reb_payload = json.loads(capsys.readouterr().out)
    assert reb_payload["signal_count"] == 2
    assert reb_payload["lineage_count"] == 1
    assert reb_payload["diagnostic_count"] == 1

    # 6. Tamper 1 byte -> verify exits 1 with SOURCE_HASH_MISMATCH
    managed = proj_dir / imp1_payload["source_relpath"]
    managed.chmod(0o600)
    buf = bytearray(managed.read_bytes())
    buf[-1] ^= 0xFF
    managed.write_bytes(bytes(buf))

    rc_tamper = main(["verify", str(proj_dir), "--json"])
    assert rc_tamper == 1
    tamper_payload = json.loads(capsys.readouterr().out)
    assert tamper_payload["ok"] is False
    assert tamper_payload["blocked"] is True
    assert any(
        issue["code"] == "SOURCE_HASH_MISMATCH" and issue["signal_id"] == sig1_id
        for issue in tamper_payload["issues"]
    )


def test_cli_project_human_output_and_lock_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    sig_path = make_synthetic_rpc3(src_dir, filename="human.tim", frames="2")
    proj_dir = tmp_path / "human_proj"

    assert main(["init", str(proj_dir)]) == 0
    assert "project:" in capsys.readouterr().out.lower()

    assert main(["import", str(proj_dir), str(sig_path)]) == 0
    assert "human.tim" in capsys.readouterr().out

    assert main(["verify", str(proj_dir)]) == 0
    assert "ok" in capsys.readouterr().out.lower()

    assert main(["rebuild-index", str(proj_dir)]) == 0
    assert "signals:" in capsys.readouterr().out.lower()

    # Holding writer lock causes CLI import to fail cleanly with WRITER_LOCK_HELD.
    with ProjectStore.open(proj_dir, require_writer=True):
        rc_locked = main(["import", str(proj_dir), str(sig_path), "--json"])
        assert rc_locked == 1
        err_payload = json.loads(capsys.readouterr().err)
        assert err_payload["code"] == "WRITER_LOCK_HELD"
