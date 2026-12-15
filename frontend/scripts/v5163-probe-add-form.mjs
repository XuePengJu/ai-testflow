/**
 * V5.16.3 侦查添加表单：供应商(/supplier) + 物流公司(/store-logistics)。
 * 点「添加」按钮 → dump 弹窗/页面表单字段 + 截图，不动数据。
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

async function dumpForm(name) {
  await page.waitForTimeout(2000);
  const els = await page.evaluate(() => {
    const vis = (el) => ((el && el.innerText) || "").replace(/\s+/g, " ").trim();
    const clean = (s) => (s || "").replace(/[*＊:：]+\s*$/, "").trim();
    const cut = (t) => (t || "").split("*")[0].split("＊")[0].split("（")[0].split("(")[0].trim();
    const cap = (el) => {
      // 弹窗内 label 与 input 同级或前兄弟
      let box = el.closest(".form-group, .form-item, .control-group, td, .row");
      if (box) {
        const l = box.querySelector("label, .control-label");
        if (l) return clean(cut(vis(l)));
      }
      let s = el.previousElementSibling;
      for (let i = 0; i < 3 && s; i++) {
        const t = cut(vis(s));
        if (t && t.length <= 12) return t;
        s = s.previousElementSibling;
      }
      const wrap = el.closest("label");
      if (wrap) return clean(cut(vis(wrap)));
      return el.getAttribute("placeholder") || el.name || "";
    };
    const out = [];
    document.querySelectorAll("input, textarea, select").forEach((el) => {
      const t = (el.type || "").toLowerCase();
      if (["hidden", "submit", "button", "file"].includes(t)) return;
      if (!el.offsetParent) return;
      const opts = el.tagName === "SELECT"
        ? [...el.querySelectorAll("option")].map((o) => o.innerText.trim()).filter(Boolean).slice(0, 10)
        : [];
      out.push({ kind: el.tagName.toLowerCase() + (t ? `[${t}]` : ""), name: el.name || el.id || "", label: cap(el),
                 ph: el.getAttribute("placeholder") || "", required: el.required || !!el.closest(".required, .must"), opts });
    });
    return out;
  });
  console.log(`\n===== ${name} ===== URL: ${page.url()}`);
  els.forEach((e, i) => console.log(`[${i}] ${e.kind} name=${e.name} 标签=${e.label}${e.required ? " ★必填" : ""}${e.ph ? " ph=" + e.ph : ""}${e.opts.length ? " 选项:" + e.opts.join("|") : ""}`));
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
}

try {
  // 1. 供应商添加
  await page.goto(BASE + "/supplier", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3500);
  const addBtn = page.locator('a:has-text("添加供应商"), button:has-text("添加供应商"), a:has-text("添加"), button:has-text("添加")').first();
  console.log("供应商页添加按钮:", await addBtn.innerText().catch(() => "(未找到)"));
  await addBtn.click();
  await dumpForm("1-supplier-add-form");

  // 2. 物流公司添加
  await page.goto(BASE + "/store-logistics", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3500);
  const addBtn2 = page.locator('a:has-text("添加"), button:has-text("添加")').first();
  console.log("物流公司页添加按钮:", await addBtn2.innerText().catch(() => "(未找到)"));
  await addBtn2.click();
  await dumpForm("2-logistics-add-form");
} catch (e) {
  console.error("侦查异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-probe.png`, fullPage: true }).catch(() => {});
} finally {
  await browser.close();
}
