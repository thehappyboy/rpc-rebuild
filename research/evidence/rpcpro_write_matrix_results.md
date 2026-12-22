# RPC3FileIO 写入、MatrixSvr 矩阵布局与 RPC Pro 5.2 打开验证（第四轮，2026-12-22）

> 结论：RPC3FileIO COM 可在副本与新建文件上写出 RPC III `.tim/.mtx`；RPC Pro 5.2 自带的 `MatrixSvr.RPCMatrix` 给出了 `.mtx` 的确切存储布局（已用于重写 `rpc_io.read_mtx`）；写出的文件被 RPC Pro 5.2 的 `THEditor.exe` 与 `MPlotter.exe` 实际打开并显示。全部写入仅在 `research/scratch/` 内执行，原始参考文件未被修改。

## 1. 环境与方法

- 环境：uv 管理的 32 位 CPython 3.11.18（`cpython-3.11.18-windows-x86-none`）+ comtypes 1.5.0 + numpy 1.26（`--with comtypes --with "numpy<2"`），`comtypes.npsupport.enable()`。
- COM 组件（本机安装，只读使用安装文件）：
  - `C:\Program Files (x86)\MTS Systems Corporation\RPCPro\Bin\RPC3FileIO.dll`（`RPC3FileIO.RPC3File.2`，RPC3FileIOv2 5.2.0.629）
  - `...\RPCPro\Bin\MatrixSvr.dll`（“MTS MatrixServer 2.0 Type Library”，ProgID `MatrixSvr.RPCMatrix(.2)`，CLSID `{39AC6C09-3FD5-476D-A24D-863463A907AD}`，`IRPCMatrix` IID `{FE8BE952-9084-11D3-8921-00A0C99D6736}`）
- 安全边界：
  - 源参考文件只读；修改实验先 `shutil.copy2` 到 `research/scratch/write_test/` 再改副本。
  - 所有输出位于 `research/scratch/write_test/`、`research/scratch/rpc3_write_repro/`；MatrixSvr 仅对 scratch 输出执行 `Store`，未覆盖任何 Master/reference 文件。
  - 每项实验前后校验源文件 SHA-256；`Sinestep1_10_4mm.tim` = `738d80545584486c082a9d77cf62d4611a6568dc02b96bc503381a02b235814d`（实验前后一致）。
  - 未连接任何台架/控制器；未调用 RPC Pro 的保存功能。
- 复现脚本：`prototype/rpc3fileio_write.py`（写入原语 + 自检；运行命令见 §6）。
- 证据截图：`research/evidence/rpcpro_open/`（5 张 PNG）。

## 2. RPC3FileIO 写入语义（observed）

| 项目 | 结果 |
|---|---|
| 新建打开 | `Open(path, 1 \| 4096 \| 64)` = `rpc3ModeWrite(1) \| rpc3ModeCreate(4096) \| rpc3ShareDenyNone(64)`，文件不存在时创建 |
| 改副本打开 | `Open(copy, 2 \| 64)` = `rpc3ModeReadWrite(2) \| rpc3ShareDenyNone(64)` |
| 头写入 | `Add(key, value)` 追加；`Item[key] = value` 替换或新增；`Remove(key)` 删除（未单独测试 Remove）；值以字符串（BSTR）传入 |
| 负载写入 | `PutData(first, last, buffer)`：**1 起始**、含端点；元素类型取自 numpy dtype（`float32`→`VT_R4`，`int16`→`VT_I2`）；返回 0 表示成功；传入 `.copy()` 的连续数组 |
| 提交 | `Close()` 写出负载并保存头：必要时自动扩展头块、写入/覆盖自动键；`Abort()` 丢弃修改 |
| 自动键 | `FORMAT=BINARY_IEEE_LITTLE_END`、`NUM_HEADER_BLOCKS`、`NUM_PARAMS`、`DATE`（Close 时改写为当前时间，即使先前显式写入 DATE 也会被覆盖） |
| 头记录 | 每记录 128 字节 = 32 字节键 + 96 字节值（NUL 填充）；**值最长 96 字符，超出静默截断，不报错** |
| 头块扩展 | Close 时按最终记录数扩展：W2（51 键）→ 13 块；W3（5 键）→ 2 块；W5（52 键）仍 13 块；S1（35 键）→ 9 块 |

