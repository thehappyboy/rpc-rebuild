# AGENTS.md

## 项目

`C:\Users\Hades\Documents\rpc-rebuild`：重构经典 MTS 793 + RPC Pro（参考 nCode）液压台架试验软件。保留 793 实时控制环与液压安全联锁，重构离线/近线层（数据、DSP、迭代监督、编排、Agent 副驾），目标为**确定性内核 + 有界 Agent**。文档与交付用中文，结论先行，区分事实/推断/未知。

## 安全边界（硬约束）

- **只连仿真器**：当前阶段只允许本机仿真器（`127.0.0.1`/`localhost`/本机 LAN IP）。真实 793 控制器与 `148.150.203.*` 台架网络保持不连接；Run/Setpoint/Reset/Power/Interlock/Profile 等控制动词只在本机仿真器上验证。实机验证需用户明确授权后另行安排。
- **只写工作区**：写入范围限项目工作区内的 `pyproject.toml`、`src/`、`tests/`、`frontend/`、`research/scratch/`、`research/evidence/`、`docs/`，以及仅用于工程文档的 `AGENTS.md`、`CLAUDE.md`、`GLOSSARY.md` 和仅用于本地规格、工单及探索地图的 `.scratch/`（`reference/` 原始参考资料保持只读）。`C:\Program Files (x86)\MTS 793`、`C:\MTS 793\client`、许可配置、注册表、防火墙保持现状。RPC Pro GUI（THEditor/MPlotter 等）只打开 `research/scratch/` 内的副本。
- **凭据不落地**：`LicKeys` 值、`Product_Key`、密钥/Cookie/Token/密码不读取、不输出、不写日志或证据；只读键名可以。
- **状态分层**：已配置 ≠ 可执行 ≠ 请求成功 ≠ 写入成功 ≠ 结果正确。写操作前先读回真实状态再决定补偿或重试；证据必须标出已证实/推断/未知。

## 开发、双轴独立审查与关票（硬约束）

以下规则适用于每张实施工单、缺陷修复和整份规格的集成交付。主执行者负责核对实证和关票。分诊标签、提交、合并或单轴通过均不能代替验收。

### 1. 开工前固定验收依据

- 先读 [工程工作流](docs/agents/workflow.md)、术语表、相关 ADR 和本次适用的技能原文。按需澄清需求，按 `/to-spec`、`/to-tickets`、`/triage` 形成可验收的本地规格和工单。已有材料直接复用。按[工单规则](docs/agents/issue-tracker.md)取回工单和父规格，开工前报出标题，核清编号、依赖与人工决策。
- 固定规格版本、逐项验收条件、数据集及摘要、独立预期值、阈值、必跑命令和测试范围。按 `/tdd` 先写明要验证的公共接口、能发现和不能发现的问题，由用户确认测试边界。已有确认无需重复询问。缺少依据时先澄清，禁止自行猜测。
- 记录当前分支、起始提交、已有工作区改动和用户指定的审查基点。未指定基点时按 `/code-review` 确认，确保覆盖本轮全部实现和修正。多轮复审保持原基点，不得移到最近一次修复前缩小范围。

### 2. 严格执行 `/implement`

1. 单项开发和修复均执行 `/implement`。整份规格由 `/implement-spec` 按依赖图编排，使用集成分支、每单独立分支和工作树、全新上下文的实施与合并子代理。每单仍执行 `/implement`，集成结果另做完整验证。依赖只按已验收的范围放行。
2. 按 `/tdd` 在已确认的公共接口逐项执行“先证明失败 → 最小实现 → 证明通过”。修复先复现问题并保留回归用例。预期来自独立真值、算例或规格，禁止用被测实现自产预期。重构留到审查阶段，改动后同样复验。
3. 开发中频繁运行类型检查和相关单个测试文件。每轮提交前运行针对性测试、受影响回归、完整测试套件，以及规格和项目要求的静态检查、构建、性能与对照验证。逐项核实退出码、实际执行数量和结果。必测数据、工具、环境或权限缺失时标记阻塞，保留未通过状态。
4. 验证通过后仅将本项改动提交到当前工作分支，核对提交内容，再执行 `/code-review`。修正以新提交追加，保留失败与修正历史。不得夹带用户改动、本地工单或凭据，不自动推送、发布或操作真实台架。

### 3. 每轮并行双轴独立审查

- 对同一基点和候选提交核对 `git rev-parse <基点>`、`git log <基点>..HEAD --oneline`、`git diff --merge-base <基点>` 与 `git ls-files --others --exclude-standard`。覆盖本次全部提交、工作区差异和相关未跟踪文件。基点无效、差异为空或范围不完整时不得判通过。
- 每轮按 `/code-review` **同时启动两名全新上下文的独立只读审查子代理**。两人均不得是实施者或修复者。分别提供同一版本和各轴依据，出报告前互不交换结论。禁止自审代替独立审查、同一代理兼任两轴或沿用上轮通过结论。
- **Standards 轴**核对仓库全部适用规范、架构决策、安全边界和测试质量。按技能提供完整代码异味基线。违规须引规则和变更位置，判断性建议单列并给依据。
- **Spec 轴**逐条追溯原始需求、父规格、工单验收项和实测结果，检查遗漏、部分实现、错误行为、越界和测试是否真正覆盖要求。逐项引用原文及证据。缺少规格不能跳轴放行。
- 分别保存 `## Standards` 和 `## Spec` 报告，各列发现数、最严重问题或无发现、依据和结论。不合并排序，不相互抵消。缺少独立审查能力、报告不全或仍有争议时保持未关闭。

