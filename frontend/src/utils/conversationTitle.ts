/**
 * 会话展示标题解析（列表侧栏与右侧聊天顶栏共用，保证两处标题一致）。
 * - 正常标题直接使用；
 * - 低信息量标题（空 / 寒暄 / 裸「任务:<id>」）优先取首条用户消息摘要
 *   （仅当前会话有消息缓存时可得），否则语义化兜底；
 * - V5.15：右侧顶栏据此显示完整标题，列表侧也复用同一规则。
 */
export type ConvTitleLike = {
  id?: string;
  title?: string | null;
};

export type TitleMessageLike = {
  role: string;
  content?: string | null;
};

/** 寒暄类标题：整条命中才算（"你好！"、"hi?" 等），正常长标题不受影响 */
const GREETING_RE =
  /^(你好|您好|你好啊|您好啊|哈喽|哈罗|嗨|嗨嗨|在吗|在么|hi+|hello+|hey|测试|test|good\s*(morning|afternoon|evening))[\s!！。~～?？]*$/i;

/** 裸任务 ID 形态：「任务:07a3ee5a45a2」（冒号中英文均可，ID 十六进制/带连字符） */
const BARE_TASK_RE = /^任务[:：]\s*[0-9a-f][0-9a-f-]{5,}$/i;

/** 标题是否属于"无信息量"形态（空 / 寒暄 / 裸任务 ID） */
export function isLowInfoTitle(title: string | null | undefined): boolean {
  const t = (title || "").trim();
  return !t || GREETING_RE.test(t) || BARE_TASK_RE.test(t);
}

/** 首条用户消息 → 15 字摘要标题 */
export function briefFromFirstMsg(msg: string | null | undefined): string {
  const s = (msg || "").replace(/\s+/g, " ").trim();
  if (!s) return "";
  return s.length > 15 ? s.slice(0, 15) + "…" : s;
}

/**
 * 解析会话展示标题。
 * @param conv 会话记录（可能还没有 title）
 * @param messages 当前已加载的消息（仅当前会话有；用于低信息量标题兜底）
 */
export function resolveConversationTitle(
  conv: ConvTitleLike | null | undefined,
  messages: TitleMessageLike[] = [],
): string {
  const t = (conv?.title || "").trim();
  if (!isLowInfoTitle(t)) return t;
  const firstUser = messages.find((m) => m.role === "user");
  const brief = briefFromFirstMsg(firstUser?.content);
  if (brief) return brief;
  if (BARE_TASK_RE.test(t)) return "测试任务会话";
  return "未命名会话";
}
