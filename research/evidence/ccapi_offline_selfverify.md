# 793 CCAPI / Coops 离线自证（第五轮，2026-12-22）

**范围**：`docs/03` §10 的 5 个问题（Q1–Q5）。**只在离线环境做只读检查与静态分析**；未连接任何 793 控制器，未启动 `Sysload.exe`/`Stmgr.exe`，未修改安装文件、注册表、许可配置或防火墙；注册表只枚举名称，不读取许可值（LicKeys 的值未读出）。

**结论（先看）**

| # | 问题 | 结论 | 证据强度 |
|---|---|---|---|
| 1 | CCAPI/Coops 是否有开发者文档、示例、支持声明 | 安装内**无** CCAPI/Coops 的 XML 文档、PDB、源码或开发文档；793 帮助 PDF（5 份）0 命中；唯一“示例”是 `Http793Listener.exe`（35 KB，HTTP 9999 演示监听器）+ `SimpleAppHost.dll`（4.6 KB，ASP.NET 宿主壳）。旧 `ocom_*` COM 文件仍在，但 5.9 是否支持无文档说明 | 实测（文件/字符串/IL） |
| 2 | 连接是否需要额外许可 | 客户端程序集（ICCAPI/Coops/Oliver/MTS.Core）**无任何许可检查代码/引用/字符串**；连接路径 IL 只校验协议握手与 `SystemProxy.state()==1`；`Http793Listener` 读 `mproj://license/LicKeys/` 仅用于网页显示。注册表已有 24 个 793 功能选件许可键（无 CCAPI/Coops 键）。**控制器端是否校验许可未知** | 实测（静态）；控制器端未知 |
| 3 | 连接条件 / 应用类型 | 连接 = DNS 解析 + TCP 58582 + 控制器回送的第二端口 + 握手 XOR + ARP 取 MAC + 版本查询 + 等待系统 `state()==1`；**不要求同机、无账号口令/TLS**。`ApplicationType` 不是连接参数；它是工位应用 `StnApp` 的属性（`setAppType` 发往控制器），`Monitor=4`/`Summary=8` 是否只读由控制器决定，**离线无法证实** | 实测（IL+反射）；控制器端语义未知 |
| 4 | 写调用安全约束 | 未实机测试。给出 L0–L6 共 7 层护栏：环境门（仅仿真/回环）、身份/角色（Monitor/Summary 观测、Control 单独授权）、连接/状态检查、写前安全状态读回（watchdog、PowerSafetyMask、CStops、联锁、MainPower）、写操作目录与人工确认、执行约束（超时/读回/不重试/失联安全序列）、审计 | 文档+IL 推导，**未运行验证** |
| 5 | `148.150.203.<boxId>` 与跨机 | 代码中地址公式为 `"148.150.203." + (boxId+1)*8`（boxId 0→`.8`、1→`.16` … 15→`.128`；>15 抛异常；负数未检查）；仿真模式下为 `localhost`。主控制器地址 = `ConnectToController(controllerName)` 传入值（安装默认 `148.150.203.191`）。跨机需二层可达（`SendARP` 取 MAC）且控制器放行 TCP 58582 与回送端口 | 实测（IL+反射）；防火墙/跨网段未测试 |

---

## 1. 材料与方法（全部只读）

| 方法 | 工具/脚本 | 产物 |
|---|---|---|
| 安装树/文档检索 | `find`/`grep`；`pdftotext` 转 5 份 793 Help PDF | `research/scratch/ccapi_verify/pdftxt/`（CCAPI/Coops/AppLink/148.150.203/http793 均 0 命中） |
| 程序集元数据与 `#US` 字符串 | `research/scratch/ccapi_verify/scan_assemblies.py`（dnfile） | `research/evidence/ccapi_offline/assembly_scan.txt` |
| IL 反汇编（craft-anything 内置 ECMA-335 引擎；ILSpy CLI 未安装） | `managed_members_list(include_il=true)` 对 `AppLinkContext`、`SocketDownlink`、`RSystem`、`HttpListenerDemo.Program`、`StnApp` 等类型抽取；整理为文本 | `research/evidence/ccapi_offline/{applinkcontext,socketdownlink,httplistener_program,rsystem}.il.txt` |
| 常量/枚举值 | dnfile 读取 Constant 表 | 见 §3–§5 |
| 纯本地运行验证（无网络） | `research/evidence/ccapi_offline/reflect_probe.ps1`（32 位 PowerShell 反射加载 `CCApi\*.dll`，只调用 `ipFromBoxId`、读常量/枚举） | `research/evidence/ccapi_offline/reflect_probe.txt`（exit 0） |
| 注册表只读枚举 | PowerShell `Get-Item`/`GetValueNames()`（仅名称；仅显示 `Base_Section` 的 4 个非敏感值） | 见 §4 |
| 文件指纹 | `sha256sum` | `research/evidence/ccapi_offline/file_hashes.txt` |

