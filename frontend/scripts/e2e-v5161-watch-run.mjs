/**
 * V5.16.1 探针 v2：任务「5」执行已在队列中，只盯终态 + 展开报告截图。
 */
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-v516";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
let failed = 0;
const check = (ok, name) => { console.log(`${ok ? "✅" : "❌"} 步骤：${name}`); if (!ok) failed++; };

try {
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  await page.click('button[aria-label="退出登录"]');
  await page.waitForSelector(".auth-modal", { timeout: 8000 });
  await page.fill('.auth-modal input[placeholder="用户名"]', "admin");
  await page.fill('.auth-modal input[placeholder="密码"]', "Admin@123");
  await page.click(".auth-modal .auth-btn");
  await page.waitForTimeout(2500);
  check(true, "admin 登录");

  await page.click('button[aria-label^="用例库"]');
  await page.waitForSelector(".cases-page", { timeout: 8000 });
  await page.waitForTimeout(1500);
  const row = page.locator("tbody tr", { hasText: "5" }).first();
  await row.locator(".cl-name").click();
  await page.waitForSelector(".task-drawer.show", { timeout: 8000 });
  await page.click('.task-drawer.show button:has-text("自动化")');
  await page.waitForTimeout(1000);
  check(true, "打开任务「5」自动化 Tab");

  console.log("… 轮询等待执行终态（最长 420s）");
  // waitForFunction 签名：(fn, arg, options) —— options 必须是第 3 参
  await page.waitForFunction(
    () => {
      const txt = document.querySelector(".task-drawer.show")?.innerText || "";
      const busy = txt.includes("执行中") || txt.includes("排队中");
      return !busy && (txt.includes("完成") || txt.includes("全部通过") || txt.includes("执行失败"));
    },
    undefined,
    { timeout: 420000 },
  );
  check(true, "执行到达终态");
  await page.screenshot({ path: `${OUT}/5-run-final.png` });

  const firstRow = page.locator(".task-drawer.show .case-table tbody tr").first();
  await firstRow.click();
  await page.waitForTimeout(2500);
  await page.screenshot({ path: `${OUT}/6-report.png` });
  const drawerText = await page.locator(".task-drawer.show").innerText();
  const m = drawerText.match(/(\d+)\s*\/\s*(\d+)/);
  console.log("最新 run 通过率：", m ? `${m[1]}/${m[2]}` : "(未解析)");
} catch (e) {
  console.error("❌ 步骤：探针异常", e.message);
  await page.screenshot({ path: `${OUT}/err-watch.png` }).catch(() => {});
  failed++;
} finally {
  await browser.close();
}
process.exit(failed === 0 ? 0 : 1);
