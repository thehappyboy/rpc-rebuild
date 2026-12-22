# 通道语义与方向匹配复核

对应 [10 通道定义与线性精度](../../docs/10_通道定义与线性精度.md)。只读原版材料、本机示例和原始时历，未改动原始文件。没有用本机软件播放、连接控制器或修改标定。以下区分原版证据、项目决策与离线算例。

## 1. 工具链的证据

A 指 `research/txt/inst_RPCPro_Apps.txt`，T 指 `research/txt/inst_RPCPro_Tools.txt`。以下为文本行号。本机训练材料 `research/txt/Inverse Tool.txt` 的 partitioning、correlation channels 和 multiple control bands 各节可交叉核对。

| 位置 | 手册或现有配置支持的结论 | 结论边界 |
|---|---|---|
| A 2210–2247、2366、2406–2417、2464–2477、2564–2572、3713–3722 | 逻辑位置、站通道和工作模式分开。通道可关联安装和极性照片。计算响应来自表达式，异常中止时可能未计算 | 物理输入存在不证明计算结果有效 |
| A 3939–4038、5601–5610、6340–6344 | 极性检查需要合格参考和可比通道。编辑前检查事件方向、相位与 XY 关系。原版还给出已知正载荷下的 DC 相位判断 | 单个频点不适用于所有物理量。共同反向也可能保留成对相关关系 |
| T 4319–4348、9000–9032 | Channel FRF 分析同一时历两通道。谱矩阵 FRF 的 H1 需要 DSD 和 CSD。H2 或相干加权输出还要 RSD | 不能从单通道对照推断多输入线性结果已达标 |
| T 10549–10587、10600–10626、10638–10683 | Inverse 的列参考驱动，行参考响应。可定义控制频带、子系统和奇异性检查。处理后的前向矩阵及仿真滤波矩阵有不同用途。Correlation 保留误差和统计但不贡献驱动修正 | 手册没有要求把所有采集输出都作为 FRF 行。项目的纯 Monitor 明确在辨识前排除 |
| A 6573–6589、7041–7056、7253–7262、7312–7323、7385–7436、7746–7751 | 已有驱动加修正生成新驱动，增益可在响应侧、驱动侧或两侧。滤波、去均值、去偏置、渐变和误差归一化口径影响比较 | 对标必须先锁定是否只对响应去均值等选项。没有逐项复算证明所有内部顺序 |
| A 9540–9541 | 原版 Test Pro 的在线监控配置只支持物理通道 | 本项目可离线评价计算量，不推断原版在线支持，也不要求与旧配置兼容 |

**实际流程配置**。EDM 的 `Model Response Analysis - H1, H2 & Hv.Toolprj` 中，步骤 3 读取 DSD、CSD、RSD。步骤 7 的 Use Scaling 为 TRUE，Column Scaling TH 指向驱动，Row Scaling TH 指向响应，Define Control Bands 为 FALSE。字段存在不代表该样本启用了分频控制。完整流程定位见[默认流程核对](../../docs/rpc-pro/processes.md)。

