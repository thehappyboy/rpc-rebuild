# RPC Pro 标准流程与工作空间配置

本页保留早先的 Setup 界面观察，并补充标准模板全部流程及调用关系。本文不声称已逐项实跑。

## Setup：创建或打开及关联控制器

来源：RPC Pro Applications Software Reference，第 37 页，3.16–3.16.2（../../reference/RPC Technology/1_Tools/RPCPro_Apps.pdf）。本机 RPCProject1 空项目中打开 Setup，观察到 Create 页、名称 Default、Attach to controller 已勾选；未继续创建或连接控制器。此默认状态只代表本次观察。

前置与入口：须先打开项目，再启动 Setup Pro。无现有 Setup 时窗口自动进入 Create 页；已有 Setup 时进入 Open 页。连接控制器的应用（手册举 Model Pro、Simulate Pro）使用前须先创建 Setup，之后可从这些应用编辑 Setup。

未关联控制器：不选 Attach to controller 时，软件创建含 0 个 drive 和 0 个 response 通道的 Setup；随后添加通道时，通道描述、满量程、限值和单位使用默认值。以后可重开 Setup，选择并关联控制器或更换所选控制器。

关联控制器：选中后系统可查询控制器的通道配置。手册对 Series 793 FlexTest 指出，系统从 Station Manager 获取通道数量、描述、满量程和单位，并填入 Setup Pro 的 Station Drive 与 Station Response 页。该行为是控制器特定例子，不等同于已验证所有控制器。

迁移判断（建议）：保留离线创建、稍后关联和更换控制器的路径；增强为清楚显示配置来源、离线默认值与控制器读取值，并在应用读取结果前展示差异和人工确认。不要把空通道的离线 Setup 当成已完成的台架配置，也不要把读取配置等同于硬件试验已验证。

原观察未覆盖模板、保存及其余应用。下文和主文按手册与安装配置补齐，真实控制器连接与执行仍未验证。

## 标准模板中的全部流程

以下是后续只读盘点。上面的 Setup 观察保留为独立记录。安装版 A、T 和配置的来源见[复核依据](../../research/evidence/rpcpro_inventory.md)。[主文](../08_RPCPro原版功能与引导逻辑.md)解释六个应用的业务步骤，[工具表](tools.md)列出可组合能力。

RPCProject1 的五份 Processes.Processesprj 共列 29 行。逐项核对同目录对应的 Toolprj，5 个 None 均为零步，剩余 24 项共 61 步。按应用计数，同名跨应用不去重。步骤来自配置的 Name 字段，右栏为作用、依赖和需复核的事项。配置不表示已被调用。

| 应用及表内序号 | 流程名 | 步数 | 配置顺序 | 输入、结果或注意事项 |
|---|---|---:|---|---|
| Acquire 1 | None | 0 | — | 不挂接可选流程，不能据此断言跳过全部业务动作 |
| Acquire 2 | Acquire Response Analysis | 3 | Plotter Utility - Response → Spectrums - ASD → Statistics - Response | 当前采集时历 → 时历图、自谱、统计。可在采集后自动触发 |
| Acquire 3 | Resample Data | 1 | Resample | 指定输入 → 新采样率版本。批量处理前核对目标采样率 |
| Acquire 4 | Spectrums Calculation | 1 | Spectrums - PSD | 时历 → 谱矩阵。步骤标题含 PSD，不据此推断所有谱参数 |
| Acquire 5 | Statistics Calculation | 1 | Statistics | 时历 → 统计结果。与文件产物分开留痕 |
| Acquire 6 | Levelcross Calculation | 1 | Levelcross | 时历 → 穿级计数，检查级别与通道 |
| Acquire 7 | Remove Mean | 1 | Region Scale and Offset - Remove Mean | 区域运算实现去均值，复核选择范围 |
| Acquire 8 | Remove Offset | 1 | Region Scale and Offset - Remove Offset | 区域运算实现去偏置，需明确参考 |
| Acquire 9 | Remove Trend | 1 | Region Scale and Offset - Remove trends | 区域运算处理趋势，先辨别真实慢变化 |
| Acquire 10 | Remove Trend and Mean | 2 | Region Scale and Offset - Remove trends or drifts → Region Scale and Offset - Remove Mean | 两步的输入字段均指向当前采集时历，需查实际中间绑定 |
| Analyze 1 | None | 0 | — | 不挂接可选流程 |
| Analyze 2 | Plotter Preparation | 3 | Plotter Utility → Spectrums → Levelcross | 三个工具共用编辑器当前时历，生成互补视图 |
| Analyze 3 | Remove Mean | 1 | Region Scale and Offset - Remove Mean | 针对当前编辑上下文，作用域与采集侧分离 |
| Analyze 4 | Remove Offset | 1 | Region Scale and Offset - Remove Offset | 针对编辑对象，需追溯参考段 |
| Analyze 5 | Remove Trend | 1 | Region Scale and Offset - Remove trends | 保留局部处理范围及趋势依据 |
| Analyze 6 | Remove Trend and Mean | 2 | Region Scale and Offset - Remove trends or drifts → Region Scale and Offset - Remove Mean | 第 1 步读编辑器时历，第 2 步读最近时历。与 Acquire 同名但绑定不同 |
| Analyze 7 | Select Regions | 2 | Statistical Region Selection - Damage → Region Mapping | 从当前时历对应的损伤时历选区，再把最近区域映射回当前时历 |
| Model 1 | Model Sequential Drive Gen | 3 | SequentialDG - DSD → Spectrums - DSD → Matrix Math - DSD | 按驱动通道分别生成，保存分通道身份和驱动谱 |
| Model 2 | Model Simultaneous Drive Gen | 3 | SimultaneousDG - DSD → Spectrums - DSD → Matrix Math - DSD | 各驱动同时激励，核对输入矩阵与谱形 |
| Model 3 | Model Response Analysis | 7 | Spectrums - RSD → Spectrums - CSD → FRF - H1 → Matrix Math - H1 → Inverse - H1 → Plotter Utility → Plotter Utility | DSD 与响应谱组合，生成 H1，检查与求逆，再查看前向和逆 |
| Model 4 | None | 0 | — | 不挂接可选流程 |
| Model 5 | Model Response Analysis - H1, H2 & Hv | 15 | Spectrums - RSD → Spectrums - CSD → FRF - H1 → Matrix Math - H1 → Matrix Math - H2 → Matrix Math - Hv → Inverse - H1 → Inverse - H2 → Inverse - Hv → Plotter Utility → Plotter Utility → Plotter Utility → Plotter Utility → Plotter Utility → Plotter Utility | 三路结果分别计算、求逆和绘图，实际变量见下表 |
| Model 6 | Model Sequential XDrive Gen | 3 | XDriveDG - Sequential → Spectrums - DSD → Matrix Math - DSD | 多通道按段顺序激励，区别于每通道单文件 |
| Simulate 1 | Simulate Drive Gen | 1 | SimulateDG | 单步驱动生成。内部状态不从节点名臆测 |
| Simulate 2 | None | 0 | — | 不挂接可选流程 |
| Simulate 3 | Simulate Rsp Analysis | 1 | SimulateRA | 单步响应分析。与展开版需另做数值对照 |
| Simulate 4 | Simulate DG MultiStep | 2 | SimulateDG_DCR → SimulateDG_ApplyDCR | 分开记录修正量和应用修正的结果 |
| Simulate 5 | Simulate RA MultiStep | 4 | SimulateRA_FilterResponse → SimulateRA_CalculateError → SimulateRA_CalculateFilteredError → SimulateRA_CalculatePlotASDs | 分开检查响应、误差、滤后误差及绘图谱 |
| Test 1 | None | 0 | — | 本模板只有空占位，试验业务依靠序列和事件，不能据此认定 Test 不支持流程 |