关键文件 SHA-256（完整见 `file_hashes.txt`）：

| 文件 | SHA-256（前 16 位） | 版本/说明 |
|---|---|---|
| `CCApi\MTS.Controller.ICCAPI.dll` | `8d452bab3eca5d3d` | 1.2.0.0 |
| `CCApi\MTS.Controller.CCAPI.Oliver.Coops.dll` | `2f6553f0762717fa` | 1.2.0.0 |
| `CCApi\MTS.Controller.CCAPI.Oliver.dll` | `7d2f4c3ec2fa9480` | 1.2.0.0 |
| `CCApi\MTS.Core.dll` | `03f8b3400ec9c48a` | 1.2.0.0 |
| `Http793Listener.exe` | `e231c7e1fbf31a51` | 1.0.0.0；引用 SimpleAppHost 1.0.0.0 + CCApi 1.2.0.0 |
| `SimpleAppHost.dll` | `f3b26785391d8486` | 1.0.0.0；2 类型/3 方法 |
| `793SystemOptions.xml` / `_en.lng` | `bd0b02c17316d863` / `86129a96dc3d8dc6` | Demo Mode 键与说明 |
| `793ControllerOptions.xml` | `79038dccd0fa0f41` | 默认控制器 IP `148.150.203.191` |

---

## 2. Q1：CCAPI/Coops 文档、示例与支持状态

**实测事实**

- `C:\Program Files (x86)\MTS 793\` 仅含 `Help/`、`Teds/`、`ntbin/` 与少数顶层文件（`License.TXT`、`system Software Readme.htm`、`SYSDEF.udf` 等）。全盘查找 `*ccapi*`、`*coops*`、`*http793*`、`*.xml`（相关）、`*.pdb`、`*.cs`、`*.sln`、`*.chm`：CCAPI 相关只有 `ntbin\CCApi`、`ntbin\CCApi11` 两组程序集、`ntbin\CoopsLink.dll`、`Http793Listener.exe`(+`.config`) 与 4 个选项 XML；**无 XML 文档、无 PDB、无源码示例**。
- 793 Help PDF 中 5 份（`793_Control_Software`、`Options`、`Controller_Overview`、`Utility_Software`、`Hybrid Simulation`）转文本后检索 `ccapi|coops|applink|148.150.203|http793`：**0 命中**。`License.TXT` 是通用 MTS EULA，无 CCAPI/Coops 条款。
- `CCApi11\`（1.1.0.0）与 `CCApi\`（1.2.0.0）并存，两者均只有 DLL；`Http793Listener.exe` 引用 1.2.0.0。
- 旧 COM 文件仍在 `ntbin\`（`ocom_rt.exe`、`ocom_boxes.exe`、`ocom_units.dll`、`ocom_util.dll` 等），但本机没有任何说明其在 5.9 上受支持的文档。
- 唯一可执行示例 `Http793Listener.exe`（IL 见 `httplistener_program.il.txt`）：
  - `Main`：`SimpleAppHost.SimpleHost.InitialiseHost()` → `HttpListener` 前缀 `http://+:9999/`，认证方案 = `AuthenticationSchemes.Anonymous`（32768），后台线程循环处理请求。
  - 通过 `MTS793Boxes.IMTSSettingsMgr.QueryString` 读 `mproj://system/Base_Section/Product_Name`、`mproj://793registry/Base_Section/Version_Num`/`Build_Num`、`mproj://controller/Base_Section/System_IP_Address`、`mproj://license/LicKeys/<键>`、`mproj://system/StMgr_User_Preferences/GenericAppsMenu`、`mproj://system/Base_Section/Exe_Dir`。
  - URL 关键字：`MTSINFO`、`MTSHELP`、`MTSOPTIONS`、`MTSSYSINFO`/`DEMOMTSSYSINFO`、`MTSSTNINFO(<站名>)`/`DEMOMTSSTNINFO(...)`、`SYSSTATE`/`DEMOSYSSTATE`、`FILE(...)`。
  - 含 `DEMO` 的 URL 只把连接 IP 换成 `127.0.0.1`（否则用 `mproj://controller/Base_Section/System_IP_Address`）；**不是离线仿真环境**，仍调用 `ISystem.ConnectToController(ip)` 与 `AppLinkContext.Connect(ip)`。
  - `ConnectAndGetInfo(ip, station)`：若已有旧连接，先调用 `ISystem.Simulation()`（见 §5：它是查询，不是命令）再 `DisconnectFromController()`；随后 `new RSystem()` → `ConnectToController(ip)` → 另建 `new AppLinkContext()` → `Connect(ip)` → `SystemProxy`（`GetObject("system")`）→ 读取系统/工位信息；异常时清空 `_curIp`。
