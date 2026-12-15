/**
 * V5.16.3e 探测：采购订单页「点击添加商品」弹窗的商品选择 DOM。
 * 目标：拿到明细行选择的可用定位器（弹窗容器/搜索框/商品行/确定按钮/明细表格字段）。
 */
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = "https://erp.agentest.vip";
const OUT = "/tmp/e2e-v5163";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  storageState:
    "/Users/xp/Documents/软件测试示例项目/ai-testflow/outputs/u_1/0e5d5aff0eea/explore/storage_state.json",
});
const page = await ctx.newPage();
const log = (...a) => console.log(new Date().toTimeString().slice(0, 8), ...a);

try {
  await page.goto(BASE + "/purchase-order/add", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  await page.screenshot({ path: `${OUT}/po-add-before-modal.png`, fullPage: true });

  // 找「添加商品」入口
  const entries = await page.evaluate(() =>
    [...document.querySelectorAll("button, a, span, div")]
      .filter((e) => /添加商品|选择商品/.test(e.innerText || "") && (e.innerText || "").length < 20)
      .map((e) => `${e.tagName}.${(e.className || "").slice(0, 30)} :: ${(e.innerText || "").trim()}`)
  );
  log("添加商品入口候选:", JSON.stringify([...new Set(entries)], null, 1));

  await page.locator('button:has-text("添加商品")').first().click();
  await page.waitForTimeout(3000);
  await page.screenshot({ path: `${OUT}/po-goods-modal.png`, fullPage: true });

  const modal = await page.evaluate(() => {
    const m = document.querySelector(".modal.in, .modal.show, .modal:not([style*='display: none'])");
    if (!m) return { found: false };
    const txt = (e) => (e.innerText || "").trim().replace(/\s+/g, " ").slice(0, 60);
    const rows = [...m.querySelectorAll("tbody tr")].slice(0, 6).map((tr) => ({
      tds: [...tr.querySelectorAll("td")].map((td) => txt(td)),
      inputs: [...tr.querySelectorAll("input")].map((i) => `${i.type}:${i.name || i.className.slice(0, 20)}`),
      btns: [...tr.querySelectorAll("button, a")].map((b) => txt(b)),
    }));
    const inputs = [...m.querySelectorAll("input, select")].map((i) => ({
      tag: i.tagName.toLowerCase(),
      type: i.type || "",
      name: i.getAttribute("name") || "",
      id: i.id || "",
      ph: i.getAttribute("placeholder") || "",
      cls: (i.className || "").slice(0, 30),
    }));
    const btns = [...m.querySelectorAll("button, a.btn")].map((b) => txt(b)).filter(Boolean);
    return { found: true, cls: m.className, id: m.id, title: txt(m.querySelector(".modal-title") || m), rows, inputs, btns: [...new Set(btns)] };
  });
  log("弹窗探测:", JSON.stringify(modal, null, 1));

  // 尝试勾选第一行并确认
  if (modal.found && modal.rows.length) {
    const firstCb = page.locator('.modal input[type="checkbox"]').nth(1);
    await firstCb.check().catch((e) => log("勾选失败:", e.message.split("\n")[0]));
    await page.waitForTimeout(800);
    await page
      .locator('.modal button:has-text("确定"), .modal button:has-text("选择"), .modal button:has-text("提交")')
      .first()
      .click()
      .catch((e) => log("确定点击失败:", e.message.split("\n")[0]));
    await page.waitForTimeout(2500);
    await page.screenshot({ path: `${OUT}/po-after-select.png`, fullPage: true });
    const detail = await page.evaluate(() =>
      [...document.querySelectorAll("input, select")].map((i) => `${i.tagName.toLowerCase()} name=${i.getAttribute("name") || "-"} id=${i.id || "-"} value="${i.value || ""}"`).filter((s) => /goods|price|num|stock|amount/i.test(s))
    );
    log("明细字段:", JSON.stringify(detail, null, 1));
  }
} catch (e) {
  console.error("异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-modal.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}
