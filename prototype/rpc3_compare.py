"""Summarise RPC3FileIO COM probe results (research/scratch/probe_*.json + .npy)
against prototype/rpc_io.py and write research/evidence/rpc3fileio_probe_results.md.

Run (64-bit, numpy):  uv run --no-project --with numpy python prototype/rpc3_compare.py
The probe JSONs are produced by prototype/rpc3fileio_probe.py under 32-bit Python.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import rpc_io  # noqa: E402

CASES = {
    "mtx": "reference/RPC Technology/1_Tools/8_Case Signals/case4/FRFX_0_SHP.mtx",
    "case4": "reference/RPC Technology/1_Tools/8_Case Signals/case4/BRAKES_8CHAN_14_DRV.tim",
    "case2": "reference/RPC Technology/1_Tools/8_Case Signals/case2/10 Chan Rsp.tim",
    "fig8": "reference/RPC Technology/1_Tools/8_Case Signals/case1/Fig8_11ch_BigStr_kN_204p8_edt.tim",
    "rearbrk": "reference/RPC Technology/1_Tools/8_Case Signals/case5/Rear_Brk_FRFX_1_DRV.tim",
    "edm_drv": "reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_mount_y/noise_0to35hz2n_2.tim",
    "edm_rsp": "reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_mount_y/noise_0to35hz2n_2_rsp.tim",
    "edm_sine": "reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_mount_y/Sinestep1_10_4mm.tim",
}


def compare(name: str, rel: str) -> dict:
    src = os.path.join(ROOT, rel)
    probe = os.path.join(ROOT, "research", "scratch", f"probe_{name}.json")
    if not os.path.exists(probe):
        return {}
    d = json.load(open(probe, encoding="utf-8"))
    com = np.load(probe + ".npy")
    hdr = {k: v[1] for k, v in d["ItemByKey"].items()}
    with open(src, "rb") as f:
        py_hdr, blocks = rpc_io._parse_header(f)
    diff = [k for k in set(hdr) & set(py_hdr)
            if str(hdr[k]).strip() != str(py_hdr[k]).strip()]
    r = {
        "file": os.path.basename(src), "size": d["size"], "FileSize": d["FileSize"],
        "keys_com": len(d["Keys"]), "keys_py": len(py_hdr), "key_set_equal": set(d["Keys"]) == set(py_hdr),
        "value_diffs": len(diff), "value_diff_keys": diff,
        "data_type": hdr.get("DATA_TYPE"), "format": hdr.get("FORMAT"),
        "elems": int(com.size), "payload_equal_raw": bool(d.get("payload_equal_raw")),
        "source_unchanged": bool(d.get("source_unchanged")), "error": d.get("GetData_error"),
        "com_sha256": d.get("com_sha256"), "file_payload_sha256": d.get("file_payload_sha256"),
    }
    if name == "mtx":
        try:
            m = rpc_io.read_mtx(src)
            r["rpc_io"] = "read_mtx ok %s %s" % (m.data.shape, m.data.dtype)
        except Exception as e:  # noqa: BLE001
            r["rpc_io"] = "read_mtx ValueError: %s" % str(e)[:120]
        return r
    try:
        th = rpc_io.read_tim(src)
    except Exception as e:  # noqa: BLE001
        r["rpc_io"] = "read_tim ERROR %s: %s" % (type(e).__name__, e)
        return r
    nch, frames, ppf = int(hdr["CHANNELS"]), int(hdr["FRAMES"]), int(hdr["PTS_PER_FRAME"])
    ppg = int(hdr.get("PTS_PER_GROUP", str(ppf)))
    n = frames * ppf
    groups = (n + ppg - 1) // ppg
    padded = groups * ppg
    if padded != n:
        r["padded"] = "%d valid + %d pad points in final group" % (n - (groups - 1) * ppg, padded - n)
    if com.dtype == np.int16:
        scale = np.array([float(hdr[f"SCALE.CHAN_{c}"]) for c in range(1, nch + 1)])
        eng = (com.astype(np.float64) * np.tile(np.repeat(scale, ppg), groups)
               ).reshape(groups, nch, ppg).transpose(1, 0, 2).reshape(nch, padded)[:, :n]
        r["transform"] = "raw int16 * SCALE.CHAN_n (per group block), trim padded tail"
    else:
        eng = com.astype(np.float64).reshape(groups, nch, ppg).transpose(1, 0, 2).reshape(nch, padded)[:, :n]
        r["transform"] = "raw float32 reshape, trim padded tail"
    r["shape_match"] = eng.shape == th.data.shape
    r["exact_equal"] = bool(np.array_equal(eng, th.data))
    r["max_abs_diff"] = float(np.abs(eng - th.data).max()) if eng.shape == th.data.shape else None
    return r


def main() -> int:
    rows = []
    for name, rel in CASES.items():
        r = compare(name, rel)
        if r:
            r["case"] = name
            rows.append(r)
    out = os.path.join(ROOT, "research", "evidence", "rpc3fileio_probe_results.md")
    lines = [
        "# RPC3FileIO COM 只读探针结果（2026-12-22）",
        "",
        "环境：uv 管理的 32 位 CPython 3.11.18 + comtypes 1.5.0 + numpy 1.26（`python -c \"ctypes.sizeof(c_void_p)\"`=4）。",
        "方法：`prototype/rpc3fileio_probe.py` 把每个样本复制到 `research/scratch/rpc3copy/` 后再以",
        "`RPC3FileIO.RPC3File.2` 的 `Open(copy, rpc3ModeRead|rpc3ShareDenyNone=64)` 只读打开；调用属性与 `GetData(1..N, SAFEARRAY)`；",
        "结束后 `Abort()`，校验源文件 SHA-256 未变。未调用任何写入方法（PutData/Add/Remove/SetModifiedFlag/Save）。",
        "",
        "| 样例 | 类型/格式 | 文件大小 (=FileSize) | COM 键数 vs rpc_io | 值差异(去空白) | COM 元素 | 原始负载逐字节相同 | COM↔rpc_io 数据 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r["case"] == "mtx":
            dat = "n/a（.mtx）；" + r.get("rpc_io", "")
        else:
            dat = "完全相等" if r.get("exact_equal") else ("不一致" if "exact_equal" in r else r.get("rpc_io", ""))
        lines.append("| %s | %s / %s | %d / %s | %d vs %d (%s) | %d | %d | %s | %s |" % (
            r["file"], r["data_type"], r["format"], r["size"], r["FileSize"] == r["size"],
            r["keys_com"], r["keys_py"], "集合相同" if r["key_set_equal"] else "不同",
            r["value_diffs"], r["elems"], "是" if r["payload_equal_raw"] else "否", dat))
    lines += [
        "",
        "## 结论",
        "",
        "1. 头属性：COM `Keys()/Items()` 与 `Item(key)` 返回的键集合与 `rpc_io._parse_header` 完全一致；所有头值以字符串（BSTR）返回。",
        "   唯一差异是纯空白值（如 `DESCRIPTION`/`OPERATION` 为空字符串 vs rpc_io 去空白后为 ''），语义相同。",
        "2. 数据：`GetData` 为 1 起始索引且按调用方 SAFEARRAY 元素类型返回原始存储值——`SHORT_INTEGER` 返回 int16 计数（不乘 SCALE），",
        "   `FLOATING_POINT` 返回 float32；两者与文件头后原始负载逐字节一致。RPC III 时间历程为分组解复用布局（每组每通道 ppg 点），",
        "   工程单位 = int16 × `SCALE.CHAN_n`，`rpc_io.read_tim` 与 COM 原始值换算结果完全相等（max_abs_diff = 0）。",
        "3. `FORMAT=BINARY`（Fig8 样例）与 `BINARY_IEEE_LITTLE_END` 在本机 COM 下均按小端原样返回，与 rpc_io 一致。",
        "3a. 奇数帧样例 `Rear_Brk_FRFX_1_DRV.tim`（FRAMES=81, ppf=1024, ppg=2048）：COM 返回 671744 个 int16 = 41 组×8 通道×2048，",
        "   最后一组每通道前 1024 点为有效数据、后 1024 点为零填充（实测仅 CH8 在最后帧非零）。原 `read_tim` 的 `assert n % ppg == 0` 会失败；",
        "   已改为向上取整分组、读取补齐负载后按通道截回 frames×ppf，并加入本对照。",
        "4. 矩阵（2026-12-22 round 4 更新，详见 docs/02 §12 与 research/evidence/rpcpro_write_matrix_results.md）：",
        "   通过 RPC Pro 5.2 自带的 MatrixSvr.RPCMatrix 生成已知矩阵并 Load/Data 回读，确定布局：",
        "   P = LINES+1 个频率平面（平面 0 = DC、平面 LINES = Nyquist，二者只存实部）；每个 (row,col) 块 = 2×LINES 个 float32，",
        "   排列 [DC, Nyquist, re(1), im(1), ..., re(LINES-1), im(LINES-1)]。",
        "   MATRIX_STORE=2（满矩阵）：块按列主序（列外层、行内层），共 COLUMNS×ROWS 块；MATRIX_TYPE=8（MatrixSvr 5.2 写出）与",
        "   15（Master 中 4x4/12x12/Model.mtx 旧文件）共用此布局。MATRIX_STORE=5（对角紧凑）：仅 min(ROWS,COLUMNS) 个对角块，",
        "   如 FRFX_0_SHP.mtx（type 8, store 5, LINES=512, 8×8）负载 8192 = 2×LINES×min(ROWS,COLUMNS)。",
        "   已按此重写 `rpc_io.read_mtx`；24 个样本与 MatrixSvr Data() 比对 max_abs_diff = 0；矩阵中 DC/Nyquist 虚部恒返回 0。",
        "5. 写入路径（2026-12-22 round 4，详见 research/evidence/rpcpro_write_matrix_results.md）：`prototype/rpc3fileio_write.py`",
        "   用 RPC3FileIO 的 Add/Item/PutData/Close 在副本或新文件上写出 .tim/.mtx；rpc_io 与 MatrixSvr 回读 max_abs_diff = 0，",
        "   RPC Pro 5.2 的 THEditor/MPlotter 已实际打开显示生成文件（截图 research/evidence/rpcpro_open/）；源样本 SHA-256 未变。",
        "   限制：头值最长 96 字符（超出静默截断）；Close 时 DATE 自动改写为当前时间；NUM_HEADER_BLOCKS 自动扩展。",
    ]
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("wrote", out)
    for r in rows:
        print(r["case"], r["file"], "keys", r["keys_com"], "diffs", r["value_diffs"], "raw", r["payload_equal_raw"],
              "data", r.get("exact_equal", r.get("rpc_io")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
