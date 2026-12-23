"""TDD Slice 5: rpc-native inspect <file> [--json] CLI tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import make_synthetic_rpc3
from rpc_native.cli import main


def test_cli_inspect_json_excludes_tail_padding_from_stats(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 3 frames * 4 ppf = 12 valid samples, ppg=8 -> 4 tail-padding zeros.
    # Valid samples: ch1 = all 10.0, ch2 = all -20.0.
    path = make_synthetic_rpc3(
        tmp_path,
        filename="odd_inspect.tim",
        frames="3",
        pts_per_frame=4,
        pts_per_group=8,
        channels_raw=[[100] * 12, [-200] * 12],
        scales=["0.1", "0.1"],
        units=["kN +Aft", "mm"],
        tail_pad_override={2: [0, 5, 0, 0]},
    )

    rc = main(["inspect", str(path), "--json"])
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""

    payload = json.loads(captured.out)
    manifest = payload["manifest"]
    assert manifest["original_filename"] == "odd_inspect.tim"
    assert manifest["valid_samples"] == 12
    assert manifest["tail_pad_samples"] == 4
    assert manifest["channels"][0]["unit_parse_note"] is not None
    assert "+Aft" in manifest["channels"][0]["unit_parse_note"]
    assert any(
        d["code"] == "NONZERO_TAIL_PADDING" and d["channel_indices"] == [2]
        for d in manifest["diagnostics"]
    )

    stats = payload["channel_stats"]
    assert len(stats) == 2
    assert stats[0]["raw_index"] == 1
    assert stats[0]["valid_samples"] == 12
    assert stats[0]["mean"] == pytest.approx(10.0, abs=1e-12)
    assert stats[0]["rms"] == pytest.approx(10.0, abs=1e-12)
    assert stats[1]["mean"] == pytest.approx(-20.0, abs=1e-12)
    assert stats[1]["rms"] == pytest.approx(20.0, abs=1e-12)


def test_cli_inspect_json_zero_completed_frames(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = make_synthetic_rpc3(
        tmp_path,
        filename="zero_frames.tim",
        data_type="FLOATING_POINT",
        frames="0:3",
        pts_per_frame=4,
        pts_per_group=8,
    )

    rc = main(["inspect", str(path), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["manifest"]["valid_samples"] == 0
    assert any(
        d["code"] == "INCOMPLETE_ACQUISITION" and d["severity"] == "block"
        for d in payload["manifest"]["diagnostics"]
    )
    assert payload["channel_stats"][0]["mean"] is None
    assert payload["channel_stats"][0]["rms"] is None


def test_cli_inspect_human_text_output(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = make_synthetic_rpc3(tmp_path, filename="readable.tim", frames="2")

    rc = main(["inspect", str(path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "readable.tim" in out
    assert "BINARY_IEEE_LITTLE_END" in out
    assert "SHORT_INTEGER" in out
    assert "valid_samples" in out


def test_cli_inspect_reports_structured_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad = make_synthetic_rpc3(tmp_path, filename="big_end.tim", fmt="BINARY_IEEE_BIG_END")
    rc = main(["inspect", str(bad), "--json"])
    assert rc == 1
    err_payload = json.loads(capsys.readouterr().err)
    assert err_payload["code"] == "UNSUPPORTED_FORMAT"

    missing = tmp_path / "does_not_exist.tim"
    rc_missing = main(["inspect", str(missing), "--json"])
    assert rc_missing == 1
    err_missing = json.loads(capsys.readouterr().err)
    assert err_missing["code"] == "FILE_NOT_FOUND"
