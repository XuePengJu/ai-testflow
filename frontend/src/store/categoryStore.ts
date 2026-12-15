/**
 * 分类 store（zustand，M4）：多级分类树 + 任务归类 + 列表过滤。
 * 后端语义：
 * - 每用户独立树；删除分类 = 级联删子树，其下任务回落「未分类」
 * - move-task：category_id=null 表示移回未分类
 * V5.13（方案 A+C）：
 * - 分类可归属被测站点（target_id，TestTarget.id 字符串）；POST body 增可选 target_id
 * - 站点节点不来自 categories，前端拉 GET /api/targets 动态渲染树顶层
 * - CategoryFilter 增加 `t-{targetId}` 字符串形态（点站点节点 = 按站点筛任务）
 */
import { create } from "zustand";
import { api, apiJson, API, toast } from "../api/client";
import { getAuthSnapshot } from "../contexts/authState";
import { siteDisplayName } from "../utils/site";
import type { CategoryNode } from "../types";

export type CategoryFilter = number | "all" | "none" | (string & {});

/** 站点筛选形态：`t-{targetId}`（targetId = TestTarget.id 字符串） */
export type TargetFilter = `t-${string}`;

/** GET /api/targets 元素的前端子集（id 为字符串，见后端 TestTarget.id String(64)） */
export interface TargetLite {
  id: string;
  name: string;
  base_url: string;
}

/** 判断筛选值是否为站点形态 `t-{id}` */
export function isTargetFilter(f: CategoryFilter): f is TargetFilter {
  return typeof f === "string" && f.startsWith("t-") && f.length > 2;
}

/** 从 `t-{id}` 提取 target id；非站点筛选返回 null */
export function targetIdOfFilter(f: CategoryFilter): string | null {
  return isTargetFilter(f) ? f.slice(2) : null;
}

interface CategoryState {
  categories: CategoryNode[];
  loaded: boolean;
  /** 任务列表过滤条件（含 `t-{targetId}` 站点形态） */
  filter: CategoryFilter;
  /** 折叠状态（分类 id → 是否折叠） */
  collapsed: Record<number, boolean>;
  /** V5.13：被测站点列表（GET /api/targets），供分类树渲染站点节点 */
  targets: TargetLite[];

  refresh: () => Promise<void>;
  /** 拉取被测站点列表（refresh 内并行调用，也可独立触发） */
  loadTargets: () => Promise<void>;
  /** 重命名 / 改址被测站点（PATCH /api/targets/{id}） */
  renameTarget: (id: string, patch: { name?: string; base_url?: string }) => Promise<boolean>;
  /** 删除被测站点：其下分类升级为普通分类（不删除），历史任务保留 */
  removeTarget: (id: string) => Promise<boolean>;
  setFilter: (f: CategoryFilter) => void;
  toggleCollapse: (id: number) => void;
  /** 创建分类；targetId 非空 = 在该站点下创建（一级或继承自父分类） */
  create: (name: string, parentId: number | null, targetId?: string | null) => Promise<boolean>;
  rename: (id: number, name: string) => Promise<boolean>;
  move: (id: number, parentId: number | null) => Promise<boolean>;
  remove: (id: number) => Promise<boolean>;
  moveTask: (taskId: string, categoryId: number | null) => Promise<boolean>;
  reset: () => void;
}

