# CCAPI/Coops 运行期自证（本地 Demo 仿真器）

> 日期：2026-12-22
> 范围：仅本机 **Demo System Loader / 模拟 Supervisor / DSP Simulator**。未连接任何真实 793 控制器，未向 `148.150.203.*` 发起连接，未修改安装文件、许可值或防火墙。
> 运行期写入仅限本地仿真：ApplicationType 切换；`Ch 1`（Force，功率 Off）设定值 `0.0 → 0.1 → 0.0` 的 `JamSetpointToValue` 测试。测试后已恢复 `Setpoint=0`、`ApplicationType=Control`。

## 0. 结论摘要

| 项 | 运行期观察（事实） | 说明/仍未验证 |
|---|---|---|
| 连接 | `RSystem.ConnectToController("127.0.0.1")` 成功；`IsConnected=True`、`Simulation=True`、`UniqueID=O-70-08-10-FE-9F-16`（与本机 WLAN MAC `70-08-10-FE-9F-16` 一致）；`CCApi11` 1.1 程序集同样连接成功 | 仅本机仿真 Supervisor；真实控制器未连 |
| 站加载 | Station Manager 加载 `demo.cfg` 后 `GetStationNameList()=[demo.cfg]`；`FindStationByName("demo.cfg")` 返回 `RStation`，`LoadState=Ready`，`ApplicationType=Control` | `get_StationName()` 抛 `NotImplementedException`；`ApplicationName` 为空 |
| 主机名 | `localhost`、`127.0.0.1`、`10.69.35.180` 均可连接；`no-such-controller.invalid` 失败：`CCApiException: Controller shutdown the socket connection` | 跨机/防火墙未测 |
| 许可（Q2） | 连接、找站、读状态、切换 ApplicationType、设定值 jam 均无许可错误 | 现有安装许可未改动、`LicKeys` 值未读取；**不能**据此证明无许可检查 |
| ApplicationType（Q3） | `set_ApplicationType` 接受 `Monitor(4)`、`Summary(8)`、`Control(2)`、`Unknown(0)`、`Manager(1)` 并回读成功；**Monitor / Summary 下 `JamSetpointToValue(0.1)` 返回 `NoError`，实际 Setpoint 变为 `0.0999999974737875`，`Ch 1 Command` 信号跟随；恢复 `0.0` 成功** | 仿真 Supervisor 上 **ApplicationType 不构成写操作访问控制**；真实控制器/其它固件未验证 |
| 安全状态读取（Q4） | 读数可用：`TestState=Stop`、`ProgramState=Stop`、`CStopsEnabled=False`、`PowerInterlock.State=True(signal=1)`、`ProgramStopInterlock=False`、`ProgramHoldInterlock=False`、`LocalControlEnableParm.State=True`、`HPU On=0`、`HPU High=0`、`TestControlChangeLock=False`；共 97 个对象、50 个信号、2 个控制通道 | `MainPower` 为 null、`GateInterlock` 为 null（本配置）；护栏 L1/L4 必须客户端实现 |
| 写操作约束（Q4） | 仅执行过 Ch 1 `JamSetpointToValue`；未执行 Run/Hold/Reset/Interlock/Power/SetTestState/Profile 播放 | 真实控制器写约束未验证 |

## 1. 仿真器配置（实际执行）

### 1.1 问题与来源