## 逐步核对一个跨流程依赖

以同时激励及 Model Response Analysis - H1, H2 & Hv 为例。设 R 为 `$MODEL_MODE_ROOT$` 解析后的根名。表中只写名称后缀，矩阵和时历按各自类型绑定。标准模板与 EDM 中的 15 步文件并非逐字节相同，以下列出的主要绑定在两者一致。

| 步骤 | 读取 | 产出或用途 |
|---|---|---|
| Drive Gen 1–3 | 生成激励后读 R_drv | 得到 R_dsd，进入驱动谱矩阵处理。响应流程没有重新计算 DSD 的步骤 |
| RA 1 | R_rsp | R_rsd |
| RA 2 | R_drv、R_rsp | R_csd |
| RA 3 | R_dsd、R_csd、R_rsd | 配置打开三个输出，R_h1_70、R_h2_70、R_hcoh_70。Coherence 字段为 0.5 |
| RA 4、5、6 | 依次读三个结果 | 各自进入 Matrix Math。第 6 步的标签含 Hv，实读 hcoh |
| RA 7、8、9 | 再读第 3 步各结果 | 分别求逆。不能把 4–6 步的最后输出当作求逆输入 |
| RA 10、11、12 | 第 3 步三个结果 | 分别绘制 |
| RA 13、14、15 | 对应的三个 _inv | 分别绘制逆矩阵 |

**产品判断**。跨流程缺少 DSD 时应指回生成它的驱动和参数。改动某个绘图标签不应触发重新辨识。某个矩阵只用于诊断也可能决定工程师是否接受求逆，不能仅根据无直接数据连线就删除检查。T 9000–9032 的 Hcoh 是相干加权输出，不能只看 Hv 名称就选择算法。

## 读取一个旧流程时必须问的五个问题

1. **在哪里调用？** 工具可独立配置。流程可属于工作空间或项目，也可嵌套。跨应用可见仍受内层步骤和上下文限制。T 1055–1069、1748–1878。
2. **输入是谁？** `#` 在 Model、Simulate、Test 和批处理分别指激励模式、迭代前缀、当前驱动和当前批文件。`&`、`@` 指编辑器时历和区域。`!` 表示 Simulate 上轮前缀。`*` 按类型取最近修改对象。保留表达式并记录每一步实际解析值。T 1479–1560。
3. **参数来自哪里？** 检查工具默认配置、步骤实例与 Batch Processor 的局部或共享配置。锁住输入、复制配置与直接改工作空间的影响不同。T 1567–1593、1846–1849、3800–3825。
4. **输出被谁使用？** 结果可能是新文件、同名修订、临时对象、图形或统计。局部禁用步骤后若必需输入丢失，应指出被阻塞的步骤。不能用同名旧文件补位。
5. **能否还原？** File History Viewer 可从选定文件的修改历史建流程，但统计等不输出 RPC 文件的步骤和固定不可编辑步骤会遗漏。历史不能直接当成完整执行规格。T 8738–8813。

研究原版时可按配置顺序核对离线步骤和数据依赖。产品不提供旧流程导入或自动运行。新流程并行前需明确数据依赖、读写先后和确认条件。见 [当前产品范围](../adr/0010-import-and-linear-accuracy.md)。