export const useCategoryStore = create<CategoryState>((set, get) => ({
  categories: [],
  loaded: false,
  filter: "all",
  collapsed: {},
  targets: [],

  async refresh() {
    const snap = getAuthSnapshot();
    if (!snap.token) {
      set({ categories: [], loaded: false, targets: [] });
      return;
    }
    // 分类与站点并行拉取；targets 拉取失败不影响分类渲染（站点区自然退化为空）
    const [rows] = await Promise.all([
      apiJson<CategoryNode[]>(API + "/categories"),
      get().loadTargets(),
    ]);
    if (rows) set({ categories: Array.isArray(rows) ? rows : [], loaded: true });
  },

  async loadTargets() {
    const snap = getAuthSnapshot();
    if (!snap.token) {
      set({ targets: [] });
      return;
    }
    const rows = await apiJson<TargetLite[]>(API + "/targets");
    if (rows) set({ targets: Array.isArray(rows) ? rows : [] });
  },

  async renameTarget(id, patch) {
    const body: Record<string, string> = {};
    if (patch.name !== undefined) body.name = patch.name;
    if (patch.base_url !== undefined) body.base_url = patch.base_url;
    const row = await apiJson<TargetLite>(API + "/targets/" + id, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
    if (!row) return false;
    toast("站点已更新");
    await get().loadTargets();
    return true;
  },

  async removeTarget(id) {
    const tg = get().targets.find((t) => t.id === id);
    const label = tg ? siteDisplayName(tg) : id;
    const catCount = get().categories.filter((c) => c.target_id === id).length;
    const msg =
      `删除被测站点「${label}」？\n` +
      `其下 ${catCount} 个分类将转为普通分类（不删除、层级保留），` +
      `历史任务保留但不再归属该站点。`;
    if (!window.confirm(msg)) return false;
    let r: Response;
    try {
      r = await api(API + "/targets/" + id, { method: "DELETE" });
    } catch {
      toast("删除站点失败");
      return false;
    }
    if (!r.ok) {
      toast(`删除站点失败（HTTP ${r.status}）`);
      return false;
    }
    toast("已删除站点");
    if (get().filter === `t-${id}`) set({ filter: "all" });
    await get().refresh();
    return true;
  },

  setFilter(f) {
    set({ filter: f });
  },

  toggleCollapse(id) {
    set((s) => ({ collapsed: { ...s.collapsed, [id]: !s.collapsed[id] } }));
  },

  async create(name, parentId, targetId) {
    // target_id 为可选契约字段：仅在明确传入时携带，兼容未升级的后端
    const body: Record<string, unknown> = { name, parent_id: parentId };
    if (targetId != null) body.target_id = targetId;
    const row = await apiJson<CategoryNode>(API + "/categories", {
      method: "POST",
      body: JSON.stringify(body),
    });
    if (!row) return false;
    toast("分类已创建");
    await get().refresh();
    return true;
  },

  async rename(id, name) {
    const r = await apiJson<{ ok: boolean }>(API + "/categories/" + id, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
    if (!r) return false;
    await get().refresh();
    return true;
  },

  async move(id, parentId) {
    const r = await apiJson<{ ok: boolean }>(API + "/categories/" + id, {
      method: "PATCH",
      body: JSON.stringify({ parent_id: parentId }),
    });
    if (!r) return false;
    await get().refresh();
    return true;
  },

  async remove(id) {
    const cat = get().categories.find((c) => c.id === id);
    const msg = cat
      ? `删除分类「${cat.name}」将级联删除其子分类，其下任务回落「未分类」，确定？`
      : "确定删除该分类？";
    if (!window.confirm(msg)) return false;
    let r: Response;
    try {
      r = await api(API + "/categories/" + id, { method: "DELETE" });
    } catch {
      toast("删除失败");
      return false;
    }
    if (!r.ok) {
      toast(`删除失败（HTTP ${r.status}）`);
      return false;
    }
    const d = (await r.json().catch(() => null)) as
      | { deleted_categories?: number; tasks_to_uncategorized?: number }
      | null;
    toast(`已删除 ${d?.deleted_categories ?? 1} 个分类，${d?.tasks_to_uncategorized ?? 0} 个任务回落未分类`);
    if (typeof get().filter === "number" && get().filter === id) set({ filter: "all" });
    await get().refresh();
    return true;
  },

  async moveTask(taskId, categoryId) {
    const r = await apiJson<{ ok: boolean }>(API + `/categories/move-task/${taskId}`, {
      method: "PUT",
      body: JSON.stringify({ category_id: categoryId }),
    });
    if (!r) return false;
    await get().refresh();
    return true;
  },

  reset() {
    set({ categories: [], loaded: false, filter: "all", collapsed: {}, targets: [] });
  },
}));

/** 由扁平列表构建两级树（后端未限层级，但 UI 按缩进渲染任意层级） */
export function buildTree(
  cats: CategoryNode[],
  parentId: number | null = null,
  depth = 0,
): (CategoryNode & { depth: number; children: CategoryNode[] })[] {
  return cats
    .filter((c) => c.parent_id === parentId)
    .map((c) => ({ ...c, depth, children: cats.filter((x) => x.parent_id === c.id) }));
}