## 3. 写入实验（`research/scratch/write_test/`）

| 编号 | 文件 | 操作 | 结果（observed） |
|---|---|---|---|
| W1 | `W1_mod_copy.tim` | 复制 `Sinestep1_10_4mm.tim`（1 通道 FLOATING_POINT，9 帧×1024 点，51 键，13 块，43520 B）；`Open(2\|64)`；`Item['DESCRIPTION']` 改写；`PutData(1,4,[1.25,-2.5,3.75,4.0])`；`Close` | 大小不变 43520 B；`DESCRIPTION` 为新值；仅前 4 个 float 与源不同，其余 36860 B 负载逐字节相同；`rpc_io.read_tim` 前 4 点 = `[1.25,-2.5,3.75,4.0]`，其后与源相同 |
| W2 | `W2_new_full.tim` | 新建（`1\|4096\|64`）；从源复制全部头键（跳过 `NUM_HEADER_BLOCKS/NUM_PARAMS/FORMAT`，更新 `DESCRIPTION`）；`PutData(1, 9216, payload)` 一次写入全部 float32 | 最终 43520 B = 源大小；51 键 13 块；负载 36864 B 与源逐字节相同；`rpc_io.read_tim` 与源**完全相等**；`DATE` 为新时间；`FORMAT` 自动生成 |
| W3 | `W3_new_min.tim` | 新建仅 `Add('HELLO','world')` + `PutData(1,4,[1,2,3,4])` | 1040 B = 2 块×512 + 16 B；最终 5 键：`FORMAT`、`NUM_HEADER_BLOCKS`=2、`NUM_PARAMS`=5、`HELLO`、`DATE` |
| W4 | `W4_long.tim` | 新建：`SHORT`、`LONGVAL`（200 个 `x`）、`EXACT95`（95 个 `y`） | 2 块；`NUM_PARAMS`=7；COM `Item('LONGVAL')` 长度 96（截断），`EXACT95` 长度 95（保留）；无错误返回 |
| W5 | `W5_longitem.tim` | 复制 `Sinestep1` 后 `Open(2\|64)`：`DESCRIPTION` 写 300 字符、`Add('EXTRA_KEY', …)`、`Close` | 51→52 键，仍 13 块；`DESCRIPTION` 存 96 字符；负载 36864 B 不变；`rpc_io.read_tim` 正常 |
| S1 | `S1_short_2ch.tim` | 新建 2 通道 `SHORT_INTEGER` `.tim`：31 个显式键 + 4 个自动键 = 35 键；`FRAMES=3, PTS_PER_FRAME=1024, PTS_PER_GROUP=2048, CHANNELS=2, DELTA_T=0.001`，`SCALE.CHAN_1=0.5`、`SCALE.CHAN_2=0.002`，`INT_FULL_SCALE=32752`，`OPERATION=TAD`，`TIME_TYPE=DRIVE`，`FILE_TYPE=TIME_HISTORY`；`PART.CHAN_1=1, PART.NCHAN_1=2`；`MAP.CHAN_1=1, MAP.CHAN_2=2`；`DESC.CHAN_1='Probe A'`/`UNITS.CHAN_1=mm`、`DESC.CHAN_2='Probe B'`/`UNITS.CHAN_2=kN`；`PutData(1,8192,int16)` | 20992 B = 9 块×512 + 16384 B；组数 `ceil(3072/2048)=2`，每组 2 通道各 2048 点，末组每通道后 1024 点零填充；`rpc_io.read_tim` 形状 `(2, 3072)`、dt=0.001、通道名 `['1','2']`；CH1 前 5 点 `[-250.0,-249.5,-249.0,-248.5,-248.0]`、CH2 前 5 点 `[-4.0,-3.986,-3.972,-3.958,-3.944]`，与期望工程值（int16×SCALE）**完全相等**；COM `GetData(1,8192,np.int16)` 与写入原始 int16 完全相等 |
| S4a | `S4_mtx_full_rpc3fileio.mtx` | 新建复数满矩阵：`ROWS=2, COLUMNS=3, LINES=4, DELTA_F=2.5, MATRIX_TYPE=8, MATRIX_STORE=2, PARTITIONS=1`，`DESC.ROW_n/UNITS.ROW_n/DESC.COL_n/UNITS.COL_n/INT_FULL_SCALE`，48 个 float32 负载 | 3776 B = 7 块×512 + 192 B；`rpc_io.read_mtx` 读为 `full` 形状 `(5,2,3)`、delta_f=2.5、maxdiff 0；`MatrixSvr.Load` 成功（R,C,P=2,3,5，IsComplex=True），`Data()` maxdiff 0 |
| S4b | `S4_mtx_diag_rpc3fileio.mtx` | 新建对角复数矩阵：`ROWS=3, COLUMNS=4, LINES=4, DELTA_F=5.0, MATRIX_STORE=5`，24 个 float32 负载 | 4192 B = 8 块×512 + 128 B；`rpc_io.read_mtx` 读为 `diagonal-only` 形状 `(5,3,4)`、delta_f=5.0、maxdiff 0；`MatrixSvr.Load` 成功，`Data()` maxdiff 0 |

