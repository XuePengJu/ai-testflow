/**
 * V5.12.1 目检：站点徽章剥协议头后域名完整显示。
 * 场景：admin 登录 → AI 会话侧栏徽章截图 → 用例库（左栏站点区块 + 行内徽章）截图。
 */
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const BASE = "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-sitearchive";
mkdirSync(OUT, { recursive: true });

const step = (name, ok, extra = "") =>
  console.log(`${ok ? "✅" : "❌"} ${name}${extra ? " — " + extra : ""}`);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));

try {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);

  // 访客 → 退出 → admin 登录
  await page.locator('button[aria-label="退出登录"]').click();
  await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 8000 });
  await page.locator('.auth-modal input[type="text"], .auth-modal input:not([type="password"])').first().fill("admin");
  await page.locator('.auth-modal input[type="password"]').fill("Admin@123");
  await page.locator(".auth-btn").click();
  await page.locator(".auth-modal").waitFor({ state: "hidden", timeout: 8000 });
  await page.waitForTimeout(1500);
  step("admin 登录", true);

  // 场景 1：AI 会话侧栏徽章
  await page.locator('.rail-btn:has-text("AI 会话")').click();
  await page.waitForTimeout(1200);
  const badge = page.locator(".conv-site-badge").first();
  const visible = await badge.isVisible().catch(() => false);
  let text = "";
  if (visible) {
    text = (await badge.innerText()).trim();
    await badge.scrollIntoViewIfNeeded();
    await badge.screenshot({ path: `${OUT}/v5121-1-sidebar-badge.png` });
  }
  step(
    "侧栏徽章剥协议头",
    visible && text.length > 0 && !text.includes("://"),
    `文本="${text}"（期望 erp.agentest.vip 且无 ://）`,
  );
  await page.screenshot({ path: `${OUT}/v5121-2-sidebar-full.png` });

  // 场景 2：用例库站点区块 + 行内徽章
  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForTimeout(1200);
  const siteBtn = page.locator(".cl-site-item").nth(1); // 第一个具体站点（nth(0)=全部站点）
  const siteText = (await siteBtn.innerText().catch(() => "")).trim();
  step("左栏站点行剥协议头", !siteText.includes("://"), `文本="${siteText.replace(/\s+/g, " ")}"`);
  const rowBadge = page.locator(".cl-target-badge").first();
  const rowText = (await rowBadge.innerText().catch(() => "")).trim();
  step("行内徽章剥协议头", rowText.length > 0 && !rowText.includes("://"), `文本="${rowText}"`);
  await page.screenshot({ path: `${OUT}/v5121-3-caselibrary.png` });

  step("无 pageerror", errors.length === 0, errors.join(" | ").slice(0, 300));
} catch (e) {
  step("脚本异常", false, String(e).slice(0, 400));
  await page.screenshot({ path: `${OUT}/v5121-error.png` });
} finally {
  await browser.close();
}
