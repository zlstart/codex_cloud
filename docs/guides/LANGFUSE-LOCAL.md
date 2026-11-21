# 本地运行 Langfuse

这套可选部署给 FAMSUN 提供本机运行追踪。它独立于应用数据库和任务沙箱，包含 Langfuse Web、Worker、PostgreSQL、ClickHouse、Redis、MinIO 六个服务。应用也可以直接连接 Langfuse Cloud，参见 [追踪配置](TRACING.md)。

## 准备条件与版本

- Docker Engine / Docker Desktop，Docker Compose v2（支持 `up --wait`），Python 3。
- 建议至少 **4 核 CPU、16 GiB 内存**，这是 Langfuse 官方的单机建议；还要给 FAMSUN 和任务沙箱留出资源。镜像和追踪数据需要额外磁盘空间，长期运行应配置备份与容量监控。
- 本项目的轻量使用配置限制 Web / Worker 各 3 GiB、ClickHouse 3 GiB、PostgreSQL / MinIO 各 1 GiB、Redis 512 MiB。它们是上限，不是预先占用量；增加并发和数据量前应重新评估。
- Langfuse Web / Worker 固定为 **4.83.0**，ClickHouse 固定为 **26.3.62.3**；PostgreSQL 17、Redis 7、Chainguard MinIO 固定镜像摘要，避免 `latest` 随启动变化。镜像配置位于 [compose.langfuse.yaml](../../compose.langfuse.yaml)。

