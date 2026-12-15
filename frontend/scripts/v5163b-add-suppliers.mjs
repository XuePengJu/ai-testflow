/**
 * V5.16.3b 补添加：供应商分类（按 name 填）→ 供应商。
 * 物流公司已在 v5163 添加成功（顺丰/京东/中通），不重复。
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
  await page.locator('button:has-text("保存")').first().click();
  await page.waitForTimeout(2500);
  const url = page.url();
  await page.screenshot({ path: `${OUT}/${name}-after-save.png`, fullPage: true });
  const ok = !url.includes("/add");
  log(`${name} 提交后 URL: ${url} ${ok ? "✅" : "⚠仍在表单页"}`);
  if (ok && checkText) {
    const found = await page.locator(`text=${checkText}`).first().isVisible().catch(() => false);
    log(`${name} 「${checkText}」可见: ${found ? "✅" : "❌"}`);
  }
  return ok;
}

try {
  // ===== 1. 供应商分类 ×2（编码+名称+排序，按 name 填）=====
  const cats = [["SC-9008-1", "电子元器件", "1"], ["SC-9008-2", "办公用品", "2"]];
  for (const [code, name, sort] of cats) {
    await page.goto(BASE + "/supplier-category/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    await page.locator('input[name="supplierCategoryCode"]').fill(code);
    await page.locator('input[name="supplierCategoryName"]').fill(name);
    await page.locator('input[name="supplierCategorySort"]').fill(sort);
    await saveAndVerify(`cat-${code}`, name);
  }

  // ===== 2. 供应商 ×3 =====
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
    await page.locator('select[name="show_address_area"]').selectOption({ label: s.area })
      .catch((e) => log(`⚠ 地区「${s.area}」选择失败: ${e.message.split("\n")[0]}`));
    await page.locator('textarea[name="supplierAddress"]').fill(s.addr);
    await saveAndVerify(`sup-${s.code}`, s.name);
  }

  // ===== 3. 核对列表 + 采购订单下拉 =====
  await page.goto(BASE + "/supplier", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const supList = await page.locator("tbody").first().innerText().catch(() => "");
  log("供应商列表核对:", ["深圳华信电子", "东莞精密五金", "郑州办公耗材"].map((n) => `${n}=${supList.includes(n) ? "✅" : "❌"}`).join(" "));
  await page.screenshot({ path: `${OUT}/final-supplier-list.png`, fullPage: true });

  await page.goto(BASE + "/purchase-order/add", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  const opts = await page.evaluate(() => {
    const get = (n) => { const s = document.querySelector(`select[name=${n}]`); return s ? [...s.querySelectorAll("option")].map((o) => o.innerText.trim()).filter(Boolean) : []; };
    return { supplierId: get("supplierId"), logisticsId: get("logisticsId") };
  });
  log("采购订单页下拉现状:", JSON.stringify(opts));
} catch (e) {
  console.error("补添加异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-add-b.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}