### 4. 修正后从测试重新开始

仅在 TDD 新增用例首次验证时，因预先声明的目标行为尚未实现而出现的预期失败属于开发步骤。保留断言失败证据，完成最小实现并证明同一用例通过，再继续下一项。此步骤不单独触发提交与审查，也不免除提交前完整验证或修正后的复审。环境错误、已有用例回归、验收或复测失败均不得归为预期失败。

任一非预期测试失败或任一轴发现问题，记录复现条件、影响和根因，逐项修正。集成审查发现的问题按 `/implement-spec` 交给一名全新实施子代理集中修复。判断性建议逐项给出采纳或不适用的证据，由独立审查确认，禁止实施者自行豁免。

**每次修正后必须重新运行针对性测试、回归、全量测试和全部必检项，追加修复提交，再由两名新的独立审查者从原基点重做双轴审查。** 即使上一轮只有一轴失败，也要两轴重做。循环至同一最终版本测试全部通过、双轴均明确通过、无未解决问题。合并、重构或测试与配置变更导致候选版本变化时，原通过记录仅作历史证据。

### 5. 以实证关票

- 主工作区的 `.scratch/` 是唯一工单记录位置。各子代理返回证据，由主执行者逐轮汇总到工单 `## Comments`，长记录放在主工作区 `research/evidence/`。清理临时工作树前，必须从主工作区回读并确认各轮脱敏证据完整可访问。
- 记录日期、规格与工单编号、原基点、候选提交、工作区状态、环境与数据摘要。逐项关联验收条件、复现命令、退出码、通过/失败/跳过数量、预期与实测值、偏差及产物路径。
- 附两轴各自的审查者标识、独立报告、问题编号、修复提交、复测与复审结果。记录必需的人工验收。测试、构建、实机和人工验收分别陈述，不能相互替代。
- **禁止降低标准关票**。不得删改失败用例以求通过、跳过必测项、吞掉失败、反复重跑只报成功、削弱断言、放宽容差、缩小数据或覆盖范围、无依据更新黄金结果、用模拟结果冒充规定实测，或把未解决问题转为新票、`wontfix` 后宣称完成。确需更正规格或测试基准时，保留原始失败证据，先取得用户明确确认，独立记录变更原因与版本，重新走完整验证和双轴审查，不得倒签原版本通过。
- 只有**同一最终版本**的全部验收项、必测项、双轴审查及规定的人工确认均有可复核通过证据，才可在工单追加明确的关票结论。否则写明阻塞原因、缺失证据和下一步，保持工单打开。单票通过不自动关闭父规格，集成验收失败时重新打开受影响的工单。

## 当前仿真环境（2026-12-22）

- 本机 793 客户端 5.9C：`C:\MTS 793`（配置/数据）+ `C:\Program Files (x86)\MTS 793\ntbin`（程序，CCAPI 在 `ntbin\CCApi` 与 `ntbin\CCApi11`）；RPC Pro 5.2 与 nCode 2020 已安装。
- 仿真配置来自用户 329 台架备份（5.7D，已整体合入）：HWI `793 CONTROLLER 2048hzCATARC 329 with IMC.HWI`、76 个 `.scf` 标定文件、EtherCAT 插件、13 个站配置 + `Config\demo.cfg`。保留 5.9C 的 `Controller.793settings`（`System_IP_Address=127.0.0.1`、`HWI_File`=备份 HWI）、2 个 `project.793settings`、6 个 `.uas`。备份/恢复文件在 `research/scratch/sim_verify/`，清单在 `research/evidence/ccapi_runtime/rig_config_manifest.txt`。
- **启动仿真**（`Run_Demo_Mode=No`；先 Demo Loader，待 `Sup.exe` 监听 `0.0.0.0:58582` 后再启动 Station Manager；已有 Sup 时不要再运行 Demo Loader）：

```powershell
Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Sysload.exe" -ArgumentList "/DSP","/SUP","/SIM","/MIN" -WorkingDirectory "C:\MTS 793"
```

```powershell
Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Stmgr.exe" -ArgumentList '-Project Project1 -St "1_MPLS\Spindle Matrix.cfg"' -WorkingDirectory "C:\MTS 793"
```

  轻量基线站改用 `/St demo.cfg`。Station Manager 状态栏显示 `Simulation` 才算连上仿真器；停止用 `Sysload.exe /UnloadSimulation`（cwd `C:\MTS 793`）或关闭 Stmgr 后结束 `Sup/Dsp`。站配置路径含空格必须带引号。
