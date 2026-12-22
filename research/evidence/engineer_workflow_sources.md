# 工程师全流程推演的依据与边界

本文区分原版能力、样本观察和产品决策。对应 [07 工程师全流程](../../docs/07_工程师全流程与产品决策.md)。此次只读核对手册文本、既有流程文件与时历文件头。未启动软件、未连接控制器、未执行播放或实机试验。

## 1. 原版资料

行号对应本机 `research/txt/` 下的已提取文本，按下方 SHA-256 识别版本。原版资料和文本不随 Git 分发。未逐页比对本机参考目录中的同名 PDF 与安装版文本，不能以同名推断版本完全一致。

| 资料与位置 | 实际支持的结论 | 推演边界 |
|---|---|---|
| RPC Pro Applications，100-114-917 P，`inst_RPCPro_Apps.txt`，第 995–1008、2212–2294、3903–4041、4154–4290 行 | 原版有应用工作空间、通道配置、饱和、尖峰、漂移诊断及问题区段检查 | 实物安装与传感器是否正确仍需现场证据 |
| 同上，第 5862–5911、6341–6385 行，Model Pro | 生成整形激励，结合响应估计前向和逆模型。原版提示检查极性、对称性、相干和串扰 | 手册建议值不能自动作为每种台架的验收线 |
| RPC Pro Tools，100-114-918 N，`inst_RPCPro_Tools.txt`，第 5160–5179、7773–7782 行 | Control Band Estimator 的输入有同时激励和两次重复的条件。Engineering Rank Inverse 之前应检查小奇异值相关输入方向 | 不能用统一截断值替代工程判断 |
| Applications，第 6510–6545、6872–6914、7416–7432、7656–7670、7972–8016 行 | 目标处理、初始驱动、响应分析和迭代。Finish 可选具体驱动生成带 `_FIN` 后缀的副本，可记录等效使用量 | 新产品拟增加明确的接受范围和变更追溯。文件名不能证明审批 |
| Applications，第 9119–9158、9228–9232、9336–9353 行 | Sequence Builder 支持 MDA 配额分配、随机排序和序列事件。MDA 针对同一驱动连续出现次数，余量分配存在例外 | 跨驱动的部件热条件是新设计要求，未证实原版已包含该功能 |
| Applications，第 9543–9577、11511–11544 行 | 逐点监控需要参考，渐变段可能不参与该监控。恢复粒度有前提，恢复段与原执行可能出现重叠 | 应分别保留执行事实、监控覆盖和有效计入证据 |
| Tools，第 1479–1544、1808–1878、3771–3905、8760–8773 行 | 通配符随上下文解析，可自建流程、批量运行、从部分历史生成流程 | 并发执行时需明确绑定对象，不能假设每个步骤都能从原版历史重建 |
| `ncode_glyphref.txt` 第 5665–5704、5775–5785 行，`ncode_glyphworks.txt` 第 3407–3433、4103–4135 行 | 时间序列输入可逐测试传入、组合或使用多个端口，图中分支可禁用，逻辑允许时可调整顺序 | 文件组合、数据流分支和实际计算并行是三个不同概念 |

MTS 公开的 [RPC Connect 产品说明](https://www.mts.com/en/products/software-monitoring/rpc-connect-software)和[基础培训提纲](https://www.mts.com/-/media/service/Training/RPC_Connect_Basic_Software_Operation.pdf?as=1&hash=AA9FF2BE4DF9A1E15C7F4917650531AB)用于交叉核对业务阶段。RPC Connect 与本机 RPC Pro 5.2 属于不同代产品。MTS 的[弹性体耐久试验介绍](https://www.mts.com/en/applications/automotive/elastomeric-mounts-bushings/elastomer-durability-testing)说明温度属于相关试验条件，不能从该介绍推导本项目的冷却时长、限值或恢复条件。

## 2. 本机样本

- `reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/Processes/` 下的 `Model Response Analysis - H1, H2 & Hv.Toolprj` 有 15 步。第 3 步的 H1 结果供第 4、7、10 步引用。第 3 步还引用 DSD，生成 DSD 的配置可在 `Model Simultaneous Drive Gen.Toolprj` 中找到。可据此推断文件复用与跨流程依赖，不能证明原版实际并发执行。
- case6 的 `simult_L0_rsp_2ch_ext.tim` 中前两路描述为 Vert 1 Accel 和 Vert 2 Accel，单位字段均为 Volts。不能仅凭描述推断标定系数。其余案例清点见[先前核对](architecture_review_baselines.md)。
- 180 条记录、36 组、配额 A 12/B 6/C 3 及中断场景均为设计示例。当前无现场热模型、温度判据或实机验证结果。

## 3. 复核方法与文件指纹

在本项目根目录用只读 PowerShell 检查。时历按头块内 128 字节记录读取，键占前 32 字节，值占后 96 字节，核对 `DESC.CHAN_1/2` 和 `UNITS.CHAN_1/2`。如本机缺少原件则记录未核验。

```powershell
Get-Content research/txt/inst_RPCPro_Apps.txt | Select-Object -Skip 7971 -First 30
Get-Content research/txt/inst_RPCPro_Tools.txt | Select-Object -Skip 7772 -First 11
Get-ChildItem 'reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/Processes/*.Toolprj' | Select-String -Pattern 'ProcessSteps.Count=|Step [0-9]+\.Name=|\$MODEL_MODE_ROOT\$'
Get-FileHash 'research/txt/inst_RPCPro_Apps.txt','research/txt/inst_RPCPro_Tools.txt','research/txt/ncode_glyphref.txt','research/txt/ncode_glyphworks.txt','reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/Processes/Model Response Analysis - H1, H2 & Hv.Toolprj','reference/RPC Technology/3_EDM/00_MTS-EDM/edm/Model/Workspace1/Processes/Model Simultaneous Drive Gen.Toolprj','reference/RPC Technology/1_Tools/8_Case Signals/case6/simult_L0_rsp_2ch_ext.tim' -Algorithm SHA256
```

```text
4A62BDD7F827B9FCD2C4AA07791CC1FE2A2A21491F3FC7BD2A0800CCAFA5CD3B  inst_RPCPro_Apps.txt
4B1DA31DA6B6DEB9403583F4C9D849A6CB09B6F0E1FB377EA4BD8CF7845CFD24  inst_RPCPro_Tools.txt
D88B8EE262A2F30AF1E738929034EB0775D26D0CF8642250F02CA42BC075A962  ncode_glyphref.txt
7F32CBF8EE88FEFC8D734E37A02F77DFAFF6D7EF4B28C68C56CEB28E8A1B6D5A  ncode_glyphworks.txt
E66B89742C7C1AAC7AC438D733ADD3EF55ACB104E624E4ED195C315B1B1A49F5  Model Response Analysis - H1, H2 & Hv.Toolprj
2076CF372E66EED9DB5CA4FE074207B3EA15609448AD2977477FCD2C7529A104  Model Simultaneous Drive Gen.Toolprj
1D04C3621EE32A0570A38E114F72C35B26C5C3FE1E9F67732A0C99ADFEB51975  simult_L0_rsp_2ch_ext.tim
```
