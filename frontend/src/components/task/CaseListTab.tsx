/**
 * 用例列表 Tab。
 * - 统计条：总数 / 优先级分布 / 类型分布（从 cases 现算，后端 TaskOut 不含 report）
 * - 搜索：按 case_id / 标题 / 模块过滤
 * - 表格：一行一条、表头 sticky、列宽自适应并设最小宽度（窄屏横向滚动，不压窄列）
 * - 长「操作步骤 → 预期」默认折叠，可单行展开/收起
 * - focusCaseId（外部定位）：滚动定位 + 行高亮
 * - V2.8-fix4：删除「预期结果」独立列——整体预期已并入标题（`动作 -> 预期`），
 *   腾出的宽度加给「标题」与「测试数据」列；导图/导出同步用复合标题。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { Task, CaseItem } from "../../types";

interface Props {
  task: Task;
  focusCaseId: string | null;
  focusSeq: number;
}

const PRIORITY_CLS: Record<string, string> = { P0: "fail", P1: "run", P2: "sub" };
/** 折叠态预览步数 & 触发折叠的字符阈值 */
const COLLAPSED_STEPS = 2;
const COLLAPSED_CHARS = 160;

// 内存兜底：补全缺失用例ID（等价于后端 ensure_case_ids），防御性双保险——
// 即使后端返回里个别 case_id 为空（存量数据/异常路径），前端表格/搜索/定位也不丢编号。
function ensureCaseIds(list: CaseItem[]): CaseItem[] {
  let maxN = 0;
  for (const c of list) {
    const m = (c.case_id || "").trim().match(/^TC-?0*(\d+)$/);
    if (m) maxN = Math.max(maxN, parseInt(m[1], 10));
  }
  return list.map((c) => {
    if ((c.case_id || "").trim()) return c;
    maxN += 1;
    return { ...c, case_id: `TC-${String(maxN).padStart(3, "0")}` };
  });
}

