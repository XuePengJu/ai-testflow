/** V5.13.1 目检：测试中心移除 conversation_id 复用后页面正常渲染、无 JS 错误 */
import { chromium } from "playwright";

const BASE = "http://127.0.0.1:8000";
const shot = "/tmp/e2e-v513";
let ok = 0, fail = 0;
const step = (name, pass, extra = "") => {
  console.log(`${pass ? "✅" : "❌"} ${name}${extra ? " — " + extra : ""}`);
  pass ? ok++ : fail++;
};

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });

await page.goto(BASE, { waitUntil: "networkidle" });
await page.waitForTimeout(1500);

// 登录 admin
await page.locator('button[aria-label="退出登录"]').click();
await page.waitForTimeout(1200);
await page.locator(".auth-modal input").first().fill("admin");
await page.locator(".auth-modal input[type='password']").fill("Admin@123");
await page.locator(".auth-btn").click();
await page.waitForTimeout(2000);

// 进入测试中心
await page.locator('.rail-btn:has-text("测试中心")').click();
await page.waitForTimeout(1200);
step("测试中心页渲染", await page.locator("[data-testid='e2e-page']").count() > 0);

// 全链路/探索两种类型 Tab 存在 + 开始按钮在
// 类型卡断言：React 会在相邻文本表达式间插 <!-- --> 注释节点，text= 引擎不穿透，
// 必须用单个连续 JSX 文本（探针实测：抓取页面/AI Agent 自主探索 均 count=1 且可见）
const hasKind = await page.locator("text=抓取页面").first().isVisible();
const hasExplore = await page.locator("text=AI Agent 自主探索").first().isVisible();
step("全链路/探索类型卡可见", hasKind && hasExplore);
const startBtn = page.locator("button:has-text('开始全链路测试')");
step("开始按钮可见", await startBtn.count() > 0);

await page.screenshot({ path: `${shot}/v5131-testcenter.png` });
step("console/pageerror 全程为 0", errors.length === 0, errors.slice(0, 2).join(" | "));

await browser.close();
console.log(`\n结果：${ok} 过 / ${fail} 挂`);
process.exit(fail ? 1 : 0);
