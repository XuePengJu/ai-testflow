/**
 * V5.13 QA 回归：分类树并入站点节点（方案 A+C）。
 * 只验证不改源码。产物：/tmp/e2e-v513/ 下 1~7 号截图。
 * 运行：
 *   cd frontend && env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy \
 *   NODE_PATH="$HOME/.workbuddy/binaries/node/workspace/node_modules" \
 *   node scripts/e2e-v513-qa.mjs
 */
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const BASE = "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-v513";
mkdirSync(OUT, { recursive: true });

const results = [];
const step = (name, ok, extra = "") => {
  results.push({ name, ok, extra });
  console.log(`${ok ? "✅" : "❌"} ${name}${extra ? " — " + extra : ""}`);
};
const note = (msg) => console.log(`ℹ️ ${msg}`);

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const pageErrors = [];
const consoleErrors = [];
page.on("pageerror", (e) => pageErrors.push(String(e)));
page.on("console", (m) => {
  if (m.type() === "error") consoleErrors.push(m.text());
});

/** 弹窗（prompt/confirm）统一应答：按 flag 决定 prompt 返回值 */
let promptReply = null;
const dialogHandler = async (d) => {
  if (d.type() === "prompt") await d.accept(promptReply ?? "");
  else await d.accept();
};
page.on("dialog", dialogHandler);

async function login(user, pass) {
  await page.locator('button[aria-label="退出登录"]').click();
  await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 8000 });
  await page
    .locator('.auth-modal input[type="text"], .auth-modal input:not([type="password"])')
    .first()
    .fill(user);
  await page.locator('.auth-modal input[type="password"]').fill(pass);
  await page.locator(".auth-btn").click();
  await page.locator(".auth-modal").waitFor({ state: "hidden", timeout: 8000 });
  await page.waitForTimeout(1500);
}