- `SimpleAppHost.dll`：仅 `SimpleHost.InitialiseHost()`（`ApplicationHost.CreateApplicationHost(typeof(SimpleHost), "/", "c:\\HttpListenerWebHost")`）、`ProcessRequest(page, query)`（`SimpleWorkerRequest` → `HttpRuntime.ProcessRequest`）与构造函数；只是把 HTTP 文本处理寄宿到 ASP.NET 的最小壳，无 CCAPI 逻辑。

**结论**：Q1 的“是否随附开发者文档/示例/支持声明”——**无文档、无正式支持声明；只有二进制示例 `Http793Listener.exe`（可反编译作为用法参考）**。旧 `ocom_*` 在 5.9 上是否仍受支持：无本机证据，维持未知。

---

## 3. Q2：许可要求

**实测事实**

- 注册表（只读，仅名称）：
  - `HKLM\SOFTWARE\WOW6432Node\MTS Systems` 下存在 `793.00`、`Echo`、`MTS 793.00 System Software`、`MTS Licensing Software`；卸载项含 `MTS Systems Licensing Software`、`MTS 793.00 System Software`、`RPC Pro` 等。
  - `793.00\5.9\Base_Section` 值名（7 个）：`Root_Dir, ProgramFiles_Dir, Version_Num, Build_Num, Last_Build_Num, Default_Project_Path, ProjectFiles`。
  - `793.00\5.9\LicKeys` 值名（24 个）：`Calculations_Enabled, Output_Calcs_Enabled, PC_Per_Station_Installed, APC_Optimizer_Enabled, AIC_Optimizer_Enabled, FromTo_Optimizer_Enabled, PVP_Optimizer_Enabled, MPT_Installed, ProfEdit_Installed, Trend_Installed, Fatigue_Installed, TH_Play, TH_Acq, DOF_Enabled, TVC_Enabled, AHC_Enabled, CASC_Enabled, MPT_Variables_Enabled, CAN_Bus_Enabled, MPT_SBC_Installed, Internal_Model_Enabled, External_Model_Enabled, EtherCAT_Enabled, StateMachine_Enabled`。**均为 793 功能选件，无 CCAPI/Coops/ICCAPI 相关键**。值本身未读取。
  - `MTS Licensing Software\1.00.000`、`MTS 793.00 System Software\5.9C` 存在，无值名；`HKCU\SOFTWARE\MTS Systems` 不存在。
