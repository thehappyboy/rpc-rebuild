# RPC Pro 原版功能盘点与工程日志核对

关联[主文](../../docs/08_RPCPro原版功能与引导逻辑.md)、[工具目录](../../docs/rpc-pro/tools.md)、[标准流程](../../docs/rpc-pro/processes.md)。只读检查安装资料、模板和本地案例。未调用任何控制器、仿真器、工具执行接口或许可查询。原有 Setup 界面笔记独立保留，本轮没有重新进行 GUI 验证。

## 1. 依据及计数

- A 为 RPC Pro Applications 100-114-917 P，T 为 RPC Pro Tools 100-114-918 N，F 为 RPC Pro Fundamentals 100-105-097A 培训资料。定位依据为原有文本，未重新提取排版。安装目录与 reference 中同名应用和工具 PDF 的 SHA-256 不同，印刷页和节号不能跨版本直接套用。
- 工具目录按 T 的 Tools A-B 至 Tools S-Z 各工具主标题计数。跳过序言、工具组清单、Overview、Using、示例和子选项。得到 128 项，以标题、印刷页和正文行号交叉定位。T p.589 明确 SRS Conversion 属于 STEX Pro，不能把 128 说成本机可用数。
- 标准 RPCProject1 五个应用的 Tools.Toolsprj 内容哈希完全相同，每份列 100 个名称。每个对应 Tools 目录有 103 份单项 .Toolprj 文件。配置文件数量不等于索引行数。Setup 没有这套公共工具入口（T 1046）。EDM 的 Model 工具清单有 136 行，前 100 个显示名称逐项相同。
- 手册标题和清单按大小写、空白与标点统一，并处理 Pre Check、Ascii Conversion Tool、Message Tool、Random TH Generation 等名称差异。与标准清单匹配 94 项，与 EDM 匹配 123 项。未配对名称在工具目录尾列出。只证明名称关系，不保证参数格式或算法相同。105 个 RPCT_*.dll 是另一种计数，旧盘点中“一一对应”的说法撤回。
- 按标准模板流程表的名称回查同目录文件，核对 ProcessSteps.Count 和逐步 Name。Acquire 10 项 12 步，Analyze 7 项 10 步，Model 6 项 31 步，Simulate 5 项 8 步，Test 1 项 0 步。每组含 1 个 None。总计 29 项，其中 24 项非空，61 个步骤实例。
- cRPCProject1、RPCHSRCProject1 和 stexRPCProject1 单独抽查索引。例如 HSRC 另有轮胎 FRF 与专用流程，STEX 模板另有 SRS 处理。没有把这些配置叠加到标准流程计数。

## 2. 从历史文件还原真实操作

EDM 的 Model/Workspace1 下有 8 个数据集文件和 20 份 FileHistory 日志。按 TOOLNAME_RPC 字段统计，共 104 条记录、17 种工具名。局限是历史文件可能不全，且记录步骤不证明输出获工程师认可。这个工程不能代表所有台架和应用的使用频率。

| 记录次数 | 工具 |
|---|---|
| 12 | Import |
| 各 11 | Sine Wave Generation、Differentiate |
| 9 | Channel Extract |
| 8 | Filter |
| 各 7 | Remove Offset、Merge or Append |
| 各 6 | Ascii Conversion Tool、Header Modification、Time History Math |
| 各 4 | Cut、Channel FRF |
| 各 3 | Spectrums、Random TH Generation、Channel Transformation |
| 各 2 | Matrix Math、SimultaneousDG |

### 2.1 一个先分支、再合并的案例

定位 `right_mount_z/Other/FileHistory_2015-07-19_09-04-48_HID.log`。把实际输入输出名与工具顺序放在一起，可还原以下处理链。省略共同根名 Sinesweep1_30_5mm_rsp。

| 日志行号 | 实际操作与依赖 |
|---|---|
| 30–211 | 同一时历四次 Channel FRF，四个输出名分别保存，见下表 |
| 218–332 | Channel Extract 产生 _disp，两次 Differentiate 形成 _disp_diff、_disp_diff_diff |
| 342–368 | 另一个 Sinestep 记录也调用 Filter。不能将时间上相邻的两个不同输入强行串联 |
| 487–529 | 当前 Sinesweep 原始响应经 Filter 产生 _pt0to50_fil。名字不单独证明截止频率 |
| 632–746 | 从滤后信号取位移，再做两次微分 |
| 756–777 | 第二个分支再次读取滤后信号，取出 _disp_F |
| 804–864 | 两次 Merge or Append 将 _disp_F 与一阶、二阶微分结果先后汇合为 _disp_F_V_a |
| 880–886 | 合并结果作为 Ascii Conversion Tool 的输入 |

