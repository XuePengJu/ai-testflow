/**
 * V5.13 目检：分类树并入站点节点（方案 A+C）。
 * 流程：admin 登录 → 用例库 → 截图整页 → 断言 cat-all / cat-none 存在。
 * 站点区依赖后端新字段（GET /api/categories 的 target_id/is_auto、GET /api/targets）：
 * 后端未升级 / 无站点数据时 targets 为空 → 站点行断言打印 SKIPPED，不硬断言。
 * 运行：
 *   env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
 *   NODE_PATH="$HOME/.workbuddy/binaries/node/workspace/node_modules" \
 *   node scripts/e2e-v513-cat-site-tree.mjs
 */
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const BASE = "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-v513";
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

  // 进入用例库
  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForTimeout(1500);

  // 基础断言：分类树挂载（固定项不依赖后端新字段）
  const catAll = page.locator('[data-testid="cat-all"]');
  const catNone = page.locator('[data-testid="cat-none"]');
  const basicOk =
    (await catAll.isVisible().catch(() => false)) &&
    (await catNone.isVisible().catch(() => false));
  step("分类树挂载（cat-all / cat-none）", basicOk);
  await page.screenshot({ path: `${OUT}/1-tree.png`, fullPage: true });

  // 站点区：targets 为空（后端未升级 / 无被测系统）时降级为纯分类树 → SKIPPED
  const siteRows = page.locator('[data-testid^="cat-site-"]');
  const siteN = await siteRows.count();
  if (siteN === 0) {
    console.log("⏭️ SKIPPED 站点行断言：无站点数据（GET /api/targets 为空或后端新字段未生效）");
  } else {
    const first = siteRows.first();
    const tid = ((await first.getAttribute("data-testid")) || "").replace("cat-site-", "");
    step("站点行渲染", await first.isVisible(), `data-testid=cat-site-${tid}`);
    await page.screenshot({ path: `${OUT}/2-site-tree.png`, fullPage: true });

    // 点击站点行 → 高亮（按站点筛选任务）；再点 → 取消回全部
    await first.click();
    await page.waitForTimeout(600);
    const on = await first.evaluate((el) => el.classList.contains("on"));
    step("点站点行 → 高亮（按站点筛选）", on);
    await page.screenshot({ path: `${OUT}/3-site-filter-on.png`, fullPage: true });
    await first.click();
    await page.waitForTimeout(600);
    const off = await first.evaluate((el) => !el.classList.contains("on"));
    step("再点站点行 → 取消筛选", off);
  }

  step("无 pageerror", errors.length === 0, errors.join(" | ").slice(0, 300));
} catch (e) {
  step("脚本异常", false, String(e).slice(0, 400));
  await page.screenshot({ path: `${OUT}/error.png` });
} finally {
  await browser.close();
}