- 程序集引用：`ICCAPI` 引用 mscorlib 2.0、MTS.Core 1.2.0.0、System.Windows.Forms、System.Core；`Coops` 引用 mscorlib、ICCAPI、MTS.Core、System；`Oliver` 引用 MTS.Core/ICCAPI/mscorlib/Coops/System/MTS793Boxes/MTS793Util/System.Core/PresentationCore；`MTS.Core` 引用 BCL。**均无许可组件引用**。
- 元数据 `#Strings`/`#US` 扫描：ICCAPI/Coops/Oliver/MTS.Core 中无 `License/Licence/Expire/Trial/Demo/UserLevel/Permission` 相关方法名或用户字符串（`Http793Listener` 的 `mproj://license/LicKeys/` 除外）。
- Coops `AppLinkContext.Connect`、`SocketDownlink.Connect`、`SocketDownlink.IsVersionOk/GetVersion/Lookup`、`GetNodeId/SetNodeId` 的 IL 中**没有许可调用**；`RSystem.ConnectToController` 只是 `Context.Connect` + `GetObject("system")` + `GetProxy` + `GetObject("gSysObject")`。
- `Http793Listener.GetInstallationInfo` 用 `ProdOptionsTable`（静态表，22 行 × 3 列：说明、许可 ID、LicKeys 键名）拼 `mproj://license/LicKeys/<键>`，仅用于 `MTSOPTIONS` 页面显示；表项示例：`793.02 Calculations` / `HMD-71953` / `Calculations_Enabled`；`793.03 Calculations with Outputs` / `YFK-80434` / `Output_Calcs_Enabled`；`793.04 PC-Per-Station` / `JBS-10087` / `PC_Per_Station_Installed`；`793.05 Amplitude Phase Control` / `ARC-08028` / `APC_Optimizer_Enabled`；`793.06 Adaptive Inverse Control` / `GHM-12197` / `AIC_Optimizer_Enabled`；`793.07 Arbitrary End-level Control` / `MSD-06002` / `FromTo_Optimizer_Enabled`；`793.07 High Resolution ...` / `AMG-16073` / `FromTo_Optimizer_Enabled`；`793.10 MultiPurpose TestWare` / `TGN-09169` / `MPT_Installed`。它不阻止连接。

**结论**：客户端 CCAPI/Coops 自身不读取、不校验许可；操作许可仅体现为 793 功能选件（`LicKeys`）。**未知**：控制器/`MTS Licensing Software` 是否对 CCAPI 客户端强制许可、仿真/Demo 模式是否需要许可——无真实控制器可测，也无文档。

---

## 4. Q3：连接条件与 `ApplicationType`

**调用链（IL 实测）**：`ISystem.ConnectToController(controllerName)` → `RSystem.ConnectToController` → `AppLinkContext.Connect(controllerName)` → `SocketDownlink.Connect(server)` → `IsVersionOk()` → `SetNodeId`/`InstallDownLink(0..1023)` → `InitializeProxyTables()` → 读取 `system` 代理、检查 `state()`、枚举 `gSysObject`、按 `gSystem.getList(16, arr, 2048, ref str)` 结果对每个非零 box 调 `ipFromBoxId` + `appLinkAdd`。

**`SocketDownlink.Connect(string server)`（IL `socketdownlink.il.txt` L171–292）**

1. `Dns.GetHostAddresses(server)`：`server` 可为 IP 或主机名。
2. 新建 TCP 套接字（AF_INET/SOCK_STREAM/TCP），连接 `server:58582`（常量 `CoopsPort=58582`），`ReceiveTimeout=5000 ms`。
3. 读取 4 字节端口号（`BitConverter.ToInt32` + `IPAddress.NetworkToHostOrder`），恢复无限超时。
4. 新建第二个 TCP 套接字，连接同一主机地址的该端口；`verifyRecvSockServerAccept` 读 4 字节并校验 **received == port ^ 0xA5A5A5A5**（`-1515870811`）；控制器关闭连接或校验不符 → `CCApiException`。
5. `FindMacAddr(server)`：
   - `server` 等于 `"127.0.0.1"` 或忽略大小写等于 `"localhost"`：取本机第一个 `OperationalStatus==Up` 网卡的物理地址（找不到则为 6 字节全零并返回 true）；
   - 其他：DNS → IPv4 → `iphlpapi.SendARP(destIP, 0, mac, ref len)`；失败抛 `CCApiException("Couldn't get MAC address of controller")`。
6. 任一异常先 `CleanupSockets()` 再抛出。

**`AppLinkContext.Connect`（IL `applinkcontext.il.txt` L704–848）**