由此可知，这份 Model 工作空间里也保存了大量通常会被归到 Analyze 的操作。引导应跟随工程目的和当前对象，不能按应用名称封锁可用工具。上表只说明数据依赖和记录先后，无法证明这次是通过预设流程还是工程师逐项手动运行。

### 2.2 修订既有 FRF 参考结论

原始 [H1 复算记录](architecture_review_baselines.md)依据文件头和文件名提出假设。现有日志进一步给出工具名、输入名、窗、通道、输出名。第 44、91、138、185 行均为 Channel FRF。四项都指定输入时历 Sinesweep1_30_5mm_rsp，通道 1 Axial Displacement 到通道 2 Axial Load，AWSize=5，OverlapStart=0。原头 PARENT 为空与日志存在并不冲突。

| 日志行号 | 输出名中的标识 | AWType | UseOverlap | OverlapShift |
|---|---|---|---|---:|
| 42–66 | 无窗名 | Boxcar | FALSE | 100 |
| 89–113 | hanning_5s_70% | Hanning | TRUE | 70 |
| 136–160 | hamming_5s_70% | Hamming | TRUE | 70 |
| 183–207 | Rectangular_5s_70% | Boxcar | TRUE | 70 |

**本轮独立复算**。重新只读读取上述时历和四个矩阵。沿用前轮的 1024 点、首点起算、只取完整段、不去均值、H1 互谱比值、1–30 Hz 共 146 条谱线和复数相对二范数。分别试验步长 307 与 717 点。Hamming 和 Hann 对称窗余弦分母为 1023，周期窗为 1024。矩形窗不受分母影响。仅在内存中计算，无新算法文件。

| 候选参考 | 307 点、对称窗 | 717 点、对称窗 | 717 点、周期窗 |
|---|---:|---:|---:|
| Hamming | 0.916210% | 0.479658% | 0.472838% |
| Hanning | 1.078266% | 0.560973% | 0.558429% |
| Rectangular | 1.501203% | 0.290541% | 0.290541% |

无窗名的一份按 Boxcar、不重叠、1024 点步长复算，复数相对二范数误差约 0.0000373%。T 4346–4348 用 Shift 描述窗口移动。717 点近似窗口长度的 70%，在这三个样本上更接近历史结果。**尚未证明**原算法采用固定 717 点、具体取整、尾段及窗实现，亦未证明曾用文件与现存同名文件逐字节相同。不能据此修改正式容差或推断多通道 FRF 已对齐。

## 3. 复核入口

在仓库根目录只读检查。RPCPro/ 代表安装目录，EDM/ 代表下文的 Workspace1。数据文件摘要见[此前基准](architecture_review_baselines.md)。未涉及运行控制和写入。

```powershell
$rpc = 'C:\Program Files (x86)\MTS Systems Corporation\RPCPro'
$rp = "$rpc\Master\Templates\RPCProject1"
$w = 'reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1'
Get-ChildItem "$rpc/Bin" -File -Filter 'RPCT_*.dll' | Measure-Object
Get-ChildItem "$rp/*/Default/Tools/Tools.Toolsprj" | Get-FileHash
Get-ChildItem "$rp/*/Default/Processes/Processes.Processesprj" | Select-String '^Tool \d+\.Name=|^Count='
Get-ChildItem "$rp/*/Default/Processes/*.Toolprj" | Select-String '^ProcessSteps.Count=|^ProcessSteps.Step \d+\.Name='
Get-Content "$w/Tools/Tools.Toolsprj" | Select-String '^Tool \d+\.Name=|^Count='
Get-ChildItem $w -Recurse -File -Filter 'FileHistory*log' | Select-String '^\s*TOOLNAME_RPC=' | ForEach-Object { $_.Line.Trim() } | Group-Object
Get-ChildItem "$w/right_mount_z/Other" -Filter 'FileHistory_2015-07-19*log' | Select-String '^\s*(TOOLNAME_RPC|Input TH|AWType|AWSize|UseOverlap|OverlapShift|mInChan|mOutChan|Output Mtx)='
Get-Content -Encoding UTF8 research/txt/inst_RPCPro_Apps.txt | Select-Object -Skip 6529 -First 39
Get-Content -Encoding UTF8 research/txt/inst_RPCPro_Tools.txt | Select-Object -Skip 64 -First 722
```

