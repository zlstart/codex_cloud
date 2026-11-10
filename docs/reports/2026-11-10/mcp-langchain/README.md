# LangChain MCP 添加与连接验证

验证时间：2026-11-10 17:18–17:23（北京时间）。基线：`815f4a4`。锁定依赖：OpenAI Agents SDK 0.24.0、MCP 2.3.0、httpx2 2.16.0。

## 复现与修复

用户确认错误发生在添加连接时。旧 `.env.example` 的 `ALLOWED_MCP_HOSTS` 为空；用空列表向真实应用接口提交 `https://docs.langchain.com/mcp`，得到 HTTP 400，且不会创建连接记录。旧错误将 HTTPS、域名、凭据和端口混为一条提示，没有指出缺少哪个域名。

- `.env.example` 现在明确允许 `docs.langchain.com`；现有部署的 `.env` 不会被覆盖，显式空列表仍拒绝全部 MCP。
- 创建与编辑连接的错误明确列出缺失域名、追加配置和重启步骤；界面提供同样的说明及 LangChain 无 token 示例。
- 若连接保存后允许列表被调整，运行前校验保留明确的 MCP 配置错误，且不会创建沙箱或访问模型服务。
- SDK 传输、HTTPS、精确主机校验、禁止重定向及原生工具审批均未修改。

部署步骤见[扩展指南](../../../guides/EXTENSIONS.md#添加-langchain-文档-mcp)。Compose 环境变量改变后需重新创建应用容器，单纯 restart 不会重新载入 `.env`。

## 检查结果

| 验证 | 结果与证据边界 |
| --- | --- |
| `UV_CACHE_DIR=/tmp/codex-uv-cache ./scripts/check.sh` | Python lint、253 项测试、前端类型检查与生产构建通过；构建保留已有的大 chunk 提示 |
| 新增 API 回归 | 空允许列表拒绝且不落库；明确配置后创建返回 201、编辑返回 200；空 token、其他已有域名和伪造域名后缀边界通过 |
| 运行前回归 | 允许列表不匹配时，模型客户端和沙箱均未创建，错误明确指向 MCP 域名配置 |
| `npm run test:capabilities` | Playwright 模拟 API 的能力中心回归通过，覆盖 LangChain 空 token 创建、编辑、权限和手机布局 |
| 真实浏览器 + FastAPI + SQLite | 隔离本地实例设置 `ALLOWED_MCP_HOSTS=docs.langchain.com`；浏览器注册、添加返回 201、刷新读取、编辑返回 200、GET 持久化核对通过；无 API mock、无页面异常，见 [JSON](browser-real-api.json) |
| 真实远程 MCP | 原有 HTTP factory 下初始化、列出 3 个工具、只读 `search_docs_by_lang_chain` 调用成功，`isError=false`、返回 10 段文档；无 token、无模型调用，见 [JSON](remote-mcp.json) |

远程 `GET /mcp` 返回 405，POST 初始化正常。MCP v2 的 `server/discover` 收到 `-32601` 后由 SDK 自动回退，实际连接成功。这些返回值不构成此处的添加故障。

这次没有调用真实模型提供方，也没有更新线上部署；已验证的是配置修复、本地完整保存流程与真实远端 MCP 读取。上述独立验证不等于真实模型驱动的审批调用已重新验收；现有原生审批协议回归包含在 253 项测试中。

## 浏览器证据

真实 API 保存并编辑后的桌面视图：

![真实 API 保存成功](screenshots/real-api-persisted-desktop.png)

390 px 手机添加表单，允许列表与空 token 说明正常显示：

![手机添加连接](screenshots/real-api-create-mobile.png)