- 若已连接（`server != null`）→ `CoopsException("Link is already connected")`。
- `SocketDownlink.Connect` 的 `SocketException` 被包装为 `CCApiLinkErrorException("MtsStrings.ControllerConnectionError", ex)`。
- 版本检查：`IsVersionOk()` 调用 `GetVersion(128, ref version, 1, buildNum)`（selector 21，签名串 `"O<LS<LL"`），随后读取 `buildNum[0]` 并丢弃，**无条件返回 true**。`Connect` 中“版本不符→`MtsStrings.ControllerIncorrectVersion`”分支实际只会在 `GetVersion` 抛异常/返回空时触发，**没有真正的版本比较**。
- `thisNode = SetNodeId(0, getNodeId(1))`（selector 19 `"LLL"` / selector 20 `"OL"`），安装主下行（route 0..1023）并建代理表，触发 `ConnectionStateChanged(true)`。
- 读 `system` 对象 → `SystemProxy`：`state()` 必须等于 1，否则 `CoopsException("System is not loaded yet.")`；`mode() != 0` 记为 `bSimulation`（`Simulation()` 方法返回 `mode()==1`，见 §5）。
- `gSysObject` 不存在则跳过后续；存在则 `gSystem.getList(16, arr, 2048, ref str)`：对 `i = 1..15`，若 `arr[i] != 0` 则 `ipFromBoxId(i, bSimulation, ref ip)` 并 `appLinkAdd(ip)`（`appLinkAdd` 再建一个 `SocketDownlink`，`Connect(ip)` → `getNodeId(1)` → `SetNodeId(thisNode, node)` → `InstallDownLink(downLink, isMaster=false, node, node+16)`）；失败抛 `CCApiLinkErrorException("MtsStrings.ControllerConnectionError", SocketException)`。

**网络/依赖要求（静态）**

- 无账号/口令、无 TLS、无客户端认证；明文二进制 TCP 协议。
- 出站到控制器 TCP 58582；随后出站到控制器回送端口。本机未监听 58582（`Get-NetTCPConnection -LocalPort 58582` 无结果），本机也无 793 控制器进程。
- `Coops` 唯一本机模块引用 `iphlpapi.dll`（`SendARP`）；`Oliver` 引用 `kernel32.dll`、`ole32.dll`。
- **不要求应用与控制器同机**：`controllerName` 可为任意可解析主机名/IP；但非回环地址必须能通过 ARP 取到目标 MAC，即应用 PC 与控制器需二层可达（同广播域/VLAN）。
- 控制器端是否还有防火墙/访问控制：未测试；未改动任何防火墙规则。

**`ApplicationType`（实测）**

- 枚举值：`Unknown=0, Manager=1, Control=2, Monitor=4, Summary=8`（位标志形式）。
- **连接时不做 ApplicationType 检查**：`ConnectToController`/`AppLinkContext.Connect` 无该参数、无该比较。
- 它是工位应用对象 `StnApp` 的属性：`RStation.set_ApplicationType(value)` 存字段并调用 `StnApp.setAppType(int)`（Coops selector 697，类型串 `"OI"`，经 `Forward` 发往控制器）；`RStation.get_ApplicationType()` 读 `StnApp.getAppType()`（selector 296，`"I"`）。
- `RStation.FindStationByName`：若工位尚无 `StnApp`，以 `StnAppClass.nnew(applicationId, 2, stationId, 0)` 新建（`appType=2` 即 `Control`）并设 `ApplicationType=Control`。
- `RStation.set_ApplicationType` 在 `applicationType == 2 (Control)` 时额外查找 `"Interlock"` 动作并设为 `UponCommLossAction`（通信丢失时由客户端触发的动作）；`Monitor/Summary` 无此客户端接线。
- 控制器是否对 `Monitor/Summary` 实施只读/限权：**未知**（程序集内无相关字符串或文档）。
- `Run_Demo_Mode` 系统选项（`793SystemOptions_en.lng`）：`Yes` = 启动 Station Manager 时自动启动 Demo System Loader（模拟硬件，演示安装用）；`No` = 启动 System Loader（真实硬件）。本次未启动任何 Loader，未查询/修改该选项值。

---

## 5. Q5：`148.150.203.<boxId>` 规划与跨机

**实测事实**

- 常量 `AppLinkContext.MTS_REALTIME_NET_1 = "148.150.203."`。
- `AppLinkContext.ipFromBoxId(long boxId, bool bSimulation, ref string ipAdr)`（IL L504–538；x86 反射运行 `reflect_probe.txt`）：

