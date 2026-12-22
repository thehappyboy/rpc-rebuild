# 方案复核证据 · 案例、原型与 H1 参考

基准提交 `32a07a9`。本轮整理只读核对目录、文件头、源码与 SHA-256，整理前一轮在内存中进行的独立复算。未更改原型、原始样本或安装环境，未运行控制器或仿真器。数值复算没有保存可执行脚本，本次未新增代码。

## 1. 案例清点与配对

在项目根目录执行以下只读 PowerShell 命令可核对数量、文件名和摘要。

```powershell
Get-ChildItem 'reference/RPC Technology/1_Tools/8_Case Signals/case*/*.tim' -File | Group-Object DirectoryName | Select-Object Name,Count
Get-ChildItem 'reference/RPC Technology/1_Tools/8_Case Signals/case4' -Recurse -File | Select-Object Name,Length
Get-ChildItem 'reference/RPC Technology/1_Tools/8_Case Signals/case5/*.tim','reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/Sinesweep1_30_5mm_rsp.tim','reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/right_mount_z/*DtoF*mtx','prototype/rpc_io.py','prototype/spike_analysis.py' -File | Get-FileHash -Algorithm SHA256
```

- **已核对**。case1 至 case6 的时历数依次为 3、1、2、1、6、10，共 23 个。此前“22 个”记录没有逐文件清单，不能据此推断何时增减了哪个文件。也未重跑全部 23 个解析测试。
- **case4** 有驱动、整形矩阵和 Setup，无配对响应。**case5** Rear_Brk 的驱动与响应均为 8 路、81 帧、1024 点/帧，采样间隔 4.882813E-003 s。每通道 82,944 个有效点。驱动尾组布局有[既有 COM 对照](rpc3fileio_probe_results.md)。
- **case5 simult** 的驱动与响应为 21 和 28 路，均 316 帧、2048 点/帧。驱动含 in、lbf，响应含 kN、kNm、uE、Deg、inch。前 20 路响应为四轮各五个载荷分量，后八路为应变、角度、位移等。通道描述无法证明控制角色。
- **原型边界**。[spike_analysis.py](../../prototype/spike_analysis.py) 第 33、41 行使用标准差，第 49 行评估加微小对角项后的输入谱条件数，第 61 行残差分支未启用，第 69 行按存在混合量纲的 FRF 幅值排序。不能由此宣称已验证多重相干、FullScale 逆、通道主导性或迭代稳定性。脚本末尾写出数组，本轮未运行。

## 2. EDM 单通道频响复算

**已核对头信息**。right_mount_z 下 `Sinesweep1_30_5mm_rsp.tim` 为 3 通道浮点数据，12 帧，每帧及每组均 1024 点。取第 1 路 Axial Displacement（mm）为 x，第 2 路 Axial Load（N）为 y。四份同名前缀 DtoF FRF 矩阵均为 1×1，LINES=512，DELTA_F=0.2 Hz，单位 N/mm。PARENT 字段为空。

**前轮复算方法**。按小端浮点和分组顺序还原时历。以首样本为起点，1024 点一段，步长 307 点，仅取完整段，不去均值。Hamming 与 Hann 使用对称窗，余弦分母为 1023。矩形窗系数为 1。对加窗后的各段做负指数 DFT，逐频点用 Σ(Y·conj(X))/Σ|X|² 求 H1。矩阵按 DC、Nyquist、各正频率实部和虚部读取。在索引 5 至 150（含两端，名义 1–30 Hz）计算 ‖H估计 − H参考‖₂ / ‖H参考‖₂。

| 文件名中的窗标记 | 复数相对二范数误差 |
|---|---:|
| hamming_5s_70% | 0.9162% |
| hanning_5s_70% | 1.0783% |
| Rectangular_5s_70% | 1.5012% |

**首轮边界**。当时仅凭同名前缀、单位和数值接近将其列为候选参考。无窗标记的矩阵未用于首轮比较。以上数值不作为容差或算法等价证明。

**后续补证**。[原版工程日志 §2.2](rpcpro_inventory.md)已定位四次 Channel FRF 的输入名称、通道、窗及移动量字段，并对比 307 点和 717 点步长，补算无窗标记矩阵。旧记录的 307 点仅为首轮假设，不能把文件名中的 70% 直接认作重叠率。

## 3. 输入 SHA-256

```text
DF83D00CCF18AA11E1F8E9273FCB88C921ABF98F977C25B01BC5E2F7D12A6A53  Sinesweep1_30_5mm_rsp.tim
F8F324432A1A3E796EC9D55F850A44B122213C1E35F8DCABA2EC9C222737658F  Sinesweep1_30_5mm_rsp_DtoF_FRF_hamming_5s_70%.mtx
83DF718A396DF35691EFCB618247BC674AEEF074CBD0A363B61907569ACC525A  Sinesweep1_30_5mm_rsp_DtoF_FRF_hanning_5s_70%.mtx
E164F63930292BAB5950CDDB7ED28F3C2AD28971410B697F7C9C0AD9000F7816  Sinesweep1_30_5mm_rsp_DtoF_FRF_Rectangular_5s_70%.mtx
8AF3EEE151EBF0292F906EADBCBC8883608CA768E949974EB04C2DC194962CA7  Sinesweep1_30_5mm_rsp_DtoF_FRF.mtx
6BE1A33900EF91CD842DF325937FEE3B9816226D943514257B5FD860E25C8DCD  Rear_Brk_FRFX_1_DRV.tim
B4CBB6B21C23DA3F3C5A5705CE9511C659CD84074B227BE6F1B1BB4F695303D3  Rear_Brk_FRFX_1_RSP.tim
EEABF651B88AF3F5FC6E702FA3EF3D0C7D7153367798467E1BF4263469D4FBFB  simult_drv.tim
4E3AE13FD684D7982BB24538E5D867CEF64AA3DE4D725CA568EEA01EF3D736B6  simult_loopback_DRV.tim
E0F4F39DC848265BAE9E9EC213346A9CB21B6CCDC4DD7C7F59D659347DA49E4D  simult_loopback_RSP.tim
11CFBB46972F0FD2DCE9A6034E1D5C0189B5FB4BCB58849C95873FF2D8A1707B  simult_rsp.tim
EC91FE44C398D299B067029E11AAC540AFEC5223285A505F338A9D4797A3C0BA  rpc_io.py
6C487EF0F1FDF64E4315EA3BEC2340EB2C2AE64B4FCEB3EB23BE64E465709A21  spike_analysis.py
```
