/**
 * 站点名展示工具（V5.12.1）。
 *
 * 后端 TestTarget 的 name 在「现场填 URL 自动建档」时默认就是完整 URL（如 https://erp.agentest.vip），
 * 而侧栏/用例库的站点徽章空间很小，协议头会把域名挤成省略号 → 展示层统一剥协议头与尾斜杠，
 * 只显域名部分；完整值保留在 hover 的 title 上。
 */
export function shortenSite(raw: string | null | undefined): string {
  const s = (raw || "").trim();
  if (!s) return "";
  return s.replace(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//, "").replace(/\/+$/, "");
}

/**
 * 站点行展示名（V5.14 站点可重命名）：
 * - TestTarget.name 缺省/自动建档时通常就是 URL 本身（见后续 create_task / create_target），
 *   这种「名字只是地址回声」的情况仍按 shortenSite(base_url) 展示，避免协议头挤占；
 * - 用户自定义过 name（与 base_url / 短 URL 都不同）时优先显示自定义 name；
 * - name 与 base_url 都空时回落 "未命名站点"。
 */
export function siteDisplayName(target: {
  name?: string | null;
  base_url?: string | null;
}): string {
  const name = (target.name || "").trim();
  const base = (target.base_url || "").trim();
  const shortBase = shortenSite(base);
  if (name && name !== base && name !== shortBase && shortenSite(name) !== shortBase) {
    return name;
  }
  return shortBase || name || "未命名站点";
}
