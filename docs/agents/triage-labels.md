# Triage Labels

本项目保留五个默认角色。实施工单顶部用 `Status:` 记录当前角色，随分诊结果更新。

| 技能角色 | 本地标签 | 含义 |
|---|---|---|
| `needs-triage` | `needs-triage` | 待维护者评估 |
| `needs-info` | `needs-info` | 等待提报人补充信息 |
| `ready-for-agent` | `ready-for-agent` | 规格充分，可交给 Agent 独立实施 |
| `ready-for-human` | `ready-for-human` | 需要人工实施或现场判断 |
| `wontfix` | `wontfix` | 决定不处理，记录理由 |

就绪标签不解除依赖，也不授予发布、台架操作或其他外部写入权限。完成证据和探索子单的状态见[工单规则](issue-tracker.md)。
