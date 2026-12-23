"""Shared test fixtures and independent synthetic RPC III binary builder."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

BLOCK_BYTES = 512
RECORD_BYTES = 128
KEY_BYTES = 32
VAL_BYTES = 96

REPO_ROOT = Path(__file__).resolve().parents[1]


def build_rpc3_bytes(
    *,
    header_pairs: Sequence[tuple[str, str]],
    payload: bytes,
    header_blocks_override: int | None = None,
) -> bytes:
    """Build a raw RPC III binary image directly from the 512B/128B MTS spec."""
    pairs = list(header_pairs)
    n_blocks = header_blocks_override or max(1, (len(pairs) + 3) // 4)
    if header_blocks_override is None:
        # Ensure NUM_HEADER_BLOCKS matches the serialized block count if present.
        pairs = [
            (k, str(n_blocks) if k == "NUM_HEADER_BLOCKS" else v)
            for k, v in pairs
        ]
    buf = bytearray(n_blocks * BLOCK_BYTES)
    for idx, (key, val) in enumerate(pairs):
        if idx >= n_blocks * 4:
            break
        key_bytes = key.encode("latin1")[:KEY_BYTES]
        val_bytes = val.encode("latin1")[:VAL_BYTES]
        offset = idx * RECORD_BYTES
        buf[offset : offset + len(key_bytes)] = key_bytes
        buf[offset + KEY_BYTES : offset + KEY_BYTES + len(val_bytes)] = val_bytes
    return bytes(buf) + payload


def make_synthetic_rpc3(
    tmp_path: Path,
    filename: str = "sample.tim",
    *,
    fmt: str = "BINARY_IEEE_LITTLE_END",
    file_type: str | None = "TIME_HISTORY",
    data_type: str | None = "SHORT_INTEGER",
    time_type: str = "RESPONSE",
    delta_t: str = "0.0048828125",
    frames: str = "2",
    pts_per_frame: int = 4,
    pts_per_group: int = 4,
    channels_raw: Sequence[Sequence[int | float]] | None = None,
    scales: Sequence[str] | None = None,
    units: Sequence[str] | None = None,
    descs: Sequence[str] | None = None,
    maps: Sequence[str] | None = None,
    lower_limits: Sequence[str] | None = None,
    upper_limits: Sequence[str] | None = None,
    int_full_scale: str | None = "32752",
    repeats: str = "0",
    partitions: str = "1",
    half_frames: str = "0",
    extra_header_pairs: Sequence[tuple[str, str]] = (),
    extra_payload_bytes: bytes = b"",
    truncate_payload_bytes: int = 0,
    tail_pad_override: dict[int, Sequence[int | float]] | None = None,
) -> Path:
    """Create a synthetic RPC III file with demultiplexed group layout.

    `channels_raw` contains per-channel stored samples (already covering all planned frames).
    If `channels_raw` is None, creates 2 channels of length `planned_frames * pts_per_frame`.
    """
    if ":" in frames:
        _, planned_str = frames.split(":", 1)
        planned_frames = int(planned_str)
    else:
        planned_frames = int(frames)

    planned_samples = max(0, planned_frames * pts_per_frame)
    channels_data: list[list[int | float]]
    if channels_raw is None:
        n_ch = 2
        channels_data = [
            [i + 1 for i in range(planned_samples)],
            [-(i + 1) * 2 for i in range(planned_samples)],
        ]
    else:
        n_ch = len(channels_raw)
        channels_data = [list(ch) for ch in channels_raw]

    total_groups = (
        (planned_samples + pts_per_group - 1) // pts_per_group
        if pts_per_group > 0 and planned_samples > 0
        else 0
    )
    padded_samples = total_groups * pts_per_group
    tail_pad = padded_samples - planned_samples

    is_float = data_type == "FLOATING_POINT"
    np_dtype = np.dtype("<f4") if is_float else np.dtype("<i2")

    grouped = np.zeros((total_groups, n_ch, max(pts_per_group, 0)), dtype=np_dtype)
    for ch_idx in range(n_ch):
        arr = np.zeros(padded_samples, dtype=np_dtype)
        src = channels_data[ch_idx]
        arr[: len(src)] = np.asarray(src, dtype=np_dtype)
        if tail_pad_override and (ch_idx + 1) in tail_pad_override and tail_pad > 0:
            override_vals = tail_pad_override[ch_idx + 1]
            arr[planned_samples : planned_samples + len(override_vals)] = np.asarray(
                override_vals, dtype=np_dtype
            )
        if total_groups > 0:
            grouped[:, ch_idx, :] = arr.reshape(total_groups, pts_per_group)

    payload = grouped.tobytes()
    if truncate_payload_bytes > 0:
        payload = payload[:-truncate_payload_bytes]
    payload += extra_payload_bytes

    pairs: list[tuple[str, str]] = [
        ("FORMAT", fmt),
        ("NUM_HEADER_BLOCKS", "1"),
    ]
    if file_type is not None:
        pairs.append(("FILE_TYPE", file_type))
    if data_type is not None:
        pairs.append(("DATA_TYPE", data_type))
    pairs.extend(
        [
            ("TIME_TYPE", time_type),
            ("DELTA_T", delta_t),
            ("CHANNELS", str(n_ch)),
            ("FRAMES", frames),
            ("PTS_PER_FRAME", str(pts_per_frame)),
            ("PTS_PER_GROUP", str(pts_per_group)),
            ("REPEATS", repeats),
            ("PARTITIONS", partitions),
            ("HALF_FRAMES", half_frames),
        ]
    )
    if int_full_scale is not None:
        pairs.append(("INT_FULL_SCALE", int_full_scale))

    for c in range(1, n_ch + 1):
        scale_val = scales[c - 1] if scales is not None else "0.01"
        unit_val = units[c - 1] if units is not None else "mm"
        desc_val = descs[c - 1] if descs is not None else f"Channel {c}"
        map_val = maps[c - 1] if maps is not None else str(c)
        lo_val = lower_limits[c - 1] if lower_limits is not None else "-1"
        hi_val = upper_limits[c - 1] if upper_limits is not None else "1"
        if scale_val != "__OMIT__":
            pairs.append((f"SCALE.CHAN_{c}", scale_val))
        pairs.append((f"UNITS.CHAN_{c}", unit_val))
        pairs.append((f"DESC.CHAN_{c}", desc_val))
        pairs.append((f"MAP.CHAN_{c}", map_val))
        pairs.append((f"LOWER_LIMIT.CHAN_{c}", lo_val))
        pairs.append((f"UPPER_LIMIT.CHAN_{c}", hi_val))

    pairs.extend(extra_header_pairs)
    raw_bytes = build_rpc3_bytes(header_pairs=pairs, payload=payload)
    out = tmp_path / filename
    out.write_bytes(raw_bytes)
    return out


@pytest.fixture(scope="session")
def reference_dir() -> Path:
    """Resolve read-only reference directory via env var or repo fallback."""
    env_dir = os.environ.get("RPC_NATIVE_REFERENCE_DIR")
    candidate = Path(env_dir) if env_dir else REPO_ROOT / "reference"
    if not candidate.is_dir():
        pytest.skip(f"reference directory not available: {candidate}")
    return candidate
