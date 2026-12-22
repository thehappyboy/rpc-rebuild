"""Minimal reader for RPC III time-history (.tim/.drv/.rsp) and matrix (.mtx) files.

Format basis: MTS "RPC File Formats" (100-xxx), 512-byte blocks, 4 records/block,
each record = 32-byte keyword + 96-byte value, NUL-terminated strings.
"""
from __future__ import annotations
import os, struct
from dataclasses import dataclass, field
import numpy as np

REC = 128

def _parse_header(f) -> tuple[dict, int]:
    hdr = {}
    first = f.read(512)
    blocks = int(first[REC:2*REC][32:].split(b"\0")[0].decode("ascii").strip())
    f.seek(0)
    raw = f.read(512 * blocks)
    for i in range(0, len(raw), REC):
        rec = raw[i:i+REC]
        k = rec[:32].split(b"\0")[0].decode("latin1").strip()
        v = rec[32:].split(b"\0")[0].decode("latin1").strip()
        if k:
            hdr[k] = v
    return hdr, blocks

@dataclass
class TimeHistory:
    header: dict
    data: np.ndarray            # shape (n_channels, n_samples), engineering units (float64)
    dt: float
    channel_names: list[str] = field(default_factory=list)

    @property
    def fs(self) -> float:
        return 1.0 / self.dt

def read_tim(path: str) -> TimeHistory:
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        hdr, blocks = _parse_header(f)
        nch = int(hdr["CHANNELS"])
        dt = float(hdr["DELTA_T"])
        frames = int(hdr["FRAMES"])
        ppf = int(hdr.get("PTS_PER_FRAME", "2048"))
        ppg = int(hdr.get("PTS_PER_GROUP", str(ppf)))
        n = frames * ppf
        dtype = hdr.get("DATA_TYPE", "SHORT_INTEGER")
        payload = f.read()
    # Groups hold ppg points per channel; when frames*ppf is not a multiple of ppg the
    # final group is zero-padded to ppg (confirmed against RPC3FileIO on Rear_Brk_FRFX_1_DRV.tim:
    # FRAMES=81, ppf=1024, ppg=2048 -> 41 groups, last group holds 1024 valid + 1024 zero points).
    groups = (n + ppg - 1) // ppg
    padded = groups * ppg
    if dtype == "SHORT_INTEGER":
        flat = np.frombuffer(payload[: padded * nch * 2], dtype="<i2").astype(np.float64)
        scale = np.array([float(hdr[f"SCALE.CHAN_{c}"]) for c in range(1, nch + 1)])
        flat *= np.tile(np.repeat(scale, ppg), groups)  # int * SCALE.CHAN_n = engineering units
    elif dtype == "FLOATING_POINT":
        flat = np.frombuffer(payload[: padded * nch * 4], dtype="<f4").astype(np.float64)
    else:
        raise ValueError(f"unsupported DATA_TYPE {dtype}")
    # RPC III stores demultiplexed groups: per group, channel 1 block (ppg points), channel 2 block, ...
    if flat.size != padded * nch:
        raise ValueError(f"payload too short: {flat.size} samples, need {padded * nch}")
    data = flat.reshape(groups, nch, ppg).transpose(1, 0, 2).reshape(nch, padded)[:, :n]
    names = [hdr.get(f"MAP.CHAN_{c}") or hdr.get(f"DESC.CHAN_{c}") or f"CH{c}" for c in range(1, nch + 1)]
    assert blocks == int(hdr["NUM_HEADER_BLOCKS"])
    return TimeHistory(hdr, data, dt, names)

@dataclass
class Matrix:
    header: dict
    data: np.ndarray            # complex128, shape (LINES+1, ROWS, COLUMNS); planes are frequency lines
    delta_f: float
    layout_note: str = ""       # "full" or "diagonal-only"
    storage: str = ""           # MATRIX_STORE header value as text ("2" or "5")

