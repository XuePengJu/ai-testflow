/**
 * V5.14 分类树分组管理目检：常显「⋯」菜单（普通分类 + 被测站点）。
 * 流程：admin 登录 → API 造一条临时站点与分类（不动既有数据）→ 用例库验证
 * 分类新建/重命名/删除、站点重命名/删除、删除站点后分类转普通分类、筛选计数正常 → 截图。
 * 运行（frontend/ 目录）：
 *   node scripts/e2e-v514-cat-manage.mjs
 */
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";

const BASE = process.env.AITF_BASE || "http://127.0.0.1:8000";
const OUT = "/tmp/e2e-v514-cat-manage";
const PASSWORD = process.env.AITF_ADMIN_PASSWORD || "Admin@123";
mkdirSync(OUT, { recursive: true });

const step = (name, ok, extra = "") =>
  console.log(`${ok ? "✅" : "❌"} ${name}${extra ? " — " + extra : ""}`);

// ---- 用 API 造临时站点与分类（测试结束清理）----
const loginRes = await fetch(`${BASE}/api/auth/login`, {
  method: "POST",
  headers: { "Content-Type": "application/x-www-form-urlencoded" },
  body: new URLSearchParams({ username: "admin", password: PASSWORD }),
});
const loginJson = await loginRes.json();
const token = loginJson.access_token;
if (!token) throw new Error("登录失败：" + JSON.stringify(loginJson));
const authHeaders = { Authorization: `Bearer ${token}` };

const suffix = Date.now().toString(36).slice(-5);
const siteName = `分类管理测试-${suffix}`;
const rT = await fetch(`${BASE}/api/targets`, {
  method: "POST",
  headers: authHeaders,
  body: (() => {
    const fd = new FormData();
    fd.append("name", siteName);
    fd.append("base_url", `https://cat-manage-${suffix}.example.com/store`);
    return fd;
  })(),
});
const target = await rT.json();
if (!rT.ok || !target.id) throw new Error("建站点失败：" + JSON.stringify(target));

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(String(e)));
let dialogAnswer = null;
const dialogs = [];
page.on("dialog", async (d) => {
  dialogs.push({ type: d.type(), message: d.message() });
  await d.accept(dialogAnswer ?? undefined);
});

