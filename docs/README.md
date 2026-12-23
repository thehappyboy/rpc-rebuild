# RPC 重构项目导航

**当前阶段为 M0 准备期**。已有原型、旧软件接口证据和本机仿真记录。正式内核、工作台和自动化验收尚未交付。当前只允许本机仿真。开始前阅读[项目约束](../AGENTS.md)。

## 先按问题找文档

| 想确认的问题 | 维护入口 |
|---|---|
| 试验术语怎么用 | [项目术语表](../GLOSSARY.md) |
| 哪些通道进 FRF、如何匹配极性和验收线性精度 | [10 通道定义与线性精度](10_通道定义与线性精度.md) · [原版取证与环回对照](../research/evidence/channel_alignment_review.md) |
| 多车多件、分载荷建模、跨路面共用 FRF 和换件复试如何组织 | [09 领域模型与业务约束](09_领域模型与业务约束.md) · [复核证据](../research/evidence/domain_model_review.md) |
| 软件解决什么问题，哪些能力留待后续 | [01 产品范围与试验流程](01_重构蓝图与Agent方案.md) |
| 日常如何选数、建模、反复求逆、迭代、排程和交班 | [07 工程师全流程与产品决策](07_工程师全流程与产品决策.md) |
| 原版如何指导新人，跨模块交接有哪些前提 | [08 RPC Pro 原版功能与引导逻辑](08_RPCPro原版功能与引导逻辑.md) |
| 查找一个原版工具、默认流程或历史操作 | [工具矩阵](rpc-pro/tools.md) · [流程表](rpc-pro/processes.md) · [原版证据](../research/evidence/rpcpro_inventory.md) |
| 数据、算法、插件与 AI 如何协作 | [04 软件架构](04_软件架构与技术栈设计.md) · [11 M0 数据契约](11_M0数据契约与项目存储规范.md) |
| 下一阶段要交付什么，如何验收 | [06 开发计划与验收](06_开发计划与验收.md) |
| 哪些结论还缺证据 | [05 风险与验证缺口](05_方案审查与风险清单.md) |
| 从讨论到规格、拆单和开发怎么走 | [工程工作流](agents/workflow.md) |

## 为什么这样设计

- [ADR-0001 保留 793 实时控制与联锁](adr/0001-offline-control-boundary.md)
- [ADR-0002 原生文件与可重建索引分离](adr/0002-portable-project.md)
- [ADR-0003 确定性内核与 AI 的职责](adr/0003-deterministic-iteration.md)
- [ADR-0004 单独定义控制目标](adr/0004-explicit-control-objective.md)
- [ADR-0005 专业工作空间、节点流程与执行权](adr/0005-workspace-and-flow.md)
- [ADR-0006 最终驱动、执行事实与有效用量](adr/0006-final-drive-and-usage.md)
- [ADR-0007 复现方案与迭代版本](adr/0007-reproduction-plan.md)
- [ADR-0008 分载荷开发与换车换件复试](adr/0008-load-and-retest.md)
- [ADR-0009 通道来源、辨识用途和方向](adr/0009-channel-role-and-sign.md)
- [ADR-0010 原始时历导入与 MTS 精度对标](adr/0010-import-and-linear-accuracy.md)
- [ADR-0011 跨平台桌面工作台与 Windows 专属台架插件隔离](adr/0011-cross-platform-desktop-and-windows-rig-plugin.md)

## 证据与历史

[00 资料盘点](00_资料与现状盘点.md)、[02 集成取证](02_二进制取证_集成面分析.md)、[03 厂商资料摘录](03_793官方文档与开发接口摘录.md)按取证日期保留上下文。早期推断和阶段建议以现行设计及后续实测为准。初版全文可从 Git 提交 `32a07a9` 查阅。

| 路径 | 用途 |
|---|---|
| [prototype/](../prototype/) | 预研原型，不能直接作为正式算法或验收依据 |
| [research/evidence/](../research/evidence/) | 可核对的实测与边界，含[案例核对](../research/evidence/architecture_review_baselines.md)、[文件读取](../research/evidence/rpc3fileio_probe_results.md)、[矩阵与写入](../research/evidence/rpcpro_write_matrix_results.md)、[静态分析](../research/evidence/ccapi_offline_selfverify.md)和[仿真记录](../research/evidence/ccapi_runtime_selfverify.md) |
| `reference/` | 本机厂商资料和真实案例，只读，不随 Git 分发 |
| `research/scratch/` | 可再生实验区，含本机备份。不得在备份内运行脚本 |
| `.scratch/` | 本地规格、工单和探索记录。首个具体功能发布时创建，不与实验区混用 |

**维护约定**。决策理由记 ADR，现行设计改 04，阶段与验收改 06，未闭合风险记 05。新实测同步更新对应资料文档和证据，保留输入摘要、复现方法及未验证边界。工作进度由本地工单记录。
