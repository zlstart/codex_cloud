# 说明文档

[返回文档入口](../README.md) · [测试报告](../reports/README.md)

| 文档 | 内容 |
| --- | --- |
| [部署与运维](DEPLOYMENT.md) | 环境变量、Docker、存储、启动与维护 |
| [架构与运行边界](ARCHITECTURE.md) | 会话、执行器、数据流与隔离边界 |
| [API 与事件契约](API.md) | HTTP API、流式事件和认证规则 |
| [Skills / MCP / 子代理](EXTENSIONS.md) | 业务能力配置与扩展 |
| [Langfuse 追踪](TRACING.md) | 模型、工具和任务追踪配置、数据范围与验证边界 |
| [本地 Langfuse](LANGFUSE-LOCAL.md) | 独立 Compose 部署、初始化、连接与维护 |
| [SDK 能力复用审计](SDK-CAPABILITY-AUDIT.md) | 原生 SDK 能力选择、依据及已知集成缺口 |

## 设计与实施计划

这些文件记录当时的设计和实施安排；完成情况以对应日期的测试报告及当前源码为准。

- [2026-11-02 SDK 原生重构设计](specs/2026-11-02-sdk-native-agent-design.md)
- [2026-11-02 SDK 原生重构计划](plans/2026-11-02-sdk-native-agent.md)
- [2026-11-03 工作空间改进计划](plans/2026-11-03-workspace-refinement.md)
- [2026-11-03 生产任务验收计划](plans/2026-11-03-production-acceptance.md)

- [2026-11-04 执行稳定性与下载修复计划](plans/2026-11-04-runtime-stability.md)
- [2026-11-21 工作台样式与 Langfuse](plans/2026-11-21-langfuse-workspace.md)