- 本机 `C:\MTS 793\Controllers\MTS FlexTest 200\Config` 为空，缺少 `793 CONTROLLER.HWI`；直接启动 Demo System Loader 报 `Cannot open the hardware configuration file: 'C:\MTS 793\Controllers\MTS FlexTest 200\793 CONTROLLER.HWI'`。
- 安装介质 `C:\MTS 793\client\data1.hdr` 中列出 `793 CONTROLLER.HWI`、`FTGT_DEMO.HWI`，但 `data1.cab` 为 InstallShield `ISc(` 格式，本机无解包工具（未安装第三方工具）。
- 用户提供 793 文件夹备份 `D:\工作资料\Test_Rig\2_MTS329\3_维护保养\329_PC\3_MTS 793_PC.tar.gz`（11.1 MB）。仅从中取出 3 个文件到 `research/scratch/sim_verify/backup_cfg/`：
  - `MTS 793/Controllers/MTS FlexTest 200/793 CONTROLLER 2048hzCATARC 329 with IMC.HWI`（100032 B，XML，HWI 版本对应 793 5.7D）
  - `MTS 793/Controllers/MTS FlexTest 200/Config/1_MPLS/demo.cfg`（48783 B）
  - `MTS 793/Controllers/MTS FlexTest 200/Controller.793settings`（仅作参考）

### 1.2 对 `C:\MTS 793` 的改动（均有备份）

| 文件/位置 | 改动 | 原状备份 |
|---|---|---|
| `Controllers\MTS FlexTest 200\793 CONTROLLER 2048hzCATARC 329 with IMC.HWI` | 新增（从备份复制） | 原不存在 |
| `Controllers\MTS FlexTest 200\Config\demo.cfg` | 新增（从备份 `1_MPLS\demo.cfg` 复制） | 原不存在 |
| `Controllers\MTS FlexTest 200\Controller.793settings` | `System_IP_Address`：`148.150.203.191` → `127.0.0.1`；`HWI_File`：`793 CONTROLLER.HWI` → `793 CONTROLLER 2048hzCATARC 329 with IMC.HWI` | `research/scratch/sim_verify/Controller.793settings.bak` |
| `System.793settings` | `Run_Demo_Mode` 保持 `No`（曾改 `Yes`，已改回）；Station Manager 首次启动自动追加 `Display_EULA=No` | `research/scratch/sim_verify/System.793settings.bak` |

当前哈希见 `config_hashes.txt`。`System.793settings`：`92bf54d0…cc6c`；`Controller.793settings`：`f95a120f…89e5`；HWI：`795afbd5…83e9`；`demo.cfg`：`bb4931b6…f488`。

### 1.3 可用启动步骤（已验证）

1. 直接启动 Demo System Loader（不需要先改 `Run_Demo_Mode`）：
   ```
   C:\Program Files (x86)\MTS 793\ntbin\Sysload.exe /DSP /SUP /SIM /MIN   （工作目录 C:\MTS 793）
   ```
   加载完成后 `Sup.exe`（窗口 `Demo MTS FlexTest 200 Supervisor`）监听 `0.0.0.0:58582`，`Dsp.exe`（窗口 `DSP Simulator`）运行；`Sysload.exe` 退出。
2. 启动 Station Manager：
   ```
   C:\Program Files (x86)\MTS 793\ntbin\Stmgr.exe /Project Project1 /St demo.cfg   （工作目录 C:\MTS 793）
   ```
   窗口标题 `Station Manager < MTS FlexTest 200 : demo.cfg : default >`，底部状态栏显示 `Simulation`（截图 `station_manager_demo.png`）。

### 1.4 尝试过但失败的路径（记录）

- `Run_Demo_Mode=No` 且 `System_IP_Address=148.150.203.191`：Station Manager 停在 `Searching for a MTS FlexTest 200 Controller...`，不连接（未等待到超时，手动结束）。
- `Run_Demo_Mode=Yes`（Station Manager 自动拉起 `Sysload.exe /sim /min /sup /dsp /Controller "MTS FlexTest 200"`）：Sysload 加载成功（Sup/Dsp 运行），但 Station Manager 8–9 秒后报 `Fatal Error: Error connecting to supervisor process: (downsock::_new) did not receive a node number before timeout.`；根因未查清。随后同一 Sup 用 CCAPI 探针可正常连接，说明 Sup 本身可用。**不要**在已有 Sup 运行时再让 Stmgr 自动拉起第二个 Demo System Loader（第二个 Sup 无法接管）。
- 结论：可行组合为 `Run_Demo_Mode=No` + `System_IP_Address=127.0.0.1` + 先手动启动 Demo System Loader、待 58582 监听后再启动 Station Manager。

