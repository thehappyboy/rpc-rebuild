# 重构蓝图：开放 RPC 工作台 + Agent 副驾

> 目标：保留 793 实时控制的确定性，把 **数据、分析、迭代决策、编排、报告** 重构成开放、可测、可回放的现代平台，并让 Agent 在受控边界内做迭代调参、信号分析与诊断。
> 依据：`docs/00_资料与现状盘点.md`。
> **最新定型架构基线（2026-12-22）**：经进一步明确产品目标（**不做 1:1 复刻、根治大项目卡顿、单一 Python 高速主栈、先线性后非线性、第一阶段专注重构 RPC Pro 并预留模块化插件槽位以便后续将 793 能力作为模块并入**），具体技术栈、反卡顿目录规范与模块接口契约以 **[`docs/04_软件架构与技术栈设计.md`](04_软件架构与技术栈设计.md)** 为准。

## 1. 结论先行

1. **重构边界与台架通用性**：不重写 793 实时控制环与液压安全联锁。重构对象是 793/RPC Pro 之上的 **离线与近线层**（数据、DSP、迭代监督、编排、交互）。**架构保持台架拓扑无关（Rig-Topology Agnostic）**：MTS 793 + RPC Pro 适用于多种台架——包括 **MTS 320（四立柱轮耦合道路模拟试验台）**、**MTS 329（24 通道轴耦合道路模拟试验台）**、MAST 多轴台及制动/零部件台架；内核统一面向通用 `N 驱动 × M 响应` 矩阵与多通道时历，具体台架的通道编组、对称关系、耦合分区与现场 SOP 通过声明式 `RigProfile`（台架配置模板）注入，绝不硬编码单一台架假设。
2. **核心思想：确定性内核 + 有界 Agent**。实时与数值计算全部由确定性的 DSP/迭代引擎完成；Agent 只在两次迭代之间做"观察 → 诊断 → 提议"，所有写台架动作经确定性监督器与人工审批。
3. **两条落地路径并行**：
   - **旁路**：用 `VirtualRPC.drv/.rsp` 文件握手 + 自研迭代引擎，先脱离 RPC Pro 在数字孪生上跑通闭环；
   - **嵌入**：短期继续把 RPC Pro/793 当执行器，把 Agent 做成只读分析/报告与参数建议工具。
4. **第一阶段可量化验收**：在 case1–case6 真实信号与虚拟台架上，FRF/相干/逆矩阵与 RPC Pro 输出逐元素对齐；迭代收敛所需次数不劣于人工基线，并全程可回放。

---

