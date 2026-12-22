# AGENTS.md

## 项目

`C:\Users\Hades\Documents\rpc-rebuild`：重构经典 MTS 793 + RPC Pro（参考 nCode）液压台架试验软件。保留 793 实时控制环与液压安全联锁，重构离线/近线层（数据、DSP、迭代监督、编排、Agent 副驾），目标为**确定性内核 + 有界 Agent**。文档与交付用中文，结论先行，区分事实/推断/未知。

## 安全边界（硬约束）

- **只连仿真器**：当前阶段只允许本机仿真器（`127.0.0.1`/`localhost`/本机 LAN IP）。真实 793 控制器与 `148.150.203.*` 台架网络保持不连接；Run/Setpoint/Reset/Power/Interlock/Profile 等控制动词只在本机仿真器上验证。实机验证需用户明确授权后另行安排。
- **只写工作区**：写入范围限项目工作区内的 `pyproject.toml`、`src/`、`tests/`、`frontend/`、`research/scratch/`、`research/evidence/`、`docs/`（`reference/` 原始参考资料保持只读）。`C:\Program Files (x86)\MTS 793`、`C:\MTS 793\client`、许可配置、注册表、防火墙保持现状。RPC Pro GUI（THEditor/MPlotter 等）只打开 `research/scratch/` 内的副本。
- **凭据不落地**：`LicKeys` 值、`Product_Key`、密钥/Cookie/Token/密码不读取、不输出、不写日志或证据；只读键名可以。
- **状态分层**：已配置 ≠ 可执行 ≠ 请求成功 ≠ 写入成功 ≠ 结果正确。写操作前先读回真实状态再决定补偿或重试；证据必须标出已证实/推断/未知。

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

- `docs/00_资料与现状盘点.md` — 进入项目、资料/软件/案例数据盘点与各轮更新摘要；接手项目时先读。
- `docs/01_重构蓝图与Agent方案.md` — 目标架构、分阶段路线图、验收、风险表；做方案取舍或新功能时读。
- `docs/02_二进制取证_集成面分析.md` — 集成面与二进制取证：RPC3FileIO/MatrixSvr（§10–§12）、CCAPI/Coops 静态（§13）、仿真运行期（§14）、完整 329 配置（§15）；涉及接口、文件格式、连接、仿真验证时读。
- `docs/03_793官方文档与开发接口摘录.md` — 793 官方文档摘录、ICCAPI 映射、护栏 L0–L6、已关闭的厂商问题（§10–§11）；设计读写约束与安全流程时读。
- `docs/04_软件架构与技术栈设计.md` — **最新定型架构基线**：分步演进（Stage 1 专攻重构 RPC Pro 并预留 793 模块插件契约）、反卡顿数据底座（原生 `.tim/.mtx` + 单文件 `project.sqlite` + Min-Max 保峰金字塔）、`Python 3.12 (FastAPI/NumPy/SciPy)` + `Tauri v2 (Sidecar) / React / TypeScript / uPlot` 技术栈与里程碑 M1–M4。
- `research/evidence/ccapi_runtime_selfverify.md` — 仿真器配置与启动/失败路径、CCAPI 运行期探针结果；动仿真器或 CCAPI 前读。
- `research/evidence/ccapi_offline_selfverify.md` — CCAPI/Coops 静态离线自证与 L0–L6 护栏细节。
- `research/evidence/rpcpro_write_matrix_results.md`、`research/evidence/rpc3fileio_probe_results.md` — RPC3FileIO/MatrixSvr 读写与 GUI 打开实测。
