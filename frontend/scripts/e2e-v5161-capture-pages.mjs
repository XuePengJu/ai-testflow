/**
 * V5.16.1 探针：为旧探索任务「5」补抓 /purchase-order/add 真实页面结构摘要。
 * 复用探索留下的登录态（storage_state.json），抓 [eN] 元素清单 + select 选项，
 * 按 explore_pages_md 同款格式写入 outputs/u_1/0e5d5aff0eea/explore/pages.md。
 */
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const BASE = "https://erp.agentest.vip";
const TASK_DIR = "/Users/xp/Documents/软件测试示例项目/ai-testflow/outputs/u_1/0e5d5aff0eea";
const STATE = path.join(TASK_DIR, "explore", "storage_state.json");
const TARGET_PATH = "/purchase-order/add";
const OUT_DIR = "/tmp/e2e-v516";

fs.mkdirSync(OUT_DIR, { recursive: true });

const COLLECT_JS = () => {
  const vis = (el) => ((el && el.innerText) || "").replace(/\s+/g, " ").trim();
  const clean = (s) => (s || "").replace(/[*＊:：]+\s*$/, "").trim();
  // DBERP 表单标题：字段包装 div 的前置兄弟 div（必填带 *，付款方式标题后粘提示文案）。
  // 实测 DOM：col-xs-4.form-group > col-sm-12(标题) + col-xs-10(input)；全页 0 个 <label>
  const cutCaption = (t) => {
    t = clean(t || "").split("*")[0].split("＊")[0];
    return t.split("（")[0].split("(")[0].trim();
  };
  const formCaption = (el) => {
    let n = el.parentElement;
    for (let i = 0; i < 4 && n; i++) {
      for (let s = n.previousElementSibling; s; s = s.previousElementSibling) {
        const t = cutCaption(vis(s));
        if (t && t.length <= 12) return t;
      }
      const own = cutCaption(vis(n));
      if (own && own.length <= 12 && n.children.length <= 3) return own;
      n = n.parentElement;
    }
    return "";
  };
  // 真实可见标签探测：DBERP 的 input 与 label 无 for 关联，
  // 沿父链向上找「元素之前最近的 label/.control-label」（前面的才是字段标签，后面的可能是提示文案）
  const precedingLabel = (el) => {
    let box = el.parentElement;
    for (let i = 0; i < 4 && box; i++) {
      let best = null;
      for (const l of box.querySelectorAll("label, .control-label, .field-label")) {
        if (l.contains(el) || !vis(l)) continue;
        // DOCUMENT_POSITION_PRECEDING = l 在 el 之前；取其中最靠近 el 的（文档序最后）
        if (el.compareDocumentPosition(l) & Node.DOCUMENT_POSITION_PRECEDING) {
          if (!best || (best.compareDocumentPosition(l) & Node.DOCUMENT_POSITION_FOLLOWING)) best = l;
        }
      }
      if (best) return clean(vis(best));
      box = box.parentElement;
    }
    return "";
  };
  const visibleLabel = (el) => {
    const aria = el.getAttribute("aria-label");
    if (aria && aria.trim()) return clean(aria);
    if (el.id) {
      const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (vis(l)) return clean(vis(l));
    }
    const wrap = el.closest("label");
    if (vis(wrap)) return clean(vis(wrap));
    const pl = precedingLabel(el);
    if (pl) return pl;
    const ph = el.getAttribute("placeholder");
    if (ph && ph.trim()) return clean(ph);
    let s = el.previousElementSibling;
    for (let i = 0; i < 3 && s; i++) {
      if (vis(s)) return clean(vis(s));
      s = s.previousElementSibling;
    }
    return el.name || "";  // 兜底：字段名（可能是英文，护栏会按事实源纠正）
  };
  const out = [];
  const seen = new Set();
  const push = (bucket, role, name, info) => {
    name = (name || "").replace(/\s+/g, " ").trim().slice(0, 40);
    if (!name) return;
    const key = role + "|" + name;
    if (seen.has(key)) return;
    seen.add(key);
    bucket.push({ role, name, info: info || {} });
  };
  const form = [], btns = [], links = [];
  document.querySelectorAll("input, textarea").forEach((el) => {
    const t = (el.type || "").toLowerCase();
    if (["hidden", "submit", "button", "file"].includes(t)) return;
    const anchor = (el.tagName.toLowerCase() + '[name="' + (el.name || el.id) + '"]');
    const info = { anchor };
    if (el.value && el.value.trim()) info.prefill = el.value.trim().slice(0, 40);
    if (t === "checkbox" || t === "radio") { push(form, t, formCaption(el) || visibleLabel(el), info); return; }
    push(form, "textbox", formCaption(el) || visibleLabel(el), info);
  });
  document.querySelectorAll("select").forEach((el) => {
    const opts = [...el.querySelectorAll("option")].map((o) => o.innerText.trim()).filter(Boolean);
    push(form, "combobox", formCaption(el) || visibleLabel(el), {
      anchor: 'select[name="' + (el.name || el.id) + '"]',
      opts: opts.slice(0, 12).join(" | "),
    });
  });
  document.querySelectorAll("button, [role=button], input[type=button], input[type=submit]").forEach((el) => {
    push(btns, "button", el.innerText || el.value || el.getAttribute("aria-label") || el.title);
  });
  document.querySelectorAll("a[href]").forEach((el) => {
    push(links, "link", el.innerText || el.getAttribute("aria-label") || el.title);
  });
  // 表单字段优先（用例生成的主料），按钮次之，导航链接只留 8 个防挤占
  return [...form, ...btns.slice(0, 12), ...links.slice(0, 8)].slice(0, 60);
};

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1440, height: 900 },
  storageState: fs.existsSync(STATE) ? STATE : undefined,
});
const page = await ctx.newPage();
let failed = 0;
const check = (ok, name) => { console.log(`${ok ? "✅" : "❌"} 步骤：${name}`); if (!ok) failed++; };

