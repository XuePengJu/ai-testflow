/**
 * api client：平移自旧前端 api() 封装（frontend-legacy/index.html）。
 *
 * 行为契约（V2.1 分级加密，逐条对齐旧实现）：
 * 1. 有 token → Authorization: Bearer
 * 2. cryptoOn（token+encKey+非 admin）→ JSON 请求体加密为 {enc:...}；FormData 保持明文
 * 3. 401 → 默认清登录态 + toast + 1.2s 后重载；keep401=true 时原样返回由调用方处理
 * 4. 响应 {"enc":...}（单键）→ 透明解密重建 Response；无密钥遇密文 → 重新登录
 */
import { aesGcmEncrypt, aesGcmDecrypt } from "../crypto/aesGcm";
import { getAuthSnapshot, type AuthSnapshot } from "../contexts/authState";
import type {
  ExecutionRunOut,
  ExecutionStartResp,
  QualityHistoryPoint,
  QualityRunStatus,
  QualitySummaryResp,
  TaskPagesResp,
} from "../types";

export const API = "/api";
/** 子路径部署前缀（window.__AITF_API_BASE__，单源部署为空串）。与 ai-testgen 对齐。 */
export const RAW_API_BASE = (typeof window !== "undefined" && (window as unknown as { __AITF_API_BASE__?: string }).__AITF_API_BASE__) || "";
export const API_BASE = RAW_API_BASE.replace(/\/+$/, "");
export function withBase(path: string): string { return API_BASE ? API_BASE + path : path; }

function cryptoOn(snap: AuthSnapshot): boolean {
  return !!(snap.token && snap.encKey && snap.me && snap.me.role !== "admin");
}

export interface ApiOptions extends Omit<RequestInit, "body"> {
  body?: BodyInit | null;
  /** true：401 不强制登出，由调用方处理（如改密"旧密码错误"） */
  keep401?: boolean;
}

export async function api(path: string, opts: ApiOptions = {}): Promise<Response> {
  const snap = getAuthSnapshot();
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) };
  if (snap.token) headers["Authorization"] = "Bearer " + snap.token;

  let o: RequestInit & { keep401?: boolean } = { ...opts };
  const keep401 = !!opts.keep401;
  delete (o as Record<string, unknown>).keep401;

  // 字符串 body 一律声明 JSON（admin 不加密时同样需要，否则 text/plain → 422）；
  // 加密开启时再把明文 JSON 包成 {enc:...}
  if (opts.body && typeof opts.body === "string") {
    headers["Content-Type"] = "application/json";
    if (cryptoOn(snap)) {
      o = { ...o, body: JSON.stringify({ enc: aesGcmEncrypt(snap.encKey!, opts.body) }) };
    }
  }
  o = { ...o, headers };

  const r = await fetch(path, o);

  if (r.status === 401) {
    if (keep401) {
      // keep401：原样交给调用方，但密文体先透明解密（如改密码"旧密码错误"detail）
      try {
        const d = await r.clone().json();
        if (cryptoOn(snap) && d && d.enc && typeof d.enc === "string") {
          return new Response(aesGcmDecrypt(snap.encKey!, d.enc), {
            status: r.status,
            statusText: r.statusText,
            headers: r.headers,
          });
        }
      } catch {
        /* 非 JSON 响应体，原样返回 */
      }
      return r;
    }
    let detail = "";
    try {
      let d = await r.clone().json();
      if (cryptoOn(snap) && d && d.enc) {
        try {
          d = JSON.parse(aesGcmDecrypt(snap.encKey!, d.enc));
        } catch {
          /* 解不开就当没有 detail */
        }
      }
      detail = (d && d.detail) || "";
    } catch {
      /* 非 JSON 响应体 */
    }
    window.dispatchEvent(new CustomEvent("aitf-logout-invalid"));
    toast(detail || "登录已失效，请重新登录");
    setTimeout(() => location.reload(), 1200);
    throw new Error(detail || "401");
  }

  // 加密响应 {"enc": ...} 统一处理：有密钥→透明解密；无密钥（版本升级等边界）→重新登录
  if ((r.headers.get("content-type") || "").includes("application/json")) {
    try {
      const d = await r.clone().json();
      if (d && typeof d === "object" && "enc" in d && Object.keys(d).length === 1) {
        if (!cryptoOn(snap)) {
          window.dispatchEvent(new CustomEvent("aitf-logout-invalid"));
          toast("登录状态需要刷新，请重新登录");
          setTimeout(() => location.reload(), 1200);
          throw new Error("no-key");
        }
        return new Response(aesGcmDecrypt(snap.encKey!, d.enc), {
          status: r.status,
          statusText: r.statusText,
          headers: r.headers,
        });
      }
    } catch (e) {
      if (e instanceof Error && e.message === "no-key") throw e;
    }
  }
  return r;
}

/** 轻量 toast（事件驱动，避免为 client 引入 React 依赖环） */
export function toast(msg: string): void {
  window.dispatchEvent(new CustomEvent("aitf-toast", { detail: msg }));
}