try {
  // ---------- 0. admin 登录 → 用例库 ----------
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  await login("admin", "Admin@123");
  step("0-admin 登录", true);

  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForTimeout(1500);

  // ---------- 1. 树结构 ----------
  const catAll = page.locator('[data-testid="cat-all"]');
  const catNone = page.locator('[data-testid="cat-none"]');
  const basicOk =
    (await catAll.isVisible().catch(() => false)) &&
    (await catNone.isVisible().catch(() => false));
  step("1a-cat-all / cat-none 存在", basicOk);

  const siteRows = page.locator('[data-testid^="cat-site-"]');
  const siteN = await siteRows.count();
  if (siteN === 0) {
    step("1b-站点节点渲染", false, "无 cat-site-* 行（targets 为空？）");
  } else {
    const siteRow = siteRows.first();
    const siteText = (await siteRow.innerText()).replace(/\s+/g, " ").trim();
    const noProto = !siteText.includes("://");
    step("1b-站点节点渲染且剥协议头", noProto, `文本="${siteText}"`);

    const cntText = (await siteRow.locator(".cat-count").innerText()).trim();
    step("1c-站点计数=5", cntText === "5", `计数显示="${cntText}"（期望 5）`);
  }

  const siteBlockN = await page.locator(".cl-site-block").count();
  step("1d-旧「被测站点」区块已删（无 cl-site-block）", siteBlockN === 0, `残留 ${siteBlockN} 个`);

  await page.screenshot({ path: `${OUT}/1-tree.png`, fullPage: true });

  // ---------- 2. 站点筛选 ----------
  if (siteN > 0) {
    const siteRow = siteRows.first();
    const tid = ((await siteRow.getAttribute("data-testid")) || "").replace("cat-site-", "");
    const expectCnt = parseInt((await siteRow.locator(".cat-count").innerText()).trim(), 10);

    await siteRow.click();
    await page.waitForTimeout(800);
    const rows = page.locator('[data-testid^="case-row-"]');
    const rowN = await rows.count();
    let allBadged = rowN > 0;
    for (let i = 0; i < rowN; i++) {
      if ((await rows.nth(i).locator(".cl-target-badge").count()) === 0) allBadged = false;
    }
    step(
      "2a-点站点→筛选行全带 cl-target-badge",
      allBadged,
      `行数=${rowN}，站点计数=${expectCnt}（tid=${tid.slice(0, 8)}…）`,
    );
    if (rowN !== expectCnt)
      note(`筛选后行数(${rowN}) 与站点计数(${expectCnt}) 不一致——若为用例集聚合（groupByChain）合并所致属预期，请人工确认`);
    await page.screenshot({ path: `${OUT}/2-filtered.png`, fullPage: true });

    const on = await siteRow.evaluate((el) => el.classList.contains("on"));
    step("2b-站点行高亮", on);

    await siteRow.click();
    await page.waitForTimeout(800);
    const rowsAfter = await page.locator('[data-testid^="case-row-"]').count();
    const off = await siteRow.evaluate((el) => !el.classList.contains("on"));
    step("2c-再点取消筛选恢复全部", off && rowsAfter > rowN, `恢复后行数=${rowsAfter}`);
    await page.screenshot({ path: `${OUT}/3-cleared.png`, fullPage: true });
  }

  // ---------- 3. 站点下建一级分类 + 删除还原 ----------
  if (siteN > 0) {
    const siteRow = siteRows.first();
    const addBtn = siteRow.locator("button.cat-add");
    promptReply = "冒烟测试分类";
    await siteRow.hover();
    await addBtn.click();
    promptReply = null;
    await page.waitForTimeout(1500);

    const newRow = page.locator('.cat-row', { has: page.locator('.cat-name:text("冒烟测试分类")') }).first();
    const created = await newRow.isVisible().catch(() => false);
    if (created) {
      // 新节点应位于站点行下方（DOM 顺序 + 纵向位置）
      const below = await page.evaluate(() => {
        const site = document.querySelector('[data-testid^="cat-site-"]');
        const rows = [...document.querySelectorAll(".cat-row")];
        const nr = rows.find((r) => r.querySelector(".cat-name")?.textContent === "冒烟测试分类");
        if (!site || !nr) return false;
        return rows.indexOf(nr) === rows.indexOf(site) + 1;
      });
      step("3a-站点下建分类成功且位于站点行正下方", below);
      await page.screenshot({ path: `${OUT}/4-created.png`, fullPage: true });

      // 删除还原：行内 🗑 → confirm 接受
      await newRow.hover();
      await newRow.locator("button.cat-rm").click();
      await page.waitForTimeout(1500);
      const gone = !(await newRow.isVisible().catch(() => false));
      step("3b-删除该分类还原数据", gone);
    } else {
      step("3a-站点下建分类成功", false, "未看到「冒烟测试分类」节点（prompt 可能未被应答或创建失败）");
      await page.screenshot({ path: `${OUT}/4-created.png`, fullPage: true });
    }
  }

  // ---------- 4. 归类菜单 ----------
  const menuBtn = page.locator('[data-testid^="cat-menu-"]').first();
  if (await menuBtn.isVisible().catch(() => false)) {
    const row = menuBtn.locator("xpath=ancestor::tr[1]");
    await row.hover();
    await menuBtn.click();
    await page.waitForTimeout(600);
    const menu = page.locator('[data-testid^="cat-move-"]').first();
    const menuOpen = await menu.isVisible().catch(() => false);
    if (menuOpen) {
      const menuText = await menu.innerText();
      const hasSiteGroup = siteN > 0 ? /erp\.agentest\.vip/.test(menuText) : true;
      const hasNone = menuText.includes("未分类");
      step("4a-归类菜单含站点分组+未分类", hasSiteGroup && hasNone);
      await page.screenshot({ path: `${OUT}/5-catmenu.png`, fullPage: true });
      // Round 2：Esc 关闭
      await page.keyboard.press("Escape");
      await page.waitForTimeout(400);
      const closedEsc = !(await menu.isVisible().catch(() => false));
      step("4b1-Esc 关闭归类菜单", closedEsc);
      // 重新打开 → 点外关闭
      await menuBtn.click();
      await page.waitForTimeout(400);
      const reopened = await menu.isVisible().catch(() => false);
      await page.locator(".cl-title").click();
      await page.waitForTimeout(400);
      const closed = !(await menu.isVisible().catch(() => false));
      step("4b2-点外关闭归类菜单", reopened && closed);
    } else {
      step("4a-归类菜单打开", false);
    }
  } else {
    note("列表无任务行，归类菜单 SKIPPED");
    console.log("⏭️ SKIPPED 4-归类菜单：无任务行");
  }

  // ---------- 5. 会话侧栏回归（本次未改，应原样保留） ----------
  await page.locator('.rail-btn:has-text("AI 会话")').click();
  await page.waitForTimeout(1500);
  const badge = page.locator(".conv-site-badge").first();
  const badgeVisible = await badge.isVisible().catch(() => false);
  if (badgeVisible) {
    const badgeText = (await badge.innerText()).trim();
    step("5a-会话行 conv-site-badge 剥协议头", badgeText === "erp.agentest.vip", `文本="${badgeText}"`);
    const orphanDot = await page.evaluate(() =>
      [...document.querySelectorAll(".h-meta *")].some(
        (el) => el.children.length === 0 && el.textContent.trim() === "·",
      ),
    );
    step("5b-行尾无孤立「·」", !orphanDot);
  } else {
    step("5a-会话行 conv-site-badge 存在", false, "侧栏未见徽章（可能无会话数据）");
  }
  await page.screenshot({ path: `${OUT}/6-sidebar.png`, fullPage: true });

  // ---------- 6. 登出回归（hook 崩溃点） ----------
  const errBefore = pageErrors.length;
  const t0 = Date.now();
  await page.locator('button[aria-label="退出登录"]').click();
  await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 3000 }).catch(() => {});
  const modalIn3s = await page.locator(".auth-modal").isVisible().catch(() => false);
  const dt = Date.now() - t0;
  step(
    "6a-登出→auth-modal 3s 内出现",
    modalIn3s && dt <= 3000,
    `耗时 ${dt}ms`,
  );
  await page.screenshot({ path: `${OUT}/7-logout.png`, fullPage: true });

  // test/test1234 登录 → 侧栏正常 → 再登出不崩
  await page
    .locator('.auth-modal input[type="text"], .auth-modal input:not([type="password"])')
    .first()
    .fill("test");
  await page.locator('.auth-modal input[type="password"]').fill("test1234");
  await page.locator(".auth-btn").click();
  await page.locator(".auth-modal").waitFor({ state: "hidden", timeout: 8000 });
  await page.waitForTimeout(1200);
  const railOk = (await page.locator(".rail-btn").count()) > 0;
  step("6b-test 登录后侧栏正常", railOk);
  await page.locator('button[aria-label="退出登录"]').click();
  await page.waitForTimeout(1000);
  const modal2 = await page.locator(".auth-modal").isVisible().catch(() => false);
  step("6c-test 再登出不崩（modal 再次出现）", modal2);

  // ---------- 7. console 巡检 ----------
  step("7a-全程无 pageerror", pageErrors.length === 0, pageErrors.join(" | ").slice(0, 400));
  if (consoleErrors.length) {
    note(`console error ${consoleErrors.length} 条：\n` + consoleErrors.slice(0, 10).map((s) => "  · " + s.slice(0, 200)).join("\n"));
  } else {
    note("console error 0 条");
  }
} catch (e) {
  step("脚本异常", false, String(e).slice(0, 400));
  await page.screenshot({ path: `${OUT}/error.png`, fullPage: true });
} finally {
  await browser.close();
}

const fail = results.filter((r) => !r.ok).length;
console.log(`\n===== 汇总：${results.length - fail}/${results.length} PASS，${fail} FAIL =====`);
process.exit(fail > 0 ? 1 : 0);
