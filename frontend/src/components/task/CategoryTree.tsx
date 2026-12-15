/**
 * 分类树（M4 → V5.14）：任务列表侧栏顶部。
 * - 「全部 / 未分类」固定项 + 站点节点（GET /api/targets 动态渲染树顶层）+ 用户分类树
 * - 站点行点击 = 按 `t-{targetId}` 筛任务（再点取消）
 * - V5.14 分组管理：分类行与站点行右侧常显「⋯」操作菜单（新建子分类 / 重命名 / 删除 /
 *   站点重命名·删除），桌面与窄屏/触屏都可直接点到，不再依赖 hover 小字符图标
 * - 站点下一级分类 = categories 中 target_id=X 且 parent_id=null（含 is_auto 自动派生页）
 *   其下子孙照 parent_id 缩进；auto 节点加「自动」小标，可重命名/删除
 * - 无站点数据（targets 空）→ 站点区不渲染，退化为纯分类树
 * - 站点重命名走 PATCH /api/targets/{id}；删除站点后其下分类转普通分类、任务保留（后端语义）
 * - 新建（顶级 / 子分类）、重命名、删除；点击分类行 = 过滤任务列表（filter 存 categoryStore）
 */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  buildTree,
  isTargetFilter,
  useCategoryStore,
  type CategoryFilter,
  type TargetLite,
} from "../../store/categoryStore";
import { useTaskStore } from "../../store/taskStore";
import { toast } from "../../api/client";
import { siteDisplayName } from "../../utils/site";
import type { CategoryNode } from "../../types";

type CatTreeNode = CategoryNode & { depth: number; children: CategoryNode[] };

interface MenuItem {
  label: string;
  onClick: () => void;
  testId?: string;
  danger?: boolean;
}

/** 行内「⋯」操作菜单：常显触发钮 + 下拉项；点外部 mousedown 关闭。 */
function RowMenu({ testId, items }: { testId: string; items: MenuItem[] }) {
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const el = e.target instanceof Node ? e.target : null;
      if (wrapRef.current && el && !wrapRef.current.contains(el)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);
  return (
    <span
      className="cat-menu-wrap"
      ref={wrapRef}
      onClick={(e) => e.stopPropagation()}
    >
      <button
        type="button"
        className={"cat-more" + (open ? " on" : "")}
        title="管理"
        aria-label="管理"
        aria-haspopup="menu"
        aria-expanded={open}
        data-testid={testId}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((o) => !o);
        }}
      >
        ⋯
      </button>
      {open && (
        <span className="cat-menu" role="menu" onClick={(e) => e.stopPropagation()}>
          {items.map((it) => (
            <button
              key={it.label}
              type="button"
              role="menuitem"
              className={it.danger ? "danger" : ""}
              data-testid={it.testId}
              onClick={(e) => {
                e.stopPropagation();
                setOpen(false);
                it.onClick();
              }}
            >
              {it.label}
            </button>
          ))}
        </span>
      )}
    </span>
  );
}

interface CatRowProps {
  cat: CatTreeNode;
  /** 所属站点 id（父分类归属站点的兜底继承；cat.target_id 优先） */
  targetId?: string | null;
}