## 2. 运行期探针与结果

探针脚本与输出全部在 `research/evidence/ccapi_runtime/`，均为 32 位 PowerShell（`SysWOW64\WindowsPowerShell\v1.0\powershell.exe`），加载 `ntbin\CCApi`（1.2.0.0）或 `ntbin\CCApi11`（1.1.0.0）程序集，连接目标仅 `127.0.0.1`/`localhost`/`10.69.35.180`。

### 2.1 连接（`runtime_connect_probe*.txt`）

- 首次直接连接（Station Manager 未启动，站列表为空）：`CONNECT_OK elapsed_ms=264`；`IsConnected=True`；`Simulation=True`；`UniqueID=O-70-08-10-FE-9F-16`；`StationCount=0`；`DISCONNECT_OK`。
- Station Manager 打开 `demo.cfg` 后：`StationCount=1`，`Station: demo.cfg`。
- `CCApi11` 1.1 程序集：`CONNECT_OK elapsed_ms=280`；`Simulation=True`；`StationCount=1`；`Station: demo.cfg`。

### 2.2 主机名（`runtime_names_probe.txt`）

| 目标 | 结果 |
|---|---|
| `localhost` | `CONNECT_OK elapsed_ms=202`，`Simulation=True`，`Stations=demo.cfg` |
| `127.0.0.1` | `CONNECT_OK elapsed_ms=92`，`Simulation=True`，`Stations=demo.cfg` |
| `10.69.35.180`（本机 WLAN 地址） | `CONNECT_OK elapsed_ms=88`，`Simulation=True`，`Stations=demo.cfg` |
| `no-such-controller.invalid` | `CONNECT_FAIL elapsed_ms=275 :: CCApiException: Controller shutdown the socket connection` |

`Sup.exe` 监听 `0.0.0.0:58582`。全程未观察到与 `148.150.203.*` 的连接。

### 2.3 站状态与对象（`runtime_readonly_probe.txt`、`runtime_objects_probe.txt`、`runtime_state_probe.txt`）

站级读数（`FindStationByName("demo.cfg")` 后）：

| 项 | 值 |
|---|---|
| `ApplicationType` | `Control`（`FindStationByName` 后默认） |
| `LoadState` | `Ready` |
| `TestState` / `RequestedTestState` / `ProgramState` | `Stop` / `Stop` / `Stop` |
| `ProgramStateParameter` 选项 | `Stop|Hold|Run` |
| `TestStateParameter` 选项 | `Run|Stop|Hold|Starting|Stopping|Holding|Resuming` |
| `ControllingApplicationParameter` | `Station Manager` |
| `MinHydraulicPowerState` / `MaxHydraulicPowerState` | `Off` / `Off` |
| `Min/MaxPowerStateParameter` 选项 | `Off|Pilot|Low|High` |
| `TestControlChangeLock` | `False` |
| `CStopsEnabled` / `CStopInterlocks.Count` | `False` / `1` |
| `LocalControlEnableParm.State` | `True` |
| `PowerInterlock` | `state=True override=False signal=1` |
| `ProgramStopInterlock` | `state=False override=False signal=0` |
| `ProgramHoldInterlock` | `state=False override=False signal=0` |
| `GateInterlock` | `<null>` |
| `MainPower` | `<null>`（对象字典中只有 `HPU`=`RHsm`，无 `RHps`/`RMainPower`） |
| `MasterSpan.Target` | 空（`<null>`/无值） |
| `get_StationName()` | 抛 `NotImplementedException: The method or operation is not implemented.` |
| `ApplicationName` | 空字符串 |

对象字典 `GetAllObjects(IObject, true)`：97 项。关键对象：

