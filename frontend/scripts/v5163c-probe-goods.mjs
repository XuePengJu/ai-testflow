/**
 * V5.16.3c 探测：商品分类 / 商品 列表页 + 添加表单的元素锚点。
 * 只读取不写入，输出 name/id/类型/标题/必填/当前值/下拉选项/按钮文案。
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

const DUMP = () =>
  page.evaluate(() => {
    const textOf = (n) => (n.innerText || n.textContent || "").trim().split("\n")[0].slice(0, 40);
    const hasCn = (s) => /[一-龥]/.test(s);
    function findLabel(el) {
      let cur = el;
      for (let i = 0; i < 4; i++) {
        let sib = cur.previousElementSibling;
        while (sib) {
          const t = textOf(sib);
          if (t && hasCn(t)) return t;
          sib = sib.previousElementSibling;
        }
        cur = cur.parentElement;
        if (!cur || cur.tagName === "FORM" || cur.tagName === "BODY") break;
      }
      return "";
    }
    const fields = [];
    document.querySelectorAll("input, select, textarea").forEach((el) => {
      const st = getComputedStyle(el);
      if (st.display === "none" || st.visibility === "hidden" || el.offsetParent === null) return;
      if (el.type === "hidden") return;
      const name = el.getAttribute("name") || "";
      const id = el.id || "";
      let value = "";
      if (el.tagName === "SELECT") {
        const sel = el.options[el.selectedIndex];
        value = sel ? sel.innerText.trim() : "";
      } else value = el.value || "";
      const label = findLabel(el);
      const options =
        el.tagName === "SELECT"
          ? [...el.querySelectorAll("option")]
              .map((o) => `${o.innerText.trim()}(v=${o.value})`)
              .slice(0, 15)
          : [];
      fields.push({
        tag: el.tagName.toLowerCase(),
        type: el.type || "",
        name,
        id,
        label,
        required: /\*/.test(label),
        value,
        placeholder: el.getAttribute("placeholder") || "",
        classes: (el.className || "").slice(0, 40),
        options,
      });
    });
    const buttons = [...document.querySelectorAll("button, a.btn")]
      .map((b) => textOf(b))
      .filter((t) => t && hasCn(t));
    return { url: location.pathname, title: document.title, fields, buttons };
  });

async function probe(route, tag) {
  await page.goto(BASE + route, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const info = await DUMP();
  await page.screenshot({ path: `${OUT}/${tag}.png`, fullPage: true });
  log(`\n===== ${route} (${tag}) title="${info.title}" =====`);
  if (location_login(info)) return info;
  log("按钮:", JSON.stringify([...new Set(info.buttons)]));
  for (const f of info.fields) {
    let line = `  ${f.tag}${f.type ? "[" + f.type + "]" : ""} name=${f.name || "-"} id=${f.id || "-"} 标题="${f.label}"${f.required ? " ★必填" : ""} 当前值="${f.value}"`;
    if (f.placeholder) line += ` ph="${f.placeholder}"`;
    console.log(line);
    if (f.options.length) console.log("     选项:", f.options.join(" | "));
  }
  return info;
}
function location_login(info) {
  const isLogin = /login/i.test(info.url);
  if (isLogin) log("⚠ 登录态失效，已跳转登录页");
  return isLogin;
}

try {
  await probe("/store-brand", "brand-list");
  await probe("/store-brand/add", "brand-add");
  await probe("/store-unit", "unit-list");
  await probe("/store-unit/add", "unit-add");
} catch (e) {
  console.error("探测异常:", e.message);
} finally {
  await browser.close();
}
