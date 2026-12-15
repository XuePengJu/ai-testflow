/**
 * V5.16.3 探路：DBERP 基础数据（供应商/物流公司）页面结构侦查。
 * 用探索留下的 admin-test 登录态，逐个打开页面，dump URL/按钮/表单字段 + 截图。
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

async function dumpPage(name) {
  await page.waitForTimeout(2500);
  const url = page.url();
  const title = await page.title();
  const els = await page.evaluate(() => {
    const vis = (el) => ((el && el.innerText) || "").replace(/\s+/g, " ").trim();
    const clean = (s) => (s || "").replace(/[*＊:：]+\s*$/, "").trim();
    const cut = (t) => (t || "").split("*")[0].split("＊")[0].split("（")[0].split("(")[0].trim();
    const cap = (el) => {
      let n = el.parentElement;
      for (let i = 0; i < 4 && n; i++) {
        for (let s = n.previousElementSibling; s; s = s.previousElementSibling) {
          const t = cut(vis(s));
          if (t && t.length <= 12) return t;
        }
        const own = cut(vis(n));
        if (own && own.length <= 12 && n.children.length <= 3) return own;
        n = n.parentElement;
      }
      return "";
    };
    const out = [];
    document.querySelectorAll("input, textarea, select").forEach((el) => {
      const t = (el.type || "").toLowerCase();
      if (["hidden", "submit", "button", "file"].includes(t)) return;
      out.push({ kind: el.tagName.toLowerCase() + (t ? `[${t}]` : ""), label: cap(el) || el.getAttribute("placeholder") || el.name || "",
                 ph: el.getAttribute("placeholder") || "", visible: !!el.offsetParent });
    });
    document.querySelectorAll("button, a.btn, .btn").forEach((el) => {
      const t = vis(el);
      if (t && t.length <= 20 && el.offsetParent) out.push({ kind: "btn", label: t });
    });
    return out;
  });
  console.log(`\n===== ${name} =====\nURL: ${url}\n标题: ${title}`);
  els.forEach((e, i) => console.log(`[${i}] ${e.kind} ${e.label}${e.ph ? ` (placeholder=${e.ph})` : ""}`));
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });
  return { url, title, els };
}

try {
  await page.goto(BASE + "/home", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(4000);
  console.log("登录态用户:", await page.locator("text=admin-test").first().isVisible().catch(() => false));

  // 供应商（SPA 直接路由，侧栏菜单折叠时链接隐藏）
  await page.goto(BASE + "/supplier", { waitUntil: "domcontentloaded" });
  const s = await dumpPage("1-supplier-list");
  console.log("供应商页 dump 元素数:", s.els.length);

  // 物流公司：先试常见路由，不行再从页面上找链接
  await page.goto(BASE + "/logistics", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  if (!(await page.locator("text=物流公司").first().isVisible().catch(() => false))) {
    console.log("试 /logistics-company …");
    await page.goto(BASE + "/logistics-company", { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
  }
  await dumpPage("2-logistics-list");
} catch (e) {
  console.error("探路异常:", e.message);
  await page.screenshot({ path: `${OUT}/err-explore.png` }).catch(() => {});
} finally {
  await browser.close();
}
