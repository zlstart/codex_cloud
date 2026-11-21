# 工作台样式与 Langfuse 验收

日期：2026-11-21（北京时间）。基线：`main` 的 `2d50466`。本轮覆盖界面精修、Langfuse 替换、本地部署和实际追踪交付；没有重新执行此前的三体数值模拟。

## 结果

**通过。** 后端 266 项测试、前端类型检查/构建、时间线/预览/渲染/下载浏览器回归通过。5 个视口的界面检查通过。本地 Langfuse 六个服务均健康；真实 Responses + Docker 任务成功，36 条观察记录入库，含 3 次模型调用、2 次工具调用，正文、用量与用户/会话关联均已核实。

按用户要求，`AGENT_TRACING_ENABLED` 和 `AGENT_TRACING_INCLUDE_SENSITIVE_DATA` 均默认 `true`；两者仍可显式关闭。缺少 Langfuse 凭据时显示未配置且任务继续。新任务不再向 OpenAI Traces 导出，旧历史链接仍可回放。

## 界面

保留深蓝侧栏和丰尚橙，直接修订原有样式规则。正文为 14 px；提高辅助文字可读性、输入焦点与文件信息层级，执行记录和状态更易辨认。手机输入为 16 px，扩大主要触控区域。设置页使用分组卡片，修复宽度被基础弹窗规则覆盖的问题，并保持底部操作可见；短屏欢迎页可以完整滚动浏览。

`frontend/tests/workspace-polish.mjs` 使用固定 API 数据、真实 Chromium，覆盖 1440×1000、1024×768、390×844、320×568、1280×600。欢迎页、聊天、执行记录、设置、Langfuse 状态和能力中心无水平溢出，检查无浏览器错误。它是布局测试，画面中的三体结果是测试数据，不代表本轮重新运行了物理模拟。

| 桌面聊天 | 桌面监控设置 |
| --- | --- |
| ![桌面聊天](screenshots/desktop-chat.png) | ![监控设置](screenshots/desktop-monitoring.png) |

手机截图：[聊天](screenshots/mobile-chat.png)、[监控设置](screenshots/mobile-monitoring.png)、[能力中心](screenshots/mobile-capabilities.png)。完整断言结果见 [ui-layout.json](evidence/ui-layout.json)。该回归已加入 CI。

## 实际任务与逐轮观察

应用使用生产前端构建、真实 FastAPI、SQLite、Docker 和配置的第三方 Responses 提供方 `qwen3.8-flash`。通过真实浏览器注册临时测试账号，提交生成简短自包含 HTML 的任务，要求实际写入并读取校验。没有 mock 模型或修改生成文件。

- 开始：19:26:22.896；完成：19:27:02.102，耗时 **39.21 秒**。
- 运行 ID：`c2452738001f4c42856f5d5c85d6feb5`。
- Langfuse trace ID：`c4a352d0e05efbfa9383feb2a0174a1f`。
- 72 条持久化事件按序回放，2 次 `exec_command` 完成，3 次模型响应。
- 运行期间 27 次 `/health` 请求全部成功，最长 9.59 ms；浏览器无脚本错误。
- HTML 预览成功，点击下载得到 384 字节，逐字节与授权文件 API 一致。

| 模型轮次 | 观察到的输入 token（含缓存） | 后续活动 |
| --- | ---: | --- |
| 1 | 7,306 | 执行 Python，创建 HTML |
| 2 | 7,677 | 再次使用工具读取文件确认 |
| 3 | 8,131 | 返回最终文件链接 |

这些数据来自实际持久化事件，见 [逐轮摘要](evidence/loop-summary.json)。本轮输入均未达到 32,000 token 压缩阈值，不构成模型原生压缩验收。

![真实应用执行记录](screenshots/live-run.png)

下载原件：[monitoring-check.html](artifacts/monitoring-check.html)。SHA-256：`e0880dfeb162586c767660df66b9d436b7f74a8d207ef389cb88eabdc2451fb2`。另见 [HTML 预览截图](screenshots/html-preview.png)。

## Langfuse 入库与部署

Langfuse **4.83.0** Web / Worker、PostgreSQL、ClickHouse、Redis、MinIO 均正常运行，项目密钥认证通过。镜像固定摘要，端口只绑定本机，配置文件以 0600 创建且被 Git 忽略。应用配置仅包含项目凭据，不包含数据库或管理员密码。`down` 保留数据卷。证据见 [本地部署检查](evidence/local-deployment.json)，使用方法见 [部署指南](../../../guides/LANGFUSE-LOCAL.md)。