## 2. 目标架构

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 交互层  Web/桌面工作台 · Notebook · Chat(Agent) · 报告导出(HTML/PDF/Excel)    │
├─────────────────────────────────────────────────────────────────────────────┤
│ Agent 层（非实时，有界）                                                      │
│  编排器(状态机/工作流) → 迭代副驾 · 数据编辑副驾 · 模型体检 · 分析师           │
│  MCP Tool Server（强类型工具，读/算/提议/受控写 四级）                         │
│  知识与记忆：SOP/判据/历史迭代/参数变更理由（可检索、带证据 ID）                 │
├─────────────────────────────────────────────────────────────────────────────┤
│ 监督与安全层（确定性，Agent 不可绕过）                                         │
│  驱动/响应/损伤/RMS 限值 · 速率与幅值包络 · 每次下发前检查 · 审批令牌 · 审计日志 │
├─────────────────────────────────────────────────────────────────────────────┤
│ 工作流/实验管理层                                                             │
│  不可变运行记录(Run) · 内容哈希工件 · 数据血缘 DAG · 参数集版本 · 回放         │
├─────────────────────────────────────────────────────────────────────────────┤
│ 计算层（纯函数、可单测、可并行）                                                │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐ ┌──────────────────────┐ │
│  │ 预处理/校验    │ │ 频谱/FRF/相干 │ │ 逆模型        │ │ 迭代引擎              │ │
│  │ 尖峰/跳变/掉落 │ │ H1/H2/Hv     │ │ 缩放校正+SVD  │ │ 初始驱动·误差·增益     │ │
│  │ 去均值/偏置/   │ │ 多重/偏相干   │ │ 控制频带/分区 │ │ Turbo(Drive/Rsp/Dual/ │ │
│  │ 滤波/taper     │ │ 条件数诊断    │ │ clip/前向滤波 │ │ TVT)·区域·网格搜索    │ │
│  └──────────────┘ └──────────────┘ └──────────────┘ └──────────────────────┘ │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │ 损伤/疲劳：雨流计数 · 直方图 · 损伤谱 · 当量幅值 · ASD/PSD/RDS · 阶次   │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│  外部引擎适配：nCode flowproc（批处理 GlyphWorks/DesignLife/VibeSys）、MATLAB │
├─────────────────────────────────────────────────────────────────────────────┤
│ 数据层（开放格式为真相源，RPC III 作为互操作格式）                              │
│  原生：Parquet/Arrow 时历 + Zarr/HDF5 大矩阵 + JSON/YAML 清单（单位、通道、   │
│        采样、来源、变换链、哈希）                                              │
│  导入导出：RPC III .tim/.drv/.rsp/.mtx/.hist/.rgn/.dconfig/.rconfig/.ea/.prj  │
│            nCode .s3t/.flo/.fdb，MDF4，CSV；全部带 round-trip 校验              │
├─────────────────────────────────────────────────────────────────────────────┤
│ 台架抽象层（Rig HAL：统一 playout(drive)→response 接口）                        │
│  ① 793 实机路径：RPC Pro + RPC TestServer / 793 C++ 库 / MPT                    │
│  ② VirtualRPC 握手：RPC Pro 迭代 ↔ 任意外部模型（驱动 .drv / 返回 .rsp）           │
│  ③ 虚拟台架：线性状态空间/FRF + 非线性代理（EDM/神经网络/黑箱）                    │
│  ④ 回放台架：直接重放历史 drv→rsp 对，零风险回归测试                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. 数据层

- **原生模型**：`Project → RigProfile(台架类型模板：如 MTS 320 四立柱轮耦合 / MTS 329 24ch 轴耦合 / MAST / 通用 N×M 子系统) → Setup(通道表/自由度分组/对称对/单位/量程/控制模式) → Dataset → Artifact(kind=time_history|matrix|histogram|regions|report)`；每个工件含 `id, kind, channels[名/单位/缩放/量程], sample_rate, sha256, lineage{op, inputs, params}`。
- **时历存储**：列式 Parquet（按帧组）或 HDF5，避免每次迭代复制数百 MB 的整型 `.tim`；驱动与响应以浮点工程单位存储，导出时再量化回短整型并校验误差。
- **互操作适配器**：`rpc3`（`.tim/.drv/.rsp/.mtx` 读写，原型已验证读路径）、`ncode`（`.s3t` 读写或经 flowproc 转换）、`mdf4`、`ascii`。每个适配器过 **round-trip 测试**（读→写→读，与原 RPC Pro HeaderViewer 字段一致）。
- **数据血缘**：任何派生工件记录 `(操作名, 版本, 输入哈希, 参数)`；这同时是 Agent 审计、实验复现与缓存失效的依据。
- **命名兼容**：保留 RPC 惯例后缀（`_edt/_rsp/_drv/_fwd/_inv/_fil/_rgn`）作为导出标签，减少老用户迁移成本。

**复用评估**：社区有 `galuszkm/pyRPC3`（MIT，读 `.rsp/.rpc/.tim` 并写文件）、`a-ma72/rpc3-file`（PyPI `rpc3-file`，读写 `.rsp/.tim`）等实现（来源为 2026-12 检索结果，GitHub 页面抓取 404，许可证/活跃度需复核）。建议：**以 `rpc3-file` 作为对照实现做差分测试**；自研 `prototype/rpc_io.py` 仅 150 行已通过 22 文件实测，可先作为内核，待格式覆盖（浮点、ASCII、histogram、regions）扩展时再决定吸收或替换。