## 4. 本机资料和配置的 SHA-256

```text
4A62BDD7F827B9FCD2C4AA07791CC1FE2A2A21491F3FC7BD2A0800CCAFA5CD3B  research/txt/inst_RPCPro_Apps.txt
4B1DA31DA6B6DEB9403583F4C9D849A6CB09B6F0E1FB377EA4BD8CF7845CFD24  research/txt/inst_RPCPro_Tools.txt
4D5AF5FB84F4413F579357EFDA8BF4C8553FD9BBDC94FDE70F9AB10785AFE322  research/txt/RPC Pro Fundamentals.txt
D8F3521868281F04E6B8695A9C1B69EB718D44DCB7131AD88F6E364A5E4F7F9F  RPCPro/Documents/RPCPro_Apps.pdf
288554AD3254A510F85500E6A64B2746E6568E31751710FF2B9EA8F41E87DB65  RPCPro/Documents/RPCPro_Tools.pdf
27B255071815542F917AA7398ACEAB39AD297CEEDB007A21B769A45559757FB6  RPCPro/Master/Templates/RPCProject1/THEditor.Menuprj
63F67816438C49686553CEFB4BC6F9AE421761CF1011DF3819FECF8F40850D97  EDM/Tools/Tools.Toolsprj
C7772D0B758070DE0F3C482AF1AF86FC8532EA07D12DD323209498FF0B2140BA  EDM/right_mount_z/Other/FileHistory_2015-07-19_09-04-48_HID.log
E6E68A463B012030B7B7702FDC85F0C976618DE60B8B3F3D60B122DA73F886C3  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Tools/Tools.Toolsprj
E6E68A463B012030B7B7702FDC85F0C976618DE60B8B3F3D60B122DA73F886C3  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Tools/Tools.Toolsprj
E6E68A463B012030B7B7702FDC85F0C976618DE60B8B3F3D60B122DA73F886C3  RPCPro/Master/Templates/RPCProject1/Model/Default/Tools/Tools.Toolsprj
E6E68A463B012030B7B7702FDC85F0C976618DE60B8B3F3D60B122DA73F886C3  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Tools/Tools.Toolsprj
E6E68A463B012030B7B7702FDC85F0C976618DE60B8B3F3D60B122DA73F886C3  RPCPro/Master/Templates/RPCProject1/Test/Default/Tools/Tools.Toolsprj
82A0E65E19DF8326802175C2A0494762C3990A96D33C63A973697E641E4ED907  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Processes.Processesprj
082E1A28A99A58217F10664984E141BF793243D8F70EED94C09B24DF3A135687  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Processes.Processesprj
02ACEA7B81FEB62A77AFE88F4F35784DB28DF85D5BF2F9DAE25FF3862BBF7835  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Processes.Processesprj
B59A21A89CF31D01CA69BD9A9F017E9C77410C7525E339EFA1A142E008044F64  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/Processes.Processesprj
95566DFA75C6CCCA01E3F113E4CA4B71D90DC47E614FB91E7A93B927FC53A2AA  RPCPro/Master/Templates/RPCProject1/Test/Default/Processes/Processes.Processesprj
B6C5C49789E60771D47C305E732958DF6557955C1120607AA0F7BAA80F6B09A3  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Acquire Response Analysis.Toolprj
CCAAC216B719CEF0326A60AFF2E237343B7DC0F708D05C70894B26A117DC4C86  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Levelcross Calculation.Toolprj
822475C5E8F1743E3BC717988FE181A9AB64A7D84F70C4E3C02DD597431343B1  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/None.Toolprj
D6AF58EF015595B9E28C6ACDA2B2264F7E1F87E3261EFD69BE0D0025CA4115D1  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Remove Mean.Toolprj
D66E92F5BD0250216264E581153EFCE749EAD307D59E62DC1C492BE5777DAB64  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Remove Offset.Toolprj
83972F8CBF87E54B29FEA8D88653CEC9BA3ACE8F59FED7135FA04B19FF46B33C  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Remove Trend and Mean.Toolprj
75303038132ED524F18324E5AB202B086A046001955F7BF8966C35BE002CB35B  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Remove Trend.Toolprj
81B432CD644EE0F4F93729E8D03FBD37B989CBF53D8F3757401E46D24ABD363E  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Resample Data.Toolprj
33759749110247A6061EDDDE80CC8088F448F2F4C3DF1AECBEF2FB866F7C29C7  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Spectrums Calculation.Toolprj
DD4B09C7BFD802D0473D9B34EB409651CE7DC09DFCD8EB1F66D14D3D939D0BC9  RPCPro/Master/Templates/RPCProject1/Acquire/Default/Processes/Statistics Calculation.Toolprj
822475C5E8F1743E3BC717988FE181A9AB64A7D84F70C4E3C02DD597431343B1  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/None.Toolprj
775E378504BD949C365D576662AF33B8B57B9595FC8327E78620026BF38E732C  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Plotter Preparation.Toolprj
4502EEC3707CBA3812CC991E8034044C9A8DE3CD138C0E749707AA378385DD12  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Remove Mean.Toolprj
DC929B2ED34723E92FED20FFCE000D0089D7FD6090D0639BC9814250356EFCF7  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Remove Offset.Toolprj
2F1558D228D35EF751D1D98F037EFD13641FDEEACEB677FBB87FB4D260A9879B  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Remove Trend and Mean.Toolprj
DC9E3035071567240B3C8BD9FE56EA33CE32B03AB53E1CA50E03C2D726000170  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Remove Trend.Toolprj
C4DE0DBA91CC0549B0CC5ACBE744F7E70B9C467DEDB16B168FCFD577140F8964  RPCPro/Master/Templates/RPCProject1/Analyze/Default/Processes/Select Regions.Toolprj
7D892EC9D5FD7C83DB70D17B19640F0D6557474D7328BF4539804C7C6B400E0B  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Model Response Analysis - H1, H2 & Hv.Toolprj
4C342366977A1A7D7042119D27BC604EB78040539791D9F606ACBA720703DDD8  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Model Response Analysis.Toolprj
99ACFC7E651122EC73CE8B47C6DBE3BF58BEA8525506EDA49B12CCAFE4583EDE  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Model Sequential Drive Gen.Toolprj
6143973A135B7598404F08A83E39B7C57570E7D31AD2B9B5E8B799A0865BDEB7  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Model Sequential XDrive Gen.Toolprj
C748EF4C44A7FD603EC70A074CECAB6BB896B5A66CAD59C547AB4754E2AB54DA  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/Model Simultaneous Drive Gen.Toolprj
822475C5E8F1743E3BC717988FE181A9AB64A7D84F70C4E3C02DD597431343B1  RPCPro/Master/Templates/RPCProject1/Model/Default/Processes/None.Toolprj
7C45B6379962305052FB82E0529F2E1C0ABB98D061E1BC5AACF32A813A53A6F2  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/None.Toolprj
12FB848C232F213C6F6DCF185AAE8A41CEDB564C3EA2D753DEBE8779F92DD2EB  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/Simulate DG MultiStep.Toolprj
BA0AE3D9BF3B9A4424BF7E4B67F776E6401EC4977416BF025F6B292C7A304A9A  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/Simulate Drive Gen.Toolprj
60B60A9D71DF72869B92F2F7E517D656C8BA5F4941677D1A87B5B849B0399F71  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/Simulate RA MultiStep.Toolprj
6227C02DD47591F52D69CABBBA18101C5824AE5A2F430BDD294598E31A06E0A6  RPCPro/Master/Templates/RPCProject1/Simulate/Default/Processes/Simulate Rsp Analysis.Toolprj
7C45B6379962305052FB82E0529F2E1C0ABB98D061E1BC5AACF32A813A53A6F2  RPCPro/Master/Templates/RPCProject1/Test/Default/Processes/None.Toolprj
E66B89742C7C1AAC7AC438D733ADD3EF55ACB104E624E4ED195C315B1B1A49F5  EDM/Processes/Model Response Analysis - H1, H2 & Hv.Toolprj
D0CB287D1A5AEB087236422A7F2F492998615D620B81B89C1C3E3A56C9499913  EDM/Processes/Model Response Analysis.Toolprj
99ACFC7E651122EC73CE8B47C6DBE3BF58BEA8525506EDA49B12CCAFE4583EDE  EDM/Processes/Model Sequential Drive Gen.Toolprj
6143973A135B7598404F08A83E39B7C57570E7D31AD2B9B5E8B799A0865BDEB7  EDM/Processes/Model Sequential XDrive Gen.Toolprj
2076CF372E66EED9DB5CA4FE074207B3EA15609448AD2977477FCD2C7529A104  EDM/Processes/Model Simultaneous Drive Gen.Toolprj
822475C5E8F1743E3BC717988FE181A9AB64A7D84F70C4E3C02DD597431343B1  EDM/Processes/None.Toolprj
BB7639B7EE109C36DF1DC51860CD6328EA51C7550066506C01A4EBE34C6633AE  EDM/left_mount_y/Other/FileHistory_2015-04-22_11-12-24_HID.log
55AAB52EB7B1B120888CB77D3377324F8ECDD538710AF149607D9DC4A404EF91  EDM/left_mount_z/Other/FileHistory_2015-04-22_10-50-56_HID.log
0B1DCD67ACC80CE1C93115E335D2789C5B5FF7E276A7A4F0BD7CA87681AB85BF  EDM/left_mount_z/Other/FileHistory_2015-07-15_13-31-51_HID.log
38AA401EC4443C9DE1393754216AD4559FEBFED42C88E6AC5180F609E091C5E8  EDM/left_mount_z/Other/FileHistory_2015-07-15_14-11-30_HID.log
39BA3ABE456BEBA5D86946CB4EF64E52C1D440849E5F2A1E2AAE9540949D068F  EDM/left_mount_z/Other/FileHistory_2015-07-15_19-37-51_HID.log
D8E790B7DED7193A43BD1FC674C40508EE1392EB573262BE28F472F13535F8C4  EDM/left_x/Other/FileHistory_2015-04-22_11-39-56_HID.log
B4543B4A2EAD7847F3B86E5BDFDBF8D04F54E8EE1FA74948A3EB197FC8C4239D  EDM/left_x/Other/FileHistory_2015-04-22_11-42-14_HID.log
5CE2C3225A33EEA47B37A9E4CE47630CF413BB02FB3557DC9A30EA2D9F7C1DD6  EDM/rear_mount_x/Other/FileHistory_2015-04-22_13-15-12_HID.log
486617196A229374E99518A991230856CFC19F9D0E9657C0973E0523A7947D68  EDM/rear_mount_y/Other/FileHistory_2015-04-22_13-27-35_HID.log
84BF59652286637E0D16B50B76EA6FD700B859A82364684134838AFACA2B0000  EDM/rear_mount_z/Other/FileHistory_2015-04-22_14-09-07_HID.log
1C51E031B7BB2963FFDDE89F232EA5676012BDD9029B95AC271768C118EBACB1  EDM/rear_mount_z/Other/FileHistory_2015-07-08_14-50-15_HID.log
5CFB7D2F1CE46E8DCB2951ED23841D5C69F9550A787D18F400D821C8CF0A83A6  EDM/rear_mount_z/Other/FileHistory_2015-07-15_13-31-32_HID.log
B97B02DFAF68D568A5F01676CD3EE11AE86B42C86B6797F8B854DAE8E7A4B6D2  EDM/right_mount_y/Other/FileHistory_2015-04-22_09-39-07_HID.log
D0E74648C3C0B94747515085B3733ED7F07DABC8E13740079956329DA0A405B2  EDM/right_mount_z/Other/FileHistory_2015-04-22_08-38-56_HID.log
64E74D4CCB16813FD6EF5AA7A703E92F22476715B7293EBBAEF2154933078D50  EDM/right_mount_z/Other/FileHistory_2015-04-22_09-38-35_HID.log
A95DE6A9CA14806A022BB2B2BE47FA76A6DF59454334000B5F344824473C1C61  EDM/right_mount_z/Other/FileHistory_2015-04-22_09-38-47_HID.log
A64F7AC710B2C0F682986C3056C08852F1E88B567A997CF264157364C52ACB19  EDM/right_mount_z/Other/FileHistory_2015-07-15_20-29-08_HID.log
DF77E81F1651509E21094DAFFEF7495812E307A90F3BF793E45CB579800861D3  EDM/right_mount_z/Other/FileHistory_2015-07-16_10-29-31_HID.log
A508E3C92CB7FDA14021D72E5CBA11AA905211ECA0FD263B5F8247FD1E566281  EDM/right_mount_z/Other/FileHistory_2015-07-16_13-19-16_HID.log
```
