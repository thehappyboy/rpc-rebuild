# 原始时历全量边界核验（M0 实证）

> 日期：2026-12-22　范围：`reference/` 下全部 `.tim`/`.drv`/`.rsp`（共 179 个文件，含 `case1–case6` 全部 23 个案例文件）
> 方法：只读扫描，未修改任何原始文件，未连接控制器或仿真器。复现脚本位于 `research/scratch/audit_raw_tim.py`。

## 1. 核心结论 [实测]

- **总计扫描**：`179` 个原始时历文件，常规整数 `FRAMES` 解码通过 `163` 个，非整数 `FRAMES` 触发解析失败 `16` 个。
- **`case1–case6` 全部 23 个文件 23/23 通过解码**：无多余尾字节（`extra_bytes = 0`）、无 NaN/Inf、无缺失 `UNITS`/`SCALE`、无 int16 满量程削波、无重复头键、`PARTITIONS = 1`、`INT_FULL_SCALE = 32752`。
- **新发现的真实格式边界（M1 解码器必须显式处理）**：
  1. **`FORMAT` 变体**：除 `BINARY_IEEE_LITTLE_END` 外，实测存在 `FORMAT = BINARY`（`case1/Fig8_11ch_BigStr_kN_204p8_edt.tim`，由 `nCODE DACREM Creation` 生成）；MTS 官方手册 `RPC_File_Formats.pdf` 确认 `BINARY` 与 `BINARY_IEEE_LITTLE_END` 处理方式相同。
  2. **`DATA_TYPE` 变体**：`SHORT_INTEGER`（23 份案例文件、MTS329 培训数据、`VIRTUALRPC.DRV`）与 `FLOATING_POINT`（EDM 全部样本）。
  3. **奇帧末组零填充**：共 `5` 个文件存在末组填充（含 `case5/Rear_Brk_FRFX_1_DRV.tim` 与 `_RSP.tim`，以及 3 份 MTS329 培训文件），均满足 `PTS_PER_FRAME=1024, PTS_PER_GROUP=2048` 且奇数帧，末组后 `1024` 点非零计数均为 `0`。统计、切片和辨识必须只取 `FRAMES × PTS_PER_FRAME` 个有效样本。
  4. **`REPEATS` 字段**：共 `17` 个文件带有 `REPEATS = 1` 或 `2`（覆盖 `case3`、`case5 simult/loopback`、`case6` 全部 10 个文件及 EDM `simult_drv.tim`），表示激励重复结构，必须保留供辨识与 Control Band Estimator 校验。
  5. **`FRAMES = "<A>:<B>"` 不完整采集标记（16 个 EDM 响应文件）**：全部 16 个失败样本均为 EDM 浮点响应文件，头字段形如 `FRAMES = 2:21`、`3:12`、`1:12`、`9:9`。其文件负载字节数等于 `B × PTS_PER_FRAME × CHANNELS × 4`；实测抽检（`9:9`、`2:21`、`3:12`、`1:12`）显示仅前 `A` 组非零，其余 `B - A` 组全为 `0.0`（与手册 `Resume at aborted frame` 场景一致；具体 `A` 是否可能包含半满末帧属[未知]）。**M1 解析器禁止把 `B` 静默当作有效帧数，也禁止直接崩溃；必须解析并标记 `INCOMPLETE_ACQUISITION`，默认阻断自动辨识。**
  6. **头字段语义陷阱**：
     - `UNITS` 存在大小写混用（`kN` / `kn`、`G` / `g's`）、方向内嵌（`kN +Aft`、`kNm +About_Aft`）与工程量/电压混用（`case6/simult_L0_rsp_2ch_ext.tim`：`DESC='Vert 1 Accel'` 但 `UNITS='Volts'`）。
     - `LOWER_LIMIT`/`UPPER_LIMIT` 在部分文件为归一化比例（如 `[-1, 1]` 或 `[-0.944287, 0.944287]`），在 nCode 导出文件中为 `[-1000, 1000]`，**绝不能当作工程满量程（`FullScale`）**；16 位整型编码满量程为 `SCALE.CHAN_n × INT_FULL_SCALE`。

## 2. `case1–case6` 全部 23 份案例文件清单与 SHA-256 [实测]