---

## 4. 计算层：把 RPC 算法产品化为可测算子

每个算子 = 纯函数 + JSON Schema 参数 + 结果校验 + 单测。关键算子：

| 模块 | 算子 | 要点 |
|---|---|---|
| 预处理 | `remove_offset/mean`, `filter`, `taper`, `spike_detect/fix`, `unit_convert`, `channel_transform` | 与 Analyze Pro 顺序一致：去偏置 → 去均值 → 滤波/Taper → 生成 desired |
| 频谱 | `psd`, `asd`, `csd`, `coherence`(ordinary/partial/multiple), `spectral_conditioning` | Welch 参数（Win、重叠、Flooring）显式可配 |
| FRF | `estimate_frf(H1/H2/Hv)`, `frf_qc` | 输出幅值/相位/相干/条件数/对角占优/极性/对称性评分；直接实现 Model Pro 判据（偏相干≥0.5、多重相干≥0.7、DC 相位、逆 FRF 噪声、串扰） |
| 逆模型 | `inverse(H, bands, partitions, clip, scaling, svd/rcond)` | 按通道 `FullScale`（满量程，与 `RPCT_Inverse` 一致）做非方阵缩放校正；支持子矩阵分区（适配四立柱解耦或轴耦合四角分区）；输出前向 `_fwd`、逆 `_inv`、仿真滤波器 `_fil` |
| 初始驱动 | `initial_drive(desired, Hinv, regions)` | 可复现随机种子 |
| 迭代引擎 | `iterate(...)` | 状态机：`drive_k → playout → rsp_k → err_k → metrics_k → update → drive_{k+1}`；实现常规更新 + Turbo 变体 + 区域 + 限值；每步产出带血缘的工件 |
| 迭代指标 | `iter_metrics` | 各通道 RMS 误差、归一化 RMS 收敛/发散、ASD 误差按频段、相干、损伤比（Damage/ZXP）、驱动峰值/峰均比、稳定性裕度（增益×条件数×最大奇异值） |
| 损伤/统计 | `rainflow`, `histogram`, `damage`, `equivalent_amplitude`, `ride_comfort`, `order_analysis`, `resonance` | 参考 nCode 算法口径原生实现；必要时可用 nCode 做黄金数值对照（不依赖教学 `.flo` 资产） |
| 虚拟台架 | `VirtualRig.playout(drive)→rsp` | ① 线性：由 FRF/状态空间生成；② 回放：历史 drv→rsp；③ 非线性：EDM/NARX/神经网络代理（参考 `3_EDM` 的 MATLAB 方案） |

**工程约束**：实时环不在本层；单次迭代计算目标 ≤ 数秒（21×28 通道 1580 s 数据，Welch 631 段在当前原型 17 s，需向量化/多线程降到 <5 s）；所有随机过程固定种子；数值结果带容差断言。

---

## 5. 台架抽象层（Rig HAL）

统一接口：

```python
class Rig(Protocol):
    def capabilities(self) -> RigCapabilities: ...          # 通道、单位、量程、fs、模式
    def arm(self, setup: SetupSpec, safety: SafetyEnvelope) -> None: ...
    def playout(self, drive: TimeHistory, *, timeout_s: float) -> TimeHistory: ...
    def status(self) -> RigStatus: ...
    def abort(self) -> None: ...
```

适配器优先级：

