# Langfuse 运行监控

FAMSUN 将 OpenAI Agents SDK 的原生运行、模型、工具、委派和审批追踪发送到 **Langfuse**。监控与正文采集均默认开启；显式设置 `false` 可以关闭。模型仍通过原有 Responses API 提供方执行，Langfuse 不接管模型请求，也不需要 OpenAI 追踪密钥。

## 配置

```dotenv
AGENT_TRACING_ENABLED=true
AGENT_TRACING_INCLUDE_SENSITIVE_DATA=true
AGENT_TRACING_WORKFLOW_NAME="FAMSUN conversation"
LANGFUSE_PUBLIC_KEY=pk-lf-your-project-key
LANGFUSE_SECRET_KEY=sk-lf-your-project-secret
LANGFUSE_BASE_URL=https://cloud.langfuse.com
LANGFUSE_PROJECT_ID=your-project-id
LANGFUSE_TRACING_ENVIRONMENT=production
# 可选：Docker 内部上报地址与浏览器访问地址不同时设置
LANGFUSE_PUBLIC_BASE_URL=
```

`LANGFUSE_BASE_URL` 使用所选云区域或自托管地址。`LANGFUSE_PROJECT_ID` 是浏览器 `/project/<id>` 中的项目 ID；未设置时仍然上报，只是不生成直接链接。`LANGFUSE_PUBLIC_BASE_URL` 默认使用上报地址，必须是无凭据、查询参数和片段的 HTTP(S) 地址。项目密钥只留在服务端，不进入模型容器、API 响应或事件元数据。`AGENT_API_KEY`、`OPENAI_API_KEY`、旧 `OPENAI_TRACING_API_KEY` 均不会作为 Langfuse 密钥的回退。

缺少任意 Langfuse 项目密钥时，事件状态为 `missing_key`，任务仍正常执行。服务端初始化失败时为 `unavailable`。`AGENT_TRACING_ENABLED=false`、`OPENAI_AGENTS_DISABLE_TRACING=1/true` 、`LANGFUSE_TRACING_ENABLED=false`、`OTEL_SDK_DISABLED=true` 或 SDK 的 `set_tracing_disabled(True)` 可禁用记录。配置在进程启动时加载，修改后需重启后端。

本地 Docker 部署与初始化见 [Langfuse 本地部署](LANGFUSE-LOCAL.md)。

## 记录范围与隐私

默认开启正文采集，Langfuse 能看到第三方 Responses 服务的模型输入、输出和工具参数、结果，方便逐轮分析复杂任务。需要隐藏正文时设置 `AGENT_TRACING_INCLUDE_SENSITIVE_DATA=false`：SDK 不记录正文，OpenInference 同时关闭输入、输出和调用参数采集；结构、时间、状态以及数值 token usage 继续保留。模型和工具正文可能包含用户上传内容，应按部署方的访问权限与保留策略管理 Langfuse 项目。

完整模型输入/输出以 JSON 各保存一次，不再将每条历史消息和工具 schema 重复展开为 OTel 属性，避免复杂任务挤掉默认 128 个属性预算中的身份、模型及用量。500 条历史消息和 200 个工具的回归覆盖完整正文与关键字段保留。

SDK 在关闭正文后不提供模型名称；因此该模式仍有逐次 token 计量，但不会猜测子代理模型名称或自动计算模型成本。开启正文时使用提供方返回的模型名称，成本显示依赖 Langfuse 对该模型的价格配置。

应用元数据只包含不透明的 run/user/session ID，不写入用户邮箱、密码、cookie 或 API 密钥。错误根节点使用固定状态说明，不把提供方异常的原始内容再次写入追踪。模型/工具的正常内容采集遵循上述开关。

## 生命周期与事件

一个任务对应一个最终 **32 位十六进制 OTel trace ID**，按 run ID 稳定生成；内部 SDK trace ID 带 `trace_` 前缀。会话 ID 用于 Langfuse session 分组，user ID 与 environment 传播到全部子观察记录。一个外层上下文覆盖审批暂停、恢复和委派执行；上下文进入与退出均发生在任务 worker 内，避免不同线程或并发任务串线。

Langfuse SDK 5.2.0 与 OpenInference Agents 2.8.6 将原生 SDK span 转换为 OTel 并后台批量上传。应用在启动时替换默认 OpenAI processors，**不会同时向 OpenAI Traces 上报**。OpenInference 2.8.6 未转换关闭正文后的 SDK `ResponseSpanData.usage`；应用的薄 processor 仅补充公开的数值 token 字段，不重建模型循环或读取隐藏正文。

运行结束时不调用同步 `flush()`、`auth_check()` 或 `get_trace_url()`，所以监控服务故障不会阻塞正常结果和取消。后端关闭时先等待任务 worker 清理，再在线程中关闭监控客户端并排空队列。上传使用 SDK 的后台队列和 HTTP 超时；异常退出或断网时可能丢失尚未交付的记录。

鉴权事件流与历史回放保留：

```json
{
  "provider": "langfuse",
  "status": "enabled",
  "trace_id": "0123456789abcdef0123456789abcdef",
  "url": "https://cloud.langfuse.com/project/example/traces/0123456789abcdef0123456789abcdef",
  "workflow_name": "FAMSUN conversation",
  "sensitive_data": true
}
```

`enabled` 说明记录与导出已配置，不代表服务端已确认接收。Langfuse 中的记录可能稍后才可查询；验证应在明确截止时间内轮询 `GET /api/public/v2/observations?traceId=<32hex>` 并处理游标分页。查看正文和计量时附加 `fields=core,basic,io,model,usage,metrics,trace_context`，默认只返回核心与基本字段；`input` / `output` 返回 JSON 字符串。当前本地版本不提供旧 `/api/public/traces` 查询路由；该路由的 404 不能用作上报失败证据。追踪访问仍需要对应 Langfuse 项目权限。旧 OpenAI 追踪历史继续以原链接回放，新任务仅使用 Langfuse。

## 验证与官方依据

`backend/tests/test_tracing.py` 使用真实 Agents、OpenInference、Langfuse SDK 与内存 OTel exporter；模型 Responses 是确定性 HTTP fixture，不冒充真实提供方验收。覆盖正文采集开关、token 计量、审批接受/拒绝、并发身份隔离、取消、流式运行及禁用状态。API 测试验证 worker 配置、事件回放和跨用户隔离；前端测试验证自托管链接与旧历史兼容。真实提供方和 Langfuse 部署验收另见本次测试报告。

- [Langfuse OpenAI Agents 集成](https://langfuse.com/integrations/frameworks/openai-agents)
- [Agents SDK tracing 与自定义 processors](https://openai.github.io/openai-agents-python/tracing/)
- [Langfuse Python SDK](https://github.com/langfuse/langfuse-python)
- [OpenInference Agents instrumentation](https://github.com/Arize-ai/openinference/tree/main/python/instrumentation/openinference-instrumentation-openai-agents)