/**
 * M4：JSON 便捷封装。ok → 解析返回；非 ok → toast 错误 detail 并返回 null。
 * 统一处理 422 数组校验信息（避免显示 [object Object]）。
 */
export async function apiJson<T>(path: string, opts: ApiOptions = {}): Promise<T | null> {
  let r: Response;
  try {
    r = await api(path, opts);
  } catch {
    return null;
  }
  if (!r.ok) {
    let detail = `HTTP ${r.status}`;
    try {
      const d = (await r.json()) as { detail?: unknown };
      if (typeof d.detail === "string") detail = d.detail;
      else if (Array.isArray(d.detail)) {
        const first = d.detail[0] as { msg?: string } | undefined;
        detail = first?.msg || detail;
      }
    } catch {
      /* 非 JSON 错误体 */
    }
    toast(detail);
    return null;
  }
  if (r.status === 204) return null;
  try {
    return (await r.json()) as T;
  } catch {
    return null;
  }
}

/**
 * M3：任务导出文件下载。GET /api/tasks/{id}/download?fmt=xlsx|json|xmind
 * - FileResponse 二进制流，中间件只加密 JSON → 响应天然明文透传
 * - GET 无请求体，不受请求侧加密影响；仅需 Bearer
 */
export async function downloadTaskFile(taskId: string, fmt: string, taskName: string): Promise<void> {
  const snap = getAuthSnapshot();
  const headers: Record<string, string> = {};
  if (snap.token) headers["Authorization"] = "Bearer " + snap.token;
  const r = await fetch(`${API}/tasks/${taskId}/download?fmt=${encodeURIComponent(fmt)}`, { headers });
  if (!r.ok) {
    let detail = `下载失败（HTTP ${r.status}）`;
    try {
      const d = await r.json();
      if (d && typeof d.detail === "string") detail = d.detail;
    } catch { /* 非 JSON 错误体 */ }
    toast(detail);
    return;
  }
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${taskName || taskId}.${fmt}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/* ===== M0 质量看板（admin-only，与 app/api/quality.py 对齐） ===== */

/** 最新聚合结果（未运行过时 exists=false，前端渲染空态） */
export function getQualitySummary(): Promise<QualitySummaryResp | null> {
  return apiJson<QualitySummaryResp>(`${API}/quality/summary`);
}

/** 后台触发一轮完整测试（pytest + e2e + 聚合）；运行中调用返回 409 → null */
/** 运行范围：全部缺省=全量；unit/api 不勾不跑；e2e true=全部套件 / 数组=m1~m5 子集 / []=跳过 */
export interface QualityRunScope {
  unit?: boolean | null;
  api?: boolean | null;
  e2e?: boolean | string[] | null;
}

export function startQualityRun(scope?: QualityRunScope): Promise<{ run_id: string; status: string; plan?: unknown } | null> {
  return apiJson<{ run_id: string; status: string; plan?: unknown }>(
    `${API}/quality/run`,
    { method: "POST", body: JSON.stringify(scope ?? {}) },
  );
}

/** 当次（或最近一次）运行状态与阶段进度 */
export function getQualityRunStatus(): Promise<QualityRunStatus | null> {
  return apiJson<QualityRunStatus>(`${API}/quality/run/status`);
}

/** 趋势数组（时间升序，最多近 30 次） */
export function getQualityHistory(): Promise<QualityHistoryPoint[] | null> {
  return apiJson<QualityHistoryPoint[]>(`${API}/quality/history`);
}

/* ===== M3 自动化执行（契约 3，与 app/api/automation 对齐） ===== */

/** POST /api/tasks/{task_id}/run-auto：触发执行。无 cases_json→400、进行中→409（均已由 apiJson toast） */
export function runTaskAuto(taskId: string): Promise<ExecutionStartResp | null> {
  return apiJson<ExecutionStartResp>(`${API}/tasks/${taskId}/run-auto`, { method: "POST" });
}

/** V5.16 重新生成脚本响应 */
export interface RegenAutoResp {
  task_id: string;
  auto_dir: string;
  summary: string;
  files: number;
  errors: number;
  cases: number;
  pages_guarded: boolean;
}

/** POST /api/tasks/{task_id}/regen-auto：重新生成自动化脚本（同步 10~30s；覆盖旧脚本，执行历史保留） */
export function regenTaskAuto(taskId: string): Promise<RegenAutoResp | null> {
  return apiJson<RegenAutoResp>(`${API}/tasks/${taskId}/regen-auto`, { method: "POST" });
}

/** GET /api/tasks/{task_id}/executions：执行列表（新→旧） */
export function getTaskExecutions(taskId: string): Promise<ExecutionRunOut[] | null> {
  return apiJson<ExecutionRunOut[]>(`${API}/tasks/${taskId}/executions`);
}

/** GET /api/executions/{run_id}：执行详情（running 时只带 progress/total，report 为 null） */
export function getExecution(runId: string): Promise<ExecutionRunOut | null> {
  return apiJson<ExecutionRunOut>(`${API}/executions/${runId}`);
}

/** POST /api/executions/{run_id}/retry：复制配置建新 run；原 run 运行中→409（apiJson toast） */
export function retryExecution(runId: string): Promise<ExecutionStartResp | null> {
  return apiJson<ExecutionStartResp>(`${API}/executions/${runId}/retry`, { method: "POST" });
}

/** 附属文件 URL（截图/trace）。path 为 run 内相对路径（契约白名单 shots/、trace/），逐段编码防注入 */
export function executionFileUrl(runId: string, path: string): string {
  return `${API}/executions/${runId}/files/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/**
 * M3：截图等图片取流。<img> 标签无法携带 Bearer 头，统一 fetch blob → objectURL。
 * 返回的 URL 由调用方负责 URL.revokeObjectURL 释放。
 */
export async function fetchExecutionImage(runId: string, path: string): Promise<string | null> {
  try {
    const r = await api(executionFileUrl(runId, path));
    if (!r.ok) return null;
    return URL.createObjectURL(await r.blob());
  } catch {
    return null;
  }
}

/* ===== 页面探索可视化（与 app/api/automation.py pages 端点对齐） ===== */

/** GET /api/tasks/{task_id}/pages：页面探索结果（无产物时后端返回空数组，不报错） */
export function fetchTaskPages(taskId: string): Promise<TaskPagesResp | null> {
  return apiJson<TaskPagesResp>(`${API}/tasks/${taskId}/pages`);
}

/**
 * 页面探索截图取流（与 fetchExecutionImage 同模式：<img> 无法带 Bearer，fetch blob → objectURL）。
 * name 为截图文件名（page-001.png）；404（无截图）等失败返回 null，由调用方渲染占位。
 */
export async function fetchPageScreenshot(taskId: string, name: string): Promise<string | null> {
  try {
    const r = await api(`${API}/tasks/${taskId}/pages/screenshot/${encodeURIComponent(name)}`);
    if (!r.ok) return null;
    return URL.createObjectURL(await r.blob());
  } catch {
    return null;
  }
}

/**
 * 探索实时画面取流（GET /api/tasks/{task_id}/live-shot，返回 explore/ 下序号最大的 step-NNN.png）。
 * 与 fetchPageScreenshot 同模式：<img> 无法带 Bearer，fetch blob → objectURL。
 * 404（尚无截图：探索未出第一步 / 任务未跑）等失败返回 null，由调用方渲染占位并等下一轮轮询。
 * 返回的 objectURL 由调用方负责 URL.revokeObjectURL 释放（LiveShotView 每轮刷新前释放上一张）。
 */
export async function fetchTaskLiveShot(taskId: string): Promise<string | null> {
  try {
    const r = await api(`${API}/tasks/${taskId}/live-shot`);
    if (!r.ok) return null;
    return URL.createObjectURL(await r.blob());
  } catch {
    return null;
  }
}

/**
 * 探索录屏取流（GET /api/tasks/{task_id}/video，webm blob → objectURL，同截图鉴权模式）。
 * 404（无录屏：静态抓取 / 旧任务）等失败返回 null，由调用方隐藏播放入口。
 */
export async function fetchTaskVideo(taskId: string): Promise<string | null> {
  try {
    const r = await api(`${API}/tasks/${taskId}/video`);
    if (!r.ok) return null;
    return URL.createObjectURL(await r.blob());
  } catch {
    return null;
  }
}

/* ===== M3 计划先行（与 app/api/tasks.py 的 explore-plan 端点对齐） ===== */

/** 探索计划的单条业务流（每条：名称 + 操作步骤描述数组） */
export interface ExplorePlanFlow {
  name: string;
  steps: string[];
}

/** GET /api/tasks/{task_id}/explore-plan 响应（exists=false = 尚未生成计划） */
export interface ExplorePlanResp {
  exists: boolean;
  confirmed: boolean;
  goal?: string;
  entry_url?: string;
  flows: ExplorePlanFlow[];
}

/** 读取任务探索计划与确认状态（计划先行关闭 / 未跑到 plan 步骤时 exists=false） */
export function fetchExplorePlan(taskId: string): Promise<ExplorePlanResp | null> {
  return apiJson<ExplorePlanResp>(`${API}/tasks/${taskId}/explore-plan`);
}

/**
 * 确认（可编辑后的）探索计划：POST /api/tasks/{task_id}/explore-plan/confirm。
 * body 只回传勾选的业务流；成功后任务恢复执行，调用方刷新任务列表即可看到续跑。
 */
export function confirmExplorePlan(
  taskId: string,
  flows: ExplorePlanFlow[],
): Promise<{ ok: boolean; confirmed: boolean; flows: ExplorePlanFlow[] } | null> {
  return apiJson<{ ok: boolean; confirmed: boolean; flows: ExplorePlanFlow[] }>(
    `${API}/tasks/${taskId}/explore-plan/confirm`,
    { method: "POST", body: JSON.stringify({ flows }) },
  );
}