1. **ReplayRig（回放）**：用 case3/5/6 的历史 drv/rsp 对，立即支撑 CI 与 Agent 评测；零风险。
2. **VirtualRig（数字孪生）**：FRF/状态空间 + 非线性代理；把 `VirtualRPC.drv/.rsp` 握手协议封装成 `VirtualRpcRig`，即可让 RPC Pro 的 Simulate Pro 驱动我们的模型（或反过来，由我们的引擎驱动 RPC Pro 的虚拟控制器）。**这是无需碰硬件就能验证"新引擎 vs RPC Pro 引擎"的桥**。
3. **RpcProTestServerRig（793 实机，经 RPC TestServer）**：首先只读监控（`RPCControllerStatus.exe`、日志、输出文件）。二进制取证（`docs/02`）表明存在 RPC Pro 内部软件控制链 `RPCProServer.exe`（.NET Remoting）→ `ControllerDocument` → `RPC2mSrv.exe`，但无公开文档/SDK，且 IL 未见认证、依赖交互桌面 → **仅作研究性适配器，默认关闭，不进入生产/实机写路径**。虚拟试验的文件握手（`VirtualRPC.drv/.bat/.rsp`）是文档化且推荐的桥。
4. **Lib793Rig**：基于 793 编程面（C++ 编程库 RtSystem/RtStation/RtChannel/RtProfile/RtSequence，或 793 自带 `CCApi` 程序集 `MTS.Controller.ICCAPI/Oliver.Coops` 的 `ISystem/IStation/IControlMode/ITimeHistoryAcquisition`）的薄封装。第二轮取证（`docs/02` §10.4）确认 CCAPI 含控制/采集动词、经 TCP AppLink 访问 793 实时对象；但许可、是否受支持 SDK、版本匹配以及与 RPC Pro 并存性均未知。**厂商已停止开发与维护、无官方支持（用户 2026-12-22 确认）** → 只能自行研究/离线自证 → **仅在离线/仿真环境做只读验证；完成离线自证与安全评审前不用于真实控制器控制**。第五轮已完成 CCAPI/Coops 静态离线自证（`docs/02` §13、`research/evidence/ccapi_offline_selfverify.md`）：无客户端许可检查；连接 = TCP 58582 + 控制器回送端口 + ARP 取 MAC + 系统 `state()==1`；`ApplicationType` 是 `StnApp` 属性非连接参数且控制器端只读语义未证实；`ipFromBoxId` 公式为 `148.150.203.(boxId+1)*8`（仿真→`localhost`）；第六轮完成本地 Demo 仿真器配置与运行期自证（`docs/02` §14、`research/evidence/ccapi_runtime_selfverify.md`）：`RSystem.ConnectToController("127.0.0.1")` 连接本机仿真 Supervisor 成功（`Simulation=True`，`demo.cfg` 加载，97 对象/50 信号可读）；**实测 Monitor/Summary 下 `JamSetpointToValue(0.1)` 仍返回 `NoError` 并生效 ⇒ ApplicationType 不构成写保护，护栏 L0–L6 必须客户端实现**。本地仿真仅执行设定值 `0↔0.1`（功率 Off，已恢复）；真实控制器、Run/Hold/Reset/Power/Profile 与 C++ 库均未验证。C++ 库为 2003 年文档，ABI/许可/控制器版本匹配同样未知。

**安全层（独立于 Agent 的确定性模块）**：
- 每次 `playout` 前检查：驱动峰值/有效值 ≤ 包络、变化率 ≤ 限值、频谱能量 ≤ 包络、通道/单位/量程一致、试件与台架状态就绪、急停/联锁信号正常。
- 分级授权：`read` < `compute` < `propose` < `execute_sandbox` < `execute_rig`；后两者需要审批令牌（人工点击或预授权的有界策略，如"仅虚拟台架自动执行"）。
- 任何 Agent 工具都不能直接调用 `execute_rig`；只能创建"待批准的执行请求"，由监督器执行并写审计日志。
- 明确 RPC 文档警告：Drive/Response Limits 只是迭代控制限，**不是安全限**；安全限必须由硬件联锁 + 本层包络独立保证。

