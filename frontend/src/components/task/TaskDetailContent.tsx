/**
 * 任务详情公共主体（整页 TaskDetailPage 与移动端弹窗 TaskDetailDrawer 共用）。
 * - 顶部：返回/关闭 + 标题 + 版本切换 + 状态 + meta
 * - Tab：思维导图（默认）/ 用例列表 / 导出 / 自动化
 * - 正文 flex 占满剩余高度；底部固定「💬 继续优化（回到会话）」
 * - running 状态：显示步骤进度卡 + 2s 详情轮询（taskStore.pollDrawer）
 */
import { useEffect, useState } from "react";
import { ArrowLeft, Menu } from "lucide-react";
import { useTaskStore } from "../../store/taskStore";
import { statusBadge } from "../chat/TaskStepsCard";
import { buildChain } from "../../utils/taskChain";
import TaskStepsCard from "../chat/TaskStepsCard";
import CaseListTab from "./CaseListTab";
import MindMapTab from "./MindMapTab";
import ExportTab from "./ExportTab";
import ExecutionPanel from "./ExecutionPanel";

type TabKey = "mindmap" | "cases" | "export" | "auto";

interface Props {
  variant: "page" | "drawer";
  /** 整页模式：返回来源视图；弹窗模式：关闭 */
  onBack: () => void;
  /** V5.14 专注布局（整页模式）：打开全局导航浮层 */
  onOpenNav?: () => void;
}