说明：矩阵头中的行/列描述键为 `DESC.ROW_n`、`UNITS.ROW_n`、`DESC.COL_n`、`UNITS.COL_n`（全大写前缀）；`DELTA_F` 缺失时 MatrixSvr 样本仍可打开（MPlotter 对 F2 显示 0.0–0.8 Hz），但自写文件显式给出 `DELTA_F`。

## 4. MatrixSvr.RPCMatrix 与 .mtx 布局（observed）

### 4.1 引擎行为

- `Store(FileName)` / `Load(FileName)` 可用；`Zeros(R,C,P)`、`SetValue(row,col,plane,value)`（1 起始）、`MakeComplex(realMatrix, imagMatrix)`（两操作数必须均为**实数**矩阵；传入复数矩阵报 `Complex constructor requires two real matrices`）、`Data()`（属性 get，必须调用；`obj.Data` 不调用得到的是 `bound_named_property`）。
- 无法直接 `SetValue(..., 1+2j)`（comtypes：`Cannot put complex in VARIANT`）；复数矩阵通过分别构建实部/虚部实数矩阵再 `MakeComplex` 生成。
- `Data()` 返回：非 1×1 复数矩阵为 `(2R, C, P)`（行方向实/虚交错），`d[0::2] + 1j*d[1::2]` 得 `(R, C, P)`，再转置为 `(P, R, C)` 即与 `rpc_io.read_mtx` 同序；1×1 矩阵 `NDimensions=1`，返回长度 `2P` 的扁平序列（按平面交错 re, im）。
- `IsDiagonalOnly` 在 `Data()` 调用前为 True/False 反映存储是否对角；调用 `Data()` 后翻为 False（须先读）。
- `Store` 约束：`LINES = NPlanes - 1`；NPlanes=5 正常；NPlanes=1 报 COMError（`'z[:,:,planes]'`）；`Zeros(3,4,2)` 产出 18 float、`LINES=1` 的无效文件（`read_mtx` 抛 `ValueError`，xcheck 跳过）；失败的 `Store` 留下 0 字节文件（已清理）。内嵌字符串：`In Store method, the number of lines, %d, is not equal to 2**k or 2**k + 1, where k >= 7`、`Size of FFT must be divisible by 4, Number of planes must be 1 + a multiple of 4`。

### 4.2 文件布局（与 24 个 `.mtx` 的 MatrixSvr `Data()` 对照 `max_abs_diff = 0`）

- 频率轴：`P = LINES + 1` 个频率平面；平面 k 对应 `k*DELTA_F`；平面 0 = DC，平面 `LINES` = Nyquist，**只存实部**（读出虚部恒 0）。
- 每个 `(row, col)` 块 = `2*LINES` 个 float32：
  `[DC, Nyquist, re(1), im(1), re(2), im(2), …, re(LINES-1), im(LINES-1)]`
  即第 0 对 = (平面 0 实部, 平面 LINES 实部)，第 k 对（k=1..LINES-1）= (平面 k 实部, 平面 k 虚部)。
