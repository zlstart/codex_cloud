# 2026-12-03 复杂任务与工作台回归

在独立 SQLite 数据目录上，通过工作台 HTTP 接口提交了 **5 个独立业务任务和 1 次同会话续算，6 次均通过**。模型为当前配置的 `qwen3.8-flash`，使用 Responses API、Agents SDK 0.24.0 和真实 Docker 沙箱。业务批次于北京时间 11:03–11:10 运行，代码基于 `2d50466` 及本批次修复。

## 业务任务

每个任务均核对授权下载的 JSON 和事先独立计算的期望。重复提交同一请求只产生一次运行。分页接口和 SSE 回放的事件序号逐条一致。六次运行共记录 1,339 条事件和 48 次工具返回。下表链接为本次实际上传和下载的文件。[逐次指令、期望值、实测值、运行 ID、工具退出码和文件 SHA-256](evidence/live-runs.json)

| 任务 | 核对结果 | 输入与产物 |
| --- | --- | --- |
| 采购审批稽核 | 逐单检查折扣、5,000 元审批门槛和签字。2 单通过，共 9,980 元。3 单缺项，共 11,800 元。 | [采购单 DOCX](artifacts/procurement/procurement.docx) · [逐单结果](artifacts/procurement/purchase_audit.json) |
| 库存对账 | 跨两张表去重、排除作废流水并处理调拨。6 条有效流水，4 个仓库与料号组合的差异合计 −1。 | [盘点与流水 XLSX](artifacts/inventory/inventory.xlsx) · [分仓余额](artifacts/inventory/inventory_audit.json) |
| 销售净额 | 按交易 ID 去重，扣除贷项后剩 6 笔唯一交易。北区 4,998 分、南区 1,450 分、东区 3,000 分，合计 9,448 分。 | [销售流水](artifacts/revenue/ledger.csv) · [分区汇总](artifacts/revenue/revenue.json) |
| 排程与关键路径 | 对乱序依赖做正推和反推。关键路径 A → B → D → F，工期 12 天，C、E 各有 1 天总浮时。 | [活动与依赖](artifacts/schedule/schedule.csv) · [排程结果](artifacts/schedule/schedule.json) |
| 电表积分 | 同一分钟保留最后一笔，剔除超过 15 分钟的缺测间隔。覆盖 30 分钟、缺测 20 分钟，梯形积分为 8.083333 kWh。 | [电表读数](artifacts/energy/meter.csv) · [首轮用电量](artifacts/energy/energy.json) |
| 同会话调整阈值 | 复用原 CSV 和上一轮产物，将阈值改为 20 分钟。覆盖 50 分钟、缺测 0 分钟，共 14.416667 kWh，比首轮增加 6.333333 kWh。 | [续算结果](artifacts/energy-followup/revised_energy.json) |

## 发现、修复与复验

| 首次复现 | 修复后的验证 |
| --- | --- |
| 采购任务调用沙箱中缺少的 `unzip`，命令退出 127，持久化工具事件却缺少失败状态。模型换用可用工具后完成稽核。 | 新服务上另跑一次真实任务。退出 7 的命令记录为 `failed`，随后三次退出 0 均记录为 `completed`，下载文件中两行合计为 7。另用真实 PTY 确认运行中的进程没有提前报告成功。旧事件保留原样。[模型复测](evidence/shell-calibration.json) · [PTY 与 SQLite 验证](evidence/shell-events.json) |
| 用户在提交请求等待期间继续输入会丢失草稿。运行中在输入框按回车会向服务端发送取消请求。 | 延迟启动响应并连续输入，确认成功后只保留新草稿。模拟启动失败，两段未发送的文字均可编辑重试。运行中回车可换行，点击停止才发送一次取消请求。 |
| 浏览器在 SSE 断线重连时收到 503，会永久停在恢复中。主答案逐字引用子助手时，执行记录还会隐去子助手的结果。 | Chromium 从已处理的事件序号 11 继续接收，最终答案仅显示一次。切换会话后旧流停止重试。子助手结果和归属可在历史中展开。 |
| 全局文件空间打开后会漏掉新产物和修订。删除另一个会话后，其文件仍在结果里，点开会返回 404。 | 持续搜索时收到的新文件和修订即时可见。删除失败可重试，成功后关联文件消失，其他会话的文件和搜索条件保留。[删除后的搜索结果](screenshots/removed-session-files.png) |
| 工作簿实时更新时，读者会被送回第一张表或第一页。长文件名还可能丢失扩展名，导致上传成功后预览返回 415。 | 更新、插入工作表后保持当前表、页码及标签焦点。长文件名保留扩展名，两份同名表分别预览出 135 和 246，下载字节与各自原件一致。[保留阅读位置](screenshots/preview-preserved-workbook-page.png) |
| Excel 导出器声明的工作表尺寸与实际 XML 不符时，预览会把下限显示成精确行数，或者把实际 2 行显示成 100 行。 | 完整读到结尾时采用实测尺寸。有界读取在第 1,001 行停止且声明值过小时，显示“至少 1,001 行”。声明正确的 1,030 行对照仍显示其总数。 |
| Docker 冒烟测试把容器启动时间计入取消用例的 15 秒准备期限，导致等待 PTY 就绪超时。 | 单独计时测得容器准备耗时 28.11 秒，随后 PTY 启动耗时约 0.26 秒。测试现在分别计时，并在取消和配额中断后检查容器已删除、配额测试文件已生成。 |

## 回归范围与复跑

- `./scripts/check.sh` 运行 Ruff、全部后端测试（262 项）、TypeScript 类型检查和生产构建。Vite 对 PDF 相关大包给出体积提示。[最终构建与各回归命令的输出摘要](evidence/regression.txt)
- 25 项 Node 单测覆盖时间线、工具输出、文件链接和预览。Chromium 覆盖草稿、断线、审批、能力管理、工作簿更新、删除与下载。断网、延迟和密集文件修订由 Playwright 提供可重复的 API/SSE 数据。
- 真实 Chromium 与 FastAPI 另完成 17 组部署验收，覆盖两个账号、中文同名文件、上传大小边界、移动端、重启恢复等。另有 4 个后端工作流通过真实 TCP 完成 59 次 HTTP 请求，审批工作流使用受控 worker。[部署验收明细](evidence/browser-workflows.json) · [HTTP 请求记录](evidence/api-workflows.json)
- Docker 冒烟覆盖原生工具和 HTTPS、文件持久化、取消清理、超配额中断。使用项目沙箱镜像后，在项目根目录运行 `PYTHONPATH=backend .venv/bin/python tests/docker_smoke.py`。
- 复跑浏览器回归时，在 `frontend` 启动应用，设置 `FAMSUN_TEST_BASE_URL` 指向其地址，依次运行 `npm run test:ui`、`test:timeline`、`test:previews`、`test:rendering` 和 `test:capabilities` 对应的 npm 脚本。`npm run test:downloads` 自建临时后端。

本批次使用合成业务数据。旧版本已截掉的文件扩展名需要重新上传原件才能恢复。超出读取上限的工作表若声明了大于已观察范围的行数，预览仍采用文件声明值。真实模型验收覆盖上表任务，本批次没有验证供应商原生上下文压缩。
