"""RPC3FileIO write-path probe and minimal writer (32-bit COM) + round-trip self-test.

All outputs go to a scratch directory (default research/scratch/rpc3_write_repro).
Source reference files are only READ; modify-in-place is exercised on copies.
Run (32-bit):
  uv run --no-project --managed-python --python cpython-3.11.18-windows-x86-none \
      --with comtypes --with "numpy<2" python prototype/rpc3fileio_write.py

Verified on RPC3FileIOv2 5.2.0.629 (RPC3FileIO.RPC3File.2):
  - Open(create) flags = rpc3ModeWrite(1) | rpc3ModeCreate(4096) | rpc3ShareDenyNone(64)
  - Open(existing copy) flags = rpc3ModeReadWrite(2) | rpc3ShareDenyNone(64)
  - Add(key, value) / Item[key] = value (header value max 96 chars, longer is silently truncated)
  - PutData(first, last, buffer): 1-based, element type taken from array dtype (float32/int16)
  - Close(): writes payload and header; auto-generates FORMAT, NUM_HEADER_BLOCKS, NUM_PARAMS, DATE
    (DATE is overwritten with the close time, NUM_HEADER_BLOCKS expands to fit all records).
For matrix layout see prototype/rpc_io.py read_mtx and docs/02 §12.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys

import numpy as np
import comtypes
import comtypes.client

comtypes.npsupport.enable()

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import rpc_io  # noqa: E402

BIN = r"C:\Program Files (x86)\MTS Systems Corporation\RPCPro\Bin"
RPC3FILEIO_DLL = os.path.join(BIN, "RPC3FileIO.dll")
MATRIXSVR_DLL = os.path.join(BIN, "MatrixSvr.dll")

MODE_READ = 0
MODE_WRITE = 1
MODE_READWRITE = 2
MODE_CREATE = 4096
SHARE_DENY_NONE = 64

_mod = comtypes.client.GetModule(RPC3FILEIO_DLL)
comtypes.CoInitialize()


def _new_rpc3file():
    return comtypes.client.CreateObject("RPC3FileIO.RPC3File.2", interface=_mod.IRPC3File)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _require_inside(path: str, out_dir: str) -> None:
    a, b = os.path.realpath(path), os.path.realpath(out_dir)
    if os.path.commonpath([a, b]) != b or a == b:
        raise ValueError(f"refusing to write outside scratch out_dir: {path}")


# --------------------------------------------------------------------------- #
# Write primitives
# --------------------------------------------------------------------------- #
def create_file(path: str, keys, flat: np.ndarray) -> dict:
    """Create a new RPC file from header keys + flat payload array (float32/int16)."""
    if os.path.exists(path):
        os.remove(path)
    flat = np.ascontiguousarray(flat)
    o = _new_rpc3file()
    try:
        o.Open(path, MODE_WRITE | MODE_CREATE | SHARE_DENY_NONE)
        for k, v in keys:
            o.Add(str(k), str(v))
        res = o.PutData(1, int(flat.size), flat.copy())
        size_before_close = o.FileSize
        o.Close()
    finally:
        del o
    return {"path": path, "put_data_result": res, "elements": int(flat.size),
            "size_before_close": size_before_close, "size": os.path.getsize(path)}


def modify_copy(src: str, dst: str, out_dir: str, header_updates: dict | None = None,
                put_first: int | None = None, put_values: np.ndarray | None = None) -> dict:
    """Copy src to dst, then modify the copy in place through RPC3FileIO."""
    _require_inside(dst, out_dir)
    src_hash = sha256(src)
    shutil.copy2(src, dst)
    o = _new_rpc3file()
    try:
        o.Open(dst, MODE_READWRITE | SHARE_DENY_NONE)
        for k, v in (header_updates or {}).items():
            o.Item[k] = str(v)
        res = None
        if put_first is not None and put_values is not None:
            vals = np.ascontiguousarray(put_values)
            res = o.PutData(int(put_first), int(put_first) + int(vals.size) - 1, vals.copy())
        o.Close()
    finally:
        del o
    if sha256(src) != src_hash:
        raise RuntimeError("source file changed during modify_copy")
    return {"path": dst, "put_data_result": res, "size": os.path.getsize(dst),
            "source_unchanged": True}


def tim_from_template(src: str, dst: str, out_dir: str, header_updates: dict | None = None,
                      data: np.ndarray | None = None) -> dict:
    """Create a new .tim using all header keys of src (except auto keys) and its payload or data."""
    _require_inside(dst, out_dir)
    src_hash = sha256(src)
    r = _new_rpc3file()
    try:
        r.Open(src, MODE_READ | SHARE_DENY_NONE)
        keys = [str(k) for k in r.Keys()]
        items = [str(v) for v in r.Items()]
        file_size = r.FileSize
        with open(src, "rb") as f:
            hdr, blocks = rpc_io._parse_header(f)
        payload_bytes = file_size - blocks * 512
        dtype = np.float32 if hdr.get("DATA_TYPE") == "FLOATING_POINT" else np.int16
        payload = np.zeros(payload_bytes // np.dtype(dtype).itemsize, dtype=dtype)
        payload = np.asarray(r.GetData(1, payload.size, payload), dtype=dtype)
        r.Abort()
    finally:
        del r
    updates = dict(header_updates or {})
    skip = {"NUM_HEADER_BLOCKS", "NUM_PARAMS", "FORMAT", "DATE"} | set(updates)
    pairs = [(k, updates.get(k, v)) for k, v in zip(keys, items) if k not in skip]
    pairs += list(updates.items())
    flat = payload if data is None else np.asarray(data, dtype=payload.dtype).reshape(-1)
    info = create_file(dst, pairs, flat)
    if sha256(src) != src_hash:
        raise RuntimeError("source file changed during tim_from_template")
    info.update({"source_unchanged": True, "source_payload_elements": int(payload.size),
                 "payload_identical_to_source": bool(data is None and np.array_equal(flat, payload))})
    return info


def synthetic_tim_2ch(dst: str, out_dir: str) -> tuple[dict, np.ndarray]:
    """Create a synthetic 2-channel SHORT_INTEGER .tim (3 frames x 1024 pts, ppg=2048)."""
    _require_inside(dst, out_dir)
    frames, ppf, ppg, nch = 3, 1024, 2048, 2
    n = frames * ppf
    groups = (n + ppg - 1) // ppg
    raw = np.zeros((groups, nch, ppg), dtype=np.int16)
    for c in range(nch):
        for gi in range(groups):
            for j in range(ppg):
                s = gi * ppg + j
                if s >= n:
                    continue
                raw[gi, c, j] = ((s % 1000) - 500) if c == 0 else (((s * 7) % 4000) - 2000)
    keys = [
        ("FILE_TYPE", "TIME_HISTORY"), ("DATA_TYPE", "SHORT_INTEGER"), ("TIME_TYPE", "DRIVE"),
        ("DELTA_T", "1.000000E-003"), ("DESCRIPTION", "synthetic 2ch SHORT_INTEGER written by RPC3FileIO"),
        ("CHANNELS", "2"), ("COMPUTED_CHANNELS", "0"), ("PTS_PER_FRAME", "1024"),
        ("PTS_PER_GROUP", "2048"), ("BYPASS_FILTER", "0"), ("HALF_FRAMES", "0"), ("REPEATS", "0"),
        ("FRAMES", "3"), ("PARTITIONS", "1"), ("PART.CHAN_1", "1"), ("PART.NCHAN_1", "2"),
        ("OPERATION", "TAD"), ("AVERAGES", "0"), ("INT_FULL_SCALE", "32752"),
        ("SCALE.CHAN_1", "5.000000000e-001"), ("UPPER_LIMIT.CHAN_1", "1"), ("LOWER_LIMIT.CHAN_1", "-1"),
        ("MAP.CHAN_1", "1"), ("SCALE.CHAN_2", "2.000000000e-003"), ("UPPER_LIMIT.CHAN_2", "1"),
        ("LOWER_LIMIT.CHAN_2", "-1"), ("MAP.CHAN_2", "2"),
        ("DESC.CHAN_1", "Probe A"), ("UNITS.CHAN_1", "mm"), ("DESC.CHAN_2", "Probe B"), ("UNITS.CHAN_2", "kN"),
    ]
    info = create_file(dst, keys, raw.reshape(-1))
    return info, raw


def write_mtx(path: str, out_dir: str, data_cplx: np.ndarray, store: int, delta_f: float,
              desc_rows=None, units_rows=None, desc_cols=None, units_cols=None) -> dict:
    """Write a complex .mtx using the layout verified in docs/02 §12.

    data_cplx: complex128 (planes=LINES+1, ROWS, COLUMNS); plane 0 (DC) and plane LINES (Nyquist)
    are stored as single real values (imaginary parts dropped).
    store=2: full, blocks column-major; store=5: diagonal-only, min(ROWS,COLUMNS) blocks.
    """
    _require_inside(path, out_dir)
    data_cplx = np.asarray(data_cplx, dtype=np.complex128)
    planes, rows, cols = data_cplx.shape
    lines = planes - 1
    blocks = []
    if store == 2:
        for c in range(cols):
            for r in range(rows):
                v = data_cplx[:, r, c]
                blk = [v[0].real, v[-1].real]
                for k in range(1, lines):
                    blk += [v[k].real, v[k].imag]
                blocks.append(blk)
    elif store == 5:
        for k in range(min(rows, cols)):
            v = data_cplx[:, k, k]
            blk = [v[0].real, v[-1].real]
            for p in range(1, lines):
                blk += [v[p].real, v[p].imag]
            blocks.append(blk)
    else:
        raise ValueError("store must be 2 (full) or 5 (diagonal-only)")
    flat = np.asarray(blocks, dtype=np.float32).reshape(-1)
    keys = [("ROWS", str(rows)), ("COLUMNS", str(cols)), ("FILE_TYPE", "MATRIX"),
            ("DATA_TYPE", "FLOATING_POINT"), ("MATRIX_TYPE", "8"), ("MATRIX_STORE", str(store)),
            ("LINES", str(lines)), ("DELTA_F", f"{delta_f:.6E}"), ("PARTITIONS", "1"),
            ("PART.ROW_1", "1"), ("PART.COL_1", "1"), ("PART.NROW_1", str(rows)), ("PART.NCOL_1", str(cols))]
    for i in range(rows):
        keys.append((f"DESC.ROW_{i+1}", (desc_rows or {}).get(i, f"row {i+1}")))
        keys.append((f"UNITS.ROW_{i+1}", (units_rows or {}).get(i, "units")))
    for j in range(cols):
        keys.append((f"DESC.COL_{j+1}", (desc_cols or {}).get(j, f"column {j+1}")))
        keys.append((f"UNITS.COL_{j+1}", (units_cols or {}).get(j, "units")))
    keys.append(("INT_FULL_SCALE", "32752"))
    return create_file(path, keys, flat)


# --------------------------------------------------------------------------- #
# Self-test (round-4 evidence, reproducible)
# --------------------------------------------------------------------------- #
SRC_SINE = os.path.join(ROOT, "reference", "RPC Technology", "3_EDM", "00_MTS-EDM", "edm", "Model",
                        "Workspace1", "left_mount_y", "Sinestep1_10_4mm.tim")


def _expected_mtx(data_cplx: np.ndarray) -> np.ndarray:
    e = data_cplx.copy()
    e[0] = e[0].real
    e[-1] = e[-1].real
    return e


def _matrixsvr_check(path: str, expected: np.ndarray):
    try:
        comtypes.client.GetModule(MATRIXSVR_DLL)
        full = __import__("comtypes.gen._FE8BE945_9084_11D3_8921_00A0C99D6736_0_1_0", fromlist=["IRPCMatrix"])
        obj = comtypes.client.CreateObject("MatrixSvr.RPCMatrix", interface=full.IRPCMatrix)
        obj.FileName = path
        obj.Load()
        R, C, P = obj.NRows, obj.NCols, obj.NPlanes
        d = np.array(obj.Data())
        if R == 1 and C == 1:
            sv = (d.reshape(P, 2)[:, 0] + 1j * d.reshape(P, 2)[:, 1]).reshape(P, 1, 1)
        else:
            sv = (d[0::2] + 1j * d[1::2]).transpose(2, 0, 1)
        return float(np.abs(sv - expected).max()), bool(obj.IsComplex)
    except Exception as e:  # noqa: BLE001
        return f"skipped: {type(e).__name__}: {e}", None


def selftest(out_dir: str) -> int:
    os.makedirs(out_dir, exist_ok=True)
    results = []
    src_hash = sha256(SRC_SINE)

    # S0: modify a copy in place (header + first 4 samples)
    p0 = os.path.join(out_dir, "W1_mod_copy.tim")
    info = modify_copy(SRC_SINE, p0, out_dir,
                       header_updates={"DESCRIPTION": "W1 modified by RPC3FileIO probe"},
                       put_first=1, put_values=np.array([1.25, -2.5, 3.75, 4.0], dtype=np.float32))
    th_src, th0 = rpc_io.read_tim(SRC_SINE), rpc_io.read_tim(p0)
    with open(p0, "rb") as f:
        h0, b0 = rpc_io._parse_header(f)
    ok0 = (info["size"] == os.path.getsize(SRC_SINE) and h0["DESCRIPTION"] == "W1 modified by RPC3FileIO probe"
           and np.array_equal(th0.data[0, :4], np.array([1.25, -2.5, 3.75, 4.0]))
           and np.array_equal(th0.data[0, 4:], th_src.data[0, 4:]) and info["source_unchanged"])
    results.append(("W1 modify copy (header + 4 samples)", ok0,
                    f"size={info['size']} desc={h0['DESCRIPTION']!r} first4={th0.data[0,:4].tolist()} rest_equal={bool(np.array_equal(th0.data[0,4:], th_src.data[0,4:]))}"))

    # W2: create new .tim from template + full payload
    p2 = os.path.join(out_dir, "W2_new_full.tim")
    info2 = tim_from_template(SRC_SINE, p2, out_dir,
                              header_updates={"DESCRIPTION": "W2 created from template by RPC3FileIO probe"})
    th2 = rpc_io.read_tim(p2)
    ok2 = (info2["size"] == os.path.getsize(SRC_SINE) and info2["payload_identical_to_source"]
           and np.array_equal(th2.data, th_src.data) and info2["source_unchanged"])
    results.append(("W2 create from template (full payload)", ok2,
                    f"size={info2['size']} == src {os.path.getsize(SRC_SINE)}; payload identical={info2['payload_identical_to_source']}; read_tim equal={bool(np.array_equal(th2.data, th_src.data))}"))

    # S1: synthetic 2-channel SHORT_INTEGER .tim
    p1 = os.path.join(out_dir, "S1_short_2ch.tim")
    (info1, raw) = synthetic_tim_2ch(p1, out_dir)
    th1 = rpc_io.read_tim(p1)
    nch, ppg = 2, 2048
    n = 3 * 1024
    groups = raw.shape[0]
    padded = groups * ppg
    exp = raw.transpose(1, 0, 2).reshape(nch, padded)[:, :n].astype(np.float64)
    exp[0] *= 0.5
    exp[1] *= 0.002
    o = _new_rpc3file()
    o.Open(p1, MODE_READ | SHARE_DENY_NONE)
    buf = np.zeros(raw.size, dtype=np.int16)
    com_raw = np.asarray(o.GetData(1, raw.size, buf), dtype=np.int16)
    o.Abort()
    del o
    ok1 = bool(np.array_equal(th1.data, exp) and np.array_equal(com_raw, raw.reshape(-1)))
    results.append(("S1 synthetic SHORT_INTEGER 2ch .tim", ok1,
                    f"size={info1['size']} frames/groups={groups} read_tim equal={bool(np.array_equal(th1.data, exp))} COM raw equal={bool(np.array_equal(com_raw, raw.reshape(-1)))} first5 ch1={th1.data[0,:5].tolist()} ch2={th1.data[1,:5].tolist()}"))

    # S4: complex mtx full (store 2) and diagonal (store 5)
    L = 4
    P = L + 1
    r1, c1 = 2, 3
    d1 = np.zeros((P, r1, c1), dtype=np.complex128)
    for k in range(P):
        for i in range(r1):
            for j in range(c1):
                re = 100 * (i + 1) + 10 * (j + 1) + (k + 1)
                im = 0.0 if k in (0, L) else 0.25 + i * 9 + j * 3 + k
                d1[k, i, j] = re + 1j * im
    pm1 = os.path.join(out_dir, "S4_mtx_full_rpc3fileio.mtx")
    write_mtx(pm1, out_dir, d1, 2, 2.5, desc_rows={0: "Row A", 1: "Row B"},
              units_rows={0: "g", 1: "g"}, desc_cols={0: "Col X", 1: "Col Y", 2: "Col Z"},
              units_cols={0: "g/N", 1: "g/N", 2: "g/N"})
    m1 = rpc_io.read_mtx(pm1)
    e1 = _expected_mtx(d1)
    err_io1 = float(np.abs(m1.data - e1).max())
    err_sv1, cplx1 = _matrixsvr_check(pm1, e1)
    okm1 = err_io1 == 0.0 and err_sv1 == 0.0
    results.append(("S4 mtx full (MATRIX_STORE=2, MATRIX_TYPE=8)", okm1,
                    f"size={os.path.getsize(pm1)} layout={m1.layout_note} shape={m1.data.shape} rpc_io maxdiff={err_io1} MatrixSvr maxdiff={err_sv1} IsComplex={cplx1}"))

    r2, c2 = 3, 4
    d2 = np.zeros((P, r2, c2), dtype=np.complex128)
    for k in range(P):
        for i in range(min(r2, c2)):
            re = 100 * (i + 1) + (k + 1)
            im = 0.0 if k in (0, L) else 0.25 + 1000 * i + (k + 1)
            d2[k, i, i] = re + 1j * im
    pm2 = os.path.join(out_dir, "S4_mtx_diag_rpc3fileio.mtx")
    write_mtx(pm2, out_dir, d2, 5, 5.0)
    m2 = rpc_io.read_mtx(pm2)
    e2 = _expected_mtx(d2)
    err_io2 = float(np.abs(m2.data - e2).max())
    err_sv2, cplx2 = _matrixsvr_check(pm2, e2)
    okm2 = err_io2 == 0.0 and err_sv2 == 0.0
    results.append(("S4 mtx diagonal (MATRIX_STORE=5, MATRIX_TYPE=8)", okm2,
                    f"size={os.path.getsize(pm2)} layout={m2.layout_note} shape={m2.data.shape} rpc_io maxdiff={err_io2} MatrixSvr maxdiff={err_sv2} IsComplex={cplx2}"))

    results.append(("source reference SHA-256 unchanged", sha256(SRC_SINE) == src_hash,
                    f"sha256={src_hash[:16]}…"))
    all_ok = True
    for name, ok, detail in results:
        all_ok &= bool(ok)
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    print("ALL PASS" if all_ok else "SOME CHECKS FAILED")
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(ROOT, "research", "scratch", "rpc3_write_repro"),
                    help="output directory (must stay under research/scratch)")
    args = ap.parse_args()
    return selftest(args.out)


if __name__ == "__main__":
    sys.exit(main())
