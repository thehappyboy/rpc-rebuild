# 领域模型复核记录

[领域模型与业务约束](../../docs/09_领域模型与业务约束.md) · [架构与版本关系](../../docs/04_软件架构与技术栈设计.md) · [试验流程](../../docs/07_工程师全流程与产品决策.md)

复核时分支为 main，基准提交 `32a07a9705ce5e66dce9e5ce58e71206ccd77da1`。工作区已有未提交方案，复核采用当时工作区内容，不能用基准提交单独重建全部方案。未改动原型、原始文件或软件配置，未连接仿真器和实机。

## 1. 决策与约束核对

| 依据 | 复核发现 | 本轮处理 |
|---|---|---|
| AGENTS.md、ADR-0001、03 | 当前只允许本机仿真。历史执行资料、仿真与真实台架的证据强度不同 | 记录原始来源，仿真只形成离线候选。跨场次复用不产生实机授权 |
| ADR-0002、04、07 | 可移植项目和重建索引要求保留文件之外的标识和上下游依赖 | 区分内容、采集记录、路面片段和数据集。目录结构只负责导航 |
| ADR-0003、0005、01、08 | 交互、节点和 Agent 可以提出相同业务请求。不能因入口不同跳过条件 | 建模时区分处理、辨识、迭代和计量，按用途判断证据是否充分 |
| ADR-0004、04、06 | 迭代须绑定控制目标，而单独体检和前向辨识可以先进行 | 明确 Run 在本项目中指迭代运行。处理批次、执行尝试和耐久场次分别建模 |
| ADR-0006、07、08 | 原版可以从外部引入驱动。外来文件的可见性不能自动赋予验收资格 | 可以先浏览、核对和草拟计划。保留原验收来源，不补造开发轮次 |
| 用户本轮工程规则 | 原“换件后统一复核模型与驱动”没有区分开发和耐久阶段 | 分载荷建模与迭代。核心部件配置及载荷不变时跨工况共享 FRF。迭代后换车、换件或故障复试引用对应最终驱动，场次分开 |
| 00、02、05 与原型 | 文件头能够说明存储与样本结构，不能证明实物安装、配对同步、真实控制角色或模型适用性 | 保留已知、未核实和未验证的差异。工程阈值和实际复试用量由相应规范决定 |

新增 ADR-0007、0008 分别说明复现方案版本和分载荷复用边界。原 ADR-0001–0006 不变。车型数量、已有工作空间或原版 _FIN 后缀均不作为新项目的执行限制或审批凭证。

## 2. 只读文件头与原型检查

在案例目录检查了 23 份时历文件头，TIME_TYPE 为 DRIVE 的 10 份，RESPONSE 的 13 份。上游早期“22 个”记录不用于声明完整解析覆盖。下表数值直接来自头字段，点数按 FRAMES × PTS_PER_FRAME 计算。单位与 MAP、DESC 只展示第 1 通道。

