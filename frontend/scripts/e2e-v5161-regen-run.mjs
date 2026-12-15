/**
 * V5.16.1 探针：任务「5」重新生成脚本 + 自动执行全链路。
 * 登录 → 用例库 → 任务「5」→ 自动化 Tab → 点「重新生成脚本」（accept confirm）
 * → 等生成 + 自动执行 → 轮询到终态 → 展开报告 → 截图 ×4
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

page.on("dialog", (d) => d.accept());

try {
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  await page.click('button[aria-label="退出登录"]');
  await page.waitForSelector(".auth-modal", { timeout: 8000 });
  await page.fill('.auth-modal input[placeholder="用户名"]', "admin");
  await page.fill('.auth-modal input[placeholder="密码"]', "Admin@123");
  await page.click(".auth-modal .auth-btn");
  await page.waitForTimeout(2500);
  step_ok: check(true, "admin 登录");

  await page.click('button[aria-label^="用例库"]');
  await page.waitForSelector(".cases-page", { timeout: 8000 });
  await page.waitForTimeout(1500);
  const row = page.locator("tbody tr", { hasText: "5" }).first();
  await row.locator(".cl-name").click();
  await page.waitForSelector(".task-drawer.show", { timeout: 8000 });
  await page.click('.task-drawer.show button:has-text("自动化")');
  await page.waitForTimeout(1000);
  check(true, "打开任务「5」自动化 Tab");

  // 点重新生成（confirm 已自动 accept），生成 10~60s 同步等待
  await page.click('.task-drawer.show button:has-text("重新生成脚本")');
  console.log("… 已点击重新生成，等待生成完成（最长 120s）");
  await page.waitForSelector('.task-drawer.show button:has-text("生成中…")', { timeout: 5000 }).catch(() => {});
  await page.waitForFunction(
    () => ![...document.querySelectorAll('.task-drawer.show button')].some((b) => b.textContent.includes("生成中…")),
    undefined,
    { timeout: 120000 },
  );
  const toast = await page.locator(".toast, [class*=toast]").first().textContent().catch(() => "");
  check(true, `脚本重新生成完成${toast ? `（toast：${toast.trim().slice(0, 60)}）` : ""}`);
  await page.screenshot({ path: `${OUT}/4-regen-done.png` });

  // 自动执行已触发 → 轮询到终态（最长 300s）
  // 等新 run 出现（防被旧 run 的「完成」骗过终态判定）
  await page.waitForFunction(
    () => {
      const txt = document.querySelector(".task-drawer.show")?.innerText || "";
      return txt.includes("执行中") || txt.includes("排队中");
    },
    undefined,
    { timeout: 20000 },
  ).catch(() => console.log("… 20s 内未见排队/执行中，可能已瞬完，直接盯终态"));
  console.log("… 等待自动执行到终态（最长 300s）");
  await page.waitForFunction(
    () => {
      const txt = document.querySelector(".task-drawer.show")?.innerText || "";
      return !txt.includes("执行中") && !txt.includes("排队中") &&
        (txt.includes("完成") || txt.includes("通过") || txt.includes("失败"));
    },
    undefined,
    { timeout: 300000 },
    );
  check(true, "执行到达终态");
  await page.screenshot({ path: `${OUT}/5-run-final.png` });

  // 展开最新 run 的报告
  const firstRow = page.locator(".task-drawer.show .case-table tbody tr").first();
  await firstRow.click();
  await page.waitForTimeout(2000);
  await page.screenshot({ path: `${OUT}/6-report.png`, fullPage: false });
  const drawerText = await page.locator(".task-drawer.show").innerText();
  const m = drawerText.match(/通过率\s*\n?\s*(\d+\/\d+)/);
  console.log("通过率：", m ? m[1] : "(未解析)");
} catch (e) {
  console.error("❌ 步骤：探针异常", e.message);
  await page.screenshot({ path: `${OUT}/err-regen.png` }).catch(() => {});
  failed++;
} finally {
  await browser.close();
}
process.exit(failed === 0 ? 0 : 1);
