// Deterministic UI fixtures; this verifies browser rendering, not a live model run.
import { chromium } from "playwright";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { mkdir, writeFile } from "node:fs/promises";
import assert from "node:assert/strict";
const output =
  process.env.FAMSUN_TEST_OUTPUT ||
  fileURLToPath(new URL("../../test-results/ui-polish/", import.meta.url));
const baseUrl = process.env.FAMSUN_TEST_BASE_URL || "http://127.0.0.1:5173";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({
  executablePath:
    process.env.CHROMIUM_EXECUTABLE_PATH ||
    (existsSync("/usr/bin/chromium") ? "/usr/bin/chromium" : undefined),
  headless: true,
  args: ["--no-sandbox"],
});
const now = "2026-11-21T08:00:00Z";
const user = {
  id: "u-style",
  name: "产品体验",
  email: "style@example.test",
  role: "admin",
};
const settings = {
  provider: {
    base_url: "https://api.example.test/v1",
    model: "workspace-model",
    api_mode: "responses",
    configured: true,
    compaction_threshold: 32000,
  },
  sandbox: { backend: "docker", available: true },
  limits: { max_turns: 200, max_upload_mb: 100 },
  registration_enabled: true,
  tracing: {
    provider: "langfuse",
    status: "enabled",
    workflow_name: "FAMSUN conversation",
    sensitive_data: true,
    dashboard_url: "https://cloud.langfuse.com",
  },
};
const session = {
  id: "style-chat",
  title: "三体轨迹 · 数值模拟与可视化",
  model: "workspace-model",
  pinned: false,
  created_at: now,
  updated_at: now,
};
const files = [
  ["three_body.html", "text/html", 253700],
  ["three_body.csv", "text/csv", 306200],
  ["simulation_report.md", "text/markdown", 4520],
].map(([name, mime_type, size], i) => ({
  id: `file-${i}`,
  session_id: session.id,
  name,
  mime_type,
  size,
  kind: "output",
  created_at: now,
  url: `/api/files/file-${i}/content`,
}));
const content =
  "### 三体运行轨迹已生成\n\n已完成数值积分、轨迹采样与守恒量检查。你可以在右侧工作空间查看动画和下载原始数据。\n\n| 验证项 | 结果 |\n| --- | --- |\n| 轨迹采样点 | 1,266 个 |\n| 相对能量误差 | 1.45 × 10⁻¹³ |\n| 动画交互 | 暂停、重置与时间定位通过 |\n\n[查看运行轨迹](sandbox:/workspace/outputs/three_body.html)\n\n这是给定初始条件下的数值模拟，改变初始位置或速度会得到不同轨迹。";