export default function TaskDetailContent({ variant, onBack, onOpenNav }: Props) {
  const drawerTaskId = useTaskStore((s) => s.drawerTaskId);
  const detail = useTaskStore((s) => s.detail);
  const detailLoading = useTaskStore((s) => s.detailLoading);
  const focusCaseId = useTaskStore((s) => s.focusCaseId);
  const focusCaseSeq = useTaskStore((s) => s.focusCaseSeq);
  const tasks = useTaskStore((s) => s.tasks);
  const openDetail = useTaskStore((s) => s.openDetail);
  const [tab, setTab] = useState<TabKey>("mindmap");
  const [verOpen, setVerOpen] = useState(false);

  // Esc 返回/关闭
  useEffect(() => {
    if (!drawerTaskId) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onBack();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerTaskId, onBack]);

  // 切换任务时收起版本菜单
  useEffect(() => {
    setVerOpen(false);
  }, [drawerTaskId]);

  // 「自动化」Tab 仅 e2e/has_auto 任务可见——切到不可见任务时回落到思维导图，避免空 Tab
  useEffect(() => {
    if (tab === "auto" && drawerTaskId && detail && !(detail.kind === "e2e" || !!detail.has_auto)) setTab("mindmap");
  }, [tab, drawerTaskId, detail]);
  useEffect(() => {
    if (!verOpen) return;
    const onDown = (e: MouseEvent) => {
      if (!(e.target as HTMLElement).closest(".ver-switch")) setVerOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [verOpen]);

  if (!drawerTaskId) return null;

  const t = detail;
  const casesCount = t?.cases?.length || t?.cases_count || 0;
  /** 迭代版本链（v1…vN）；>1 才显示版本切换器 */
  const chain = t ? buildChain(tasks, t.id) : [];
  const curVer = chain.find((n) => n.id === t?.id)?.version ?? 0;

  /** 继续优化：关闭详情 → 跳回 AI 会话 → 回到任务所属会话 → 挂载迭代引用 chip（输入框聚焦） */
  async function onContinueOptimize(): Promise<void> {
    if (!t) return;
    const { useChatStore } = await import("../../store/chatStore");
    onBack();
    window.dispatchEvent(new CustomEvent("nav-to", { detail: "main" }));
    await useChatStore.getState().openIterate(t);
  }

  // 迭代前置条件：任务已终态 + 已关联会话（后端对历史任务做了反查兜底，正常不会为空）
  const iterable = !!t && (t.status === "completed" || t.status === "failed") && !!t.conversation_id;
  /** 自动化 Tab 显隐（契约 6：kind=e2e 或已有脚本） */
  const autoVisible = !!t && (t.kind === "e2e" || !!t.has_auto);
  const iterTitle = !t
    ? "加载中"
    : !(t.status === "completed" || t.status === "failed")
      ? "任务进行中，完成后可继续优化"
      : !t.conversation_id
        ? "该任务未关联会话，无法回到会话迭代"
        : "回到会话，基于本任务已有用例继续补充（不会从零生成）";

  if (detailLoading || !t) {
    return <div className="task-detail"><div className="drawer-empty" style={{ margin: "auto" }}>加载任务详情…</div></div>;
  }

  const metaRow = (
    <>
      {t.status === "completed" && <span>{casesCount} 个用例</span>}
      {t.duration_ms > 0 && <span>耗时 {(t.duration_ms / 1000).toFixed(1)}s</span>}
      <span>{t.kind === "business" ? "业务用例" : "接口用例"}</span>
      <span>{t.source_type === "iterate" ? "迭代生成" : t.source_type === "chat" ? "对话生成" : t.source_type}</span>
    </>
  );

  const continueBtn = (
    <button
      type="button"
      className={"btn-primary btn-md" + (variant === "page" ? " task-continue-btn" : "")}
      disabled={!iterable}
      title={iterTitle}
      onClick={() => void onContinueOptimize()}
    >
      💬 继续优化（回到会话）
    </button>
  );

  return (
    <div className={`task-detail task-detail-${variant}`} data-task-id={t.id}>
      <div className="drawer-head">
        <div className="drawer-title-row">
          {variant === "page" && onOpenNav && (
            <button
              type="button"
              className="drawer-nav-btn"
              onClick={onOpenNav}
              title="应用导航"
              aria-label="打开应用导航"
            >
              <Menu size={16} />
            </button>
          )}
          {variant === "page" && (
            <button type="button" className="drawer-back" onClick={onBack} title="返回（Esc）">
              <ArrowLeft size={16} />
              <span>返回</span>
            </button>
          )}
          <span className="drawer-title">{t.name}</span>
          {chain.length > 1 ? (
            <div className="ver-switch">
              <button
                type="button"
                className="ver-btn"
                title="切换该任务的迭代版本"
                aria-expanded={verOpen}
                onClick={() => setVerOpen((v) => !v)}
              >
                {curVer ? `v${curVer}` : "版本"} ▾
              </button>
              {verOpen && (
                <div className="ver-menu" role="menu">
                  {chain
                    .slice()
                    .reverse()
                    .map((n) => (
                      <button
                        key={n.id}
                        type="button"
                        role="menuitem"
                        className={`ver-item ${n.id === t.id ? "active" : ""}`}
                        onClick={() => {
                          setVerOpen(false);
                          if (n.id !== t.id) void openDetail(n.id);
                        }}
                      >
                        <span className="vi-ver">v{n.version}</span>
                        <span className="vi-name">{n.name}</span>
                        <span className="vi-meta">
                          {n.status === "completed"
                            ? `${n.cases_count} 条`
                            : n.status === "running"
                              ? "生成中"
                              : n.status === "failed"
                                ? "失败"
                                : "排队中"}
                        </span>
                      </button>
                    ))}
                </div>
              )}
            </div>
          ) : (
            t.parent_task_id && <span className="pill pill-sub" title={`迭代自 ${t.parent_task_id}`}>迭代</span>
          )}
          <span className={`pill pill-${statusBadge(t.status).cls}`}>{statusBadge(t.status).text}</span>
          {variant === "page" && <div className="drawer-meta drawer-meta-inline">{metaRow}</div>}
          <span className="dh-spacer" />
          {variant === "page" && continueBtn}
          {variant === "drawer" && (
            <button type="button" className="drawer-close" onClick={onBack} title="关闭（Esc）">
              ×
            </button>
          )}
        </div>
        {variant === "drawer" && <div className="drawer-meta">{metaRow}</div>}
      </div>

      {(t.status === "running" || t.status === "pending") && (
        <div className="drawer-running">
          <TaskStepsCard task={t} />
        </div>
      )}

      <div className="drawer-tabs">
        <button
          type="button"
          className={`dtab ${tab === "mindmap" ? "active" : ""}`}
          onClick={() => setTab("mindmap")}
        >
          思维导图
        </button>
        <button
          type="button"
          className={`dtab ${tab === "cases" ? "active" : ""}`}
          onClick={() => setTab("cases")}
        >
          用例列表{t.cases?.length ? `（${t.cases.length}）` : ""}
        </button>
        <button
          type="button"
          className={`dtab ${tab === "export" ? "active" : ""}`}
          onClick={() => setTab("export")}
        >
          导出
        </button>
        {autoVisible && (
          <button
            type="button"
            className={`dtab ${tab === "auto" ? "active" : ""}`}
            onClick={() => setTab("auto")}
          >
            自动化
          </button>
        )}
      </div>

      <div className="drawer-body">
        {tab === "mindmap" && <MindMapTab task={t} />}
        {tab === "cases" && <CaseListTab task={t} focusCaseId={focusCaseId} focusSeq={focusCaseSeq} />}
        {tab === "export" && <ExportTab task={t} />}
        {tab === "auto" && autoVisible && <ExecutionPanel task={t} />}
      </div>

      {/* 底部固定操作栏：抽屉模式保留原样；整页专注布局下「继续优化」已移到顶栏右侧，
          mm 控件槽位改为画布右下角悬浮胶囊，不再占一整行高度 */}
      {variant === "drawer" ? (
        <div className="drawer-footer">
          <div id="mm-ctrl-slot" className="mm-ctrl-slot" />
          <span className="df-hint">需要补充用例？</span>
          {continueBtn}
        </div>
      ) : (
        <div id="mm-ctrl-slot" className="mm-ctrl-slot mm-float-slot" />
      )}
    </div>
  );
}