| 案例 | 文件 | 类型 | 通道数 | 有效点数/通道 | 点/组 | 采样间隔 s | 单位 | MAP | DESC |
|---|---|---|---:|---:|---:|---:|---|---|---|
| case1 | 4Chan Desired Accel.tim | RESPONSE | 4 | 143360 | 2048 | 1.953125E-003 | g's | 5 | LF Spindle Vrt Accel +UP |
| case1 | 4Chan Vert System Displacement.tim | RESPONSE | 4 | 143360 | 2048 | 1.953125E-003 | Inches | 1 | Left Front Vert Disp |
| case1 | Fig8_11ch_BigStr_kN_204p8_edt.tim | RESPONSE | 11 | 12288 | 2048 | 4.882813E-003 | kN +Aft | 1 | CAB001 Left Front Longitudinal Force on Wheel Hub (Fx) |
| case2 | 10 Chan Rsp.tim | RESPONSE | 10 | 147456 | 8192 | 1.953125E-003 | g's | 1 | LF Spindle Vrt Accel +UP |
| case3 | simult_drv.tim | DRIVE | 20 | 308224 | 1024 | 4.882813E-003 | in | LF Vert | LF Vert |
| case3 | simult_rsp_ext.tim | RESPONSE | 20 | 308224 | 1024 | 4.882813E-003 | lbf | 1 | LF WFT Fz - 3 |
| case4 | BRAKES_8CHAN_14_DRV.tim | DRIVE | 8 | 34816 | 2048 | 4.882813E-003 | mm | 1 | Left Front Vert |
| case5 | Rear_Brk_FRFX_1_DRV.tim | DRIVE | 8 | 82944 | 2048 | 4.882813E-003 | mm | 9 | Left Rear Vert |
| case5 | Rear_Brk_FRFX_1_RSP.tim | RESPONSE | 8 | 82944 | 2048 | 4.882813E-003 | G | 3 | LRVA |
| case5 | simult_drv.tim | DRIVE | 21 | 647168 | 2048 | 2.441406E-003 | in | L F Vert | L F Vert |
| case5 | simult_loopback_DRV.tim | DRIVE | 4 | 62464 | 1024 | 4.882813E-003 | Volts | 1 | Channel 1 |
| case5 | simult_loopback_RSP.tim | RESPONSE | 4 | 62464 | 1024 | 4.882813E-003 | Volts | 1 | Channel 1 |
| case5 | simult_rsp.tim | RESPONSE | 28 | 647168 | 2048 | 2.441406E-003 | kN | 1 | LF Fx |
| case6 | simult_eri_16chan_rsp.tim | RESPONSE | 16 | 395264 | 2048 | 1.953125E-003 | kN | 1 | LF WFT Fx-1 |
| case6 | simult_eri_drv.tim | DRIVE | 16 | 395264 | 2048 | 1.953125E-003 | kN | Left Long Comp | Left Long Comp |
| case6 | simult_L0_drv_2ch_ext.tim | DRIVE | 2 | 37888 | 1024 | 4.882813E-003 | mm | 1 | Vert Drive |
| case6 | simult_L0_rsp_2ch_ext.tim | RESPONSE | 2 | 37888 | 1024 | 4.882813E-003 | Volts | 1 | Vert 1 Accel |
| case6 | simult_L100_drv_2ch_ext.tim | DRIVE | 2 | 37888 | 1024 | 4.882813E-003 | mm | 1 | Vert Drive |
| case6 | simult_L100_rsp_2ch_ext.tim | RESPONSE | 2 | 37888 | 1024 | 4.882813E-003 | Volts | 1 | Vert 1 Accel |
| case6 | simult_L150_drv_2ch_ext.tim | DRIVE | 2 | 37888 | 1024 | 4.882813E-003 | mm | 1 | Vert Drive |
| case6 | simult_L150_rsp_2ch_ext.tim | RESPONSE | 2 | 37888 | 1024 | 4.882813E-003 | Volts | 1 | Vert 1 Accel |
| case6 | simult_L50_drv_2ch_ext.tim | DRIVE | 2 | 37888 | 1024 | 4.882813E-003 | mm | 1 | Vert Drive |
| case6 | simult_L50_rsp_2ch_ext.tim | RESPONSE | 2 | 37888 | 1024 | 4.882813E-003 | Volts | 1 | Vert 1 Accel |

- D01–D02。两个目录同时有 simult_drv.tim，通道数和采样间隔不同。case4 仅有一份驱动时历，未见对应响应。
- D03。Rear_Brk 两份时历都是 81 × 1024 点，组大小 2048 点。41 组共容纳每通道 83,968 点，末组有 1,024 个填充位置。文件头不能证明同步，既有解码对照见 [RPC3FileIO 记录](rpc3fileio_probe_results.md)。
- D04。case5 的 simult 配置为 21 路驱动和 28 路响应。头字段不足以推出响应优先级。
- D05–D06。case6 的四组 L 文件同为 2 通道、37,888 点、相同采样间隔。响应描述中含 Accel，单位仍为 Volts。L0、L50、L100、L150 的物理含义未从名称推断，不能把它们直接映射为空载、半载、满载。
- [rpc_io.py](../../prototype/rpc_io.py) 的 read_tim 按 FRAMES 和 PTS_PER_FRAME 截取，显示名优先取 MAP 再取 DESC。部分首列 MAP 是数字，可能与工程名称完全不同。原型提供解码参考，未实现通道物理身份、试件或场次管理。[spike_analysis.py](../../prototype/spike_analysis.py) 是估计原型，不作为领域验收证据。

