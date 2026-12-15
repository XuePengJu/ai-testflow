/**
 * V5.16 探针：自动化 Tab「重新生成脚本」按钮渲染验证（不真点，避免触发 LLM 生成）。
 * 链路：登出访客 → admin 登录 → 用例库 → 点任务「5」行名开抽屉 → 自动化 Tab → 断言按钮 + 截图 ×3
 */
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = process.env.V516_URL || "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-v516";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const step = (ok, name) => console.log(`${ok ? "✅" : "❌"} 步骤：${name}`);
let failed = 0;
const check = (ok, name) => { step(ok, name); if (!ok) failed++; };

try {
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);

  // 登出访客（默认自动登录）→ admin 登录
  await page.click('button[aria-label="退出登录"]');
  await page.waitForSelector(".auth-modal", { timeout: 8000 });
  await page.fill('.auth-modal input[placeholder="用户名"]', "admin");
  await page.fill('.auth-modal input[placeholder="密码"]', "Admin@123");
  await page.click(".auth-modal .auth-btn");
  await page.waitForTimeout(2500);
  step(true, "admin 登录");

  // 用例库 → 任务「5」
  await page.click('button[aria-label^="用例库"]');
  await page.waitForSelector(".cases-page", { timeout: 8000 });
  await page.waitForTimeout(1500);
  const row = page.locator("tbody tr", { hasText: "5" }).first();
  await row.locator(".cl-name").click();
  await page.waitForSelector(".task-drawer.show", { timeout: 8000 });
  check(true, "打开任务「5」详情抽屉");
  await page.screenshot({ path: `${OUT}/1-drawer.png` });

  // 自动化 Tab
  await page.click('.task-drawer.show button:has-text("自动化")');
  await page.waitForTimeout(1500);
  const regenBtn = page.locator('.task-drawer.show button:has-text("重新生成脚本")');
  const visible = await regenBtn.isVisible().catch(() => false);
  check(visible, "「重新生成脚本」按钮可见");
  const execBtn = page.locator('.task-drawer.show button:has-text("执行")');
  check(await execBtn.isVisible().catch(() => false), "「执行」按钮仍可见");
  await page.screenshot({ path: `${OUT}/2-exec-tab.png` });

  // hover 按钮区放大截图（第 3 张）
  const card = page.locator('.task-drawer.show .set-card').first();
  await card.screenshot({ path: `${OUT}/3-header-card.png` });

  console.log(failed === 0 ? "ALL PASS" : `FAILED=${failed}`);
} catch (e) {
  console.error("❌ 步骤：探针异常", e.message);
  await page.screenshot({ path: `${OUT}/err.png` }).catch(() => {});
  failed++;
} finally {
  await browser.close();
}
process.exit(failed === 0 ? 0 : 1);