- `MATRIX_STORE=2`（满矩阵）：块按**列主序**（c 外层，r 内层），块数 `COLUMNS*ROWS`，共 `2*LINES*ROWS*COLUMNS` 个 float32。`MATRIX_TYPE=8` 为 MatrixSvr 5.2 写出值；`MATRIX_TYPE=15` 见于 Master 旧文件（`4x4.mtx`、`4x4_loopback.mtx`、`12x12.mtx`、`12x12_loopback.mtx`、`Model.mtx`），两者布局相同；type-15 文件经 MatrixSvr Load/Store 后 `MATRIX_TYPE` 重写为 8，负载逐字节相同。
- `MATRIX_STORE=5`（对角紧凑）：只存 `min(ROWS, COLUMNS)` 个对角块（d=0..min-1），同样打包，共 `2*LINES*min(ROWS,COLUMNS)` 个 float32。样本：`FRFX_0_SHP.mtx`（type 8, store 5, LINES=512, 8×8, 8192 float, 39936 B）、`20x20_Loopback.mtx`（store 5, LINES=1024, 40960 float）、`simult_dsd.mtx`（1×1）、`FRFX_0_SHP` EDM 样本。1×1 的 `DSD_BANDS.mtx`/`FRF*.mtx` 等为 store 2（1×1 时满/对角等价，1024 float）。
- 实数矩阵也使用同一复数打包格式，虚部为 0（例：`A_real_2x3x5.mtx` 原始负载 `[111,115,112,0,113,0,114,0, 211,215,…]`，type 8, store 2）。

### 4.3 已知向量（`research/scratch/write_test/msvr_out/`）

- `F1_complex_2x3x5.mtx`（满复数 2×3，LINES=4，store 2，48 float，3776 B）：`Re(i,j,k)=100*(i+1)+10*(j+1)+(k+1)`，`Im(i,j,k)=0.25+i*9+j*3+k`（i=0..1, j=0..2, k=1..3；k=0、4 为 0）。原始负载前 16 个 float：`[111, 115, 112, 1.25, 113, 2.25, 114, 3.25, 211, 215, 212, 10.25, 213, 11.25, 214, 12.25, …]` → 块顺序 `(r0,c0),(r1,c0),(r0,c1),(r1,c1),(r0,c2),(r1,c2)`。
- `F2_complex_diag_3x4x5.mtx`（对角复数 3×4，LINES=4，store 5，24 float，4192 B）：`Re(i,i,k)=100*(i+1)+(k+1)`，`Im(i,i,k)=0.25+1000*i+(k+1)`（k=1..3）。原始负载：`[101,105,102,2.25,103,3.25,104,4.25, 201,205,202,1002.25,203,1003.25,204,1004.25, 301,305,302,2002.25,303,2003.25,304,2004.25]`；DC/Nyquist 的虚部（1.25/5.25）未保存（读出 0）。
- 回存对照：`F3_restore_4x4.mtx`（源 `Master/4x4.mtx`，type 15→8）、`F4_restore_FRFX.mtx`（`FRFX_0_SHP.mtx`）、`F5_restore_20x20.mtx`（`Master/20x20_Loopback.mtx`）：负载与源逐字节相同（maxdiff 0，payload equal True）；源文件 SHA-256 未变（如 `Master/4x4.mtx` = `6f76eafa469afae9874a4da4f4cd339dbfcf201f813d43ebc33d75c8119e9d31`）。
- 非对角复数虚部在 DC/Nyquist 的丢弃：测试 C（`C_complex_diag_3x4x5.mtx`）与 F2 均显示 DC/Nyquist 仅保存实部。

### 4.4 `rpc_io.read_mtx` 重写与对照

- `prototype/rpc_io.py::read_mtx` 现按 `MATRIX_STORE`（`2`=满，`5`=对角）与负载长度解码；未知存储码/长度抛 `ValueError`，不再猜测。返回 `Matrix(header, data, delta_f, layout_note, storage)`，`data` 为 `complex128` 形状 `(LINES+1, ROWS, COLUMNS)`。
- 对照脚本 `research/scratch/write_test/mtx_xcheck2.py`：24 个 `.mtx`（6 个 Master 样本 + 8 个 reference/EDM 样本 + 10 个 MatrixSvr 输出，在 32 位 + MatrixSvr COM 下）全部 OK、`max_abs_diff = 0`、`srcUnchanged=True`；无效边角 `Zeros_3x4x2.mtx` 被跳过（`read_mtx` 抛 `ValueError`）。
- `S4a/S4b`（由 RPC3FileIO 独立按布局写出，不经 MatrixSvr）：`read_mtx` 与 `MatrixSvr.Load/Data()` 均 `max_abs_diff = 0`、`IsComplex=True`。