const detail = {
  session,
  files,
  runs: [],
  messages: [
    {
      id: "user-1",
      role: "user",
      content: "请模拟三体的运行轨迹，生成可交互的 HTML 动画，并验证数值结果。",
      created_at: now,
    },
    {
      id: "answer-1",
      role: "assistant",
      content,
      run_id: "style-run",
      created_at: now,
    },
  ],
};
const event = (sequence, type, data) => ({
  sequence,
  run_id: "style-run",
  type,
  data,
  created_at: now,
});
const events = [
  event(1, "tool.started", {
    call_id: "call-sim",
    name: "shell",
    arguments: { command: "python simulate_three_body.py" },
  }),
  event(2, "tool.completed", {
    call_id: "call-sim",
    name: "shell",
    output: "Simulation complete. 1266 samples; conservation checks passed.",
  }),
  event(3, "tool.started", {
    call_id: "call-check",
    name: "shell",
    arguments: { command: "node verify_animation.mjs" },
  }),
  event(4, "tool.completed", {
    call_id: "call-check",
    name: "shell",
    output: "16 checks passed.",
  }),
  event(5, "run.completed", {}),
];
const results = [];
for (const [label, width, height] of [
  ["desktop", 1440, 1000],
  ["tablet", 1024, 768],
  ["mobile", 390, 844],
  ["mobile-small", 320, 568],
  ["short", 1280, 600],
]) {
  const page = await browser.newPage({
    viewport: { width, height },
    reducedMotion: "reduce",
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let data = [];
    if (path === "/api/auth/me") data = user;
    else if (path === "/api/settings") data = settings;
    else if (path === "/api/sessions") data = [session];
    else if (path === "/api/files") data = files;
    else if (path === "/api/extensions")
      data = {
        skills: [
          {
            id: "style-skill",
            name: "数值模拟分析",
            description: "验证数值结果，生成可复现的可视化与分析报告。",
            type: "skill",
            enabled: true,
            status: "ready",
            content: "# 数值模拟分析",
            editable: true,
          },
        ],
        mcp_servers: [],
        subagents: [],
      };
    else if (path === `/api/sessions/${session.id}`) data = detail;
    else if (path === "/api/runs/style-run/timeline")
      data = { events, next_cursor: 5, has_more: false, status: "completed" };
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(data),
    });
  });
  await page.goto(baseUrl);
  await page.getByRole("heading", { name: "让灵感，成为生产力。" }).waitFor();
  await page.screenshot({
    path: `${output}/${label}-welcome.png`,
    fullPage: true,
  });
  await page.locator(".suggestions > button").last().scrollIntoViewIfNeeded();
  assert(await page.locator(".suggestions > button").last().isVisible());
  if (height < 700)
    await page.screenshot({
      path: `${output}/${label}-welcome-scrolled.png`,
      fullPage: true,
    });
  const welcome = await page.evaluate(() => ({
    width: innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    inputFont: getComputedStyle(document.querySelector(".composer textarea"))
      .fontSize,
  }));
  assert(welcome.scrollWidth <= width, `${label} welcome overflow`);
  if (width < 550)
    assert(
      Number.parseFloat(welcome.inputFont) >= 16,
      `${label} input can trigger mobile zoom`,
    );
  if (width <= 800)
    await page.getByRole("button", { name: "打开导航" }).click();
  await page.locator(".session-select").first().click();
  await page.locator(".final-answer").waitFor();
  await page.getByRole("button", { name: "执行记录", exact: true }).click();
  await page.locator(".timeline-tool").first().waitFor();
  await page.locator(".chat-scroll").evaluate((el) => (el.scrollTop = 0));
  await page.screenshot({
    path: `${output}/${label}-chat.png`,
    fullPage: true,
  });
  const chat = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    bodyFont: getComputedStyle(document.querySelector(".message-content"))
      .fontSize,
    scroll: document.querySelector(".chat-scroll").scrollWidth,
    client: document.querySelector(".chat-scroll").clientWidth,
  }));
  assert(chat.scrollWidth <= width, `${label} chat page overflow`);
  assert(chat.scroll <= chat.client + 1, `${label} chat content overflow`);
  assert(
    Number.parseFloat(chat.bodyFont) >= 14,
    `${label} message text is too small`,
  );
  await page.getByRole("button", { name: "丰尚助手", exact: true }).click();
  await page.getByRole("dialog", { name: "工作台设置" }).waitFor();
  await page.screenshot({
    path: `${output}/${label}-settings.png`,
    fullPage: true,
  });
  const modal = await page.getByRole("dialog").evaluate((el) => ({
    client: el.clientWidth,
    scroll: el.scrollWidth,
    footerVisible: (() => {
      const r = el.querySelector(".admin-modal-footer").getBoundingClientRect();
      return r.top >= 0 && r.bottom <= innerHeight;
    })(),
  }));
  assert(
    modal.scroll <= modal.client + 1,
    `${label} settings horizontal overflow`,
  );
  assert(modal.footerVisible, `${label} settings actions not visible`);
  const monitoring = page.getByRole("region", { name: "运行监控" });
  await monitoring.evaluate((el) =>
    el.scrollIntoView({ block: "center", behavior: "instant" }),
  );
  assert.match(await monitoring.innerText(), /正文采集\s+开启/);
  await page.screenshot({
    path: `${output}/${label}-monitoring.png`,
    fullPage: true,
  });
  await page.getByRole("button", { name: "关闭弹窗" }).click();
  if (width <= 800)
    await page.getByRole("button", { name: "打开导航" }).click();
  await page.getByRole("button", { name: "能力中心", exact: true }).click();
  await page.locator(".capability-row").waitFor();
  await page.screenshot({
    path: `${output}/${label}-capabilities.png`,
    fullPage: true,
  });
  const capabilities = await page
    .locator(".main-content")
    .evaluate((el) => ({ width: el.clientWidth, scrollWidth: el.scrollWidth }));
  assert(
    capabilities.scrollWidth <= capabilities.width + 1,
    `${label} capability overflow`,
  );
  assert.deepEqual(errors, [], `${label} browser errors`);
  results.push({
    label,
    width,
    height,
    welcome,
    chat,
    modal,
    capabilities,
    errors,
  });
  await page.close();
}
await browser.close();
await writeFile(
  `${output}/result.json`,
  JSON.stringify(
    { fixture: "mocked API, real Chromium rendering", results },
    null,
    2,
  ),
);
console.log(
  JSON.stringify({
    passed: results.length,
    screenshots:
      results.length * 5 + results.filter((r) => r.height < 700).length,
    output,
  }),
);
