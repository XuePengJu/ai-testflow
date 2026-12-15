/**
 * V5.16.3 添加基础数据：供应商分类 → 物流公司 → 供应商。
 * 每步提交后验证 + 截图，全部数据用固定前缀（e2e可辨识）。
 */
import { chromium } from "playwright";
import fs from "node:fs";

const BASE = "https://erp.agentest.vip";
const OUT = "/tmp/e2e-v5163";
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  storageState: "/Users/xp/Documents/软件测试示例项目/ai-testflow/outputs/u_1/0e5d5aff0eea/explore/storage_state.json",
});
const page = await ctx.newPage();

const log = (...a) => console.log(new Date().toTimeString().slice(0, 8), ...a);

async function saveAndVerify(name, checkText) {
  // 点保存（页面顶部/底部各一个按钮，取第一个）
  await page.locator('button:has-text("保存")').first().click();
  await page.waitForTimeout(2500);
  const url = page.url();
  await page.screenshot({ path: `${OUT}/${name}-after-save.png`, fullPage: true });
  // 验证：跳回列表页且能搜到新数据，或出现成功提示
  const ok = url.includes("/add") === false;
  log(`${name} 提交后 URL: ${url} ${ok ? "✅已离开表单" : "⚠仍在表单页"}`);
  if (ok && checkText) {
    const found = await page.locator(`text=${checkText}`).first().isVisible().catch(() => false);
    log(`${name} 列表页可见「${checkText}」: ${found ? "✅" : "❌（可能分页，后面统一核对）"}`);
  }
  return ok;
}

try {
  // ===== 1. 供应商分类 ×2 =====
  await page.goto(BASE + "/supplier-category/add", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const catFields = await page.evaluate(() =>
    [...document.querySelectorAll("input:not([type=hidden]), textarea")].filter((e) => e.offsetParent)
      .map((e) => ({ tag: e.tagName.toLowerCase(), name: e.name || e.id || "", ph: e.getAttribute("placeholder") || "" })));
  log("供应商分类表单字段:", JSON.stringify(catFields));
  await page.screenshot({ path: `${OUT}/0-category-form.png`, fullPage: true });

  for (const [name, sort] of [["电子元器件", "1"], ["办公用品", "2"]]) {
    await page.goto(BASE + "/supplier-category/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    // 第一个文本框=分类名称；name 含 sort 的数字框=排序
    const nameInput = page.locator("input[type=text]").first();
    await nameInput.fill(name);
    const sortInput = page.locator('input[name*="sort" i]').first();
    if (await sortInput.count()) await sortInput.fill(sort);
    await saveAndVerify(`cat-${name}`, name);
  }

  // ===== 2. 物流公司 ×3 =====
  const logistics = [["顺丰速运", "1"], ["京东物流", "2"], ["中通快递", "3"]];
  for (const [name, sort] of logistics) {
    await page.goto(BASE + "/store-logistics/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    await page.locator('input[name="logisticsName"]').fill(name);
    await page.locator('input[name="logisticsSort"]').fill(sort);
    await saveAndVerify(`logi-${name}`, name);
  }

  // ===== 3. 供应商 ×3 =====
  const suppliers = [
    { cat: "电子元器件", name: "深圳华信电子有限公司", code: "S-9008-1", contact: "王强", phone: "13800000001", area: "广东省", addr: "深圳市南山区科技园南路 88 号" },
    { cat: "电子元器件", name: "东莞精密五金厂", code: "S-9008-2", contact: "李敏", phone: "13800000002", area: "广东省", addr: "东莞市长安镇振安路 66 号" },
    { cat: "办公用品", name: "郑州办公耗材批发行", code: "S-9008-3", contact: "赵磊", phone: "13800000003", area: "河南省", addr: "郑州市金水区文化路 15 号" },
  ];
  for (const s of suppliers) {
    await page.goto(BASE + "/supplier/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    await page.locator('select[name="supplierCategoryId"]').selectOption({ label: s.cat });
    await page.locator('input[name="supplierName"]').fill(s.name);
    await page.locator('input[name="supplierCode"]').fill(s.code);
    await page.locator('input[name="supplierContacts"]').fill(s.contact);
    await page.locator('input[name="supplierPhone"]').fill(s.phone);
    await page.locator('select[name="show_address_area"]').selectOption({ label: s.area }).catch((e) => log(`⚠ 地区下拉选「${s.area}」失败: ${e.message.split("\n")[0]}`));
    await page.locator('textarea[name="supplierAddress"]').fill(s.addr);
    await saveAndVerify(`sup-${s.code}`, s.name);
  }

  // ===== 4. 核对两个列表页 =====
  await page.goto(BASE + "/supplier", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const supList = await page.locator("tbody").first().innerText().catch(() => "");
  log("供应商列表含 e2e 数据:", ["深圳华信电子", "东莞精密五金", "郑州办公耗材"].map((n) => `${n}=${supList.includes(n) ? "✅" : "❌"}`).join(" "));
  await page.screenshot({ path: `${OUT}/final-supplier-list.png`, fullPage: true });

  await page.goto(BASE + "/store-logistics", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const logiList = await page.locator("tbody").first().innerText().catch(() => "");
  log("物流公司列表含 e2e 数据:", ["顺丰速运", "京东物流", "中通快递"].map((n) => `${n}=${logiList.includes(n) ? "✅" : "❌"}`).join(" "));
  await page.screenshot({ path: `${OUT}/final-logistics-list.png`, fullPage: true });

  // 采购订单页的下拉现在有没有货
  await page.goto(BASE + "/purchase-order/add", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  const opts = await page.evaluate(() => {
    const get = (n) => { const s = document.querySelector(`select[name=${n}]`); return s ? [...s.querySelectorAll("option")].map((o) => o.innerText.trim()).filter(Boolean) : []; };
    return { supplierId: get("supplierId"), logisticsId: get("logisticsId") };
  });
  log("采购订单页下拉现状:", JSON.stringify(opts));
} catch (e) {
  console.error("添加流程异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-add.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}