## 5. RPC Pro 5.2 打开验证（observed）

版本：`C:\Program Files (x86)\MTS Systems Corporation\RPCPro\Bin` 下各程序 5.2.0.0，产品 5.2.0.629。仅通过命令行参数打开 scratch 生成文件；未保存；关闭后无 RPC Pro 进程残留。

| 程序（pid） | 打开文件 | 观察结果 | 截图（`research/evidence/rpcpro_open/`） |
|---|---|---|---|
| `THEditor.exe`（16276） | `research/scratch/write_test/S1_short_2ch.tim`（RPC3FileIO 从零合成，SHORT_INTEGER 2ch） | 主窗口标题 `RPC Pro, cRPC Pro and STEX Pro Software -- TH: C:\Users\Hades\Documents\rpc-rebuild\research\scratch\write_test\S1_short_2ch.tim`；曲线为 3 周期锯齿（峰值约 ±250，0–3 s），与 CH1 工程值一致；右侧文件列表显示 `1 - …\S1_short_2ch.tim`；无错误对话框 | `theditor_S1_short_2ch.png` |
| `THEditor.exe`（10936） | `research/scratch/write_test/W2_new_full.tim`（模板新建，51 键 13 块） | 标题 `… -- TH: …\W2_new_full.tim`；曲线为高密度正弦（±4 mm，0–43 s），与 Sinestep 源一致；文件列表 `1 - …\W2_new_full.tim` | `theditor_W2_new_full.png` |
| `MPlotter.exe`（8872） | `research/scratch/write_test/msvr_out/F2_complex_diag_3x4x5.mtx`（MatrixSvr 生成，对角复数） | 窗口标题 `Matrix Plotter`；图内左上路径为 `C:\Users\Hades\Documents\rpc-rebuild\research\scratch\writ…`；幅值/相位图正常（幅值约 100，相位 0）；频率轴 `[0.0, 0.8] Hz` | `mplotter_F2_complex_diag_3x4x5.png` |
| `MPlotter.exe`（18816） | `research/scratch/write_test/S4_mtx_full_rpc3fileio.mtx`（RPC3FileIO 从零写出，满复数） | 窗口标题 `Matrix Plotter`；图内路径指向该文件；幅值/相位图正常；频率轴 `[0, 10.0] Hz`（= 4 个 LINES × DELTA_F 2.5） | `mplotter_S4_mtx_full_rpc3fileio.png` |
| `MPlotter.exe`（23228） | `research/scratch/write_test/S4_mtx_diag_rpc3fileio.mtx`（RPC3FileIO 从零写出，对角复数） | 窗口标题 `Matrix Plotter`；图内路径指向该文件；幅值/相位图正常；频率轴 `[0, 20.0] Hz`（= 4 × DELTA_F 5） | `mplotter_S4_mtx_diag_rpc3fileio.png` |

- 打开前后文件未被改写：以上 5 个文件 `LastWriteTime` 仍为创建时刻（08:43–08:52，打开发生在其后），大小不变；SHA-256：
  - `S1_short_2ch.tim`：`36842534e923edd51830ea669914ee897eb507bae67ef85116005e6bd4ce5ed6`（20992 B）
  - `W2_new_full.tim`：`e9a461d15c69c02884f691e3337d50469e60b6766cf15ae69065997c8e5f9235`（43520 B）
  - `F2_complex_diag_3x4x5.mtx`：`5898c61b456e0ca852f4400fe5c3311f2adadc6f25bcbd7930658b94d7ed7c91`（4192 B）
  - `S4_mtx_full_rpc3fileio.mtx`：`151575639707ed97381bca8c29450009cf1e722a3a94b55682b216acff6a57d4`（3776 B）
  - `S4_mtx_diag_rpc3fileio.mtx`：`e4661e060e2b3047810e68a9738dc117b6ea137f01bc1215ada37dfb81e4aa4a`（4192 B）
- `prototype/rpc3fileio_write.py` 复现输出（`research/scratch/rpc3_write_repro/`）各文件哈希与上表不同是正常的，因为 `DATE` 在 Close 时写入当前时间；大小与内容校验一致。

