"""工作流引擎：任务状态机 + 四 Agent 顺序编排 + 步骤日志。

在后台线程运行（FastAPI BackgroundTasks），前端轮询任务状态即可看到实时进度。
"""
import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path

from sqlalchemy import select, func

from app.core.utils import utcnow

logger = logging.getLogger("workflow.engine")

from app.core.config import UPLOAD_DIR, OUTPUT_DIR, AITF_API_PATH_GUARD
from app.core.db import SessionLocal
from app.models.automation import TestTarget, decrypt_credential
from app.models.conversation import Conversation
from app.models.task import Task, StepLog
from app.models.user import User
from app.services import llm_service
from app.services import llm_pool
from app.services import prompt_service
from app.services import explorer_agent
from app.services import api_path_guard
from app.services.pipeline_lib import cases_to_json
from app.services.web_crawler import PageDesc, pages_to_markdown, crawl_pages_json, run_crawl_sync
from app.services.page_category_sync import sync_page_categories
from src.models.testcase import ensure_case_ids, ensure_compound_titles, RequirementUnit, TestCase
from app.workflow.agents import (
    parser_agent, generator_agent, reviewer_agent, exporter_agent, scripter_agent,
)

# 步骤编排：(name, title, 函数, 流转数据key)
STEPS = [
    ("parser", "解析规格", parser_agent.run_parser, "units"),
    ("generator", "AI 生成用例", generator_agent.run_generator, "cases"),
    ("reviewer", "质量校验", reviewer_agent.run_reviewer, "report"),
    ("exporter", "导出文件", exporter_agent.run_exporter, "files"),
]

# M1 全链路六步编排（kind=e2e）：抓取页面 → 解析需求 → 生成 → 评审 → 脚本 → 导出
# crawler 步骤的函数为 None：需要 db/task 上下文，在循环里单独分发（见 run_task）
STEPS_E2E = [
    ("crawler", "抓取页面", None, "pages"),
    ("parser", "解析需求", parser_agent.run_parser, "units"),
    ("generator", "AI生成用例", generator_agent.run_generator, "cases"),
    ("reviewer", "质量校验", reviewer_agent.run_reviewer, "report"),
    ("scripter", "脚本生成", scripter_agent.run_scripter, "script"),
    ("exporter", "导出文件", exporter_agent.run_exporter, "files"),
]

# M5 探索式测试编排（kind=explore）：ReAct Agent 探索产出用例 → 脚本 → 导出
# explore 步骤的函数为 None：需要 db/task 上下文，在循环里单独分发（同 crawler）
STEPS_EXPLORE = [
    ("explore", "探索式测试", None, "cases"),
    ("scripter", "脚本生成", scripter_agent.run_scripter, "script"),
    ("exporter", "导出文件", exporter_agent.run_exporter, "files"),
]

# M3 计划先行编排：explore 任务首步骤先「生成探索计划」，确认后再自由探索。
# plan 步骤的函数为 None：需要 db/task 上下文，在循环里单独分发（同 explore）。
# 仅当 EXPLORE_PLAN_FIRST=1 时启用（见 _plan_first_enabled）。
STEPS_EXPLORE_PLAN = [
    ("plan", "生成探索计划", None, "plan"),
] + STEPS_EXPLORE


def _plan_first_enabled() -> bool:
    """计划先行开关（EXPLORE_PLAN_FIRST，默认开 "1"；设 "0" 走旧自由探索）。"""
    return os.getenv("EXPLORE_PLAN_FIRST", "1") == "1"


def _prepare_input(task: Task, data_dir: str) -> str:
    """返回供 ParserAgent 读取的文件路径；text 类型落盘为 .md。"""
    base = UPLOAD_DIR / data_dir if data_dir else UPLOAD_DIR
    base.mkdir(parents=True, exist_ok=True)
    if task.source_type == "text":
        p = base / f"{task.id}.md"
        p.write_text(task.input_ref, encoding="utf-8")
        return str(p)
    return str(base / task.input_ref)