部署根据 Langfuse [官方 Compose](https://github.com/langfuse/langfuse/blob/v4.83.0/docker-compose.yml)、[本地部署](https://langfuse.com/self-hosting/deployment/docker-compose)、[无界面初始化](https://langfuse.com/self-hosting/administration/headless-initialization)和[健康检查](https://langfuse.com/self-hosting/configuration/health-readiness-endpoints)配置；不启用与本任务无关的 AI Gateway。

## 启动与登录

在仓库根目录运行：

```bash
./scripts/langfuse.sh up
```

首次运行会下载镜像、初始化数据库，并等待全部服务健康。初次启动可能需要数分钟。成功后会验证数据库健康和项目 API 身份，只输出状态与访问地址。

打开 **http://127.0.0.1:3000**。管理员账号和随机密码在本机 `.env.langfuse` 的 `LANGFUSE_ADMIN_EMAIL` / `LANGFUSE_ADMIN_PASSWORD` 中，请用本机编辑器查看。服务自动创建 `famsun-local` 项目，公开注册已关闭。

也可以先运行 `./scripts/langfuse.sh init`，再检查配置后启动。生成的两个文件均以 `0600` 权限创建，并被 Git 忽略：

| 文件 | 用途 |
| --- | --- |
| `.env.langfuse` | 本地部署的数据库密码、加密密钥、管理员密码和项目 API 密钥 |
| `.env.langfuse.app` | 仅 FAMSUN 所需的追踪开关、项目 API 密钥和地址 |

重复 `init` / `up` 保留已有文件，不重置密码、API 密钥或隐私选择。不要把这两个文件上传、提交或发到聊天中。若只缺少应用配置，`init` 会从现有部署配置重建它；若丢失部署配置，应从备份恢复，不要为已有数据卷随意生成新密钥。

默认只向本机绑定 Web 的 3000 和 MinIO 媒体访问的 9090 端口。数据库、Redis、Worker、MinIO 管理界面不发布宿主端口。Docker 的内部网络不安装到任务沙箱，也不向沙箱传入任何追踪密钥。

## 连接本机开发服务

完成应用通常的 `.env` / 模型配置后，运行：

```bash
FAMSUN_LANGFUSE_LOCAL=1 ./scripts/dev.sh
```

此开关使开发脚本在应用配置后额外加载 `.env.langfuse.app`；没有开关时维持应用原配置，便于切回云端。应用中只使用项目密钥，不读取 `.env.langfuse` 中的数据库或管理员密码。

生成的应用配置包含：

```dotenv
AGENT_TRACING_ENABLED=true
AGENT_TRACING_INCLUDE_SENSITIVE_DATA=true
LANGFUSE_BASE_URL=http://127.0.0.1:3000
LANGFUSE_PUBLIC_BASE_URL=http://127.0.0.1:3000
LANGFUSE_PROJECT_ID=famsun-local
LANGFUSE_TRACING_ENVIRONMENT=development
```

`LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` 已由脚本随机写入文件。默认采集模型输入、输出和工具正文，以便排查复杂任务的每轮执行。需要关闭正文采集时，在 `.env.langfuse.app` 中将 `AGENT_TRACING_INCLUDE_SENSITIVE_DATA` 改为 `false` 并重启应用；身份、耗时与用量等运行信息仍保留。

在工作台运行一个短任务，打开该任务的 Langfuse 链接，确认相同 run 的模型调用和工具记录已经入库。配置启用和服务健康不等于某次 trace 已交付；完整的接入验收需要看到实际 trace。

Langfuse 4 的程序化验证使用 `GET /api/public/v2/observations?traceId=<trace_id>`，并以项目密钥认证。旧 `/api/public/traces/<trace_id>` 读取旧版数据表，可能在新数据已入库时仍返回 404；不要据此判定追踪丢失。

## 连接 Compose 部署的应用

先按项目原有部署说明配置 `.env`、Docker socket 用户组和任务目录，再启动 Langfuse，最后用可选 overlay 启动应用：

```bash
./scripts/langfuse.sh up
docker compose --env-file .env --env-file .env.langfuse.app \
  -f compose.yaml -f compose.langfuse-app.yaml up -d --build
```

overlay 让应用加入 `famsun-langfuse` 网络，以 `http://langfuse-web:3000` 发送追踪；浏览器链接仍使用 `LANGFUSE_PUBLIC_BASE_URL=http://127.0.0.1:3000`。应用原有 `backend` 网络保留。不要将宿主机的 `127.0.0.1:3000` 当成应用容器内的 Langfuse 地址。

这两个 Compose 项目独立管理。需要全部停止时，先停止带 overlay 的应用，再停止 Langfuse，避免仍在使用的共享网络无法移除。

## 状态、端口与维护

```bash
./scripts/langfuse.sh status  # 六个服务及健康状态
./scripts/langfuse.sh check   # 检查 Web / 数据库健康和项目密钥
./scripts/langfuse.sh logs    # 最近 100 行 Web / Worker 日志
./scripts/langfuse.sh down    # 停止服务，保留数据卷和配置
```

修改端口时，编辑 `.env.langfuse` 的 `LANGFUSE_PORT` / `LANGFUSE_MEDIA_PORT`，并同步更新 `.env.langfuse.app` 的两个地址，再重新 `up` 和重启应用。重复 `init` 不会覆盖这些手动配置。

从远程开发机访问时，可以转发 3000 和 9090 到自己的电脑，然后仍使用上述 `127.0.0.1` 地址。直接对外服务需要单独配置 HTTPS 反向代理、公开访问地址、访问控制与备份；当前配置仅用于本机或 SSH 隧道访问。

数据保存在 `famsun-langfuse` 项目的四个命名卷中：PostgreSQL、ClickHouse、Redis、MinIO。Docker 控制台日志限制为每服务 3 × 10 MiB；ClickHouse 文件日志关闭以避免重复占用磁盘。数据库追踪数据仍会随使用增长，停服务不会清除它。定期备份四个卷及 `.env.langfuse`，并按所使用版本/授权支持的保留策略管理数据。

**彻底清空是不可恢复操作**：只有确定备份无误且不再需要历史记录时，才手动运行 `docker compose --env-file .env.langfuse -f compose.langfuse.yaml down --volumes`；脚本没有自动清空命令。升级时先备份，检查 Langfuse 迁移说明，明确修改镜像版本或摘要，再重新启动。

若启动失败，先看 `status` / `logs`，检查端口冲突、Docker 内存/磁盘上限和镜像下载错误。不要用 `docker compose config` 的完整输出做报告，它会展开配置中的密钥；只做语法验证可加 `--quiet`。