def read_mtx(path: str) -> Matrix:
    """Read an RPC III matrix (.mtx).

    Layout verified 2026-12-22 against RPC Pro 5.2 MatrixSvr.RPCMatrix (max_abs_diff = 0 on all
    installed/reference samples; see docs/02 §12):
      - Frequency axis: P = LINES + 1 planes (plane 0 = DC, plane LINES = Nyquist, both real;
        plane k is at k*DELTA_F).
      - Each (row, col) block is 2*LINES float32 values packed as
            [DC, Nyquist, re(1), im(1), ..., re(LINES-1), im(LINES-1)]
        (DC and Nyquist are stored as single real values, not complex pairs).
      - MATRIX_STORE = 2 : full matrix; blocks ordered column-major (c outer, r inner),
        count COLUMNS*ROWS. MATRIX_TYPE 8 is what MatrixSvr 5.2 writes; 15 appears in legacy
        RPC files (4x4.mtx, 12x12.mtx, ...); both use this same storage.
      - MATRIX_STORE = 5 : diagonal-only compact; only min(ROWS, COLUMNS) diagonal blocks
        (d = 0..min-1), same packing.
    Unknown sizes or storage codes raise ValueError instead of guessing.
    Imaginary parts of DC/Nyquist are always returned as 0.
    """
    with open(path, "rb") as f:
        hdr, blocks = _parse_header(f)
        payload = f.read()
    rows, cols, lines = int(hdr["ROWS"]), int(hdr["COLUMNS"]), int(hdr["LINES"])
    store = hdr.get("MATRIX_STORE", "")
    dtype = hdr.get("DATA_TYPE", "FLOATING_POINT")
    if dtype != "FLOATING_POINT" or len(payload) % 4:
        raise ValueError(f"unsupported matrix DATA_TYPE {dtype} / payload {len(payload)} bytes")
    a = np.frombuffer(payload, dtype="<f4").astype(np.float64)
    planes = lines + 1

    def unpack_blocks(blocks_arr: np.ndarray) -> np.ndarray:
        # blocks_arr: (n_blocks, lines, 2) -> complex (planes=lines+1, n_blocks)
        out = np.zeros((planes, blocks_arr.shape[0]), dtype=np.complex128)
        out[0] = blocks_arr[:, 0, 0]
        out[-1] = blocks_arr[:, 0, 1]
        out[1:-1] = (blocks_arr[:, 1:, 0] + 1j * blocks_arr[:, 1:, 1]).T
        return out

    full_n, diag_n = 2 * lines * rows * cols, 2 * lines * min(rows, cols)
    mode = None
    if store == "5" and a.size == diag_n:
        mode = "diag"
    elif store == "2" and a.size == full_n:
        mode = "full"
    elif not store:
        if a.size == full_n and a.size != diag_n:
            mode = "full"
        elif a.size == diag_n and a.size != full_n:
            mode = "diag"
    if mode is None:
        raise ValueError(
            f"matrix payload has {a.size} floats (MATRIX_STORE={store!r}); expected {full_n} "
            f"(full = 2*LINES*ROWS*COLUMNS) or {diag_n} (diagonal = 2*LINES*min(ROWS,COLUMNS)) "
            f"for MATRIX_TYPE={hdr.get('MATRIX_TYPE')} LINES={lines} ROWS={rows} COLUMNS={cols}")

    if mode == "full":
        b = a.reshape(cols, rows, lines, 2)                 # c outer, r inner
        vals = unpack_blocks(b.reshape(cols * rows, lines, 2))   # (planes, cols*rows)
        data = vals.reshape(planes, cols, rows).transpose(0, 2, 1)  # (planes, rows, cols)
        note = "full"
    else:
        d = min(rows, cols)
        b = a.reshape(d, lines, 2)                          # diagonal blocks d = 0..min-1
        diag = unpack_blocks(b)                             # (planes, d)
        data = np.zeros((planes, rows, cols), dtype=np.complex128)
        for k in range(d):
            data[:, k, k] = diag[:, k]
        note = "diagonal-only"
    return Matrix(hdr, data, float(hdr.get("DELTA_F", "0")), note, store)
