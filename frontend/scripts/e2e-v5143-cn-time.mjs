// V5.14.3 验证：自动化执行「发起时间」显示北京时间（UTC naive + 8h）
// 期望：最新 run DB UTC 2026-09-30T02:18:28 → 界面显示 "09-30 10:18"
import { chromium } from "playwright";

const BASE = "http://127.0.0.1:8000";
const SHOT = "/tmp/e2e-v5143";
const TASK_NAME = "系统设置与基础数据配置";
const EXPECT = "09-30 10:18";

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 860 } });

try {
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1500);

  const logout = page.locator('button[aria-label="退出登录"]');
  if (await logout.count()) {
    await logout.click();
    await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 5000 });
    await page.locator(".auth-modal input").first().fill("admin");
    await page.locator('.auth-modal input[type="password"]').fill("Admin@123");
    await page.locator(".auth-btn").click();
    await page.waitForTimeout(1500);
  }

  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForSelector(".cases-page", { timeout: 8000 });
  const row = page.locator(`tbody tr[data-testid^='case-row-']`, { hasText: TASK_NAME }).first();
  await row.waitFor({ timeout: 8000 });
  await row.locator(".cl-name").click();
  await page.waitForSelector(".task-drawer.show", { timeout: 8000 });
  await page.locator(".dtab", { hasText: "自动化" }).click();
  await page.waitForSelector(".exec-tab table tbody tr", { timeout: 8000 });
  await page.waitForTimeout(500);

  const cell = await page.locator(".exec-tab table tbody tr").first().locator("td").nth(4).innerText();
  const shown = cell.trim();
  console.log(`✅ 步骤1 界面显示发起时间: "${shown}"（期望 "${EXPECT}"）`);
  if (shown !== EXPECT) throw new Error(`发起时间仍是 UTC 或格式不符：${shown}`);

  await page.screenshot({ path: `${SHOT}-time.png` });
  console.log("✅ 通过：发起时间已是北京时间（UTC+8）");
} catch (e) {
  await page.screenshot({ path: `${SHOT}-fail.png` }).catch(() => {});
  console.error(`❌ 失败: ${e.message}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