---

## 6. Agent 层设计

### 6.1 设计原则

- **Agent 不参与实时控制**：只在迭代间期、离线分析期行动。
- **工具优先于自由文本**：所有结论必须引用工具返回的指标与工件 ID；无证据不得下结论。
- **有界自主**：虚拟台架/回放可全自动；实机默认"提议 + 人工批准"，达到资格审查后可放开窄范围自动（如增益微调、提前停止建议）。
- **可回放**：每个 Agent 决策记录 `(观察, 诊断, 提议, 依据, 批准, 结果)`，支持"重放当时数据，验证建议是否仍成立"。
- **模型无关**：编排层不绑定单一 LLM，支持本地/私有部署模型与人工规则回退。

### 6.2 工具清单（MCP，强类型）

| 工具 | 作用 | 风险级 |
|---|---|---|
| `project_open/list_artifacts/get_header` | 浏览工程与工件元数据 | read |
| `signal_summary/rms/peak/crest/psd/coherence` | 信号统计与频谱查询 | read |
| `data_precheck` | 掉落、尖峰、跳变、超量程、单位/通道一致性、触发器配对 | read |
| `frf_qc` | 按 Model Pro 判据给 FRF 体检报告 | compute |
| `inverse_build` / `control_band_estimate` | 构建逆模型/控制频带候选 | compute |
| `iteration_run(rig="replay|virtual|rpcpro_virtual")` | 在沙箱台架运行迭代 | compute |
| `iteration_metrics/compare_iterations` | 收敛曲线、频段误差、损伤比、稳定性 | read |
| `diagnose_iteration` | 规则+模型诊断：定位发散频段、通道、限值、可能原因（模型误差/相干低/非线性/串扰/增益过大） | compute |
| `propose_gain/turbo/regions/filter` | 生成候选参数集及预期效果 | propose |
| `damage_analysis/rainflow_edit_plan` | 损伤计算与编辑建议（对标 Auto Damage Editor） | compute |
| `ncode_run_flow(flow, inputs)` | 调 nCode flowproc 做交叉验证/疲劳/振动分析 | compute |
| `rig_request_playout(drive_id, envelope)` | 创建待审批执行请求（Agent 不能直接放行） | propose/execute(受控) |
| `report_build` | 迭代报告、项目报告 | compute |

### 6.3 核心工作流：迭代副驾（状态机 + Agent 在决策点）

```
[准备]
 数据预检(判据化) → desired 生成 → FRF 体检 → 逆模型构建
        │
        ▼
[第 k 次迭代]
 playout(drive_k) → rsp_k → metrics_k ──► 限值/收敛判定(确定性)
        │                                   │ 达到 → 结束并出报告
        ▼                                   ▼ 未达到
   诊断 Agent：读 metrics_k、历史、模型体检、频段误差
        │
        ▼
   提议：调整 {各通道增益, Turbo 模式与参数, 区域/控制频带,
              是否重估 FRF/重做模型, 提前停止/继续}
        │
        ▼
   监督器校验（包络/预算/迭代次数上限/是否沙箱）→ [实机: 人工批准] → drive_{k+1}
```

**诊断知识来源**（写进技能库，带手册出处）：
- RMS 误差下降慢 + 线性系统 → 增益偏小，可上调；
- 某频段 ASD 误差持续大 + 相干低 → 该频段模型不可信，缩小控制频带/重估模型/调 Flooring；
- 误差先降后升（发散）→ 增益过大或相位裕度不足；Turbo 相位限值/FRF 校正增益保守化；
- 驱动峰值/峰均比逼近包络 → 降低驱动增益或引入 clip；
- 响应损伤比偏离 100%（ZXP）→ 检查高幅事件区域、分区专用逆模型/增益；
- 共振漂移/强非线性（幅值相关）→ 尝试 Turbo on Response/Drive/Dual 对比实验，或 EDM 神经网络代理。

