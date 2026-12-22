"""Read-only probe of the RPC3FileIO COM server (32-bit in-proc) vs prototype/rpc_io.py.

Run (must be a 32-bit interpreter):
  uv run --no-project --managed-python --python cpython-3.11.18-windows-x86-none \
      --with comtypes python prototype/rpc3fileio_probe.py <file.tim|file.mtx> [--out result.json]

Safety: the source file is never opened by the COM server. It is copied to a scratch
folder under research/scratch/rpc3copy, opened with (rpc3ModeRead | rpc3ShareDenyNone),
and only read-only verbs are called (Open / props / GetData / Abort|Close). The copy is
removed afterwards and the source hash is verified unchanged.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import sys
import tempfile

import comtypes
import comtypes.client

comtypes.npsupport.enable()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rpc_io  # noqa: E402

DLL = r"C:\Program Files (x86)\MTS Systems Corporation\RPCPro\Bin\RPC3FileIO.dll"
MODE_READ = 0
SHARE_DENY_NONE = 64


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def var_repr(v):
    """Turn a comtypes VARIANT value into a JSON-friendly (type, value) pair."""
    if isinstance(v, tuple):
        return ["tuple:" + str(len(v)), [var_repr(x) for x in v[:8]]]
    t = type(v).__name__
    if isinstance(v, (bytes, bytearray)):
        return [t, "bytes:%d:%s" % (len(v), bytes(v[:32]).hex())]
    if isinstance(v, str):
        return [t, v]
    if isinstance(v, (int, float, bool)) or v is None:
        return [t, v]
    try:
        n = len(v)
        sample = [var_repr(v[i]) for i in range(min(3, n))]
        return [t + "[%d]" % n, sample]
    except Exception:
        return [t, str(v)[:80]]


def get_data_chunk(obj, first: int, count: int, dtype):
    """Call GetData(first, first+count-1, Buffer) with a numpy SAFEARRAY VARIANT.

    The interface is 1-based: data element 1 is the first datum after the header.
    comtypes returns the [in,out] Buffer as a tuple of Python scalars.
    """
    import numpy as np
    buf = np.zeros(count, dtype=dtype)
    res = obj.GetData(first, first + count - 1, buf)
    return np.asarray(res, dtype=dtype) if res is not None else buf


def main() -> int:
    src = os.path.abspath(sys.argv[1])
    out = None
    if "--out" in sys.argv:
        out = sys.argv[sys.argv.index("--out") + 1]

    rep: dict = {"source": src, "size": os.path.getsize(src)}
    h_before = sha256(src)
    rep["sha256_before"] = h_before

    scratch = os.path.join(HERE, "..", "research", "scratch", "rpc3copy")
    os.makedirs(scratch, exist_ok=True)
    ext = os.path.splitext(src)[1]
    copy = os.path.join(scratch, os.path.splitext(os.path.basename(src))[0] + ext)

    mod = comtypes.client.GetModule(DLL)
    rep["module"] = mod.__name__
    comtypes.CoInitialize()
    obj = comtypes.client.CreateObject("RPC3FileIO.RPC3File.2", interface=mod.IRPC3File)
    rep["object"] = str(type(obj))

    shutil.copy2(src, copy)
    try:
        obj.Open(copy, MODE_READ | SHARE_DENY_NONE)
        rep["FileName"] = var_repr(obj.FileName)
        rep["FileSize"] = int(obj.FileSize)
        rep["OpenFlags"] = int(obj.OpenFlags)
        rep["Count"] = int(obj.Count)
        keys = obj.Keys()
        items = obj.Items()
        rep["Keys_type"] = var_repr(keys)[0]
        rep["Items_type"] = var_repr(items)[0]
        key_list = list(keys)
        item_list = list(items)
        rep["Keys"] = [str(k) for k in key_list]
        rep["Items"] = [var_repr(v) for v in item_list]
        props = {}
        for k in key_list:
            props[str(k)] = var_repr(obj.Item(k))
        rep["ItemByKey"] = props
        rep["Exists_CHANNELS"] = bool(obj.Exists("CHANNELS"))
        rep["Exists_BOGUS"] = bool(obj.Exists("__NO_SUCH_KEY__"))

        # Data payload (1-based element index, type chosen by caller Buffer type)
        hdr, blocks = rpc_io._parse_header(open(src, "rb"))
        rep["header_blocks"] = blocks
        rep["header_data_offset"] = blocks * 512
        payload_bytes = rep["size"] - blocks * 512
        dtype = hdr.get("DATA_TYPE", "")
        rep["DATA_TYPE"] = dtype
        import numpy as np
        ctype = {"SHORT_INTEGER": ctypes.c_short, "FLOATING_POINT": ctypes.c_float}.get(dtype)
        npdtype = {"SHORT_INTEGER": np.int16, "FLOATING_POINT": np.float32}.get(dtype)
        if ctype is not None and payload_bytes % ctypes.sizeof(ctype) == 0:
            n = payload_bytes // ctypes.sizeof(ctype)
            rep["data_elements"] = n
            try:
                chunks = []
                step = 1 << 16
                for first in range(1, n + 1, step):
                    cnt = min(step, n + 1 - first)
                    chunks.append(get_data_chunk(obj, first, cnt, npdtype))
                arr = np.concatenate(chunks) if len(chunks) > 1 else chunks[0]
                rep["GetData_chunks"] = len(chunks)
                rep["GetData_returned_dtype"] = str(arr.dtype)
                rep["GetData_returned_len"] = int(arr.size)
                raw = arr.astype(np.dtype(npdtype).newbyteorder("<"), copy=False).tobytes()
                rep["com_bytes"] = len(raw)
                rep["com_sha256"] = hashlib.sha256(raw).hexdigest()
                rep["com_first8"] = [float(x) for x in arr[:8].tolist()]
                with open(src, "rb") as f:
                    f.seek(blocks * 512)
                    file_payload = f.read(n * ctypes.sizeof(ctype))
                rep["file_payload_sha256"] = hashlib.sha256(file_payload).hexdigest()
                rep["payload_equal_raw"] = raw == file_payload
                if out:
                    np.save(out + ".npy", arr)
            except Exception as e:  # noqa: BLE001
                rep["GetData_error"] = "%s: %s" % (type(e).__name__, e)
        try:
            obj.Abort()
            rep["closed"] = "Abort"
        except Exception as e:  # noqa: BLE001
            rep["close_error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        try:
            del obj
        except Exception:
            pass
        try:
            os.remove(copy)
        except OSError:
            pass
        rep["sha256_after"] = sha256(src)
        rep["source_unchanged"] = rep["sha256_after"] == h_before

    text = json.dumps(rep, ensure_ascii=False, indent=1, default=str)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        print("wrote", out, "keys=%d size_check=%s data=%s" % (
            len(rep.get("Keys", [])), rep.get("FileSize") == rep.get("size"),
            rep.get("payload_equal_raw", rep.get("GetData_error", "n/a"))))
    else:
        print(text[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
