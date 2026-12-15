// V5.14.1 验证：自动化 Tab（exec-tab）可滚动到底
// 前置：本地 8000 服务已启动（跑的是新 build 的 dist）
import { chromium } from "playwright";

const BASE = "http://127.0.0.1:8000";
const SHOT = "/tmp/e2e-v5141";
const TASK_NAME = "系统设置与基础数据配置";

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1080, height: 640 } });

try {
  await page.goto(BASE, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(1500);

  // 访客自动登录 → 退出 → admin 登录（任务属于 user_id=1）
  const logout = page.locator('button[aria-label="退出登录"]');
  if (await logout.count()) {
    await logout.click();
    await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 5000 });
    await page.locator(".auth-modal input").first().fill("admin");
    await page.locator('.auth-modal input[type="password"]').fill("Admin@123");
    await page.locator(".auth-btn").click();
    await page.waitForTimeout(1500);
  }

  // 用例库 → 找到任务行 → 点名称开抽屉
  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForSelector(".cases-page", { timeout: 8000 });
  const row = page.locator(`tbody tr[data-testid^='case-row-']`, { hasText: TASK_NAME }).first();
  await row.waitFor({ timeout: 8000 });
  await row.locator(".cl-name").click();
  await page.waitForSelector(".task-drawer.show", { timeout: 8000 });
  await page.waitForTimeout(1000);

  // 切「自动化」Tab
  await page.locator(".dtab", { hasText: "自动化" }).click();
  await page.waitForSelector(".exec-tab", { timeout: 8000 });
  await page.waitForTimeout(800);

  const info = await page.evaluate(() => {
    const el = document.querySelector(".exec-tab");
    return {
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
      overflowY: getComputedStyle(el).overflowY,
    };
  });
  console.log(`✅ 步骤1 exec-tab 可滚动性: overflowY=${info.overflowY} scrollHeight=${info.scrollHeight} clientHeight=${info.clientHeight}`);
  if (info.overflowY !== "auto") throw new Error(`overflowY=${info.overflowY}，期望 auto`);
  if (info.scrollHeight <= info.clientHeight) throw new Error("内容不超高，无需滚动（数据不符）");

  await page.screenshot({ path: `${SHOT}-1-top.png` });

  // 滚到底，验证底部执行表格可见
  await page.evaluate(() => {
    document.querySelector(".exec-tab").scrollTop = 999999;
  });
  await page.waitForTimeout(600);
  const bottom = await page.evaluate(() => {
    const el = document.querySelector(".exec-tab");
    return { scrollTop: el.scrollTop, max: el.scrollHeight - el.clientHeight };
  });
  console.log(`✅ 步骤2 滚动到底: scrollTop=${bottom.scrollTop} / max=${bottom.max}`);
  if (bottom.max <= 0) throw new Error("max=0，不可滚");
  if (bottom.scrollTop < bottom.max - 2) throw new Error(`没滚到底 ${bottom.scrollTop}/${bottom.max}`);

  // 底部表格最后一行进入可视区
  const lastVisible = await page.evaluate(() => {
    const wrap = document.querySelector(".exec-tab");
    const rows = wrap.querySelectorAll("table tbody tr");
    if (!rows.length) return { ok: false, why: "无表格行" };
    const last = rows[rows.length - 1];
    const r = last.getBoundingClientRect();
    const w = wrap.getBoundingClientRect();
    return { ok: r.bottom <= w.bottom + 2 && r.top >= w.top - 2, why: `row.bottom=${Math.round(r.bottom)} wrap.bottom=${Math.round(w.bottom)}` };
  });
  console.log(`${lastVisible.ok ? "✅" : "❌"} 步骤3 底部行可见: ${lastVisible.why}`);
  if (!lastVisible.ok) throw new Error("底部行不在可视区");

  await page.screenshot({ path: `${SHOT}-2-bottom.png` });
  console.log("✅ 全部通过：自动化 Tab 可滚动到底，底部内容完整可见");
} catch (e) {
  await page.screenshot({ path: `${SHOT}-fail.png` }).catch(() => {});
  console.error(`❌ 失败: ${e.message}`);
  process.exitCode = 1;
} finally {
  await browser.close();
}