### 6.4 其他 Agent 场景（按落地难度排序）

1. **迭代报告/分析师**（只读）：自动汇总每次迭代的 RMS、ASD、相干、限值、损伤与结论，生成 HTML/Excel；对 nCode 结果做对比点评。
2. **FRF/逆模型体检员**（只读+计算）：自动执行 Model Pro 全部判据并给修复建议（激励整形、传感器极性检查、分区建议）。
3. **数据编辑副驾**：参考 nCode 与 RPC Analyze Pro 的工程信号处理体系，对 RLD 数据生成原生编辑方案（尖峰/漂移/纹波/触发切分/降采样/块循环/当量幅值），输出"损伤保留率 vs 时长压缩"帕累托对比（既有 29 个 `.flo` 仅为教学案例，不作为生产执行依赖）。
4. **模型寻优实验员**（虚拟台架）：自动做参数扫描/贝叶斯优化（增益、Turbo 模式、控制频带），寻找更少迭代次数或更低 RMS 的配置，并把结果沉淀为项目先验。

---

## 7. 分阶段路线图与验收

| 阶段 | 内容 | 交付物 | 验收标准 |
|---|---|---|---|
| **P0 取证与地基**（1–2 周） | 完成资料/软件盘点；RPC III 读写器（tim/drv/rsp/mtx/hist/rgn）；案例数据黄金集；确认 Python 环境与仓库结构（git init） | `prototype/rpc_io.py`、`docs/`、测试 | 22 个 `.tim` 全部解析；环回相关系数 ≥0.99；与 RPC Pro HeaderViewer/ASCII 导出一致 |
| **P1 离线引擎**（3–4 周） | 频谱/FRF/相干、逆模型（缩放、SVD、控制频带）、损伤；ReplayRig；迭代引擎闭环于虚拟台架 | `rpcbench` Python 包 + CLI | case5 FRF 与 RPC Pro `_fwd` 在容差内一致（需先产出对照）；虚拟线性台架迭代 10 次内 RMS 收敛到与 RPC Pro Simulate 同量级 |
| **P2 虚拟 RPC 桥**（2 周） | `VirtualRpcRig` 跑通 `VirtualRPC.drv/.rsp` 握手；用 RPC Pro EMULATOR 作为执行器，我方引擎作为迭代器；反向：RPC Pro 迭代器 + 我方 VirtualRig | 集成测试 | 无硬件条件下，两套引擎对同一 desired/模型给出可比驱动与误差曲线 |
| **P3 只读副驾**（2–3 周） | MCP 工具服务；迭代报告/FRF 体检/数据预检/编辑建议；Web 工作台 | MCP server + 工作台 MVP | 对真实迭代数据自动生成报告，专家评审认为结论准确、无幻觉引用；不写入任何台架 |
| **P4 建议型闭环**（3–4 周） | 诊断 Agent + 参数提议 + 沙箱自动执行 + 实机人工批准；审计与回放 | 迭代副驾 v1 | 在 ReplayRig/VirtualRig 上，Agent 调整后的收敛迭代次数 ≤ 人工基线；实机运行 100% 经批准且无越限 |
| **P5 受控自主**（视验证） | 实机窄范围自动（增益微调、停止决策、频带调整）；EDM/神经网络代理建模；nCode DesignLife/VibeSys 深度联动 | 生产版 | 按台架安全规范完成 FMEA/验证；人工接管随时可用 |

**KPI**：收敛所需迭代次数中位数；单次迭代"回采→给出下一步"周期；一次通过率；报告/分析人工工时；越限/返工次数（目标 0）。

---

## 8. 复用策略（开源与既有软件）