| boxId | bSimulation=false | bSimulation=true |
|---|---|---|
| 0 | `148.150.203.8` | `localhost` |
| 1 | `148.150.203.16` | `localhost` |
| 2 | `148.150.203.24` | `localhost` |
| 15 | `148.150.203.128` | `localhost` |
| 16 | `CCApiLinkErrorException: Applink:ipFromBoxId Invalid box id value.` | 同左（先检查 boxId，再判断仿真） |
| -1 | `148.150.203.0`（只检查 `boxId > 15`，未检查下界） | `localhost` |

- 公式：`ip = bSimulation ? "localhost" : "148.150.203." + ((boxId + 1) * 8)`。
- 调用点：`AppLinkContext.Connect` 中 `i = 1..15`（`arr[0]` 不参与循环），即附加 box 的地址只会是 `.16, .24, …, .128`；仿真模式下全部为 `localhost`。`bSimulation = (SystemProxy.mode() != 0)`。
- 主控制器地址不是由 `ipFromBoxId` 产生，而是 `ConnectToController(controllerName)` 传入的字符串。安装默认值来自 `793ControllerOptions.xml`：`mproj://controller/Base_Section/System_IP_Address` 默认 `148.150.203.191`（`system Software Readme.htm` 中该网段地址也只用于 FTP 示例）。`.191` 不在 `(boxId+1)*8` 序列内。
- 纠正：`docs/02` §10.4 之前写的“`"148.150.203." + boxId`”有误，正确为 `(boxId+1)*8`（已在 §13 修正）。

**跨机含义（推导）**

- 应用与控制器可不同机；主机名/IP 均可。非回环目标通过 `SendARP` 取控制器 MAC ⇒ 需要与控制器在同一二层网段（跨三层路由时 ARP 无法解析，连接会以 “Couldn't get MAC address of controller” 失败）。
- 控制器须允许入站 TCP 58582 及随后回送的第二个 TCP 端口（端口号由控制器动态给出）；应用侧只需出站。
- 回环路径（`127.0.0.1`/`localhost`，含仿真模式）不调用 `SendARP`，取本机第一个 Up 网卡 MAC。
- 仅本机静态/文档检查；未做跨机抓包、未探测防火墙、未连接任何控制器。

---

## 6. Q4：写调用安全护栏（未实机测试，供 Lib793Rig/Agent 设计）

**状态**：本节是护栏设计，不是实测结论；本次未对真实或仿真控制器执行任何写调用。

| 层 | 护栏规则 | 依据 |
|---|---|---|
| L0 环境门 | 现阶段仅允许回环/仿真目标：`controllerName` 仅接受 `localhost`/`127.0.0.1`（或独立批准的仿真主机）；禁止默认探测/连接 `148.150.203.0/24` 与任何台架网络；主机白名单写死在配置中并审计 | §4、§5 |
| L1 身份/角色 | 观测进程使用 `ApplicationType.Monitor(4)` 或 `Summary(8)`；`Control(2)` 只授予独立授权的控制进程；不要把 `ApplicationType` 当作已证实的只读强制手段（控制器端语义未知），客户端仍须自己做写操作白名单 | §4；`docs/03` §9 引用“793 API 相对无保护” |
| L2 连接/状态检查 | 写前必须确认：`ISystem.IsConnected()`；`ISystem.Simulation()` 为 true（仅离线阶段）；系统 `state()==1`（已加载）；记录 `UniqueID`（控制器 MAC）与版本握手结果；检查 `ConnectionStateChanged`，断链即冻结写队列 | §4 |
| L3 运行期安全状态读回 | 写前读取并记录：`IStation.MainPower`/`IPower` 状态、`PowerSafetyMask`（StationInterlocked/ChannelRunning/ActuatorInMotion 等）、`CStopsEnabled`/`CStopInterlocks`、`ProgramStopInterlock`/`ProgramHoldInterlock`/`GateInterlock`、`IInterlock.StateParameter`、`TestState`/`ProgramStateParameter`；任何一项不在预期即拒绝写 | `docs/02` §10.4/§12 |
| L4 写操作目录与审批 | 下列动词逐项白名单，每次调用前人工确认或授权链签名；仿真干跑通过后才允许更高一级：状态切换（`RequestTestStateChange`/`SetTestState`，`ProgramStates.Run/Stop/Hold` 等）、`IAction.Trigger`、设定值/量程（`SetSetpointToValue`/`JamSetpointToValue`/`SetSpanToValue`/`JamSpanToValue`/斜坡）、`ISetpointGroup.JamToTarget/RampToTarget/RampMinMaxTarget`、`IProfile.Play/Queue`、`IPower.GetHigh/Low/OffCommand`、`MainPower`、`IInterlock.Interlock/Reset/GetInterlockCommand`、`ResetTime/SetTime/ResetRunningTime`、采集启停（`IDacq`/`ITimeHistoryAcquisition` 的 `Start/Stop/Hold/Resume/Reset`）、控制器调参（`IController`/`TuningParameters`/`FilterList`） | `docs/02` §10.4 |
| L5 执行约束 | 强制 `EnableMainThreadWatchdog(true)` + `SetMainThreadWatchdogTimeout` + 心跳 `MainThreadWatchDogPing()`；禁止关闭 watchdog/联锁；每个写调用设置超时并检查返回状态（`SetPointStatus`、`ModeSwitchStatus`）；禁止自动重试非幂等命令；异常/超时即调用安全停机序列并 `DisconnectFromController()`；不手写 Coops selector/`Forward` 调用（只用 ICCAPI 公共接口） | `docs/03` §11；§4 |
| L6 审计 | 记录操作者、会话 ID、命令参数、调用前后读回值、返回码、时间戳、控制器 UniqueID；日志只追加；不持久化任何凭据（本协议本身无凭据） | 通用要求 |