实际入库检查使用 `/api/public/v2/observations`，显式请求 `core,basic,io,model,usage,metrics,trace_context` 并处理分页。36 条记录均关联正确的 trace、user、session；3 条 GENERATION 均有模型名称、输入输出和用量，2 条工具记录与 UI 对应。模型正文包含合成任务标记与生成文件名；导出记录不包含应用模型密钥或 Langfuse secret。验收报告只保存必要结构和计量，不归档密钥或登录状态。

Langfuse 显示总用量 **23,877 tokens**。其 usage 会把缓存输入和 reasoning 输出拆成细项，因此 `input` / `output` 字段不能单独相加替代 `total`。模型成本显示仍取决于 Langfuse 中的价格配置。

通过本地 Langfuse 管理员登录后，应用提供的链接可打开实际 trace 详情，显示三轮响应和工具树；点击模型节点可查看实际输入正文（[截图](screenshots/langfuse-generation.png)）。

![实际 Langfuse 运行树](screenshots/langfuse-trace.png)

最终验收结果：[report.json](evidence/report.json)。复查已有任务时使用 `FAMSUN_TEST_RUN_ID`，不会再次提交模型请求。

## 本轮发现并处理的问题

1. **长历史使追踪字段丢失。** OpenInference 将每条消息和工具 schema 展开成属性，会超过 OTel 默认 128 属性预算，挤掉身份、模型、用量和完整正文。现只保留完整 JSON 输入/输出，避免重复展开。500 条历史消息、200 个工具的两种采集模式回归通过，丢弃属性数为 0。
2. **环境标签传播不全。** 自定义 tracer provider 下只有根节点带 environment；现已传播到全部观察记录，并覆盖并发身份隔离。
3. **关闭正文时缺失用量。** 增加薄 SDK processor，将公开的数值 token 字段传递给 OTel；不读取隐藏正文。该模式下 SDK 不提供模型名称，文档明确此限制。
4. **部署健康探针。** 显式设置 Langfuse 容器监听地址，确保 loopback 探针可连接。首次环境中 XML 配置的本机文件权限也已修正；Git 检出后配置为普通可读文件。
5. **验收脚本查询了旧数据接口。** 初次 `/api/public/traces/<id>` 返回 404；实际 OTLP 记录已进入新版 observations 存储。改用 v2 API 后，复查同一任务成功，没有重跑模型。保留 [初次验收记录](evidence/initial-verification.json)，其中失败属于查询方式错误。

## 验证清单与边界

| 验证 | 结果 |
| --- | --- |
| Python lint、Shell 语法、Git whitespace | 通过 |
| 后端完整 pytest | **266 passed**，含本地凭据初始化与保护测试 |
| SDK/OTel 追踪与 API 重点回归 | **29 passed**，覆盖采集开关、审批接受/拒绝、并发、错误/取消、长历史与所有者鉴权 |
| 前端 typecheck / production build | 通过；保留已有 PDF 分包大于 500 kB 的构建提示 |
| Node 时间线、预览数据、工具与链接测试 | **27 passed** |
| `test:ui` / `test:timeline` / `test:previews` / `test:rendering` | 通过；固定 API 数据的浏览器回归 |
| `test:downloads` | 通过；临时真实后端，覆盖中文 HTML 文件名、过期登录、缺失文件、重试、关闭预览及权限边界 |
| 五视口 `test:workspace` | 通过；固定数据的真实浏览器布局验证 |
| 本地 Langfuse 部署 | 六服务健康、项目认证、实际数据入库与登录后详情页通过 |
| 真实模型任务 | 3 次响应、2 次工具调用、HTML 预览与下载、正文/用量入库通过 |

后端输出见 [backend-tests.txt](evidence/backend-tests.txt)，下载回归输出见 [download-tests.txt](evidence/download-tests.txt)。应用以本机进程接入部署的 Langfuse；容器化应用 overlay 做了 Compose 解析校验，未在本轮重新构建并启动应用容器。云端 Langfuse 未使用实际项目凭据验收。

追踪后台异步上传，运行完成时不等待网络 flush；`enabled` 仅表示配置可用，不代表每条 span 已送达。异常退出仍可能丢失尚未导出的队列内容。数值三体、长时高并发和供应商原生压缩仍以对应专项报告为准。