MTS 的 [RPC Connect 产品说明](https://www.mts.com/en/products/software-monitoring/rpc-connect-software)也分别说明 Model 的输入输出关系和 Simulate 的迭代评价。该页面描述另一代软件，仅用作业务步骤交叉核对。旧版字段以本机 A、T 和样例为准。

## 2. 原始时历中确实存在的匹配问题

- case1 的 4Chan Desired Accel.tim 首四列按 LF、LR、RF、RR 排列，MAP 为 5、6、7、8，描述中含 +UP。不能按习惯默认第二列就是右前。
- case1 的 4Chan Vert System Displacement.tim 也是四列、同采样间隔、同长度，单位 Inches，MAP 为 1、2、3、4。头信息没有给出完整的相对参考关系，不能用名称认定它是轮身相对位移，也不能与加速度直接相减。
- case1 的 Fig8_11ch_BigStr_kN_204p8_edt.tim 把方向放在单位字段中，例为 kN +Aft、kN +Right、kN +Up、kNm +About_Aft。解析时须保留原文，将单位、正轴、力与力矩分开处理。
- 当前 [rpc_io.py](../../prototype/rpc_io.py#L67) 的显示名优先取 MAP。方向提示可能仍在 DESC 或 UNITS 内。以上仅为样本观察，不能替代用户的物理方向确认。

## 3. 环回反号对照

case5 两份 loopback 文件均为小端 16 位整数，4 通道，61 帧，每帧及每组均为 1024 点。每通道 62,464 点。两侧四通道 SCALE 同为 3.053248657e−4，单位均为 Volts，故以下比值可用原始计数计算。以 x 为环回输入、y 为环回输出，按原顺序同列对照，无平移、滤波或去偏置。Pearson 相关系数采用中心化统计。相对 RMS 差使用完整时历范数，原值为 ‖x−y‖₂/‖x‖₂，假设只在输出端反号则为 ‖x+y‖₂/‖x‖₂。

| 通道 | 原始 Pearson r | 原始相对 RMS 差 | 仅输出反号后的相对 RMS 差 |
|---|---:|---:|---:|
| 1 | 0.990103 | 14.0820% | 198.4003% |
| 2 | 0.999907 | 2.2378% | 199.9838% |
| 3 | 0.999995 | 1.0998% | 199.9492% |
| 4 | 0.999995 | 0.8368% | 200.1150% |

**边界**。这是同量纲环回的离线假设扰动。没有把任何实际传感器判为反接，没有运行 MTS 的迭代器。此差值不能作为液压台架驱动与响应之间的通用误差，更不能作为通过阈值。真实迭代应比较同一物理量的目标与回采。

在项目根目录用 PowerShell 复核以下特定布局。命令只读，参数来自上述样本，不是通用 RPC 解析器。

```powershell
$p = 'reference/RPC Technology/1_Tools/8_Case Signals/case5'
$runs = foreach ($side in 'DRV','RSP') {
    $bytes = [IO.File]::ReadAllBytes((Resolve-Path "$p/simult_loopback_$side.tim"))
    $start = 512 * [int]([Text.Encoding]::ASCII.GetString($bytes,160,96).Split([char]0)[0].Trim())
    $data = [int16[]]::new(61*1024*4)
    [Buffer]::BlockCopy($bytes,$start,$data,0,$data.Length*2)
    ,$data
}
foreach ($j in 0..3) {
    $sx=$sy=$sxx=$syy=$sxy=0.0
    for ($g=0; $g -lt 61; $g++) {
        $st = ($g*4+$j)*1024
        for ($i=$st; $i -lt $st+1024; $i++) {
            $x=[double]$runs[0][$i]
            $y=[double]$runs[1][$i]
            $sx+=$x
            $sy+=$y
            $sxx+=$x*$x
            $syy+=$y*$y
            $sxy+=$x*$y
        }
    }
    $n=61*1024
    $r=($sxy-$sx*$sy/$n)/[Math]::Sqrt(($sxx-$sx*$sx/$n)*($syy-$sy*$sy/$n))
    $e=[Math]::Sqrt(($sxx+$syy-2*$sxy)/$sxx)
    $ef=[Math]::Sqrt(($sxx+$syy+2*$sxy)/$sxx)
    "$($j+1) $n r=$r err=$e flipped=$ef"
}
```

## 4. 来源文件 SHA-256

原始 .tim 按上述案例目录定位，工具配置位于 `reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/Processes/`。核对使用 `Get-FileHash -Algorithm SHA256`。本机缺失的样本应标记为未验证。

```text
4A62BDD7F827B9FCD2C4AA07791CC1FE2A2A21491F3FC7BD2A0800CCAFA5CD3B  inst_RPCPro_Apps.txt
4B1DA31DA6B6DEB9403583F4C9D849A6CB09B6F0E1FB377EA4BD8CF7845CFD24  inst_RPCPro_Tools.txt
C41DED1D65B3D8371CAF8CBAF61F5088B0264439CCC41DF958DC84AFCD7674F1  Inverse Tool.txt
2F8D942AD130B968C71F6571E83FC53035503F80708C569B8351920A3549251F  4Chan Desired Accel.tim
98FEECA6DB47E478FBB28AEA82DBB5377B5513F789CD1514C172CD9BCF5F94D6  4Chan Vert System Displacement.tim
9493EC795C6758E130C01CFBA3DBC303AD59488B8A74FE62F4FB1DF219BB017A  Fig8_11ch_BigStr_kN_204p8_edt.tim
4E3AE13FD684D7982BB24538E5D867CEF64AA3DE4D725CA568EEA01EF3D736B6  simult_loopback_DRV.tim
E0F4F39DC848265BAE9E9EC213346A9CB21B6CCDC4DD7C7F59D659347DA49E4D  simult_loopback_RSP.tim
E66B89742C7C1AAC7AC438D733ADD3EF55ACB104E624E4ED195C315B1B1A49F5  Model Response Analysis - H1, H2 & Hv.Toolprj
```