export default function CaseListTab({ task, focusCaseId, focusSeq }: Props) {
  const rawCases = task.cases || [];
  const cases = useMemo(() => ensureCaseIds(rawCases), [rawCases]);
  const [q, setQ] = useState("");
  /** 展开态（key = case_id） */
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const listRef = useRef<HTMLDivElement | null>(null);

  const stats = useMemo(() => {
    const pri: Record<string, number> = {};
    const typ: Record<string, number> = {};
    for (const c of cases) {
      if (c.priority) pri[c.priority] = (pri[c.priority] || 0) + 1;
      if (c.case_type) typ[c.case_type] = (typ[c.case_type] || 0) + 1;
    }
    return { pri, typ };
  }, [cases]);

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase();
    if (!kw) return cases;
    return cases.filter(
      (c) =>
        c.case_id.toLowerCase().includes(kw) ||
        (c.title || "").toLowerCase().includes(kw) ||
        (c.module || "").toLowerCase().includes(kw),
    );
  }, [cases, q]);

  // 外部定位：滚动 + 行高亮
  useEffect(() => {
    if (!focusCaseId || !listRef.current) return;
    const t = window.setTimeout(() => {
      const el = listRef.current?.querySelector(`[data-case-id="${focusCaseId}"]`);
      if (el) {
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.classList.add("flash");
        window.setTimeout(() => el.classList.remove("flash"), 1600);
      }
    }, 80);
    return () => window.clearTimeout(t);
  }, [focusCaseId, focusSeq]);

  if (cases.length === 0) {
    return <div className="drawer-empty">该任务暂无用例数据</div>;
  }

  const dash = <span className="dash">—</span>;

  return (
    <div className="case-tab">
      <div className="case-toolbar">
        <div className="case-stats">
          <span className="cs-total">共 {cases.length} 条</span>
          {Object.entries(stats.pri)
            .sort()
            .map(([p, n]) => (
              <span key={p} className={`pill pill-${PRIORITY_CLS[p] || "sub"}`}>
                {p}×{n}
              </span>
            ))}
          {Object.entries(stats.typ).map(([t, n]) => (
            <span key={t} className="pill pill-sub">
              {t}×{n}
            </span>
          ))}
        </div>
        <div className="case-search">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索用例编号 / 标题 / 模块…"
          />
        </div>
      </div>
      <div className="case-list" ref={listRef}>
        {filtered.length === 0 ? (
          <div className="drawer-empty">无匹配用例</div>
        ) : (
          <div className="case-table-wrap">
            <table className="case-table">
              <thead>
                <tr>
                  <th className="ct-col-id">编号</th>
                  <th className="ct-col-name">标题</th>
                  <th className="ct-col-type">类型</th>
                  <th className="ct-col-pri">优先级</th>
                  <th className="ct-col-pre">前置条件</th>
                  <th className="ct-col-steps">操作步骤 → 预期</th>
                  <th className="ct-col-data">测试数据</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((c) => {
                  const steps = c.steps || [];
                  const exps = c.step_expectations || [];
                  const totalChars = steps.reduce(
                    (n, s, i) => n + (s || "").length + (exps[i] || "").length,
                    0,
                  );
                  const stepsLong = steps.length > COLLAPSED_STEPS || totalChars > COLLAPSED_CHARS;
                  const preLong = (c.pre_condition || "").length > 80;
                  const dataLong = (c.test_data || "").length > 80;
                  const isLong = stepsLong || preLong || dataLong;
                  const isOpen = !!expanded[c.case_id];
                  const collapsed = isLong && !isOpen;
                  const shownSteps = collapsed ? steps.slice(0, COLLAPSED_STEPS) : steps;
                  const toggleBtn = isLong ? (
                    <button
                      type="button"
                      className="ct-toggle"
                      onClick={() =>
                        setExpanded((prev) => ({ ...prev, [c.case_id]: !prev[c.case_id] }))
                      }
                    >
                      {isOpen ? "收起 ▴" : `展开全部（${steps.length} 步）▾`}
                    </button>
                  ) : null;
                  return (
                    <tr key={c.case_id} data-case-id={c.case_id}>
                      <td className="ct-id">{c.case_id}</td>
                      <td className="ct-name">{c.title || dash}</td>
                      <td className="ct-text">{c.case_type || dash}</td>
                      <td className="ct-text">
                        {c.priority ? (
                          <span className={`pill pill-${PRIORITY_CLS[c.priority] || "sub"}`}>{c.priority}</span>
                        ) : (
                          dash
                        )}
                      </td>
                      <td className="ct-text">
                        {c.pre_condition ? (
                          <div className={collapsed && preLong ? "ct-clamp" : ""}>{c.pre_condition}</div>
                        ) : (
                          dash
                        )}
                      </td>
                      <td className="ct-text ct-steps-cell">
                        {steps.length > 0 ? (
                          <>
                            <div className={`ct-steps ${collapsed ? "clamped" : ""}`}>
                              {shownSteps.map((s, i) => (
                                <div key={i} className="ct-step">
                                  <div>
                                    {i + 1}. {s}
                                  </div>
                                  {exps[i] && <div className="ct-step-exp">预期：{exps[i]}</div>}
                                </div>
                              ))}
                              {collapsed && steps.length > COLLAPSED_STEPS && (
                                <div className="ct-step ct-step-more">
                                  还有 {steps.length - COLLAPSED_STEPS} 步未显示…
                                </div>
                              )}
                            </div>
                            {stepsLong && toggleBtn}
                          </>
                        ) : (
                          dash
                        )}
                      </td>
                      <td className="ct-text">
                        {c.test_data ? (
                          <>
                            <div
                              className={`ct-steps ${collapsed && dataLong ? "clamped" : ""}`}
                              title={dataLong ? c.test_data : undefined}
                            >
                              {c.test_data}
                            </div>
                            {steps.length === 0 && dataLong && toggleBtn}
                          </>
                        ) : (
                          dash
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
