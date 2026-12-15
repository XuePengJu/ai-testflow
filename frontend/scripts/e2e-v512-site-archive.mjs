/**
 * V5.12 按被测站点归档探索任务 —— QA 回归验证（只读，不写库）
 * ① 用例库页：cl-site-block 可见；站点行点击筛选 → 全部行带 cl-target-badge 且行数=站点任务数 → 再点恢复
 * ② AI 会话侧栏：conv-site-badge 存在且文本非空
 * ③ 登出回归：登出后 auth-modal 出现、无 pageerror；test 账号登录后侧栏正常；再登出不崩
 * ④ 全程 pageerror + console error 监听
 */
import { chromium } from "playwright";
import fs from "fs";

const BASE = "http://127.0.0.1:8000";
const SHOT_DIR = "/tmp/e2e-sitearchive";
fs.mkdirSync(SHOT_DIR, { recursive: true });

let okSteps = 0, failSteps = 0;
function step(name, ok, extra = "") {
  if (ok) { okSteps++; console.log(`✅ ${name} ${extra}`); }
  else { failSteps++; console.log(`❌ ${name} ${extra}`); }
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

const pageErrors = [];
const consoleErrors = [];
page.on("pageerror", (err) => pageErrors.push(`[pageerror] ${err.message}\n${err.stack ?? ""}`));
page.on("console", (msg) => {
  if (msg.type() === "error") consoleErrors.push(`[console.error] ${msg.text()}`);
});

async function logoutIfNeeded() {
  const btn = page.locator('button[aria-label="退出登录"]');
  if (await btn.count() && await btn.isVisible().catch(() => false)) {
    await btn.click();
    await page.waitForTimeout(800);
  }
}

async function login(user, pass) {
  await logoutIfNeeded();
  await page.waitForSelector(".auth-modal", { timeout: 8000 });
  await page.locator('.auth-modal input').nth(0).fill(user);
  await page.locator('.auth-modal input[type="password"]').fill(pass);
  await page.locator(".auth-btn").last().click();
  await page.waitForTimeout(1500);
}

// ===== 场景 ①：admin → 用例库站点区块 =====
await page.goto(BASE, { waitUntil: "networkidle" });
await page.waitForTimeout(1500);
await login("admin", "Admin@123");
await page.waitForTimeout(2000);

// 进入用例库
const caseLibBtn = page.locator('button[aria-label^="用例库"]').first();
await caseLibBtn.click();
await page.waitForTimeout(2500);

const siteBlock = page.locator("[data-testid='cl-site-block']");
const siteBlockVisible = await siteBlock.isVisible().catch(() => false);
step("① cl-site-block 可见", siteBlockVisible);
await page.screenshot({ path: `${SHOT_DIR}/1-caselibrary-full.png`, fullPage: false });

const siteAll = page.locator("[data-testid='cl-site-all']");
step("① 「全部站点」行可见", await siteAll.isVisible().catch(() => false));

const siteRows = page.locator("button[data-testid^='cl-site-']:not([data-testid='cl-site-all'])");
const siteRowCount = await siteRows.count();
if (siteRowCount === 0) {
  step("① 站点行筛选", false, "SKIPPED：无站点行（数据不足）");
} else {
  const firstSite = siteRows.first();
  const siteName = (await firstSite.locator(".cl-site-name").textContent())?.trim();
  const expectCount = parseInt((await firstSite.locator(".cl-site-count").textContent())?.trim() ?? "-1", 10);
  console.log(`   站点行数=${siteRowCount}，点击第一个：「${siteName}」count=${expectCount}`);

  await firstSite.click();
  await page.waitForTimeout(1500);

  const tableRows = page.locator(".cl-table tbody tr");
  const tableRowCount = await tableRows.count();
  let allBadged = tableRowCount > 0;
  for (let i = 0; i < tableRowCount; i++) {
    if (await tableRows.nth(i).locator(".cl-target-badge").count() === 0) { allBadged = false; break; }
  }
  step(`① 点击站点后表格 ${tableRowCount} 行全部带 .cl-target-badge`, allBadged);
  step(`① 行数(${tableRowCount}) = 站点任务数(${expectCount})`, tableRowCount === expectCount);
  const badgeOn = await firstSite.getAttribute("class");
  step("① 站点行高亮（on）", (badgeOn ?? "").includes(" on"));
  await page.screenshot({ path: `${SHOT_DIR}/2-site-filtered.png`, fullPage: false });

  // 再点取消恢复（点回「全部站点」等价于取消）
  await siteAll.click();
  await page.waitForTimeout(1200);
  const restoredRows = await page.locator(".cl-table tbody tr").count();
  step(`① 取消筛选后恢复（行数 ${restoredRows} >= 筛选时 ${tableRowCount}）`, restoredRows >= tableRowCount);
  await page.screenshot({ path: `${SHOT_DIR}/3-site-filter-cleared.png`, fullPage: false });
}

// ===== 场景 ②：AI 会话侧栏徽章 =====
await page.locator('.rail-btn:has-text("AI 会话")').first().click();
await page.waitForTimeout(2500);
const convBadges = page.locator(".conv-site-badge");
const badgeCount = await convBadges.count();
let badgeTextOk = false, firstBadgeText = "";
if (badgeCount > 0) {
  firstBadgeText = (await convBadges.first().textContent())?.trim() ?? "";
  badgeTextOk = firstBadgeText.length > 0;
}
step(`② 会话侧栏 .conv-site-badge 存在且文本非空（共 ${badgeCount} 个，首个：「${firstBadgeText}」）`, badgeCount > 0 && badgeTextOk);
const convPanel = page.locator(".conv-panel");
if (await convPanel.count()) {
  await convPanel.first().screenshot({ path: `${SHOT_DIR}/4-conv-sidebar-badges.png` });
} else {
  await page.screenshot({ path: `${SHOT_DIR}/4-conv-sidebar-badges.png`, fullPage: false });
}

// ===== 场景 ③：登出回归（V5.11.2 hook 崩溃点） =====
const prePageErr = pageErrors.length, preConsoleErr = consoleErrors.length;
await page.locator('button[aria-label="退出登录"]').click();
await page.waitForTimeout(3000);
const authModalShown = await page.locator(".auth-modal").isVisible().catch(() => false);
step("③ 登出后 .auth-modal 出现", authModalShown);
const noPageErr = pageErrors.length === prePageErr;
step("③ 登出过程无 pageerror（hook 数量一致，无白屏）", noPageErr);
await page.screenshot({ path: `${SHOT_DIR}/5-after-logout-authmodal.png`, fullPage: false });

// test 账号登录 → 侧栏正常渲染
await login("test", "test1234");
await page.waitForTimeout(2500);
const sidebarRows = await page.locator(".conv-panel .h-item, .conv-panel [class*='item']").count();
const convPanelVisible = await page.locator(".conv-panel").first().isVisible().catch(() => false);
step(`③ test 登录后会话侧栏正常渲染（panel 可见=${convPanelVisible}, 近似行数=${sidebarRows}）`, convPanelVisible);
await page.screenshot({ path: `${SHOT_DIR}/6-test-logged-in-sidebar.png`, fullPage: false });

// 再登出，确认不崩
const prePageErr2 = pageErrors.length;
await page.locator('button[aria-label="退出登录"]').click();
await page.waitForTimeout(3000);
const modal2 = await page.locator(".auth-modal").isVisible().catch(() => false);
step("③ test 再登出不崩（auth-modal 再次出现）", modal2 && pageErrors.length === prePageErr2);
await page.screenshot({ path: `${SHOT_DIR}/7-test-logout-again.png`, fullPage: false });

// ===== 错误巡检汇总 =====
const newConsoleErrors = consoleErrors; // 全量
console.log("\n===== 错误巡检 =====");
console.log(`pageerror 总数: ${pageErrors.length}`);
pageErrors.forEach((e) => console.log(e));
console.log(`console.error 总数: ${newConsoleErrors.length}`);
newConsoleErrors.slice(0, 20).forEach((e) => console.log(e));

await browser.close();
console.log(`\n结果：${okSteps} 通过 / ${failSteps} 失败；截图目录 ${SHOT_DIR}`);
process.exit(failSteps ? 1 : 0);