- 通道：`Ch 1`、`Ch 2`（`RChannel`，`channelType=ProgramAndControl`，`rtRate=1024`，`rwSG=False`）。ActiveMode：`Force`，`modeId=0`，`setpoint=0`，`span=1`，`spRamp=2`，`spanRamp=2`，`spLocked=False`，`spanLocked=False`。
- 本地功率：`Ch 1.LocalPower` 与对象 `HPU` 均为 `RHsm`：`powerType=HPU`，`IsReadOnly=False`，`NumStates=3`，`IsConnectedToMainPower=False`；`StateParameter` 选项 `Off|Pilot|OffToLowTransition|OffToPilotTransition|Low|LowToOffTransition|LowToHighTransition|High|HighToLowTransition`。`Ch 2.LocalPower` 为 `<null>`。
- 联锁对象：`Interlock 1`（`state=True signal=1`）、`Program Interlock 1`（`False/0`）、`Program Hold Interlock 1`（`False/0`）、`C-Stop_1/2/3 Interlock 1`（`False/0`）。
- 动作/命令对象：`Hydraulics Off`、`Interlock`、`Program Interlock`、`Program Hold Interlock`、`Program Stop`、`Program Hold`、`C-Stop Interlock`；`Park`/`Ride`/`Command 3`/`Command 4`（`RMoveTo`）。
- 信号（50 个）关键值：`Station Program State=0`、`Interlock=1`、`Interlock Reset=1`、`Run/Stop=0`、`Hold=0`、`Program Interlock=0`、`Program Hold Interlock=0`、`C-Stop Interlock=0`、`HPU On=0`、`HPU High=0`、`Station Wide Signal Status=3145729`、`Ch 1/Ch 2 Command=0`、`Active Feedback=0`、`Time≈25.45`。

### 2.4 ApplicationType 与写操作（`runtime_apptype_probe.txt`、`runtime_role_write_probe.txt`）

- `set_ApplicationType(Monitor/Summary/Control)` 全部成功并回读一致；`ApplicationType` 未知/Manager 也被接受（`Unknown=ok -> Unknown`，`Manager=ok -> Manager`），随后恢复 `Control`。
- 在 `Monitor(4)` 角色下：`JamSetpointToValue(0.1)` → `NoError`；400 ms 后 `Setpoint=0.0999999974737875`、`Ch 1 Command=0.0999999974737875`、`Active Feedback=0`；`JamSetpointToValue(0.0)` → `NoError`，`Setpoint=0`。
- 在 `Summary(8)`、`Control(2)` 角色下结果相同（0.1 被接受并生效，随后恢复 0）。
- 结论：在本机 5.9C 仿真 Supervisor 上，`ApplicationType` **没有**阻止 setpoint/span jam 写操作，且客户端 `RStation.set_ApplicationType` 不校验取值范围。L0–L6 护栏（尤其 L1 角色与 L4 写目录/人工授权）必须在客户端强制执行，不能依赖控制器或 ApplicationType。

## 3. 对 Q1–Q5 的更新

- **Q1**：静态结论不变；新增确认安装介质 `C:\MTS 793\client\Help` 含 `793_Control_Software.pdf/.chm` 等完整手册，其中说明 Demo System Loader 的启动方式与 `Simulation` 状态栏标识（PDF 文本在 `research/scratch/sim_verify/chm/`）。仍未找到 CCAPI/Coops 专门文档。
- **Q2**：本机现有许可下，连接、站加载、对象枚举、ApplicationType 切换、设定值 jam 均无许可错误。`License.TXT`、`LicKeys` 未改动；无许可场景与控制器端许可策略仍未知。
- **Q3**：连接要求已运行期确认：仿真 Supervisor 在 `0.0.0.0:58582`，`RSystem.ConnectToController(host)` 接受 `localhost`/`127.0.0.1`/局域网 IP；`Simulation=True`。ApplicationType 无控制器端强制（见 §2.4）。`Station Manager` 通过 `Controller.793settings` 的 `System_IP_Address=127.0.0.1` 连接本地仿真器，而不是通过 `Run_Demo_Mode=Yes` 自动拉起（该路径在本机报 `downsock::_new` 节点号超时）。
- **Q4**：确认 L3 安全回读字段在运行期可读（状态见 §2.3）；但 `MainPower`/`GateInterlock` 可能为 null，护栏必须处理缺失对象；L1 角色/ApplicationType 不可信；`JamSetpointToValue` 在 Monitor/Summary 下仍返回 `NoError` 并改变输出，验证了必须客户端拦截。
- **Q5**：本机仿真器接受主机名与局域网地址；`UniqueID` 为 `O-` + 首个 Up 网卡 MAC。跨子网/防火墙/真实 148.150.203.x 控制器仍未验证。