**注意**：`RStation.set_ApplicationType` 对 `Control` 应用接有 `UponCommLossAction("Interlock")`（客户端侧通信丢失动作）；不要把它当作唯一失联保护——控制器失联后的真实行为（尤其对 Monitor/Summary）未知，需在仿真+评审中验证。

---

## 7. 未验证项与剩余风险

1. **运行期仿真未执行**：本机未运行 793 控制器/`Sysload.exe`，58582 无监听；未启动 `Sysload.exe`/`Stmgr.exe`（会改变系统状态，且 Demo Mode 未确认，可能面向真实硬件）⇒ 没有实际 `ConnectToController`/仿真连接/读写往返数据。
2. **控制器端语义未知**：控制器对 `ApplicationType`（Monitor/Summary 是否只读）、许可、最大连接数、加密/认证（当前看是无认证明文）的强制情况；版本校验实际被 `IsVersionOk` 短路。
3. **网络要求**：防火墙规则、跨网段/路由、多网卡选择、控制器回送端口范围均未实测；`SendARP` 仅同二层可用为规范推导。
4. **旧 `ocom_*` COM API 在 5.9 上的可用性**未知；未测试 `CCApi11`（1.1.0.0）。
5. **帮助 CHM**（`Help/793_Control_Software.chm`）未解包，仅用同名 PDF 文本检索；如 CHM 含额外内容需另行确认。
6. 本次静态结论均基于程序集 1.2.0.0 的具体哈希版本（见 `file_hashes.txt`）；其他机器上的补丁版本可能不同。

---

## 8. 复现命令（PowerShell / uv）

```powershell
# 只读扫描程序集元数据与字符串
uv run --no-project --managed-python --with dnfile python research/scratch/ccapi_verify/scan_assemblies.py > research/scratch/ccapi_verify/assembly_scan.txt

# 离线反射探针（32 位 PowerShell；不联网、不改文件）
C:\Windows\SysWOW64\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File research\scratch\ccapi_verify\reflect_probe.ps1

# 关键文件哈希
Get-FileHash "C:\Program Files (x86)\MTS 793\ntbin\CCApi\*.dll","C:\Program Files (x86)\MTS 793\ntbin\Http793Listener.exe","C:\Program Files (x86)\MTS 793\ntbin\SimpleAppHost.dll" -Algorithm SHA256
```

IL 原始抽取文件在 `research/evidence/ccapi_offline/`（由 craft-anything `managed_members_list(include_il=true)` 生成后整理为文本；因 `ilspycmd` 未安装，`managed_ilspy_decompile` 不可用）。