| 案例文件 | FORMAT | DATA_TYPE | TIME_TYPE | Ch | fs (Hz) | FRAMES | PPF / PPG | 有效点数 | 尾组填充 | REPEATS | SHA-256（前 16 位） |
|---|---|---|---|---:|---:|---:|---|---:|---:|---:|---|
| `case1/4Chan Desired Accel.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 4 | 512.0 | 70 | 2048 / 2048 | 143360 | 0 | 0 | `2f8d942ad130b968` |
| `case1/4Chan Vert System Displacement.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 4 | 512.0 | 70 | 2048 / 2048 | 143360 | 0 | 0 | `98feeca6db47e478` |
| `case1/Fig8_11ch_BigStr_kN_204p8_edt.tim` | `BINARY` | `SHORT_INTEGER` | `RESPONSE` | 11 | 204.8 | 12 | 1024 / 2048 | 12288 | 0 | 0 | `9493ec795c6758e1` |
| `case2/10 Chan Rsp.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 10 | 512.0 | 72 | 2048 / 8192 | 147456 | 0 | 0 | `85e0f96649fa421a` |
| `case3/simult_drv.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 20 | 204.8 | 301 | 1024 / 1024 | 308224 | 0 | 2 | `194c1ee47d4ae88a` |
| `case3/simult_rsp_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 20 | 204.8 | 301 | 1024 / 1024 | 308224 | 0 | 2 | `607ccc5d4854d43e` |
| `case4/BRAKES_8CHAN_14_DRV.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 8 | 204.8 | 34 | 1024 / 2048 | 34816 | 0 | 0 | `ec1e83371b89299f` |
| `case5/Rear_Brk_FRFX_1_DRV.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 8 | 204.8 | 81 | 1024 / 2048 | 82944 | 1024 | 0 | `6be1a33900ef91cd` |
| `case5/Rear_Brk_FRFX_1_RSP.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 8 | 204.8 | 81 | 1024 / 2048 | 82944 | 1024 | 0 | `b4cbb6b21c23da3f` |
| `case5/simult_drv.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 21 | 409.6 | 316 | 2048 / 2048 | 647168 | 0 | 2 | `eeabf651b88af3f5` |
| `case5/simult_loopback_DRV.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 4 | 204.8 | 61 | 1024 / 1024 | 62464 | 0 | 2 | `4e3ae13fd684d798` |
| `case5/simult_loopback_RSP.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 4 | 204.8 | 61 | 1024 / 1024 | 62464 | 0 | 2 | `e0f4f39dc848265b` |
| `case5/simult_rsp.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 28 | 409.6 | 316 | 2048 / 2048 | 647168 | 0 | 2 | `11cfbb46972f0fd2` |
| `case6/simult_L0_drv_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `0948c66267ffc5ac` |
| `case6/simult_L0_rsp_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `1d04c3621ee32a05` |
| `case6/simult_L100_drv_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `53a0f26b54f4c729` |
| `case6/simult_L100_rsp_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `256369b4e3bb84e5` |
| `case6/simult_L150_drv_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `0948c66267ffc5ac` |
| `case6/simult_L150_rsp_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `631c5b985e55445e` |
| `case6/simult_L50_drv_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `0948c66267ffc5ac` |
| `case6/simult_L50_rsp_2ch_ext.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 2 | 204.8 | 37 | 1024 / 1024 | 37888 | 0 | 1 | `65a1b1ce22795005` |
| `case6/simult_eri_16chan_rsp.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `RESPONSE` | 16 | 512.0 | 193 | 2048 / 2048 | 395264 | 0 | 2 | `580fd8339010ebcc` |
| `case6/simult_eri_drv.tim` | `BINARY_IEEE_LITTLE_END` | `SHORT_INTEGER` | `DRIVE` | 16 | 512.0 | 193 | 2048 / 2048 | 395264 | 0 | 2 | `5789f43081ce280e` |

### 2.1 完整 SHA-256（23 份案例文件）

```text
2F8D942AD130B968C71F6571E83FC53035503F80708C569B8351920A3549251F  case1/4Chan Desired Accel.tim
98FEECA6DB47E478FBB28AEA82DBB5377B5513F789CD1514C172CD9BCF5F94D6  case1/4Chan Vert System Displacement.tim
9493EC795C6758E130C01CFBA3DBC303AD59488B8A74FE62F4FB1DF219BB017A  case1/Fig8_11ch_BigStr_kN_204p8_edt.tim
85E0F96649FA421AE2CCC797AF333ADC0C56AB6453D314783F1D9678BB3EFEFA  case2/10 Chan Rsp.tim
194C1EE47D4AE88A5EE6426BD9E20EAA9C2A9F6F62D7937595ECB1AED279F0FD  case3/simult_drv.tim
607CCC5D4854D43EB3FF2408239B784B19BDE89252037C8002BE969BBCF6C071  case3/simult_rsp_ext.tim
EC1E83371B89299FFD6A326A2920F1CF6DF5867B3CEB0AE9E26EEEA71EAFDA37  case4/BRAKES_8CHAN_14_DRV.tim
6BE1A33900EF91CD842DF325937FEE3B9816226D943514257B5FD860E25C8DCD  case5/Rear_Brk_FRFX_1_DRV.tim
B4CBB6B21C23DA3F3C5A5705CE9511C659CD84074B227BE6F1B1BB4F695303D3  case5/Rear_Brk_FRFX_1_RSP.tim
EEABF651B88AF3F5FC6E702FA3EF3D0C7D7153367798467E1BF4263469D4FBFB  case5/simult_drv.tim
4E3AE13FD684D7982BB24538E5D867CEF64AA3DE4D725CA568EEA01EF3D736B6  case5/simult_loopback_DRV.tim
E0F4F39DC848265BAE9E9EC213346A9CB21B6CCDC4DD7C7F59D659347DA49E4D  case5/simult_loopback_RSP.tim
11CFBB46972F0FD2DCE9A6034E1D5C0189B5FB4BCB58849C95873FF2D8A1707B  case5/simult_rsp.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L0_drv_2ch_ext.tim
1D04C3621EE32A0570A38E114F72C35B26C5C3FE1E9F67732A0C99ADFEB51975  case6/simult_L0_rsp_2ch_ext.tim
53A0F26B54F4C7299F6B451265BCFFA9A2D9461ADE005713E7B8D9B448D855B8  case6/simult_L100_drv_2ch_ext.tim
256369B4E3BB84E5C38A57725EA690C17BBC8B724EBBD01198CFBA29BFBC58DE  case6/simult_L100_rsp_2ch_ext.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L150_drv_2ch_ext.tim
631C5B985E55445E1CBCD92ABB8D4721C3A808106F2EB31E7399497D5AC6C232  case6/simult_L150_rsp_2ch_ext.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L50_drv_2ch_ext.tim
65A1B1CE2279500554A0D0273DD41CA90FD15B1539AC2D43BBC59C76B2082D54  case6/simult_L50_rsp_2ch_ext.tim
580FD8339010EBCC1823166E9A853503314EAC6B742C94ECFE515D2A5D998192  case6/simult_eri_16chan_rsp.tim
5789F43081CE280E3B4A5CD6035844055BB2EA32726A2814ED9E06E21533E520  case6/simult_eri_drv.tim
```

## 3. 16 份 `FRAMES = "a:b"` 样本清单 [实测]

| 相对路径（`reference/` 下） | 文件大小 (B) | `FRAMES` | 抽检非零组（0 起始） |
|---|---:|---|---|
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_mount_y/Sinestep1_10_4mm_rsp.tim` | 118784 | `9:9` | `[0..8]`（9/9） |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_mount_z/Sinestep1_10_4mm_rsp.tim` | 118784 | `8:9` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/left_x/Sinestep1_10_4mm_rsp.tim` | 118784 | `9:9` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/rear_mount_x/Sinestep1_10_4mm_rsp.tim` | 118784 | `9:9` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/rear_mount_y/Sinestep1_10_3mm_rsp.tim` | 118784 | `9:9` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/rear_mount_y/noise_0to35hz2n_2_rsp.tim` | 266240 | `2:21` | `[0, 1]`（2/21，其余全 0） |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/rear_mount_z/Sinestep1_10_4mm_rsp.tim` | 118784 | `8:9` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_y/Sinestep1_12_4mm_rsp.tim` | 131072 | `9:10` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_y/Sinestep1_15_4mm_rsp.tim` | 131072 | `8:10` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_y/Uniaxial_Z_SISO_DRV_5mm_rsp_2.tim` | 155648 | `2:12` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinestep1_15_4mm_rsp.tim` | 131072 | `10:10` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinestep1_20_4mm_rsp.tim` | 143360 | `9:11` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinestep1_30_4mm_rsp.tim` | 155648 | `9:12` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinestep1_30_5mm_rsp.tim` | 155648 | `1:12` | 未逐组抽检 |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinesweep1_30_10mm_rsp.tim` | 155648 | `1:12` | `[0]`（1/12，其余全 0） |
| `RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Uniaxial_Z_SISO_DRV_5mm_rsp.tim` | 155648 | `3:12` | `[0, 1, 2]`（3/12，其余全 0） |

## 4. 未验证边界 [未知]

- `BINARY_IEEE_BIG_END`、`ASCII` 格式及 `PARTITIONS > 1`、`HALF_FRAMES = 1` 在当前 179 份本地样本中均为 0 例；M1 需按手册契约显式拒绝未知或未验证的布局，禁止静默猜测。
- `FRAMES = "a:b"` 中第 `a` 帧内部是否存在未采满的尾段零值尚未逐点复核；进入 M1 规格时默认将该类文件标记为 `INCOMPLETE_ACQUISITION` 且阻断自动建模。
- 本轮未测试超大文件（> 2 GB）或非 ASCII 路径下的内存映射性能；该项归入 M1 性能实测。