def _apply_requirement_naming(db, task: Task, details: str) -> None:
    """解析步骤产出「需求摘要 + 任务名」→ 回写任务名 / 需求摘要 / 会话名。

    - 任务名：前端提交的只是用户原话截断，这里用模型总结的名字覆盖
    - 需求摘要：落到 task.input_summary（供详情页展示）
    - 会话名：仅当该会话下还没有其它任务时改名，避免多任务会话互相覆盖

    全流程防御式：任何异常都吞掉，绝不因为命名失败把任务打成 failed。
    """
    try:
        meta = json.loads(details or "{}")
        if not isinstance(meta, dict):
            return
        title = str(meta.get("title") or "").strip()
        req_summary = str(meta.get("req_summary") or "").strip()
        if not title and not req_summary:
            return

        if req_summary:
            task.input_summary = req_summary
        if title:
            task.name = title
        db.commit()

        conv_id = task.conversation_id
        if title and conv_id:
            siblings = db.execute(
                select(func.count()).select_from(Task).where(
                    Task.conversation_id == conv_id, Task.id != task.id)
            ).scalar_one()
            if siblings == 0:
                conv = db.get(Conversation, conv_id)
                if conv and conv.title != title:
                    conv.title = title
                    db.commit()
    except Exception:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def _commit_progress(db, step: StepLog, task: Task, accumulated: list, *,
                     cur: int, total: int, label: str, cases_so_far: int,
                     snapshot_ok: bool) -> bool:
    """提交一条生成进度（顺带「尽力而为」地刷新过程态快照）；返回更新后的 snapshot_ok。

    V1.3-fix 不变式：无论快照落库是否成功，本函数**绝不抛出**，且**绝不**把 Session 留在
    PendingRollback 状态 —— 过程态快照只是 UI 预览，没有杀死整个任务的权力。

    两条分支：
      ① 写「已产出用例」快照 + commit（仅 snapshot_ok 且 accumulated 非空时）；失败即降级：
         rollback、停用快照、清掉脏属性（否则下次 commit 会再次 flush 触发同一错误）；
      ② 纯提交 step.progress —— 即使快照已停用也必须执行，UI 实时进度不能因快照失败而消失。
    """
    progress_text = (f"正在为第 {cur}/{total} 个子任务生成用例"
                     f"（{label}）· 已生成 {cases_so_far} 条")
    step.progress = progress_text

    if snapshot_ok and accumulated:
        try:
            task.partial_cases_json = cases_to_json(accumulated)
            db.commit()
            return snapshot_ok
        except Exception:  # noqa: BLE001  快照是尽力而为，任何失败都不许外泄
            snapshot_ok = False
            logger.warning("过程态快照落库失败，已停用快照（不影响生成）", exc_info=True)
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
            # rollback 使上面的内存赋值失效；脏属性还会在下次 commit 再次触发 flush → 一并清掉并重挂进度
            task.partial_cases_json = None
            step.progress = progress_text

    try:
        db.commit()
    except Exception:  # noqa: BLE001  纯进度提交自身失败也必须回滚，绝不留 PendingRollback
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    return snapshot_ok