## 4. 当前状态

- 仿真器与 Station Manager 仍在运行：`Sup.exe`（PID 13560，`Demo MTS FlexTest 200 Supervisor`，监听 0.0.0.0:58582）、`Dsp.exe`（PID 14028，`DSP Simulator`）、`Stmgr.exe`（PID 22884，`Station Manager < MTS FlexTest 200 : demo.cfg : default >`）。
- 测试后状态：`ApplicationType=Control`、`Ch 1 Setpoint=0`、`Span=1`、`TestState=Stop`、功率 Off。
- 退出方式（任选）：关闭 Station Manager 窗口；结束 `Sup.exe`/`Dsp.exe`；或运行 `C:\Program Files (x86)\MTS 793\ntbin\Sysload.exe /UnloadSimulation`（工作目录 `C:\MTS 793`）。
- 恢复原配置：将 `research/scratch/sim_verify/*.bak` 覆盖回 `C:\MTS 793\System.793settings` 与 `C:\MTS 793\Controllers\MTS FlexTest 200\Controller.793settings`，并删除复制的 HWI、`Config\demo.cfg`。注意恢复后 `System_IP_Address=148.150.203.191`、`HWI_File=793 CONTROLLER.HWI`（该 HWI 在本机缺失）。

## 5. 未验证项与剩余风险

1. 真实 793 控制器/真实固件上的 ApplicationType 强制、许可策略、写约束未验证。
2. 使用 5.7D 版 HWI 配置 + 5.9C 仿真 Supervisor 仅完成只读查询与 Ch 1 设定值 0↔0.1 测试；更高功率、Run/Hold/Reset/Interlock/Profile 播放、采集、多通道联动未测试。
3. Station Manager `Run_Demo_Mode=Yes` 自动启动路径在本机失败（`downsock::_new` 节点号超时）根因未知；当前依赖手动启动 Demo System Loader。
4. 跨机/跨子网连接未测；`10.69.35.180` 仅本机地址。
5. 备份 HWI/`demo.cfg` 来自真实台架备份，含台架特定配置/站点信息；仅在本机 scratch/`C:\MTS 793` 使用，未复制进 `research/evidence`。
6. 未安装/运行任何第三方解包工具；安装介质 `793 CONTROLLER.HWI` 未提取。

## 6. 复现命令（PowerShell）

启动 Demo System Loader（加载完成后再启动 Station Manager）：

```powershell
Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Sysload.exe" -ArgumentList "/DSP","/SUP","/SIM","/MIN" -WorkingDirectory "C:\MTS 793"
```

```powershell
Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Stmgr.exe" -ArgumentList "/Project","Project1","/St","demo.cfg" -WorkingDirectory "C:\MTS 793"
```

运行期探针（32 位 PowerShell，只读优先）：

```powershell
& "$env:SystemRoot\SysWOW64\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Hades\Documents\rpc-rebuild\research\evidence\ccapi_runtime\runtime_state_probe.ps1"
```

```powershell
& "$env:SystemRoot\SysWOW64\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Hades\Documents\rpc-rebuild\research\evidence\ccapi_runtime\runtime_role_write_probe.ps1"
```