try {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForTimeout(1200);

  // 访客 → 退出 → admin 登录
  const logoutBtn = page.locator('button[aria-label="退出登录"]');
  if (await logoutBtn.isVisible().catch(() => false)) {
    await logoutBtn.click();
    await page.locator(".auth-modal").waitFor({ state: "visible", timeout: 8000 });
    await page.locator('.auth-modal input[type="text"], .auth-modal input:not([type="password"])').first().fill("admin");
    await page.locator('.auth-modal input[type="password"]').fill(PASSWORD);
    await page.locator(".auth-btn").click();
    await page.locator(".auth-modal").waitFor({ state: "hidden", timeout: 8000 });
    await page.waitForTimeout(1200);
  }
  step("admin 登录", true);

  await page.locator('button[aria-label^="用例库"]').click();
  await page.waitForTimeout(1500);
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForTimeout(1200);

  // ---- 站点行：常显「⋯」菜单 + 自定义名称优先 ----
  const siteRow = page.locator(`[data-testid="cat-site-${target.id}"]`);
  await siteRow.waitFor({ state: "visible", timeout: 8000 });
  const siteText = await siteRow.innerText();
  step("站点行显示自定义名称", siteText.includes(siteName), siteText.replace(/\n/g, " "));
  const siteMenuBtn = page.locator(`[data-testid="cat-site-menu-${target.id}"]`);
  const opacity = await siteMenuBtn.evaluate((el) => getComputedStyle(el).opacity);
  step("站点「⋯」按钮常显（不依赖 hover）", (await siteMenuBtn.isVisible()) && opacity === "1", `opacity=${opacity}`);
  await page.screenshot({ path: `${OUT}/01-站点行常显菜单.png` });

  // 打开站点菜单
  await siteMenuBtn.click();
  const menuVisible = await page.locator(`[data-testid="cat-site-rm-${target.id}"]`).isVisible();
  step("站点菜单展开（新建/重命名/删除）", menuVisible);
  await page.screenshot({ path: `${OUT}/02-站点菜单展开.png` });

  // 站点下新建一级分类
  dialogAnswer = `站点分类-${suffix}`;
  await page.locator(`[data-testid="cat-site-add-${target.id}"]`).click();
  await page.waitForTimeout(900);
  const catRow = page.locator(".cat-row", { hasText: `站点分类-${suffix}` }).first();
  step("站点下新建分类成功", await catRow.isVisible().catch(() => false));
  await page.screenshot({ path: `${OUT}/03-站点下新建分类.png` });

  // 站点重命名
  await siteMenuBtn.click();
  await page.locator(`[data-testid="cat-site-rename-btn-${target.id}"]`).click();
  const siteInput = page.locator(`[data-testid="cat-site-rename-${target.id}"]`);
  await siteInput.waitFor({ state: "visible", timeout: 5000 });
  await page.screenshot({ path: `${OUT}/04-站点行内重命名.png` });
  const newSiteName = `已改名站点-${suffix}`;
  await siteInput.fill(newSiteName);
  await siteInput.press("Enter");
  await page.waitForTimeout(900);
  const renamedText = await page.locator(`[data-testid="cat-site-${target.id}"]`).innerText();
  step("站点重命名生效", renamedText.includes(newSiteName), renamedText.replace(/\n/g, " "));
  await page.screenshot({ path: `${OUT}/05-站点重命名后.png` });

  // ---- 普通分类行：常显「⋯」菜单 ----
  const catId = await catRow.getAttribute("data-cat-id");
  const catMenuBtn = page.locator(`[data-testid="cat-menu-${catId}"]`);
  const catOpacity = await catMenuBtn.evaluate((el) => getComputedStyle(el).opacity);
  step("分类行「⋯」按钮常显", (await catMenuBtn.isVisible()) && catOpacity === "1", `opacity=${catOpacity}`);
  await catMenuBtn.click();
  await page.screenshot({ path: `${OUT}/06-分类菜单展开.png` });
  step("分类菜单项齐全（新建/重命名/删除）",
    (await page.locator(`[data-testid="cat-add-${catId}"]`).isVisible()) &&
    (await page.locator(`[data-testid="cat-rename-btn-${catId}"]`).isVisible()) &&
    (await page.locator(`[data-testid="cat-rm-${catId}"]`).isVisible()));

  // 分类重命名
  await page.locator(`[data-testid="cat-rename-btn-${catId}"]`).click();
  const catInput = page.locator(`[data-testid="cat-rename-${catId}"]`);
  await catInput.waitFor({ state: "visible", timeout: 5000 });
  await catInput.fill(`改名分类-${suffix}`);
  await catInput.press("Enter");
  await page.waitForTimeout(800);
  const catText = await page.locator(`.cat-row[data-cat-id="${catId}"]`).innerText();
  step("分类重命名生效", catText.includes(`改名分类-${suffix}`), catText.replace(/\n/g, " "));

  // 顶级分类新建
  await page.locator('[data-testid="cat-new-btn"]').click();
  const newInput = page.locator('[data-testid="cat-new-input"]');
  await newInput.waitFor({ state: "visible", timeout: 5000 });
  await newInput.fill(`顶级分类-${suffix}`);
  await newInput.press("Enter");
  await page.waitForTimeout(800);
  const topRow = page.locator(".cat-row", { hasText: `顶级分类-${suffix}` }).first();
  step("顶级分类新建成功", await topRow.isVisible().catch(() => false));
  await page.screenshot({ path: `${OUT}/07-分类改名与新建.png` });

  // 顶级分类删除（确认弹窗 + 消失）
  const topId = await topRow.getAttribute("data-cat-id");
  await page.locator(`[data-testid="cat-menu-${topId}"]`).click();
  await page.locator(`[data-testid="cat-rm-${topId}"]`).click();
  await page.waitForTimeout(900);
  step("顶级分类删除成功", !(await page.locator(`.cat-row[data-cat-id="${topId}"]`).isVisible().catch(() => false)),
    dialogs.at(-1)?.message?.slice(0, 40));
  await page.screenshot({ path: `${OUT}/08-分类删除后.png` });

  // 筛选计数：点击站点行 → 高亮；点全部恢复
  await page.locator(`[data-testid="cat-site-${target.id}"]`).click();
  await page.waitForTimeout(500);
  const siteOn = await page.locator(`[data-testid="cat-site-${target.id}"]`).evaluate((el) => el.classList.contains("on"));
  step("点击站点行筛选高亮", siteOn);
  await page.locator('[data-testid="cat-all"]').click();
  await page.waitForTimeout(400);
  step("点击「全部」恢复筛选",
    await page.locator('[data-testid="cat-all"]').evaluate((el) => el.classList.contains("on")));
  step("全部 / 未分类 计数可见",
    /^\s*全部\s*\d+/.test((await page.locator('[data-testid="cat-all"]').innerText())) &&
    /^\s*未分类\s*\d+/.test((await page.locator('[data-testid="cat-none"]').innerText())));

  // 删除站点：确认文案含影响范围；删除后站点消失、分类转普通分类并保留
  dialogs.length = 0;
  await page.locator(`[data-testid="cat-site-menu-${target.id}"]`).click();
  await page.screenshot({ path: `${OUT}/09-删除站点菜单.png` });
  await page.locator(`[data-testid="cat-site-rm-${target.id}"]`).click();
  await page.waitForTimeout(1200);
  const delSiteMsg = dialogs.find((d) => d.message.includes("删除被测站点"))?.message || "";
  step("删除站点确认文案说明影响范围", delSiteMsg.includes("普通分类") && delSiteMsg.includes("历史任务"), delSiteMsg.replace(/\n/g, " "));
  step("站点已删除", !(await page.locator(`[data-testid="cat-site-${target.id}"]`).isVisible().catch(() => false)));
  const orphanText = await page.locator(".cat-row", { hasText: `改名分类-${suffix}` }).first().innerText().catch(() => "");
  step("原站点下分类转为普通分类保留", orphanText.includes(`改名分类-${suffix}`), orphanText.replace(/\n/g, " "));
  await page.screenshot({ path: `${OUT}/10-删除站点后分类保留.png` });

  // 清理：删除测试分类
  const orphanId = await page.locator(".cat-row", { hasText: `改名分类-${suffix}` }).first().getAttribute("data-cat-id");
  if (orphanId) {
    await page.locator(`[data-testid="cat-menu-${orphanId}"]`).click();
    await page.locator(`[data-testid="cat-rm-${orphanId}"]`).click();
    await page.waitForTimeout(800);
  }

  step("无 pageerror", errors.length === 0, errors.join(" | ").slice(0, 300));
} catch (e) {
  step("脚本异常", false, String(e).slice(0, 500));
  await page.screenshot({ path: `${OUT}/error.png` }).catch(() => {});
} finally {
  // 兜底清理临时站点
  await fetch(`${BASE}/api/targets/${target.id}`, { method: "DELETE", headers: authHeaders }).catch(() => {});
  await browser.close();
}