function CatRow({ cat, targetId }: CatRowProps) {
  const categories = useCategoryStore((s) => s.categories);
  const filter = useCategoryStore((s) => s.filter);
  const setFilter = useCategoryStore((s) => s.setFilter);
  const rename = useCategoryStore((s) => s.rename);
  const remove = useCategoryStore((s) => s.remove);
  const create = useCategoryStore((s) => s.create);
  const collapsed = useCategoryStore((s) => s.collapsed);
  const toggleCollapse = useCategoryStore((s) => s.toggleCollapse);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(cat.name);
  const isOn = filter === cat.id;
  // 创建子分类时继承站点归属：节点自身 target_id 优先，缺省回落父级传入值
  const ownTargetId = cat.target_id ?? targetId ?? null;

  const commitRename = async () => {
    const v = name.trim();
    setEditing(false);
    if (!v || v === cat.name) return;
    if (await rename(cat.id, v)) toast("已重命名");
  };

  const menuItems: MenuItem[] = [
    {
      label: "新建子分类",
      testId: `cat-add-${cat.id}`,
      onClick: () => {
        const v = window.prompt(`在「${cat.name}」下新建子分类名称：`);
        if (v && v.trim()) void create(v.trim(), cat.id, ownTargetId);
      },
    },
    {
      label: "重命名",
      testId: `cat-rename-btn-${cat.id}`,
      onClick: () => {
        setName(cat.name);
        setEditing(true);
      },
    },
    {
      label: "删除分类",
      testId: `cat-rm-${cat.id}`,
      danger: true,
      onClick: () => {
        void remove(cat.id);
      },
    },
  ];

  return (
    <>
      <div
        className={"cat-row" + (isOn ? " on" : "")}
        style={{ paddingLeft: 8 + cat.depth * 14 }}
        data-cat-id={cat.id}
        onClick={() => setFilter(isOn ? "all" : (cat.id as CategoryFilter))}
        title="点击筛选该分类下任务"
      >
        {cat.children.length > 0 && (
          <button
            className="cat-twisty"
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              toggleCollapse(cat.id);
            }}
          >
            {collapsed[cat.id] ? "▸" : "▾"}
          </button>
        )}
        <span className="cat-name">{cat.name}</span>
        {cat.is_auto && <span className="cat-auto-tag" title="页面自动派生分类">自动</span>}
        <span className="cat-count">{cat.task_count}</span>
        <RowMenu testId={`cat-menu-${cat.id}`} items={menuItems} />
      </div>
      {editing && (
        <div className="cat-edit" style={{ paddingLeft: 8 + cat.depth * 14 }}>
          <input
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void commitRename();
              if (e.key === "Escape") setEditing(false);
            }}
            onBlur={() => void commitRename()}
            data-testid={`cat-rename-${cat.id}`}
          />
        </div>
      )}
      {!collapsed[cat.id] &&
        cat.children.length > 0 &&
        buildTree(categories, cat.id, cat.depth + 1).map((child) => (
          <CatRow key={child.id} cat={child} targetId={ownTargetId} />
        ))}
    </>
  );
}

/** 虚拟站点行：不来自 categories，计数 = taskStore 中 target_id=X 的任务数 */
function SiteRow({ target, count }: { target: TargetLite; count: number }) {
  const categories = useCategoryStore((s) => s.categories);
  const filter = useCategoryStore((s) => s.filter);
  const setFilter = useCategoryStore((s) => s.setFilter);
  const create = useCategoryStore((s) => s.create);
  const renameTarget = useCategoryStore((s) => s.renameTarget);
  const removeTarget = useCategoryStore((s) => s.removeTarget);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(target.name);
  const on = isTargetFilter(filter) && filter === `t-${target.id}`;
  const label = siteDisplayName(target);
  // 站点下的一级分类：target_id=X 且 parent_id=null（含 is_auto 自动派生页）
  const topCats = categories.filter((c) => c.target_id === target.id && c.parent_id === null);

  const commitRename = async () => {
    const v = name.trim();
    setEditing(false);
    if (!v) {
      toast("站点名称不能为空");
      return;
    }
    if (v === target.name) return;
    await renameTarget(target.id, { name: v });
  };

  const menuItems: MenuItem[] = [
    {
      label: "新建分类",
      testId: `cat-site-add-${target.id}`,
      onClick: () => {
        const v = window.prompt(`在站点「${label}」下新建分类名称：`);
        if (v && v.trim()) void create(v.trim(), null, target.id);
      },
    },
    {
      label: "重命名站点",
      testId: `cat-site-rename-btn-${target.id}`,
      onClick: () => {
        setName(target.name);
        setEditing(true);
      },
    },
    {
      label: "删除站点",
      testId: `cat-site-rm-${target.id}`,
      danger: true,
      onClick: () => {
        void removeTarget(target.id);
      },
    },
  ];

  return (
    <>
      <div
        className={"cat-row cat-site-row" + (on ? " on" : "")}
        data-testid={`cat-site-${target.id}`}
        title={`被测站点：${label}${target.base_url ? `（${target.base_url}）` : ""}\n点击按站点筛选任务`}
        onClick={() => setFilter(on ? "all" : (`t-${target.id}` as CategoryFilter))}
      >
        <span className="cat-site-icon">🌐</span>
        <span className="cat-name">{label}</span>
        <span className="cat-count">{count}</span>
        <RowMenu testId={`cat-site-menu-${target.id}`} items={menuItems} />
      </div>
      {editing && (
        <div className="cat-edit cat-site-edit">
          <input
            autoFocus
            value={name}
            placeholder="站点名称"
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void commitRename();
              if (e.key === "Escape") setEditing(false);
            }}
            onBlur={() => void commitRename()}
            data-testid={`cat-site-rename-${target.id}`}
          />
        </div>
      )}
      {topCats.map((c) => (
        <CatRow
          key={c.id}
          cat={{ ...c, depth: 1, children: categories.filter((x) => x.parent_id === c.id) }}
          targetId={target.id}
        />
      ))}
    </>
  );
}