> 警告：`runtime_role_write_probe.ps1` 会对本地仿真器 `Ch 1` 执行 `JamSetpointToValue(0.1)` 后恢复 `0.0`；不要对真实控制器运行。

## 7. 补全：完整 329 台架配置合入与 Spindle Matrix 站验证（2026-12-22 09:25–09:35）

> 用户指示：把台架备份中的标定文件、板卡配置等全部放入，形成完整 MTS 329 台架配置；仍只在模拟环境工作，禁止连接真实控制器。

### 7.1 合入范围

- 来源：`D:\工作资料\Test_Rig\2_MTS329\3_维护保养\329_PC\3_MTS 793_PC.tar.gz`（解包到 `research/scratch/sim_verify/backup_full/MTS 793/`，5.7D 5404）。
- 先停止本机仿真进程（`Sysload /UnloadSimulation` + 结束残留 `Stmgr/Sup/Dsp`），把合入前 `C:\MTS 793` 非 `client` 文件（31 个）快照到 `research/scratch/sim_verify/pre_full_config_snapshot/`。
- 合入：从备份复制 **326 个文件 / 108,678,913 字节**（新增 306、覆盖 20）。覆盖的 20 个为本机默认文件（`System.793settings`、`defaultKeyNames.ini`、EULA/echo_eula、`duc_*.ted_sim`、校准模板、HWI、项目/模板图标与 Desktop.ini、`MPT\Procedure Templates\default.000`、`MTS FlexTest 200SysLog.txt`）。
- 保留 5.9C 本机版本（未用 5.7D 覆盖，避免版本回退）：
  - `Controllers\MTS FlexTest 200\Controller.793settings`（当前 5.9C 版本且已是 `System_IP_Address=127.0.0.1`、`HWI_File=793 CONTROLLER 2048hzCATARC 329 with IMC.HWI`）。
  - `Projects\Project1\project.793settings`、`Project Templates\Standard Project\project.793settings`（与备份仅 `version_793sw` 5.9C vs 5.7D 不同）。
  - `Unit Assignment Sets\*.uas` 6 个（与备份仅差 5.9C 新增的 `LogScale dB`、`Capacitance F` 两行）。
- 未触碰 `C:\MTS 793\client`（5.9C 安装介质/帮助），未改动 `C:\Program Files (x86)\MTS 793`。
- 合入后 `C:\MTS 793` 非 `client` 文件共 337 个；清单与哈希：`rig_config_manifest.txt`、`config_hashes.txt`。

### 7.2 合入内容清单（来自备份）

