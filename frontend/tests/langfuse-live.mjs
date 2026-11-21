// Opt-in real Responses + Docker + Langfuse acceptance. No provider/API mocks.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { chromium } from "playwright";

assert.equal(
  process.env.FAMSUN_LIVE_MODEL_TEST,
  "1",
  "Set FAMSUN_LIVE_MODEL_TEST=1 for a live run",
);
assert.ok(
  process.env.LANGFUSE_PUBLIC_KEY && process.env.LANGFUSE_SECRET_KEY,
  "Configure Langfuse project credentials",
);
const baseURL = process.env.FAMSUN_TEST_BASE_URL || "http://127.0.0.1:18000";
const langfuseURL = process.env.LANGFUSE_BASE_URL || "http://127.0.0.1:3000";
const out = path.resolve(
  process.env.FAMSUN_TEST_OUTPUT || "../test-results/langfuse-live",
);
await mkdir(path.join(out, "screenshots"), { recursive: true });
await mkdir(path.join(out, "downloads"), { recursive: true });
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_EXECUTABLE_PATH || "/usr/bin/chromium",
  args: ["--no-sandbox"],
});
const context = await browser.newContext({
  baseURL,
  storageState:
    process.env.FAMSUN_TEST_STORAGE_STATE ||
    "/tmp/famsun-acceptance-admin.json",
  acceptDownloads: true,
  viewport: { width: 1440, height: 1000 },
});
const page = await context.newPage();
const report = {
  started_at: new Date().toISOString(),
  real_provider: true,
  real_docker: true,
  real_langfuse: true,
  browser_errors: [],
  health: [],
};
page.on("pageerror", (error) => report.browser_errors.push(error.message));
const json = async (url) => {
  const response = await context.request.get(url);
  assert.equal(response.status(), 200, url);
  return response.json();
};
try {
  await page.goto("/");
  const settings = await json("/api/settings");
  assert.ok(settings.provider.configured);
  assert.ok(settings.sandbox.available);
  assert.ok(
    !JSON.stringify(settings).includes(process.env.LANGFUSE_SECRET_KEY),
    "Settings must not expose the tracing secret",
  );
  report.model = settings.provider.model;
  const prompt =
    "请直接使用沙箱工具执行一次 Python 命令，生成 outputs/monitoring-check.html，内容为自包含 UTF-8 HTML，标题和 h1 都为 Langfuse 监控验收，正文含‘工具调用与文件下载正常’，不加载外部资源。不要联网或安装依赖，不需要复杂设计。写入后读取文件验证内容，最后返回该 HTML 的可点击链接。";
  let initial;
  if (process.env.FAMSUN_TEST_RUN_ID) {
    initial = await json(`/api/runs/${process.env.FAMSUN_TEST_RUN_ID}`);
    const previous = await json(`/api/sessions/${initial.session_id}`);
    await page
      .locator(".session-select")
      .filter({ hasText: previous.session.title })
      .first()
      .click();
    report.verifies_existing_run = true;
  } else {
    await page
      .getByRole("textbox", { name: "发送给丰尚助手的消息" })
      .fill(prompt);
    const submission = page.waitForResponse(
      (response) =>
        /\/api\/sessions\/[^/]+\/runs$/.test(
          new URL(response.url()).pathname,
        ) && response.request().method() === "POST",
    );
    await page.getByRole("button", { name: "发送消息", exact: true }).click();
    const submitted = await submission;
    assert.ok(submitted.ok());
    initial = await submitted.json();
  }
  report.run_id = initial.id;
  report.session_id = initial.session_id;
  const deadline = Date.now() + 600_000;
  let run;
  while (Date.now() < deadline) {
    run = await json(`/api/runs/${report.run_id}`);
    const started = performance.now();
    const health = await context.request.get("/health");
    report.health.push({
      ok: health.ok(),
      ms: Math.round((performance.now() - started) * 100) / 100,
    });
    if (["completed", "failed", "cancelled"].includes(run.status)) break;
    await page.waitForTimeout(1500);
  }
  assert.equal(run.status, "completed", `Run ended with ${run.status}`);
  report.run_started_at = run.created_at;
  report.run_finished_at = run.updated_at;
  const timeline = [];
  for (let after = 0; ;) {
    const batch = await json(
      `/api/runs/${report.run_id}/timeline?after=${after}&limit=1000`,
    );
    timeline.push(...batch.events);
    if (!batch.has_more) break;
    assert.ok(batch.next_cursor > after);
    after = batch.next_cursor;
  }
  assert.ok(
    timeline.every(
      (event, i) => !i || event.sequence > timeline[i - 1].sequence,
    ),
  );
  const trace = timeline.find((event) => event.type === "run.tracing")?.data;
  assert.equal(trace?.provider, "langfuse");
  assert.equal(trace.status, "enabled");
  assert.equal(
    trace.sensitive_data,
    true,
    "This test validates the requested default content capture",
  );
  assert.match(trace.trace_id, /^[0-9a-f]{32}$/);
  const tools = timeline.filter((event) => event.type === "tool.completed");
  assert.ok(tools.length > 0, "A real tool must have completed");
  report.trace = trace;
  report.events = timeline.length;
  report.tools_completed = tools.length;
  report.model_responses = timeline.filter(
    (event) => event.type === "context.status",
  ).length;
  const session = await json(`/api/sessions/${report.session_id}`);
  const file = session.files.find((file) =>
    file.name.endsWith("monitoring-check.html"),
  );
  assert.ok(file, "The generated HTML must be registered");
  await page.getByRole("button", { name: "执行记录", exact: true }).click();
  const traceLink = page.getByRole("link", { name: "查看 Langfuse 追踪" });
  await traceLink.waitFor();
  assert.equal(await traceLink.getAttribute("href"), trace.url);
  await page.screenshot({
    path: path.join(out, "screenshots", "live-run.png"),
    animations: "disabled",
  });
  await page
    .getByRole("button", { name: `预览 ${file.name}`, exact: true })
    .first()
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.waitFor();
  await page.waitForFunction(
    () =>
      document.querySelector(".preview-body")?.getAttribute("aria-busy") ===
      "false",
  );
  await page.screenshot({
    path: path.join(out, "screenshots", "html-preview.png"),
    animations: "disabled",
  });
  const downloading = page.waitForEvent("download");
  await dialog.getByRole("link", { name: "下载文件", exact: true }).click();
  const download = await downloading;
  const downloadedPath = path.join(out, "downloads", "monitoring-check.html");
  await download.saveAs(downloadedPath);
  const bytes = await readFile(downloadedPath);
  const original = await context.request.get(file.url);
  assert.ok(original.ok());
  assert.ok(
    bytes.equals(await original.body()),
    "Downloaded bytes must match the authorized file API",
  );
  assert.match(bytes.toString("utf8"), /Langfuse 监控验收/);
  report.download = {
    bytes: bytes.length,
    sha256: createHash("sha256").update(bytes).digest("hex"),
    matches_api: true,
  };

  // The public API is read with the project key; no credentials enter report output.
  const authorization =
    "Basic " +
    Buffer.from(
      `${process.env.LANGFUSE_PUBLIC_KEY}:${process.env.LANGFUSE_SECRET_KEY}`,
    ).toString("base64");
  // Langfuse 4 ingests OTLP into observations; the legacy traces API reads a
  // different store. Request IO/usage explicitly, since v2 omits them by default.
  const ingestDeadline = Date.now() + 120_000;
  let observations = [];
  while (Date.now() < ingestDeadline) {
    observations = [];
    const seenCursors = new Set();
    let cursor;
    do {
      const url = new URL("/api/public/v2/observations", langfuseURL);
      url.searchParams.set("traceId", trace.trace_id);
      url.searchParams.set(
        "fields",
        "core,basic,io,model,usage,metrics,trace_context",
      );
      url.searchParams.set("limit", "1000");
      if (cursor) url.searchParams.set("cursor", cursor);
      const response = await context.request.get(url.toString(), {
        headers: { authorization },
        timeout: 10_000,
      });
      assert.equal(
        response.status(),
        200,
        "Langfuse observations API must be available and authorized",
      );
      const batch = await response.json();
      observations.push(...batch.data);
      cursor = batch.meta?.cursor || batch.meta?.nextCursor;
      if (cursor) {
        assert.ok(!seenCursors.has(cursor), "Langfuse pagination must advance");
        seenCursors.add(cursor);
      }
      assert.ok(
        Date.now() < ingestDeadline,
        "Langfuse pagination exceeded the deadline",
      );
    } while (cursor);
    if (
      observations.filter((item) => item.type === "GENERATION").length >=
        report.model_responses &&
      observations.filter((item) => item.type === "TOOL").length >= tools.length
    )
      break;
    await page.waitForTimeout(2000);
  }
  assert.ok(
    observations.length > 0,
    "Trace must arrive at the real Langfuse server",
  );
  const user = await json("/api/auth/me");
  assert.ok(
    observations.every(
      (item) =>
        item.traceId === trace.trace_id &&
        item.sessionId === report.session_id &&
        item.userId === user.id,
    ),
    "Every observation must retain trace/user/session association",
  );
  const stored = {
    id: trace.trace_id,
    sessionId: report.session_id,
    userId: user.id,
    observations,
  };
  const generations = stored.observations.filter(
    (observation) => observation.type === "GENERATION",
  );
  assert.ok(generations.length > 0);
  assert.ok(
    generations.some(
      (observation) =>
        observation.usageDetails?.input > 0 || observation.usage?.input > 0,
    ),
    "Input tokens must reach Langfuse",
  );
  assert.ok(
    stored.observations.some(
      (observation) =>
        observation.type === "TOOL" ||
        /exec_command|apply_patch|shell/.test(observation.name),
    ),
    "Tool span must arrive",
  );
  assert.ok(
    generations.some((item) =>
      JSON.stringify(item.input).includes("Langfuse 监控验收"),
    ),
    "The actual synthetic prompt must arrive at Langfuse",
  );
  assert.ok(
    generations.some((item) =>
      JSON.stringify(item.output).includes("monitoring-check.html"),
    ),
    "The actual model output must arrive at Langfuse",
  );
  const exported = JSON.stringify(stored);
  for (const name of ["LANGFUSE_SECRET_KEY", "AGENT_API_KEY"]) {
    if (process.env[name])
      assert.ok(
        !exported.includes(process.env[name]),
        "Credentials must not appear in traces",
      );
  }
  report.langfuse = {
    trace_id: stored.id,
    session_id: stored.sessionId,
    user_id: stored.userId,
    observations: stored.observations.map((observation) => ({
      type: observation.type,
      name: observation.name,
      parent_id: observation.parentObservationId,
      model: observation.model,
      usage: observation.usageDetails || observation.usage,
    })),
    content_capture: true,
    synthetic_prompt_verified: true,
    model_output_verified: true,
  };
  assert.deepEqual(report.browser_errors, []);
  assert.ok(report.health.every((item) => item.ok));
  report.result = "passed";
  console.log(
    `PASS: real task, ${report.tools_completed} tools, HTML preview/download, ${generations.length} Langfuse generations, usage and content capture`,
  );
} catch (error) {
  report.result = "failed";
  report.error = error.message;
  throw error;
} finally {
  report.finished_at = new Date().toISOString();
  await writeFile(
    path.join(out, "report.json"),
    JSON.stringify(report, null, 2) + "\n",
  );
  await browser.close();
}
