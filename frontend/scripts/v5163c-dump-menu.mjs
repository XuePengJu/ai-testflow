/** V5.16.3c 枚举 DBERP 侧栏全部链接（找品牌/单位路由） */
import { chromium } from "playwright";

const BASE = "https://erp.agentest.vip";
const browser = await chromium.launch();
const ctx = await browser.newContext({
  storageState:
    "/Users/xp/Documents/软件测试示例项目/ai-testflow/outputs/u_1/0e5d5aff0eea/explore/storage_state.json",
});
const page = await ctx.newPage();

try {
  await page.goto(BASE + "/home", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(3000);
  const links = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll("a").forEach((a) => {
      const href = a.getAttribute("href") || "";
      const t = (a.innerText || a.textContent || "").trim().replace(/\s+/g, " ");
      if (!href) return;
      out.push({ href, t });
    });
    return out;
  });
  const seen = new Set();
  for (const l of links) {
    const k = l.href + "|" + l.t;
    if (seen.has(k)) continue;
    seen.add(k);
    console.log(`${l.href.padEnd(34)} ${l.t}`);
  }
} catch (e) {
  console.error("异常:", e.message);
} finally {
  await browser.close();
}