| 需求 | 候选 | 结论 |
|---|---|---|
| RPC III 文件读写 | 自研 `prototype/rpc_io.py`；`rpc3-file`（PyPI）；`pyRPC3`（MIT，检索结果） | 自研内核 + 第三方差分测试；扩展写/浮点/直方图时再评估吸收 |
| MIMO 控制/逆问题参考 | **Rattlesnake Vibration Controller**（Sandia，GPL-3.0，Python，MIMO 随机/瞬态/扫频/时历控制律，支持伪逆 FRF 控制律与虚拟试件）；**ForceFinder**（Sandia，alpha，正则化 FRF 反演/力重构） | 作为算法参考与对照实现；**GPL-3.0 不适合直接并入闭源产品**，且面向电动振动台/DAQ 而非液压 793；不直接依赖 |
| 工作流编排 | 候选：Temporal / Prefect / 轻量自研状态机 + 不可变 Run 记录 | 先自研显式状态机（迭代流程短、需要确定性回放），避免重依赖；需要长时任务/分布式再评估 |
| Agent 工具协议 | MCP（Python SDK / FastMCP） | 直接采用，工具面即产品 API |
| 数值/存储 | NumPy、SciPy、PyArrow/Parquet、HDF5、pydantic | 直接采用；遵循 `uv` 管理 |
| 信号分析与疲劳口径 | 自研 Python 原生算子（参考 nCode 算法文档；可选 `flowproc` 交叉校验） | 原生实现雨流/损伤/PSD/RDS/清洗算子；`reference/1_Glyphworks/` 下 29 个 `.flo` 仅为教学案例，不作为迁移目标或运行依赖 |
| 793 集成 | 官方 C++ 编程库、MPT DLL、VirtualRPC 协议、RPC TestServer | 仅使用厂商公开文档接口；不反编译、不绕过许可 |

---

## 9. 风险与未验证项