- **运行期探针**（32 位 PowerShell，CCAPI 探针只加载 32 位程序集）：

```powershell
& "$env:SystemRoot\SysWOW64\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Hades\Documents\rpc-rebuild\research\evidence\ccapi_runtime\runtime_state_probe.ps1"
```

  测 `Spindle Matrix.cfg` 用同目录 `runtime_state_probe_spindlematrix.ps1`。`runtime_role_write_probe.ps1` 会写本地仿真器 `Ch 1` 设定值 `0↔0.1`，只在本地仿真器运行。
- **关键运行期事实**：`RSystem.ConnectToController("127.0.0.1")` 成功，`Simulation=True`，`UniqueID=O-70-08-10-FE-9F-16`；`FindStationByName` 默认 `ApplicationType=Control`。**Monitor/Summary/Control 下 `JamSetpointToValue(0.1)` 均返回 `NoError` 并生效 ⇒ ApplicationType 不是写保护，护栏 L0–L6 必须在客户端实现**。`MainPower`/`GateInterlock` 为 null（视为不可证安全并拒绝写）；`get_StationName()` 抛 `NotImplementedException`；`Spindle Matrix.cfg` 为 1296 对象/26 通道/4 个 HSM，`demo.cfg` 为 97 对象/2 通道。

## 工具与约定

- **Python 一律走 uv**：`uv run --no-project --managed-python [--python cpython-3.11.18-windows-x86-none] [--with <pkg>] python <script>`。COM 探针需 32 位 Python（`cpython-3.11.18-windows-x86-none`）与 `comtypes`（调用前 `comtypes.npsupport.enable()`）。不安装全局 pip 包。
- **原型脚本**（`prototype/`）：`rpc_io.py` 读 `.tim/.mtx`；`rpc3fileio_probe.py` 只读 COM 对照；`rpc3fileio_write.py` COM 写入与自检（输出仅 `research/scratch/`）；`rpc3_compare.py` 汇总对照；`spike_analysis.py` FRF 可行性验证；`tlb_dump.py` 只读 TLB 导出；`dn_enums.py` dnfile 枚举常量。
- **新发现落盘**：新事实 → 更新对应 `docs/0x` 与 `research/evidence/*.md`，保留复现命令、文件哈希与边界（改了什么/没改什么）。`research/scratch/` 是可再生实验区；`research/scratch/sim_verify/backup_full/` 是解包的台架备份，只作资料，不在其中运行脚本。

## 资料索引（按需读取）

- 先读 `GLOSSARY.md` 与相关 `docs/adr/`。从 `docs/README.md` 进入项目。Matt Pocock 技能按 `docs/agents/workflow.md` 和同目录的 `issue-tracker.md`、`triage-labels.md`、`domain.md` 执行。规格与工单保留在本地，不自动同步 GitHub。
- `docs/00_资料与现状盘点.md` — 进入项目、资料/软件/案例数据盘点与各轮更新摘要；核对既有事实时读。
- `docs/01_重构蓝图与Agent方案.md` — 产品边界、试验流程、控制目标与 AI 副驾职责。
- `docs/02_二进制取证_集成面分析.md` — 集成面与二进制取证：RPC3FileIO/MatrixSvr（§10–§12）、CCAPI/Coops 静态（§13）、仿真运行期（§14）、完整 329 配置（§15）；涉及接口、文件格式、连接、仿真验证时读。
- `docs/03_793官方文档与开发接口摘录.md` — 793 官方文档摘录、ICCAPI 映射、护栏 L0–L6、已关闭的厂商问题（§10–§11）；设计读写约束与安全流程时读。
- `docs/04_软件架构与技术栈设计.md` — 唯一架构基线。Stage 1 聚焦离线 RPC 工作台，Stage 2 预留 793 插件。旧系统仅导入原始时历。SQLite 索引可重建。
- `docs/05_方案审查与风险清单.md` — 风险、待验证项与关闭条件。
- `docs/06_开发计划与验收.md` — 唯一里程碑计划，M0–M5 基准、验收与性能目标。
- `docs/07_工程师全流程与产品决策.md`、`docs/08_RPCPro原版功能与引导逻辑.md` — 新产品流程与原版取证分别维护。原版功能清单不等于交付范围。
- `docs/09_领域模型与业务约束.md` — 分载荷开发、跨工况共享 FRF、换车换件复试沿用最终驱动。
- `docs/10_通道定义与线性精度.md` — 辨识、求逆、目标与台架方向核对及 Agent 边界。先达到 MTS 线性精度，再做算法优化。旧矩阵仅作研究对照。
- `research/evidence/ccapi_runtime_selfverify.md` — 仿真器配置与启动/失败路径、CCAPI 运行期探针结果；动仿真器或 CCAPI 前读。
- `research/evidence/ccapi_offline_selfverify.md` — CCAPI/Coops 静态离线自证与 L0–L6 护栏细节。
- `research/evidence/rpcpro_write_matrix_results.md`、`research/evidence/rpc3fileio_probe_results.md` — RPC3FileIO/MatrixSvr 读写与 GUI 打开实测。