def _read_doc_text(input_path: str) -> str:
    """读取任务输入文档全文（接口路径守卫的事实源）；读不到返回空串。"""
    if not input_path:
        return ""
    try:
        return Path(input_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _apply_api_path_guard(cases, summary: str, details: str, input_path: str):
    """接口路径事实源守卫（P2）：用例里的具体接口路径必须来自接口文档。

    事实源 = 任务输入文档（api 任务即上传的 Swagger/OpenAPI 文件；business
    任务若需求文本里嵌了 Swagger JSON 同样可解析）。解析不出 → 无事实源
    模式：编造的具体接口路径统一占位替换，禁止瞎猜。
    warning 清单写进步骤 details（api_path_guard 键）+ 汇总进 summary，
    全程防御式：守卫自身异常只告警，绝不把任务打成 failed。
    """
    try:
        whitelist = api_path_guard.build_api_whitelist(_read_doc_text(input_path))
        cases, warnings = api_path_guard.guard_api_cases(cases, whitelist)
    except Exception as e:  # noqa: BLE001  守卫异常不影响主流程
        logger.warning("接口路径守卫执行失败（不影响任务）：%s", e)
        return cases, summary, details
    if warnings:
        sample = "; ".join(
            f"{w.get('case')}·{w.get('field')} {w.get('message')}"
            for w in warnings[:5]
        )
        logger.warning("接口路径守卫处理 %d 处：%s", len(warnings), sample)
        summary = f"{summary}；⚠️ 接口路径守卫处理 {len(warnings)} 处（详见步骤详情）"
    try:
        d = json.loads(details or "{}")
        if isinstance(d, dict):
            d["api_path_guard"] = {"fact_source": bool(whitelist), "warnings": warnings}
            details = json.dumps(d, ensure_ascii=False)
    except json.JSONDecodeError:
        pass  # details 非 JSON 时保留原样，warning 已进日志
    return cases, summary, details


def run_task(task_id: str) -> None:
    """执行整个工作流。异常时把任务标记为 failed 并记录错误步骤。"""
    db = SessionLocal()
    t0 = time.time()
    try:
        task = db.get(Task, task_id)
        if not task:
            return
        task.status = "running"
        db.commit()

        data_dir = task.user_data_dir(db)
        out_dir = OUTPUT_DIR / data_dir if data_dir else OUTPUT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)

        # e2e / explore 任务输入由 crawler / explore 步骤现场采集生成，不走文档输入准备
        input_path = "" if task.kind in ("e2e", "explore") else _prepare_input(task, data_dir)

        # ---- V2.4：模型解析（用户配置 > 平台默认 > 服务器 .env > mock 兜底） ----
        owner = db.get(User, task.user_id) if task.user_id else None
        eff = llm_service.resolve_effective(db, owner)
        text_cfg, vision_cfg = eff["text"], eff["vision"]
        # V5.0 P1：模型池优先（多条候选，撞限流自动切换）；池空回落单条生效配置
        llm_client = llm_pool.build_client(db, owner, "text")
        model_desc = llm_pool.describe_model(db, owner, "text") or "未配置可用模型（模拟生成）"

        # ---- V2.4：两段式视觉理解（business 输入里的图片引用） ----
        vision_note = ""
        if task.kind == "business":
            try:
                raw = Path(input_path).read_text(encoding="utf-8")
                refs = llm_service.extract_image_refs(raw)
                if refs:
                    # V5.0 P1：视觉槽同样走模型池（池空回落单条生效配置）
                    vclient = llm_pool.build_client(db, owner, "vision")
                    if vclient is not None:
                        try:
                            new_text, n = llm_service.vision_enrich(raw, vclient)
                            Path(input_path).write_text(new_text, encoding="utf-8")
                            vision_note = f"；视觉模型解析 {n} 张截图"
                        except llm_service.LLMError as e:
                            vision_note = f"；截图解析失败（{e}），已忽略图片"
                    else:
                        vision_note = f"；检测到 {len(refs)} 张图片，未配置图像识别模型已忽略"
            except (OSError, UnicodeDecodeError):
                pass    # 输入不是文本文件（理论不达），跳过

        data: dict = {}

        # 断点续跑：retry 时只保留 parser 的 completed StepLog，从中恢复 units 后跳过
        completed_steps = {
            s.name: s for s in db.execute(
                select(StepLog).where(StepLog.task_id == task_id, StepLog.status == "completed")
            ).scalars().all()
        }

        # ---- V1.3-fix：生成模板覆盖必须在**主线程预取** ----
        # 生成模板的加载发生在 generator 的 ThreadPoolExecutor 工作线程里
        # （case_generator._load_template → _build_prompt）；若在工作线程里查询**共享的
        # 请求级 Session**，多个线程会同时发查询 → 抛
        # `InvalidRequestError: This session is provisioning a new connection; concurrent
        # operations are not permitted`（_progress 的 db.commit() 归还连接时窗口最大）。
        # 故在进入并发之前（此处仍是单线程、单 Session），一次性取出该用户全部 gen 模板
        # 覆盖，工作线程只读内存 dict、零 DB 访问。
        tpl_cache = prompt_service.get_gen_overrides(db, task.user_id)

        # M1：kind=e2e 走全链路六步；M5：kind=explore 走探索三步；其余走现有四步
        if task.kind == "e2e":
            steps = STEPS_E2E
        elif task.kind == "explore":
            # M3 计划先行：默认在探索前先插入「生成探索计划」步骤（确认后继续）
            steps = STEPS_EXPLORE_PLAN if _plan_first_enabled() else STEPS_EXPLORE
        else:
            steps = STEPS

        for name, title, fn, key in steps:
            # 断点续跑：parser 已完成 → 从 StepLog.input_summary 恢复 units，跳过执行
            if name == "parser" and name in completed_steps:
                try:
                    meta = json.loads(completed_steps[name].input_summary or "{}")
                    raw_units = meta.get("units", [])
                    # JSON 反序列化后是 dict 列表，需转回 RequirementUnit 对象
                    data["units"] = [
                        RequirementUnit(**u) if isinstance(u, dict) else u
                        for u in raw_units
                    ]
                    logger.info("断点续跑：跳过 parser，恢复 %d 个测试点", len(data.get("units", [])))
                    continue
                except (json.JSONDecodeError, ValueError, TypeError):
                    logger.warning("断点续跑：parser input_summary 解析失败，重新执行 parser")

            # 断点续跑 / confirm 重入：plan 步骤已完成（plan.json 已落盘）→ 直接跳过
            if name == "plan" and name in completed_steps:
                logger.info("计划先行：任务 %s 的探索计划已生成，跳过 plan 步骤", task_id)
                continue

            step = StepLog(
                task_id=task_id, name=name, title=title,
                status="running", started_at=utcnow(),
            )
            db.add(step)
            db.commit()
            s0 = time.time()
            try:
                if name == "crawler":
                    # ---- M1 crawler：抓取被测系统页面（需要 db/task 上下文，单独分发） ----
                    def _on_page(p: PageDesc) -> None:
                        """每抓完一页 → 更新 StepLog.progress（前端轮询实时可见）。"""
                        step.progress = f"已抓取：{p.title or p.url}"
                        db.commit()

                    target = db.get(TestTarget, task.target_id) if task.target_id else None
                    url = ((target.base_url if target else "") or (task.input_ref or "")).strip()
                    if not url:
                        raise ValueError("e2e 任务缺少被测系统地址（target_id 与 url 均为空）")

                    credentials = None
                    if target and (target.username_enc or target.password_enc):
                        _u = decrypt_credential(target.username_enc)
                        _p = decrypt_credential(target.password_enc)
                        if _u or _p:
                            credentials = {"username": _u, "password": _p}

                    pages: list[PageDesc] = []
                    screenshots: dict[str, str] = {}
                    crawl_login, crawl_mode = "none", "static"
                    crawl_video_rel = ""
                    # 抓取结果落盘：任务目录 pages.json（结构缓存）+ uploads 页面摘要 md（解析输入）
                    task_out = out_dir / task.id
                    task_out.mkdir(parents=True, exist_ok=True)
                    if credentials:
                        # 有凭据 → Playwright 真实登录探索 + 截图；不可用时 crawler 内部降级静态抓取
                        result = run_crawl_sync(url, credentials, on_page=_on_page,
                                                screenshot_dir=str(task_out / "pages"))
                        pages, screenshots = result.pages, result.screenshots
                        crawl_login, crawl_mode = result.login, result.mode
                        # 探索录屏归档：移到任务目录 videos/explore.webm（与 pages/ 同级）
                        if result.video and os.path.isfile(result.video):
                            try:
                                videos_dir = task_out / "videos"
                                videos_dir.mkdir(exist_ok=True)
                                shutil.move(result.video, str(videos_dir / "explore.webm"))
                                crawl_video_rel = "videos/explore.webm"
                            except OSError as e:
                                logger.warning("探索录屏归档失败（%s），本次无录屏可播", e)
                        # 截图路径回填为相对任务目录的相对路径（pages.json 里可关联）
                        for p in pages:
                            sp = screenshots.get(p.url)
                            if sp:
                                p.screenshot = os.path.relpath(sp, task_out)
                    else:
                        pages = run_crawl_sync(url, credentials, on_page=_on_page).pages
                    (task_out / "pages.json").write_text(crawl_pages_json(pages), encoding="utf-8")
                    up_base = UPLOAD_DIR / data_dir if data_dir else UPLOAD_DIR
                    up_base.mkdir(parents=True, exist_ok=True)
                    md_path = up_base / f"{task.id}.pages.md"
                    md_path.write_text(pages_to_markdown(pages), encoding="utf-8")

                    # 被测系统上回写最近一次抓取缓存（防御式，失败不影响主流程）
                    if target:
                        try:
                            target.pages_json = crawl_pages_json(pages)
                            db.commit()
                        except Exception:  # noqa: BLE001
                            db.rollback()
                        # 页面 2 级自动派生（方案 C）：页面挂为站点下的自动分类节点。
                        # 防御式：同步失败只告警，绝不影响主流程（commit 由此处负责）。
                        if target.user_id:
                            try:
                                synced = sync_page_categories(db, target.user_id, target)
                                db.commit()
                                if synced.get("created"):
                                    logger.info("页面自动分类派生完成：target=%s 新增 %s 个",
                                                target.id, synced["created"])
                            except Exception:  # noqa: BLE001
                                db.rollback()
                                logger.warning(
                                    "页面自动分类派生失败（target=%s），已跳过不影响主流程",
                                    target.id)

                    data["pages"] = pages
                    data["pages_md"] = str(md_path)
                    out = pages
                    summary = f"共抓取 {len(pages)} 个页面（{url}）"
                    if credentials and crawl_mode == "static":
                        summary += "（JS 渲染探索不可用，已降级静态抓取）"
                    details = json.dumps(
                        {"url": url, "login": crawl_login, "mode": crawl_mode,
                         "video": crawl_video_rel,
                         "pages": [{"url": p.url, "title": p.title,
                                    "screenshot": p.screenshot} for p in pages]},
                        ensure_ascii=False)
                elif name == "plan":
                    # ---- M3 计划先行：LLM 产出 3~5 条业务流计划 → 落盘 plan.json ----
                    target = db.get(TestTarget, task.target_id) if task.target_id else None
                    url = ((target.base_url if target else "") or (task.input_ref or "")).strip()
                    if not url:
                        raise ValueError("explore 任务缺少被测系统地址（target_id 与 url 均为空）")

                    def _on_plan_progress(msg: str) -> None:
                        step.progress = msg
                        db.commit()

                    plan_result = explorer_agent.generate_explore_plan(
                        url, goal=task.name or "", llm_client=llm_client,
                        out_dir=str(out_dir / task.id), task_id=task.id,
                        progress_cb=_on_plan_progress)
                    out = plan_result["flows"]
                    summary = plan_result["summary"]
                    details = json.dumps(plan_result["details"], ensure_ascii=False)
                elif name == "explore":
                    # ---- M5 explore：ReAct Agent 探索产出用例（复用 e2e 的 target/凭据解析） ----
                    target = db.get(TestTarget, task.target_id) if task.target_id else None
                    url = ((target.base_url if target else "") or (task.input_ref or "")).strip()
                    if not url:
                        raise ValueError("explore 任务缺少被测系统地址（target_id 与 url 均为空）")

                    credentials = None
                    if target and (target.username_enc or target.password_enc):
                        _u = decrypt_credential(target.username_enc)
                        _p = decrypt_credential(target.password_enc)
                        if _u or _p:
                            credentials = {"username": _u, "password": _p}

                    task_out = out_dir / task.id
                    task_out.mkdir(parents=True, exist_ok=True)

                    # ---- M3 计划先行：已确认的探索计划 → 注入 run_explore 引导决策 ----
                    plan = None
                    if _plan_first_enabled():
                        loaded = explorer_agent.load_explore_plan(str(task_out))
                        if loaded is not None and not loaded.get("confirmed"):
                            # 异常重入（plan 未确认却到了 explore 步骤）→ 重新暂停等确认。
                            # 正常路径由 confirm API 删掉暂停步骤后再入队，不会走到这里。
                            step.status = "awaiting_confirm"
                            step.progress = "探索计划已生成，请确认业务流计划后开始探索"
                            db.commit()
                            logger.info("计划先行：任务 %s 的计划未确认，重新暂停等待确认", task_id)
                            return
                        if loaded is not None and loaded.get("confirmed"):
                            plan = loaded

                    def _on_explore_step(msg: str) -> None:
                        """每完成一步 → 更新 StepLog.progress（前端轮询实时可见探索时间线）。"""
                        step.progress = msg
                        db.commit()

                    explore_kwargs: dict = {}
                    if plan is not None:
                        explore_kwargs["plan"] = plan
                    outcome = explorer_agent.run_explore(
                        url, credentials, out_dir=str(task_out),
                        llm_client=llm_client, goal=task.name or "",
                        progress_cb=_on_explore_step, **explore_kwargs)

                    # 探索产出的用例照常走下游 scripter → exporter（预算超限也收敛交付）
                    # dict → TestCase 对象（下游 cases_to_json/ensure_* 与 e2e 链路同口径）
                    data["cases"] = [TestCase(**c) for c in outcome.cases]
                    pages_md_text = explorer_agent.explore_pages_md(url, outcome)
                    data["pages_md"] = pages_md_text
                    # V5.16 摘要落盘：explore/pages.md 作为「重新生成脚本」的事实源
                    # （此前 pages_md 只在内存，任务跑完即丢，旧任务无法重生成脚本）
                    try:
                        (task_out / "explore").mkdir(parents=True, exist_ok=True)
                        (task_out / "explore" / "pages.md").write_text(
                            pages_md_text, encoding="utf-8")
                    except OSError as e:
                        logger.warning("任务 %s 页面摘要落盘失败（不影响主流程）：%s", task_id, e)
                    data["report"] = {
                        "explore": {"url": url, "login": outcome.login,
                                    "stop_reason": outcome.stop_reason,
                                    "steps": len(outcome.steps),
                                    "cases_submitted": len(outcome.cases)}}
                    out = data["cases"]
                    summary = outcome.summary
                    details = json.dumps(outcome.details, ensure_ascii=False)
                elif name == "parser":
                    if task.kind == "e2e":
                        # e2e：解析输入从文档文本换成页面结构摘要，复用 business 提示词思路
                        out, summary, details = fn(data["pages_md"], "business", llm_client)
                    else:
                        out, summary, details = fn(input_path, task.kind, llm_client)
                    if vision_note:
                        summary = f"{summary}{vision_note}"
                elif name == "generator":
                    # V1.3：子任务已并发生成，多个线程会同时回进度。共用一个请求级 Session，
                    # 必须把「写 StepLog 进度 + 累积用例 + commit」整体串行化，否则并发 commit 出错。
                    progress_lock = threading.Lock()
                    accumulated: list = []
                    # V1.3-fix：过程态快照是「尽力而为」的 UI 预览，没有杀死任务的权力。
                    # 首次落库失败（如 TEXT 溢出 DataError）即停用快照，并保证 Session 一定被回滚到
                    # 可用态（progress_cb 的异常会被 generator 的 _emit 吞掉，没人替我们 rollback）。
                    snapshot_ok = True

                    def _progress(cur: int, total: int, unit_name: str,
                                  cases_so_far: int, new_cases=None) -> None:
                        """每个子任务完成 → 更新进度（+ 尽力而为地刷新「已产出用例」快照）。"""
                        nonlocal snapshot_ok
                        with progress_lock:
                            if new_cases:
                                accumulated.extend(new_cases)
                            snapshot_ok = _commit_progress(
                                db, step, task, accumulated,
                                cur=cur, total=total, label=unit_name,
                                cases_so_far=cases_so_far, snapshot_ok=snapshot_ok)

                    # V5.10：任务属主在「提示词」弹窗自定义的生成模板 → 注入优先于内置。
                    # V1.3-fix：本函数运行在 generator 的**工作线程**里，**绝不允许**触碰
                    # 共享 Session —— 只读主线程预取的 `tpl_cache`（key→content），零 DB 访问。
                    # kind 归一化与 prompt_service.get_gen_override 完全一致：
                    # api/action → api，其余 → req。
                    def _template_loader(kind: str, role: str) -> str | None:
                        norm = "api" if kind in ("api", "action") else "req"
                        return tpl_cache.get(prompt_service.gen_key(norm, role))

                    out, summary, details = fn(
                        data["units"], llm_client, model_desc, _progress,
                        getattr(task, "roles", None), template_loader=_template_loader)
                    # P2 接口路径事实源守卫：接口/业务用例生成后、落库前校验
                    # （e2e/explore 用例来自真实页面探索，不走文档事实源，不拦截）
                    if task.kind in ("api", "business") and AITF_API_PATH_GUARD:
                        out, summary, details = _apply_api_path_guard(
                            out, summary, details, input_path)
                elif name == "reviewer":
                    out, summary, details = fn(data["cases"], llm_client)
                elif name == "scripter":
                    # M1 占位：不真生成脚本（M2 实现），走通流程保持六步可观测
                    out, summary, details = fn(
                        data.get("pages_md", ""), data["cases"], str(out_dir / task.id))
                else:  # exporter
                    fmts = [f.strip() for f in task.formats.split(",") if f.strip()]
                    out, summary, details = fn(data["cases"], str(out_dir / task.id), fmts)
                data[key] = out
                step.status = "completed"
                step.output_summary = summary
                step.input_summary = details or ""
                step.finished_at = utcnow()
                step.duration_ms = round((time.time() - s0) * 1000, 1)
                db.commit()
                # 解析步骤顺带回写任务名 / 需求摘要 / 会话名（失败不影响主流程）
                if name == "parser":
                    _apply_requirement_naming(db, task, details)
                if name == "plan":
                    # ---- M3 计划先行：step 粒度暂停（不动全局任务状态枚举）----
                    # 任务保持 running；探索步骤标记 awaiting_confirm；引擎退出。
                    # 用户在 POST /tasks/{id}/explore-plan/confirm 确认（可编辑）后，
                    # API 覆盖 plan.json（confirmed=true）、删掉本暂停步骤并重新入队续跑。
                    db.add(StepLog(
                        task_id=task_id, name="explore", title="探索式测试",
                        status="awaiting_confirm", started_at=utcnow(),
                        progress="探索计划已生成，请确认业务流计划后开始探索",
                    ))
                    db.commit()
                    logger.info("计划先行：任务 %s 探索计划已生成，暂停等待用户确认", task_id)
                    return
            except Exception as e:  # noqa: BLE001
                # 失败可见性（V1.3-fix）：此前这里一句日志都没有 → 排查全靠 DB 反查（「黑盒」主因之一）。
                # logger.exception 落在 except 上下文内，自动带上完整堆栈。
                logger.exception("工作流步骤失败 task=%s step=%s", task_id, name)
                try:
                    db.rollback()
                except Exception:  # noqa: BLE001
                    pass
                step.status = "failed"
                step.error = str(e)
                step.finished_at = utcnow()
                step.duration_ms = round((time.time() - s0) * 1000, 1)
                try:
                    db.commit()
                    task.status = "failed"
                    # 失败也是终态：落 finished_at / duration_ms，否则界面显示 0.0s / 空白
                    task.finished_at = utcnow()
                    task.duration_ms = round((time.time() - t0) * 1000, 1)
                    db.commit()
                except Exception:  # noqa: BLE001
                    logger.exception("失败状态落库失败 task=%s step=%s", task_id, name)
                return

        cases = data["cases"]
        cases = ensure_case_ids(cases)  # 补全缺失的用例ID（TC-xxx 序号）
        cases = ensure_compound_titles(cases)  # 标题补齐为 `动作 -> 预期` 复合形式
        task.status = "completed"
        task.cases_count = len(cases)
        task.cases_json = cases_to_json(cases)
        # V1.3：过程态快照功成身退（前端改用正式 cases_json，避免两处数据源并存）
        task.partial_cases_json = None
        task.report_json = json.dumps(data["report"], ensure_ascii=False)
        task.finished_at = utcnow()
        task.duration_ms = round((time.time() - t0) * 1000, 1)
        db.commit()
    finally:
        db.close()