export default function CategoryTree() {
  const categories = useCategoryStore((s) => s.categories);
  const loaded = useCategoryStore((s) => s.loaded);
  const filter = useCategoryStore((s) => s.filter);
  const setFilter = useCategoryStore((s) => s.setFilter);
  const create = useCategoryStore((s) => s.create);
  const refresh = useCategoryStore((s) => s.refresh);
  const targets = useCategoryStore((s) => s.targets);
  // 计数语义修正（V5.12.3）：全部/未分类 直接从任务列表统计（与库页标题一致），
  // 旧「全部=各分类 task_count 之和」漏掉未分类任务，数字对不上
  const tasks = useTaskStore((s) => s.tasks);
  const allCount = tasks.length;
  const noneCount = tasks.filter((t) => t.category_id == null).length;
  const [newName, setNewName] = useState("");
  const [adding, setAdding] = useState(false);

  // 每个站点的任务数（与用例库列表同源：taskStore 全量任务，5s 轮询共享）
  const targetCount = useMemo(() => {
    const m = new Map<string, number>();
    for (const t of tasks) {
      if (!t.target_id) continue;
      m.set(t.target_id, (m.get(t.target_id) ?? 0) + 1);
    }
    return m;
  }, [tasks]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // 无站点归属的普通分类树（target_id 非空的分类一律挂到对应站点节点下）
  const plainTree = useMemo(
    () => buildTree(categories.filter((c) => c.target_id == null), null),
    [categories],
  );

  const submitNew = async () => {
    const v = newName.trim();
    setAdding(false);
    setNewName("");
    if (!v) return;
    // 头部「＋ 新建」= 无站点归属的顶级分类
    await create(v, null);
  };

  return (
    <div className="cat-panel" data-testid="category-tree">
      <div className="cat-head">
        <span>分类</span>
        <button
          className="h-del"
          type="button"
          title="新建顶级分类"
          data-testid="cat-new-btn"
          onClick={() => setAdding(true)}
        >
          ＋ 新建
        </button>
      </div>
      <div
        className={"cat-row fixed" + (filter === "all" ? " on" : "")}
        onClick={() => setFilter("all")}
        data-testid="cat-all"
      >
        <span className="cat-name">全部</span>
        <span className="cat-count">{allCount}</span>
      </div>
      {targets.length > 0 &&
        targets.map((tg) => (
          <SiteRow key={tg.id} target={tg} count={targetCount.get(tg.id) ?? 0} />
        ))}
      {plainTree.map((c) => (
        <CatRow key={c.id} cat={c} />
      ))}
      <div
        className={"cat-row fixed" + (filter === "none" ? " on" : "")}
        onClick={() => setFilter("none")}
        data-testid="cat-none"
        title="未归入任何分类的任务"
      >
        <span className="cat-name">未分类</span>
        <span className="cat-count">{noneCount}</span>
      </div>
      {adding && (
        <div className="cat-edit">
          <input
            autoFocus
            placeholder="新分类名称"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void submitNew();
              if (e.key === "Escape") {
                setAdding(false);
                setNewName("");
              }
            }}
            onBlur={() => void submitNew()}
            data-testid="cat-new-input"
          />
        </div>
      )}
      {loaded && categories.length === 0 && targets.length === 0 && !adding && (
        <div className="cat-empty">暂无分类，点「＋ 新建」整理任务</div>
      )}
    </div>
  );
}