## 3. 纸面走查

以下是规则推演，并未运行目标软件。所有工况、代号及故障均为示例。

| 操作 | 新增或改变的对象 | 必须保持不变 |
|---|---|---|
| 甲车按规范在空载和 GVW 分别开发路面 A | 两种载荷各自的前向版本、复现方案、迭代与结果 | 工况之间不交叉引用另一载荷的驱动 |
| 甲车 GVW 同一核心部件配置开发路面 B | 新目标、独立迭代及结果 | 已有 GVW 前向模型可共用，路面 A 历史不动 |
| 改为乙车执行已完成的 GVW 路面 A | 新场次、乙车状态、监控与计量记录 | 引用同一最终驱动版本，甲车开发身份不变，迭代增量为零 |
| 乙车样件故障后换件复试 | 新件身份、关联原故障的场次、复试范围与结论 | 仍用原驱动，原件用量、失败事实和原开发证据不变 |
| 只是换班，重复导入同一执行记录 | 交班记录，必要时补充新证据 | 不虚增场次、通过次数与有效用量 |

## 4. 复核方式与 SHA-256

项目根目录执行只读命令。原始时历头每条 128 字节，前 32 字节为键，后 96 字节为值，按 NUM_HEADER_BLOCKS 限定读取范围。复核时仅取上表所需字段，未输出其他项目元数据。真实文件仅在本机可用。

```powershell
Get-ChildItem 'reference/RPC Technology/1_Tools/8_Case Signals/case*/*.tim' -File | Group-Object DirectoryName | Select-Object Name,Count
Get-ChildItem 'reference/RPC Technology/1_Tools/8_Case Signals/case*/*.tim' -File | Sort-Object FullName | Get-FileHash -Algorithm SHA256
Get-FileHash -LiteralPath 'prototype/rpc_io.py','prototype/spike_analysis.py' -Algorithm SHA256
Select-String -Path 'prototype/rpc_io.py' -Pattern 'FRAMES|PTS_PER_FRAME|PTS_PER_GROUP|MAP.CHAN|DESC.CHAN'
```

下表 case 路径相对 `reference/RPC Technology/1_Tools/8_Case Signals/`，prototype 路径相对仓库根目录。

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
580FD8339010EBCC1823166E9A853503314EAC6B742C94ECFE515D2A5D998192  case6/simult_eri_16chan_rsp.tim
5789F43081CE280E3B4A5CD6035844055BB2EA32726A2814ED9E06E21533E520  case6/simult_eri_drv.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L0_drv_2ch_ext.tim
1D04C3621EE32A0570A38E114F72C35B26C5C3FE1E9F67732A0C99ADFEB51975  case6/simult_L0_rsp_2ch_ext.tim
53A0F26B54F4C7299F6B451265BCFFA9A2D9461ADE005713E7B8D9B448D855B8  case6/simult_L100_drv_2ch_ext.tim
256369B4E3BB84E5C38A57725EA690C17BBC8B724EBBD01198CFBA29BFBC58DE  case6/simult_L100_rsp_2ch_ext.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L150_drv_2ch_ext.tim
631C5B985E55445E1CBCD92ABB8D4721C3A808106F2EB31E7399497D5AC6C232  case6/simult_L150_rsp_2ch_ext.tim
0948C66267FFC5ACBD92AD38528D2F7E04B168E2B33D36344FDA8A3C85AD0A39  case6/simult_L50_drv_2ch_ext.tim
65A1B1CE2279500554A0D0273DD41CA90FD15B1539AC2D43BBC59C76B2082D54  case6/simult_L50_rsp_2ch_ext.tim
EC91FE44C398D299B067029E11AAC540AFEC5223285A505F338A9D4797A3C0BA  prototype/rpc_io.py
6C487EF0F1FDF64E4315EA3BEC2340EB2C2AE64B4FCEB3EB23BE64E465709A21  prototype/spike_analysis.py
```