| 类别 | 数量/位置 |
|---|---|
| 标定文件（传感器标定 `.scf`） | 76 个：`Calibration Files\*.scf`（位移 D_* 26、力 F_* 22、载荷 P_* 4、LFF/LFM/LRF/LRM/RFF/RFM/RRF/RRM 24） |
| 标定报告 PDF | 48 个：`Load Cell Calibration Sheets` 22、`LVDT Calibration Sheets` 26 |
| 标定模板 | 2 个：`Calibration Templates\27Pt.cal.tmpl`、`41Pt.cal.tmpl` |
| 板卡/HWI | `793 CONTROLLER 2048hzCATARC 329 with IMC.HWI`（100032 B，FlexTest 60/100/200 494.xx，含 Processor/HSM_493/HPU_493/DIO_493/UPS/HydInterface/HwInterlock、144 AnalogInput、34 AnalogOutput、19 DigitalInput、17 DigitalOutput、52 Cond_DUC、54 Daughter 等） |
| IO 插件 | `Controllers\MTS FlexTest 200\IOPlugins\EtherCAT\` 20 个文件（3 个 DLL：`EtherCatHW.dll`、`EtherCAT_sup_WIN32.dll`、`EtherCAT_dsp_WIN32.dll`；VxWorks/PPC 目标文件与 `.o`、ENI XML；另有备份原样目录） |
| 站配置 `.cfg` | 备份 13 个：`Config\1_MPLS\`（`Actuator Direct.cfg`、`Spindle Direct - Fixed Reaction.cfg`、`Spindle Direct - Vehicle Loading.cfg`、`Spindle Matrix.cfg`、`demo.cfg`、`test.cfg`）、`Config\2_Onsite\1_Full Vehicle\`（`Spindle Matrix_onsite.cfg`、`Spindle Direct - Vehicle Loading.cfg` 及 `eDAQ\` 4 个、`Main\` 1 个）；另保留本机 `Config\demo.cfg`（与备份 `1_MPLS\demo.cfg` 同哈希 `bb4931b6…`），共 14 个 |
| 项目数据 | `Projects\Project1\Profiles\` 6 个驱动文件；`MPT\Procedures\` 7 个、`MPT\Specimens\` 5 套；`Import-Export Files`；`Shutdown Recorder`、`Scope Images`、`BTW`、`CANdbc`、`IOPlugins` 目录 |
| 系统设置 | 备份 `System.793settings`（5.7D 5404，21455 B，含台架 app 设置：`Scope_Instances_Allowed=6`、`Max_Num_Meters=72`、`Import_Export_Enabled=Yes`、`Run_Demo_Mode=No`、`Display_EULA=No` 及资源管理器/站历史等；含 `Product_Key` 设置项——值未读取、未输出）。5.7D 无 `DATA_ACQ_MGR` 键，Station Manager 运行未报错 |
| 其他 | `Unit Assignment Sets`（保留 5.9C 版）、`MPT\Procedure Templates\default.000`、`defaultKeyNames.ini`、EULA 各语言、备份中的崩溃转储文本与 `*.log` |

### 7.3 重启与站加载验证（均只连本机仿真 Supervisor）

1. `Sysload.exe /DSP /SUP /SIM /MIN`（cwd `C:\MTS 793`）成功：`Sup.exe` PID 7344（`Demo MTS FlexTest 200 Supervisor`）监听 `0.0.0.0:58582`，`Dsp.exe` PID 16988（`DSP Simulator`）。System.793settings 仍为 `version_793sw="5.7D 5404"`、`Run_Demo_Mode=No`。
2. `Stmgr.exe /Project Project1 /St demo.cfg`（PID 2480）加载成功：`Station Manager < MTS FlexTest 200 : demo.cfg : default >`；只读 CCAPI 探针 `runtime_state_probe_full329.txt` 正常（97 对象，与合入前一致）。
3. 切换到台架主站配置：`Stmgr.exe /Project Project1 /St "1_MPLS\Spindle Matrix.cfg"`（**路径含空格必须带引号**；不带引号时弹 `Unable to Open File: 'C:\MTS 793\Controllers\MTS FlexTest 200\Config\Matrix.cfg'`，Stmgr 窗口标题 `Error`）。
   - 加载耗时约 8–12 s；窗口标题 `Station Manager < MTS FlexTest 200 : Spindle Matrix.cfg : 6DOF PC >`，状态栏 `Simulation`，左下警告 `Warning: [Stmgr] Gate Interlock not connected.`；截图 `station_manager_spindlematrix.png`（界面显示 Left Long Comp、Disp/Gain、6DOF PC、HSM 1 LF/RF/LR/RR、Park/Ride 等 Rig Commands）。
   - Station Manager 加载后更新了 `Config\1_MPLS\Spindle Matrix.log`（28136→28948 B）与 `demo.log`；`Spindle Matrix.cfg` 内容哈希与备份一致（`da38f768…`），`Spindle Matrix.lck` 为运行期锁文件。

### 7.4 Spindle Matrix 站 CCAPI 只读结果（`runtime_state_probe_spindlematrix.txt`，2026-12-22 09:32:47）

- 连接：`127.0.0.1`，`Simulation=True`；全程未连接 `148.150.203.*`。
- 站摘要与 `demo.cfg` 相同：`ApplicationType=Control`、`LoadState=Ready`、`TestState=RequestedTestState=ProgramState=Stop`、`ControllingApplicationParameter=Station Manager`、`Min/MaxHydraulicPowerState=Off`、`CStopsEnabled=False`、`TestControlChangeLock=False`、`LocalControlEnableParm.State=True`、`PowerInterlock=True(signal=1)`、`ProgramStopInterlock=False(0)`、`ProgramHoldInterlock=False(0)`、`GateInterlock=<null>`、`MainPower=<null>`、`MasterSpan.Target` 空。
- 对象总数 **1296**（`demo.cfg` 为 97）。
- 通道 **26 个**（`Ch 1`…`Ch 26`，`RChannel`，`ProgramAndControl`，`rtRate=1024`，`rwSG=False`），例如：
  - `Ch 5`：ActiveMode `Displacement`（modeId=1），ControlModes `Force(modeId=0)`、`Displacement(modeId=1)`；`LocalPower`=`HSM 1 LF`。
  - `Ch 1`：仅 `Displacement(modeId=0)`；`Ch 2`：`Force`+`Displacement`。
  - 全部通道 `Setpoint=0`、`Span=1`、`spLocked=False`、`spanLocked=False`、`Command/ActiveFeedback/Error=0`。
- 本地功率 **4 个 HSM 对象**：`HSM 1 LF`、`HSM 2 RF`、`HSM 3 LR`、`HSM 4 RR`（`RHsm`，`powerType=HSM`，`IsReadOnly=False`，`NumStates=3`，`IsConnectedToMainPower=False`，状态 `Off|Pilot|…|High`）；无 `RHps`/`MainPower` 对象。
- 联锁对象：`Interlock 1`（True，signal=1）、`Program Interlock 1`（False，0）、`Program Hold Interlock 1`（False，0）、`C-Stop_1 Interlock 1`（False，0）、`C-Stop_2 Interlock 1`、`C-Stop_3 Interlock 1`（state=False，signal 输出为空）。
- 信号段共 694 行（含 `HSM 1 LF On/High`、各通道 `Active Mode ID`/`Segment Integer Count` 等），探针输出中无 `!!` 异常行。
- 本条仅执行只读探针；**未**在 Spindle Matrix 站执行任何写操作、功率、Run/Hold/Reset 或 Profile 播放。

### 7.5 当前状态与未验证项

- 当前运行：`Sup.exe` PID 7344、`Dsp.exe` PID 16988、`Stmgr.exe` PID 23612，Station Manager 打开 `Spindle Matrix.cfg`，`Simulation` 模式，全站 `Stop`、功率 Off。启动命令：
  ```powershell
  Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Sysload.exe" -ArgumentList "/DSP","/SUP","/SIM","/MIN" -WorkingDirectory "C:\MTS 793"
  ```
  ```powershell
  Start-Process "C:\Program Files (x86)\MTS 793\ntbin\Stmgr.exe" -ArgumentList '-Project Project1 -St "1_MPLS\Spindle Matrix.cfg"' -WorkingDirectory "C:\MTS 793"
  ```
- 未验证：备份内其余 12 个站配置（Actuator Direct、Spindle Direct 系列、2_Onsite/eDAQ 系列）未在仿真器逐个加载；真实 IMC/EtherCAT/eDAQ 硬件与台架标定文件未做标定/采集流程；未在 Spindle Matrix 上做任何控制写入；真实控制器未连接。
- `System.793settings` 来自 5.7D 备份，5.9C 运行时未改写其版本号；若 5.9C 需要新增键（如 `DATA_ACQ_MGR`）可能由程序按默认值处理，当前未观察到异常。
- 备份 `System.793settings` 含 `Product_Key` 设置项；本次未读取或输出其值，未写入任何日志/evidence。
