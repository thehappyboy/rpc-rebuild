# RPC3FileIO COM 只读探针结果（2026-12-22）

环境：uv 管理的 32 位 CPython 3.11.18 + comtypes 1.5.0 + numpy 1.26（`python -c "ctypes.sizeof(c_void_p)"`=4）。
方法：`prototype/rpc3fileio_probe.py` 把每个样本复制到 `research/scratch/rpc3copy/` 后再以
`RPC3FileIO.RPC3File.2` 的 `Open(copy, rpc3ModeRead|rpc3ShareDenyNone=64)` 只读打开；调用属性与 `GetData(1..N, SAFEARRAY)`；
结束后 `Abort()`，校验源文件 SHA-256 未变。未调用任何写入方法（PutData/Add/Remove/SetModifiedFlag/Save）。

| 样例 | 类型/格式 | 文件大小 (=FileSize) | COM 键数 vs rpc_io | 值差异(去空白) | COM 元素 | 原始负载逐字节相同 | COM↔rpc_io 数据 |
|---|---|---|---|---|---|---|---|
| FRFX_0_SHP.mtx | FLOATING_POINT / BINARY_IEEE_LITTLE_END | 39936 / True | 54 vs 54 (集合相同) | 0 | 8192 | 是 | n/a（.mtx）；read_mtx ok (513, 8, 8) complex128 |
| BRAKES_8CHAN_14_DRV.tim | SHORT_INTEGER / BINARY_IEEE_LITTLE_END | 566784 / True | 74 vs 74 (集合相同) | 0 | 278528 | 是 | 完全相等 |
| 10 Chan Rsp.tim | SHORT_INTEGER / BINARY_IEEE_LITTLE_END | 2959872 / True | 84 vs 84 (集合相同) | 0 | 1474560 | 是 | 完全相等 |
| Fig8_11ch_BigStr_kN_204p8_edt.tim | SHORT_INTEGER / BINARY | 282112 / True | 89 vs 89 (集合相同) | 0 | 135168 | 是 | 完全相等 |
| Rear_Brk_FRFX_1_DRV.tim | SHORT_INTEGER / BINARY_IEEE_LITTLE_END | 1353216 / True | 73 vs 73 (集合相同) | 0 | 671744 | 是 | 完全相等 |
| noise_0to35hz2n_2.tim | FLOATING_POINT / BINARY_IEEE_LITTLE_END | 90112 / True | 29 vs 29 (集合相同) | 0 | 21504 | 是 | 完全相等 |
| noise_0to35hz2n_2_rsp.tim | FLOATING_POINT / BINARY_IEEE_LITTLE_END | 266240 / True | 63 vs 63 (集合相同) | 0 | 64512 | 是 | 完全相等 |
| Sinestep1_10_4mm.tim | FLOATING_POINT / BINARY_IEEE_LITTLE_END | 43520 / True | 51 vs 51 (集合相同) | 0 | 9216 | 是 | 完全相等 |

## 结论

1. 头属性：COM `Keys()/Items()` 与 `Item(key)` 返回的键集合与 `rpc_io._parse_header` 完全一致；所有头值以字符串（BSTR）返回。
   唯一差异是纯空白值（如 `DESCRIPTION`/`OPERATION` 为空字符串 vs rpc_io 去空白后为 ''），语义相同。
2. 数据：`GetData` 为 1 起始索引且按调用方 SAFEARRAY 元素类型返回原始存储值——`SHORT_INTEGER` 返回 int16 计数（不乘 SCALE），
   `FLOATING_POINT` 返回 float32；两者与文件头后原始负载逐字节一致。RPC III 时间历程为分组解复用布局（每组每通道 ppg 点），
   工程单位 = int16 × `SCALE.CHAN_n`，`rpc_io.read_tim` 与 COM 原始值换算结果完全相等（max_abs_diff = 0）。
3. `FORMAT=BINARY`（Fig8 样例）与 `BINARY_IEEE_LITTLE_END` 在本机 COM 下均按小端原样返回，与 rpc_io 一致。
3a. 奇数帧样例 `Rear_Brk_FRFX_1_DRV.tim`（FRAMES=81, ppf=1024, ppg=2048）：COM 返回 671744 个 int16 = 41 组×8 通道×2048，
   最后一组每通道前 1024 点为有效数据、后 1024 点为零填充（实测仅 CH8 在最后帧非零）。原 `read_tim` 的 `assert n % ppg == 0` 会失败；
   已改为向上取整分组、读取补齐负载后按通道截回 frames×ppf，并加入本对照。
4. 矩阵（2026-12-22 round 4 更新，详见 docs/02 §12 与 research/evidence/rpcpro_write_matrix_results.md）：
   通过 RPC Pro 5.2 自带的 MatrixSvr.RPCMatrix 生成已知矩阵并 Load/Data 回读，确定布局：
   P = LINES+1 个频率平面（平面 0 = DC、平面 LINES = Nyquist，二者只存实部）；每个 (row,col) 块 = 2×LINES 个 float32，
   排列 [DC, Nyquist, re(1), im(1), ..., re(LINES-1), im(LINES-1)]。
   MATRIX_STORE=2（满矩阵）：块按列主序（列外层、行内层），共 COLUMNS×ROWS 块；MATRIX_TYPE=8（MatrixSvr 5.2 写出）与
   15（Master 中 4x4/12x12/Model.mtx 旧文件）共用此布局。MATRIX_STORE=5（对角紧凑）：仅 min(ROWS,COLUMNS) 个对角块，
   如 FRFX_0_SHP.mtx（type 8, store 5, LINES=512, 8×8）负载 8192 = 2×LINES×min(ROWS,COLUMNS)。
   已按此重写 `rpc_io.read_mtx`；24 个样本与 MatrixSvr Data() 比对 max_abs_diff = 0；矩阵中 DC/Nyquist 虚部恒返回 0。
5. 写入路径（2026-12-22 round 4，详见 research/evidence/rpcpro_write_matrix_results.md）：`prototype/rpc3fileio_write.py`
   用 RPC3FileIO 的 Add/Item/PutData/Close 在副本或新文件上写出 .tim/.mtx；rpc_io 与 MatrixSvr 回读 max_abs_diff = 0，
   RPC Pro 5.2 的 THEditor/MPlotter 已实际打开显示生成文件（截图 research/evidence/rpcpro_open/）；源样本 SHA-256 未变。
   限制：头值最长 96 字符（超出静默截断）；Close 时 DATE 自动改写为当前时间；NUM_HEADER_BLOCKS 自动扩展。
