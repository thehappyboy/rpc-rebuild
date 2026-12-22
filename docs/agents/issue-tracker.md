# Issue tracker · 本地 Markdown

规格和工单只在本地维护。技能要求发布时，写入项目内的 Markdown 文件，不创建 GitHub Issue 或 PR。读取时按路径或“功能名 + 编号”定位，编号仅在所属目录唯一。

## 规格与工单

- 每个功能一个 `.scratch/<feature-slug>/`，规格为 `spec.md`。多工作树协作时只以主工作区的 `.scratch/` 为准，由主执行者统一追加记录。清理前先从主工作区回读工单和证据。
- 每张工单单独存为 `issues/NN-<slug>.md`，从 01 按依赖顺序编号。保留现有编号和讨论，写入前检查文件是否已存在。
- 顶部写 `Status:` 与 `Blocked by:`。状态使用[五个分诊标签](triage-labels.md)。依赖填同目录编号，如 `01, 02`，无依赖填 `None`。
- 正文写用户可观察的结果和可核验的验收项，关联父规格。讨论和验证证据追加到 `## Comments`，保留历史。
- 分诊与完成分开记录。只有依赖已逐项验收并有完成记录，才算解除阻塞。缺失或循环依赖需要先澄清。拒绝处理的前置项不能自动视为通过。`.scratch/` 已纳入 `.gitignore`，提交前仍需核对暂存区，避免误带本地工单。
- 实施工单按 [AGENTS.md 的关票硬约束](../../AGENTS.md)执行。在 `## Comments` 按轮追加测试实证、Standards 与 Spec 独立报告、修正和重新验证记录。只有同一最终版本全部通过才能写明“已验收关票”。缺证、跳过必测、任一轴未通过或修正后未重新完成全量验证和双轴独立审查，均保持打开，不得解除依赖。重开时保留原记录，以最新有效结论为准。
- 本地目录与 `research/scratch/` 实验区分开。不要在规格、工单中存储原始路谱、许可信息或凭据。提交或向外同步须遵循项目授权。

## Wayfinding operations

仅在使用 `/wayfinder` 时启用。每项探索用独立目录 `.scratch/<effort>/`，与实施工单分开编号。

1. 在 `map.md` 记录 Destination、Notes、Decisions so far、Not yet specified、Out of scope。每个明确问题一个 `issues/NN-<slug>.md`。
2. 在子单中写 `## Question`、`Type:`（research / prototype / grilling / task）和 `Blocked by:`。只有全部依赖为 `resolved` 才解除阻塞。
3. 按编号取第一个未关闭、未认领、无阻塞的问题。开始前写 `Status: claimed`。需要人参与的决定由本人作答。
4. 结论追加到 `## Answer`，写 `Status: resolved`，在地图的 `## Decisions so far` 补一句结论和子单链接。这两个状态仅用于探索。