| 项 | 状态 | 应对 |
|---|---|---|
| RPC Pro 自动化/API 接入点 | **已取证七轮（`docs/02`）** | 已确认：`RPC3FileIO` COM 是文件级接口，读写均已实测，写出的 `.tim/.mtx` 可由 RPC Pro 5.2 的 THEditor/MPlotter 打开（`docs/02` §11–§12）；`MatrixSvr.RPCMatrix` 是 RPC Pro 自带矩阵 COM 引擎，已用于确定 `.mtx` 布局；`RPCProServer` Remoting（服务运行中、监听 198.18.0.1:8080、防火墙 Public 入站放行规则）仅内部使用，不作正式接入点；`RPCT_*` 非独立 CLI（IRPCTool 宿主契约已解析）；`RPC2mSrv` `IRPC2mS` 104 个分发成员已枚举；793 CCAPI/Coops 静态离线自证（`docs/02` §13）与本地 Demo 仿真器运行期自证（`docs/02` §14）完成：连接/站加载/对象信号只读/主机名已验证；**运行期证实 ApplicationType 不强制只读，护栏必须客户端实现**；真实控制器端语义、许可强制、Run/Hold/Reset 等写操作与 Profile/采集未验证。仍未知：其它 RPC Pro 程序的写兼容性；第七轮合入用户 329 台架完整 793 配置（标定文件 76 个、标定 PDF 48 份、HWI/IMC 板卡配置、EtherCAT 插件、13 个站配置、项目样本；`docs/02` §14–§15）；仿真实测加载 `Spindle Matrix.cfg`（1296 对象、26 通道、4 个 HSM）；仍只连仿真器。正式接入点只用文件/VirtualRPC/CLI 钩子 |
| 793 C++ 库与 5.9 控制器/当前许可的可用性 | **部分未知** | CCAPI .NET 客户端已在本机 Demo 仿真器（5.9C Supervisor）连接成功并读取 `demo.cfg` 站状态（`docs/02` §14）；C++ 库未编译；真实控制器/当前许可强制未验证；实机启用前须完成离线/模拟验证与安全评审 |
| 实机安全与责任边界 | 高 | 安全包络独立于 Agent；实机写操作先人审；遵循现场 EHS/联锁规程 |
| nCode 2020/Python 3.6 与新技术栈集成 | 中 | 通过 flowproc/文件交换隔离；不把 nCode 当唯一依赖 |
| 自研 FRF/逆模型与 RPC Pro 数值差异 | 未验证 | P1 建立黄金对照与容差；记录窗口/平均/缩放口径 |
| 案例数据单位/量纲混杂导致病态 | 已实测 | 强制通道量纲元数据 + 缩放校正 + 条件数门禁 |
| 私有格式边界与许可 | 中 | 只按公开文档实现互操作；不复制 MTS/nCode 代码与资源 |
| LLM 不可靠/幻觉 | 中 | 结论必须绑定工具证据 ID；受限动作集；沙箱先行；离线评测集门禁 |
| 旧参考资料的时效性 | 中 | 以本机 5.2/5.9/2020 安装自带的文档与实测为准（已在盘点中标注版本） |
| 793 官方文档时效性 / 厂商支持（第三、四、五轮） | 中 | C++/VB 指南（2003）与集成指南（2006）证实 MTS 文档化了 `Rt*`/`ocom_*` COM API 与 appcomm（`Lib793AppsComm`）；但不覆盖本机 `.NET ICCAPI` 1.2.0.0；第五轮确认 793 安装内无 CCAPI/Coops 文档/PDB/源码，唯一示例为 `Http793Listener.exe`。**用户确认该软件已停止开发与维护、无官方支持（2026-12-22）** → 所有“厂商确认”项转为自行研究/离线自证（`docs/03` §10），离线自证与安全评审前不用于真实控制器 |
| 793 CCAPI/Coops 离线自证（第五至七轮） | 中 | 静态只读自证（`docs/02` §13）完成：无客户端许可检查；连接/地址规则见 `research/evidence/ccapi_offline_selfverify.md`。运行期自证（`docs/02` §14、`research/evidence/ccapi_runtime_selfverify.md`）在本地 Demo 仿真器完成：连接/站加载/对象信号可读、`CCApi11` 可连、主机名规则实测；**Monitor/Summary 下设定值 jam 仍生效 ⇒ ApplicationType 不可作写保护**；`MainPower`/`GateInterlock` 可能为 null。**剩余风险**：真实控制器端许可/ApplicationType/写约束、Run/Hold/Reset/Power/Profile/采集、跨机防火墙、`Run_Demo_Mode=Yes` 自动启动失败根因、旧 `ocom_*` 与 C++ 库未验证；仿真配置改动见 `research/scratch/sim_verify/*.bak`；第七轮已合入完整 329 台架配置（`docs/02` §15），Spindle Matrix 站仅只读探针，其余 12 个备份站配置与真实 IMC/EtherCAT/eDAQ 硬件、标定流程未验证 |
| RPC3FileIO 写回与 GUI 兼容性（第四轮） | 低 | `prototype/rpc3fileio_write.py` 在 scratch 副本/新文件上写出 `.tim/.mtx`，`rpc_io` 与 MatrixSvr 回读 max_abs_diff=0，THEditor/MPlotter 实际打开显示（`docs/02` §12）；限制：头值 96 字符截断、Close 改写 DATE；未测 ProjectManager/THPlotter/RPCProServer/nCode、并发写入、>2 GB 与多分区；只应在副本上写入，不要用编辑器打开原始数据 |
| RPC 文件边界样例覆盖 | 低 | `rpc_io.py` 已与 RPC3FileIO COM 对照 8 个样例；`read_tim` 修正半满组；`read_mtx` 按已确定的 `MATRIX_STORE=2/5` 布局重写并与 MatrixSvr 比对 24 个 `.mtx`（max_abs_diff=0）；剩余：多分区（PARTITIONS>1）、非 FLOATING_POINT 矩阵与 1×1 以外极端尺寸样例较少（`docs/02` §11–§12） |