try {
  await page.goto(BASE + TARGET_PATH, { waitUntil: "domcontentloaded", timeout: 30000 });
  await page.waitForTimeout(5000); // SPA 渲染
  const finalUrl = page.url();
  const title = await page.title();
  console.log("finalUrl =", finalUrl, "| title =", title);

  if (/login|sign|auth/i.test(finalUrl) || finalUrl === BASE + "/") {
    // 登录态失效 → UI 登录兜底（DBERP admin/admin123）
    console.log("登录态失效，走 UI 登录兜底…");
    await page.goto(BASE + "/login", { waitUntil: "domcontentloaded" }).catch(() => {});
    await page.waitForTimeout(2000);
    await page.screenshot({ path: `${OUT_DIR}/login-page.png` });
    const user = page.locator('input:above(input[type="password"])').first();
    await user.fill("admin");
    await page.locator('input[type="password"]').first().fill("admin123");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(4000);
    await page.goto(BASE + TARGET_PATH, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(5000);
  }

  check(page.url().includes(TARGET_PATH), `页面到达 ${TARGET_PATH}（当前 ${page.url()}）`);
  const els = await page.evaluate(COLLECT_JS);
  check(els.length >= 3, `抓到可交互元素 ${els.length} 个`);

  const lines = [
    `被测系统 ${BASE}${TARGET_PATH} 经探索 Agent 实际访问，页面结构如下：`,
    "",
    `## 页面：${BASE}${TARGET_PATH}`,
    `URL：${BASE}${TARGET_PATH}`,
    `标题：${title}`,
    "定位约定：本页面表单控件均无 <label> 关联，get_by_label / get_by_placeholder 无法命中；",
    "定位一律使用元素行给出的「定位锚点」（如 page.locator('input[name=\"…\"]')）；",
    "下拉选择一律用 select_option(label=\"选项显示文本\")——option 的 value 是内部 id 不是文本。",
    ...els.map((el, i) => {
      const rows = [`[e${i + 1}] ${el.role} ${el.name}`];
      if (el.info.anchor) rows.push(`  定位锚点：page.locator('${el.info.anchor}')`);
      if (el.info.prefill) rows.push(`  当前值：${el.info.prefill}（页面预填，勿断言为空）`);
      if (el.info.opts) rows.push(`  选项：${el.info.opts}`);
      return rows.join("\n");
    }),
  ];
  const md = lines.join("\n") + "\n";
  const dest = path.join(TASK_DIR, "explore", "pages.md");
  if (fs.existsSync(dest)) fs.copyFileSync(dest, dest + ".bak_20261001"); // 已有则备份
  fs.writeFileSync(dest, md, "utf-8");
  check(true, `pages.md 已写入（${md.length} 字符）→ ${dest}`);

  await page.screenshot({ path: `${OUT_DIR}/purchase-order-add.png`, fullPage: true });
  console.log("--- pages.md 预览（前 40 行）---");
  console.log(md.split("\n").slice(0, 40).join("\n"));
} catch (e) {
  console.error("❌ 步骤：探针异常", e.message);
  await page.screenshot({ path: `${OUT_DIR}/err-capture.png` }).catch(() => {});
  failed++;
} finally {
  await browser.close();
}
process.exit(failed === 0 ? 0 : 1);