## 6. 交付物与复现命令

- 原型/脚本：
  - `prototype/rpc3fileio_write.py`：RPC3FileIO 写入原语（`create_file`、`modify_copy`、`tim_from_template`、`synthetic_tim_2ch`、`write_mtx`）+ 自检 `selftest`（W1/W2/S1/S4a/S4b + 源哈希校验）。
  - `prototype/rpc_io.py`：`read_tim`（含半满组补齐）、`read_mtx`（按 `MATRIX_STORE=2/5` 重写）。
  - `prototype/rpc3_compare.py` → `research/evidence/rpc3fileio_probe_results.md`（已更新矩阵结论）。
  - `research/scratch/write_test/*`：各实验脚本与输出（`w_exp1..5_mtx.py`、`msvr_*.py`、`mtx_xcheck2.py` 等）。
- 自检命令（32 位，全部 PASS 的实测输出）：
  ```powershell
  uv run --no-project --managed-python --python cpython-3.11.18-windows-x86-none --with comtypes --with "numpy<2" python prototype/rpc3fileio_write.py
  ```
  输出节选：
  ```text
  [PASS] W1 modify copy (header + 4 samples): size=43520 desc='W1 modified by RPC3FileIO probe' first4=[1.25, -2.5, 3.75, 4.0] rest_equal=True
  [PASS] W2 create from template (full payload): size=43520 == src 43520; payload identical=True; read_tim equal=True
  [PASS] S1 synthetic SHORT_INTEGER 2ch .tim: size=20992 frames/groups=2 read_tim equal=True COM raw equal=True first5 ch1=[-250.0, -249.5, -249.0, -248.5, -248.0] ch2=[-4.0, -3.986, -3.972, -3.958, -3.944]
  [PASS] S4 mtx full (MATRIX_STORE=2, MATRIX_TYPE=8): size=3776 layout=full shape=(5, 2, 3) rpc_io maxdiff=0.0 MatrixSvr maxdiff=0.0 IsComplex=True
  [PASS] S4 mtx diagonal (MATRIX_STORE=5, MATRIX_TYPE=8): size=4192 layout=diagonal-only shape=(5, 3, 4) rpc_io maxdiff=0.0 MatrixSvr maxdiff=0.0 IsComplex=True
  [PASS] source reference SHA-256 unchanged: sha256=738d80545584486c…
  ALL PASS
  ```
- 只读探针报告重生成（64 位，numpy）：`uv run --no-project --managed-python --with numpy python prototype/rpc3_compare.py`。

## 7. 未验证项与剩余风险

- GUI 兼容性只覆盖 `THEditor.exe` 与 `MPlotter.exe` 的命令行打开；未测试 `ProjectManager.exe`、`THPlotter.exe`、`HeaderViewer.exe`、`HeaderEditor.exe`、`RPCProServer`/`RPC2mSrv`、nCode 以及真实台架/控制器。
- 未测试 RPC Pro 正在打开同一文件时由 RPC3FileIO 并发写入；未测试 `Remove`、`SetModifiedFlag`、`IRPC3Document.Save`、大文件（>2 GB）、`PARTITIONS>1`、多通道 FLOATING_POINT 非模板新建（仅 W2 模板新建与 S1 合成 SHORT_INTEGER）。
- 头值超出 96 字符静默截断；`Close()` 改写 `DATE`；模板新建时必须跳过/让库维护 `NUM_HEADER_BLOCKS`/`NUM_PARAMS`/`FORMAT`。这些行为是库的当前实测行为，不保证所有旧版本一致。
- MatrixSvr `Store` 对平面数敏感（NPlanes 须为 `1 + 4k` 量级；NPlanes=1 失败；NPlanes=2 产生无效文件）；`MakeComplex` 仅接受实数矩阵；旧 `MATRIX_TYPE=15` 经 MatrixSvr 重存会改写为 `MATRIX_TYPE=8`（仅在 scratch 输出上验证，未覆盖原始 Master 文件）。
- `THEditor`/`MPlotter` 为交互式编辑器，本次未保存且 mtime 未变，但今后只应在 scratch 副本上打开，不得用于原始参考数据。
