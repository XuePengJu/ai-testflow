/**
 * V5.16.3d 补齐商品基础数据：商品分类 → 品牌 → 计量单位 → 商品。
 * 依赖：商品添加表单必填 商品名称/条形码/商品分类/建议售价/品牌/基础单位。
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

async function save(name, checkText) {
  await page.locator('button:has-text("保存")').first().click();
  await page.waitForTimeout(2500);
  const url = page.url();
  await page.screenshot({ path: `${OUT}/${name}-saved.png`, fullPage: true });
  const ok = !url.includes("/add");
  log(`${name} 保存后 URL=${url} ${ok ? "✅" : "❌仍在表单页"}`);
  if (ok && checkText) {
    const found = await page
      .locator(`text=${checkText}`)
      .first()
      .isVisible()
      .catch(() => false);
    log(`  列表含「${checkText}」: ${found ? "✅" : "❌"}`);
  }
  return ok;
}

async function selectOpts(name) {
  return page.evaluate((n) => {
    const s = document.querySelector(`select[name="${n}"]`);
    return s ? [...s.querySelectorAll("option")].map((o) => o.innerText.trim()) : [];
  }, name);
}

try {
  // ===== 0. 先看计量单位现状 =====
  await page.goto(BASE + "/store-unit", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  const unitBody = await page.locator("body").innerText();
  const unitRows = await page.locator("tbody tr").count();
  log(`计量单位现状: tbody 行数=${unitRows}`);
  const needUnits = ["个", "包", "盒", "台"].filter((u) => !unitBody.includes(u));
  log("待添加单位:", needUnits.join(",") || "(已存在，跳过)");

  // 幂等：列表页已含同名则跳过
  async function existsOn(route, text) {
    await page.goto(BASE + route, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2200);
    const t = await page.locator("body").innerText();
    return t.includes(text);
  }

  // ===== 1. 商品分类 ×2 =====
  const cats = [
    ["C-0795-1", "电子元器件", "1"],
    ["C-0795-2", "办公用品", "2"],
  ];
  for (const [code, name, sort] of cats) {
    if (await existsOn("/store-goods-category", name)) {
      log(`分类「${name}」已存在，跳过`);
      continue;
    }
    await page.goto(BASE + "/store-goods-category/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2200);
    await page.locator('input[name="goodsCategoryCode"]').fill(code);
    await page.locator('input[name="goodsCategoryName"]').fill(name);
    await page.locator('input[name="goodsCategorySort"]').fill(sort);
    await save(`gcat-${code}`, name);
  }

  // ===== 2. 品牌 ×2 =====
  const brands = [
    ["B-9412-1", "华信电子", "1"],
    ["B-9412-2", "办公优选", "2"],
  ];
  for (const [code, name, sort] of brands) {
    if (await existsOn("/store-brand", name)) {
      log(`品牌「${name}」已存在，跳过`);
      continue;
    }
    await page.goto(BASE + "/store-brand/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2200);
    await page.locator('input[name="brandCode"]').fill(code);
    await page.locator('input[name="brandName"]').fill(name);
    await page.locator('input[name="brandSort"]').fill(sort);
    await save(`brand-${code}`, name);
  }

  // ===== 3. 计量单位（缺啥补啥）=====
  for (const u of needUnits) {
    if (unitBody.includes(u)) {
      log(`单位「${u}」已存在，跳过`);
      continue;
    }
    await page.goto(BASE + "/store-unit/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2200);
    await page.locator('input[name="unitName"]').fill(u);
    await page.locator('input[name="unitSort"]').fill(String(1 + ["个", "包", "盒", "台"].indexOf(u)));
    await save(`unit-${encodeURIComponent(u)}`, u);
  }

  // ===== 4. 商品 ×4 =====
  const goods = [
    { name: "贴片电阻 100Ω", num: "G-0269-1", bc: "6901234500011", cat: "电子元器件", price: "0.05", brand: "华信电子", unit: "个", spec: "0603 1%", stock: "5000", sort: "1" },
    { name: "电解电容 470uF", num: "G-0269-2", bc: "6901234500028", cat: "电子元器件", price: "1.20", brand: "华信电子", unit: "个", spec: "16V 铝电解", stock: "2000", sort: "2" },
    { name: "A4 复印纸 500张", num: "G-0269-3", bc: "6901234500035", cat: "办公用品", price: "25.00", brand: "办公优选", unit: "包", spec: "70g A4", stock: "500", sort: "3" },
    { name: "中性笔 0.5mm 黑", num: "G-0269-4", bc: "6901234500042", cat: "办公用品", price: "2.50", brand: "办公优选", unit: "盒", spec: "12支/盒", stock: "800", sort: "4" },
  ];
  for (const g of goods) {
    await page.goto(BASE + "/store-goods/add", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2600);
    await page.locator('input[name="goodsName"]').fill(g.name);
    await page.locator('input[name="goodsNumber"]').fill(g.num);
    await page.locator('input[name="goodsBarcode"]').fill(g.bc);
    // ★ goodsStock 是 readonly（库存由入库单产生），不可 fill
    await page.locator('select[name="goodsCategoryId"]').selectOption({ label: g.cat });
    await page.locator('input[name="goodsRecommendPrice"]').fill(g.price);
    await page.locator('select[name="brandId"]').selectOption({ label: g.brand });
    await page.locator('select[name="unitId"]').selectOption({ label: g.unit });
    await page.locator('input[name="goodsSpec"]').fill(g.spec);
    await page.locator('input[name="goodsSort"]').fill(g.sort);
    await save(`goods-${g.num}`, g.name);
  }

  // ===== 5. 核对：商品列表 + 采购订单页下拉 =====
  await page.goto(BASE + "/store-goods", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const listText = await page.locator("body").innerText();
  for (const g of goods) log(`  列表含「${g.name}」: ${listText.includes(g.name) ? "✅" : "❌"}`);
  await page.screenshot({ path: `${OUT}/final-goods-list.png`, fullPage: true });

  await page.goto(BASE + "/purchase-order/add", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  log("采购订单页 supplierId 选项:", JSON.stringify(await selectOpts("supplierId")));
  log("采购订单页 logisticsId 选项:", JSON.stringify(await selectOpts("logisticsId")));
  await page.screenshot({ path: `${OUT}/final-po-add.png`, fullPage: true });
} catch (e) {
  console.error("异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-goods.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}
