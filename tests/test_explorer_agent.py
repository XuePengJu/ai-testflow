"""M5 探索式测试 Agent 单测：ReAct 全链路（fake LLM + fake 浏览器）、护栏、预算收敛、
任务链路接入（engine explore 分支 + create_task kind=explore）、真实 Playwright file:// 冒烟。"""
import json
import uuid
from pathlib import Path

import pytest

from app.services import explorer_agent
from app.services.explorer_agent import (
    ExploreOutcome,
    check_case_paths,
    extract_case_paths,
    is_dangerous,
    parse_decision,
    run_explore,
)

# ---- 测试夹具：fake 浏览器（内存页面图）与 fake LLM（脚本化决策序列） ----

ENTRY = "https://demo.test/"
FORM = "https://demo.test/goods/new"


class FakePage:
    """内存中的一页：元素列表 + 链接跳转关系。"""

    def __init__(self, url: str, title: str, elements: list[dict], links: dict | None = None):
        self.url = url
        self.title = title
        self.elements = elements          # [{"ref","role","name"}]
        self.links = links or {}          # 元素 name → 目标 url


class FakeBrowser:
    """与 BrowserSession 同方法协议的假浏览器（不发真实请求、不起进程）。"""

    def __init__(self, pages: dict[str, FakePage], entry: str):
        self.pages = pages
        self.current = entry
        self.registry: dict[str, dict] = {}
        self.storage_saved = ""

    @property
    def url(self) -> str:
        return self.current

    @property
    def title(self) -> str:
        return self.pages[self.current].title

    def goto(self, url: str) -> tuple[bool, str]:
        if url not in self.pages:
            return False, f"打开失败：未知页面 {url}"
        self.current = url
        return True, "ok"

    def back(self) -> tuple[bool, str]:
        return True, "ok"

    def snapshot(self) -> tuple[str, dict[str, dict]]:
        page = self.pages[self.current]
        lines = [f"URL：{page.url}", f"标题：{page.title}"]
        self.registry = {}
        for i, el in enumerate(page.elements, start=1):
            ref = el["ref"]
            self.registry[ref] = {"role": el["role"], "name": el["name"],
                                  "css": f"#fake-{ref}", "href": el.get("href", "")}
            lines.append(f"[{ref}] {el['role']} {el['name']}")
        return "\n".join(lines), dict(self.registry)

    def click(self, ref: str) -> tuple[bool, str]:
        info = self.registry.get(ref)
        if info is None:
            return False, f"ref {ref} 无效"
        target = self.pages[self.current].links.get(info["name"])
        if target:
            self.current = target
        return True, "ok"

    def fill(self, fields: list[dict]) -> tuple[bool, str]:
        for f in fields:
            if str(f.get("ref")) not in self.registry:
                return False, f"ref {f.get('ref')} 无效"
        return True, "ok"

    def screenshot(self, path: str) -> tuple[bool, str]:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"\x89PNG-fake")
        return True, "ok"

    def try_login(self, credentials: dict) -> str:
        # 当前页有「密码」输入框则视为登录成功（模拟 web_crawler 的启发式判定）
        has_pwd = any("密码" in el["name"] for el in self.pages[self.current].elements)
        return "success" if has_pwd else "none"

    def save_storage_state(self, path: str) -> str:
        self.storage_saved = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("{}", encoding="utf-8")
        return path

    def close(self) -> None:
        pass


class FakeLLM:
    """按脚本依次吐出决策 JSON 的假 LLM（记录每次调用）。"""

    def __init__(self, decisions: list[dict]):
        self.decisions = list(decisions)
        self.calls: list[list] = []

    def chat(self, messages: list, **kwargs) -> str:
        self.calls.append(messages)
        d = self.decisions.pop(0)
        return json.dumps(d, ensure_ascii=False)


class RecordingBrowser(FakeBrowser):
    """可脚本化 goto 结果、记录 back 调用、可模拟错误页的 Fake 浏览器扩展。

    仅测试内使用，不改生产 BrowserSession 协议：
    - goto_results：url → (ok, msg)，命中时按脚本返回（模拟 404 等）
    - error_hint_text：非空时 error_hint() 返回它（模拟落入错误页）
    """

    def __init__(self, pages: dict[str, FakePage], entry: str,
                 goto_results: dict[str, tuple[bool, str]] | None = None,
                 error_hint_text: str = ""):
        super().__init__(pages, entry)
        self.goto_calls: list[str] = []
        self.back_calls = 0
        self._goto_results = dict(goto_results or {})
        self.error_hint_text = error_hint_text

    def goto(self, url: str) -> tuple[bool, str]:
        self.goto_calls.append(url)
        if url in self._goto_results:
            ok, msg = self._goto_results[url]
            if ok:
                self.current = url
            return ok, msg
        return super().goto(url)

    def back(self) -> tuple[bool, str]:
        self.back_calls += 1
        return True, "ok"

    def error_hint(self) -> str:
        return self.error_hint_text


def _demo_pages() -> dict[str, FakePage]:
    """两页小站：首页（链接 + 危险按钮场景由单测按需增删）→ 商品表单页。"""
    return {
        ENTRY: FakePage(ENTRY, "首页", [
            {"ref": "e1", "role": "link", "name": "商品管理"},
            {"ref": "e2", "role": "button", "name": "新增商品"},
        ], links={"商品管理": FORM}),
        FORM: FakePage(FORM, "商品表单", [
            {"ref": "e1", "role": "textbox", "name": "商品名称"},
            {"ref": "e2", "role": "button", "name": "保存"},
        ]),
    }


_GOOD_CASE = {
    "title": "新增商品",
    "module": "商品管理",
    "case_type": "正向",
    "priority": "P1",
    "pre_condition": "已登录",
    "steps": ["打开商品表单", "填写商品名称", "点击保存"],
    "step_expectations": ["表单展示", "名称回显", "保存成功"],
    "expected": "商品保存成功",
    "test_data": "测试商品A",
}


# ---- 1. 决策解析与用例归一化（纯函数） ----

def test_parse_decision_accepts_fenced_json():
    raw = "```json\n{\"reason\": \"看页面\", \"tool\": \"browser_snapshot\", \"args\": {}}\n```"
    plan = parse_decision(raw)
    assert plan["tool"] == "browser_snapshot"


def test_parse_decision_rejects_garbage():
    with pytest.raises(ValueError):
        parse_decision("我想点击登录按钮")   # 无 JSON
    with pytest.raises(ValueError):
        parse_decision('{"reason": "缺 tool"}')  # 缺 tool 字段


def test_normalize_case_fallback_and_drop():
    from app.services.explorer_agent import _normalize_case
    c = _normalize_case({"title": "非法类型用例", "case_type": "不知道", "priority": "P9",
                         "steps": ["步骤一", ""]})
    assert c["case_type"] == "正向" and c["priority"] == "P1"
    assert c["step_expectations"] == ["步骤一预期兜底"] or c["step_expectations"]  # 逐步预期有兜底
    assert _normalize_case({"title": ""}) is None       # 缺标题丢弃
    assert _normalize_case("not-a-dict") is None


def test_is_dangerous_keywords():
    assert is_dangerous("删除商品") == "删除"
    assert is_dangerous("确认支付") == "支付"
    assert is_dangerous("Logout") == "logout"
    assert is_dangerous("保存") == ""


# ---- 2. ReAct 全链路（fake LLM + fake 浏览器） ----

def test_full_react_loop_produces_cases(tmp_path):
    """导航 → 快照 → 点击 → 填表 → submit_cases(done) 全链路：用例落袋、步骤留痕、截图落盘。"""
    llm = FakeLLM([
        {"reason": "先看首页", "tool": "browser_snapshot", "args": {}},
        {"reason": "进入商品表单", "tool": "browser_click", "args": {"ref": "e1"}},
        {"reason": "填商品名", "tool": "browser_fill",
         "args": {"fields": [{"ref": "e1", "value": "测试商品A"}]}},
        {"reason": "功能流探索充分", "tool": "submit_cases",
         "args": {"cases": [_GOOD_CASE], "done": True}},
    ])
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          goal="探索商品管理", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))

    assert outcome.stop_reason == "done"
    assert len(outcome.cases) == 1
    case = outcome.cases[0]
    assert case["title"] == "新增商品" and case["case_type"] == "正向"
    assert case["step_expectations"] == ["表单展示", "名称回显", "保存成功"]
    # 步骤留痕：入口打开 + 4 个 LLM 决策步
    assert len(outcome.steps) == 5
    assert [s["action"] for s in outcome.steps] == [
        "browser_navigate", "browser_snapshot", "browser_click", "browser_fill", "submit_cases"]
    # 每步含 URL / 动作 / LLM 理由 / 截图相对路径，截图文件真实落盘
    for s in outcome.steps:
        assert s["url"] and s["action"] and s["reason"]
        assert s["screenshot"].startswith("explore/step-")
        assert (tmp_path / s["screenshot"]).is_file()
    # details 可 JSON 序列化（StepLog.input_summary 契约）
    payload = json.dumps(outcome.details, ensure_ascii=False)
    assert '"stop_reason": "done"' in payload
    # 点击后页面确实切换到了表单页（page_obs 记录了两个页面）
    assert FORM in outcome.page_obs


def test_llm_unavailable_converges_without_browser(tmp_path):
    """未配置模型：不启动浏览器直接优雅收敛（后台任务安全，不访问网络）。"""
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=None)
    assert outcome.stop_reason == "llm_unavailable"
    assert outcome.cases == [] and outcome.steps == []


# ---- 3. 护栏：域名锁定 / 危险操作黑名单 ----

def test_domain_lock_rejects_and_feeds_back(tmp_path):
    """LLM 请求越域 URL → 拒绝执行，拒绝原因进入 history 反馈，循环继续。"""
    llm = FakeLLM([
        {"reason": "想去外域", "tool": "browser_navigate", "args": {"url": "https://evil.com/x"}},
        {"reason": "继续域内", "tool": "browser_snapshot", "args": {}},
        {"reason": "结束", "tool": "submit_cases", "args": {"cases": [_GOOD_CASE], "done": True}},
    ])
    browser = FakeBrowser(_demo_pages(), ENTRY)
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: browser)

    assert outcome.stop_reason == "done"
    # 越域步被标记拒绝，且浏览器从未离开 demo.test
    nav = outcome.steps[1]
    assert nav["action"] == "browser_navigate" and "拒绝" in nav["result"] and "越域" in nav["result"]
    assert browser.current == ENTRY
    # 拒绝原因回喂 LLM（决策上下文的 history 里可见）
    assert any("越域" in json.dumps(m, ensure_ascii=False) for m in llm.calls[-1])
    # 后续用例照常提交
    assert len(outcome.cases) == 1


def test_dangerous_blacklist_blocks_click(tmp_path):
    """点击「删除」按钮 → 命中黑名单直接拒绝并反馈。"""
    pages = _demo_pages()
    pages[ENTRY].elements.append({"ref": "e3", "role": "button", "name": "删除商品"})
    llm = FakeLLM([
        {"reason": "试试删除", "tool": "browser_click", "args": {"ref": "e3"}},
        {"reason": "被拒后结束", "tool": "submit_cases", "args": {"cases": [], "done": True}},
    ])
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: FakeBrowser(pages, ENTRY))

    assert outcome.stop_reason == "done"
    click = outcome.steps[1]
    assert click["action"] == "browser_click" and "危险操作黑名单" in click["result"]
    assert any("黑名单" in json.dumps(m, ensure_ascii=False) for m in llm.calls[-1])


def test_invalid_ref_rejected(tmp_path):
    """点击快照中不存在的 ref → 拒绝并提示先快照。"""
    llm = FakeLLM([
        {"reason": "瞎点", "tool": "browser_click", "args": {"ref": "e99"}},
        {"reason": "结束", "tool": "submit_cases", "args": {"cases": [], "done": True}},
    ])
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
    assert "无效" in outcome.steps[1]["result"]


# ---- 4. 预算控制：优雅收敛、已提交用例保留 ----

def test_max_steps_budget_keeps_submitted_cases(tmp_path, monkeypatch):
    """MAX_STEPS=2：第 1 步提交用例；此后进入预算保底（remaining<=2 只准交卷），
    连续 3 次拒绝非交卷动作后收敛，已提交用例保留。"""
    monkeypatch.setenv("EXPLORE_MAX_STEPS", "2")
    llm = FakeLLM([
        {"reason": "先交一批", "tool": "submit_cases",
         "args": {"cases": [_GOOD_CASE], "done": False}},
        {"reason": "还想再看", "tool": "browser_snapshot", "args": {}},
        {"reason": "还想再看", "tool": "browser_snapshot", "args": {}},
        {"reason": "还想再看", "tool": "browser_snapshot", "args": {}},
    ])
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))

    assert outcome.stop_reason == "max_steps"
    assert len(outcome.cases) == 1, "已提交用例必须保留（优雅收敛）"
    assert len(llm.calls) == 4, "1 次正常决策 + 3 次预算拒绝决策（拒绝不消耗步数）"
    assert "max_steps" in outcome.summary


def test_token_budget_converges(tmp_path, monkeypatch):
    """token 预算耗尽 → 首轮决策后即收敛且不崩。"""
    monkeypatch.setenv("EXPLORE_MAX_TOKENS", "10")
    llm = FakeLLM([
        {"reason": "看页面", "tool": "browser_snapshot", "args": {}},
        {"reason": "不应被消费", "tool": "browser_snapshot", "args": {}},
    ])
    outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
    assert outcome.stop_reason == "token_budget"
    assert len(llm.calls) == 1, "首轮决策消耗预算后，第二轮之前即收敛"


def test_login_with_credentials(tmp_path):
    """有账密 → 首步自动登录，storage_state 落盘，登录态记录进 details。"""
    pages = _demo_pages()
    pages[ENTRY].elements.append({"ref": "e9", "role": "textbox", "name": "密码"})
    llm = FakeLLM([
        {"reason": "结束", "tool": "submit_cases", "args": {"cases": [], "done": True}},
    ])
    outcome = run_explore(ENTRY, {"username": "admin", "password": "secret"},
                          out_dir=str(tmp_path), llm_client=llm,
                          browser_factory=lambda: FakeBrowser(pages, ENTRY))

    assert outcome.login == "success"
    assert outcome.steps[1]["action"] == "browser_login"
    assert outcome.details["storage_state"].endswith("storage_state.json")
    assert (tmp_path / "explore" / "storage_state.json").is_file()


# ---- 5. 任务链路：create_task kind=explore + engine explore 分支 ----

def _user_id(username: str) -> int:
    from app.core.db import SessionLocal
    from app.models.user import User
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.username == username).first()
        assert u, f"用户 {username} 不存在"
        return u.id
    finally:
        db.close()


def test_create_task_explore_auto_conversation(client, accounts, db_session):
    """kind=explore 未传会话：自动建 target + 会话 + 两条消息（复用 e2e 兜底逻辑）。"""
    token = accounts["user"]["token"]
    r = client.post("/api/tasks", headers={"Authorization": f"Bearer {token}"}, data={
        "kind": "explore", "url": "https://example.com", "name": "探索冒烟",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "explore" and body["target_id"]
    conv_id = body["conversation_id"]
    assert conv_id, "explore 任务必须享受 e2e 同样的会话兜底"

    from app.models.conversation import Conversation, Message
    conv = db_session.get(Conversation, conv_id)
    assert conv is not None and conv.title == "探索冒烟"
    msgs = (db_session.query(Message)
            .filter(Message.conversation_id == conv_id)
            .order_by(Message.id.asc()).all())
    assert [m.content for m in msgs] == [
        "🤖 发起探索式测试：https://example.com",
        "正在自主探索被测系统并生成测试用例…",
    ]


def test_create_task_explore_requires_url_or_target(client, accounts):
    """kind=explore：url / target_id 都不传 → 400。"""
    token = accounts["user"]["token"]
    r = client.post("/api/tasks", headers={"Authorization": f"Bearer {token}"}, data={
        "kind": "explore", "name": "缺地址",
    })
    assert r.status_code == 400


def test_engine_explore_wiring(client, accounts, db_session, monkeypatch):
    """engine kind=explore 分支接线：explore → scripter → exporter 三步，任务 completed。

    注：M3 计划先行（EXPLORE_PLAN_FIRST=1）默认开；本用例固定旧自由探索路径，
    计划先行的暂停/恢复接线由 tests/test_explore_plan.py 覆盖。
    """
    monkeypatch.setenv("EXPLORE_PLAN_FIRST", "0")
    from app.models.task import StepLog, Task
    from app.workflow import engine

    task = Task(id=f"explore-{uuid.uuid4().hex[:6]}", name="引擎接线", kind="explore",
                source_type="url", input_ref=ENTRY, formats="xlsx,json",
                status="pending", user_id=_user_id("alice"))
    db_session.add(task)
    db_session.commit()

    def fake_run(url, credentials=None, out_dir=None, llm_client=None,
                 goal="", progress_cb=None, browser_factory=None):
        return ExploreOutcome(
            cases=[dict(_GOOD_CASE)],
            steps=[{"n": 1, "url": url, "action": "browser_navigate", "args": {},
                    "reason": "打开入口页", "result": "ok", "screenshot": "explore/step-001.png"}],
            summary="探索 1 步，提交 1 条用例（登录：none，收敛：done）",
            stop_reason="done", login="none",
            details={"url": url, "login": "none", "stop_reason": "done", "steps": [],
                     "cases_submitted": 1},
            page_obs={url: "URL：" + url},
        )

    monkeypatch.setattr(engine.explorer_agent, "run_explore", fake_run)
    # scripter 自解析 LLM（resolve_effective → mock → None）会拒绝生成；注入假脚本客户端
    from app.workflow.agents import scripter_agent as _scripter

    class FakeScriptLLM:
        def generate(self, prompt: str) -> str:
            return 'def test_tc_001():\n    """fake 脚本"""\n    assert True\n'

    monkeypatch.setattr(_scripter, "_resolve_llm_client",
                        lambda: (FakeScriptLLM(), "fake-model"))
    engine.run_task(task.id)

    db_session.expire_all()
    t = db_session.get(Task, task.id)
    assert t.status == "completed", f"explore 任务应收敛完成：{t.status}"
    assert t.cases_count == 1
    names = [s.name for s in (db_session.query(StepLog)
                              .filter(StepLog.task_id == task.id).order_by(StepLog.id).all())]
    assert names == ["explore", "scripter", "exporter"]
    assert '"explore"' in (t.report_json or ""), "report_json 应含探索摘要"
    assert "TC-001" in (t.cases_json or ""), "用例 ID 已补全"
    explore_step = db_session.query(StepLog).filter(
        StepLog.task_id == task.id, StepLog.name == "explore").first()
    assert explore_step.input_summary and "stop_reason" in explore_step.input_summary
    scripter_step = db_session.query(StepLog).filter(
        StepLog.task_id == task.id, StepLog.name == "scripter").first()
    assert "1 个脚本文件" in (scripter_step.output_summary or "")


# ---- 6. 真实 Playwright file:// 冒烟（浏览器不可用时跳过，不阻塞 CI） ----

def test_real_playwright_file_page(tmp_path):
    """真实 Chromium 打开本地 file:// 页面：快照/截图/填表真实可转。"""
    page1 = tmp_path / "index.html"
    page1.write_text(
        "<html><head><title>探索页</title></head><body>"
        '<button id="save-btn">保存订单</button>'
        '<a id="next" href="page2.html">下一页</a></body></html>', encoding="utf-8")
    page2 = tmp_path / "page2.html"
    page2.write_text(
        "<html><head><title>表单页</title></head><body>"
        '<input placeholder="用户名"><button>提交信息</button></body></html>', encoding="utf-8")

    llm = FakeLLM([
        {"reason": "看首页", "tool": "browser_snapshot", "args": {}},
        {"reason": "去第二页", "tool": "browser_navigate", "args": {"url": page2.as_uri()}},
        {"reason": "填用户名", "tool": "browser_fill",
         "args": {"fields": [{"ref": "e1", "value": "张三"}]}},
        {"reason": "结束", "tool": "submit_cases", "args": {"cases": [_GOOD_CASE], "done": True}},
    ])
    out_dir = tmp_path / "out"
    outcome = run_explore(page1.as_uri(), out_dir=str(out_dir), llm_client=llm)

    if outcome.stop_reason == "error" and "浏览器不可用" in outcome.summary:
        pytest.skip("Playwright/Chromium 不可用，跳过真实浏览器冒烟")

    assert outcome.stop_reason == "done", outcome.summary
    assert outcome.stop_reason == "done"
    # 首页快照真实取到了按钮与链接
    first_obs = next(obs for url, obs in outcome.page_obs.items() if url.endswith("index.html"))
    assert "保存订单" in first_obs and "下一页" in first_obs
    # 第二页快照取到了表单控件，填写真实生效
    second_obs = next(obs for url, obs in outcome.page_obs.items() if url.endswith("page2.html"))
    assert "用户名" in second_obs
    assert len(outcome.cases) == 1
    shots = list((out_dir / "explore").glob("step-*.png"))
    assert len(shots) >= 4, "每个动作步都有真实截图落盘"


# ---- 7. 探索导航白名单（防编造 URL）与 404/错误页自动回退（真实排查回归） ----
#
# 背景：真实探索任务中 agent 编造路径式 URL（/erp/user/login），而目标站点是
# hash 路由 SPA（真登录页 /#/login），404 页无感知照常快照，被震荡拦截后空手而归。

HASH_LOGIN = "https://h/#/login"
HASH_USERS = "https://h/#/user/list"


def _end_decision() -> dict:
    return {"reason": "结束", "tool": "submit_cases",
            "args": {"cases": [_GOOD_CASE], "done": True}}


def _hash_pages() -> dict[str, FakePage]:
    """hash 路由 SPA：页面以 fragment 区分，链接 href 携带真实 hash 地址。"""
    return {
        HASH_LOGIN: FakePage(HASH_LOGIN, "登录", [
            {"ref": "e1", "role": "link", "name": "用户列表", "href": HASH_USERS},
        ], links={"用户列表": HASH_USERS}),
        HASH_USERS: FakePage(HASH_USERS, "用户列表", [
            {"ref": "e1", "role": "link", "name": "登录页", "href": HASH_LOGIN},
        ]),
    }


class TestExploreNavGuard:
    """修复 1/3：browser_navigate 白名单（同源 + 已见链接，防编造 URL）。"""

    def test_nav_key_normalization(self):
        """_nav_key 保留 fragment、忽略 query 与末尾斜杠（区别于 _norm_url_key）。"""
        f = explorer_agent._nav_key
        assert f("https://h/#/user/list?tab=2") == f("https://h/#/user/list")
        assert f("https://h/a/") == f("https://h/a")
        assert f("https://h") == f("https://h/")
        assert f("https://h/#/a") != f("https://h/#/b")
        assert f("https://h/#/a") != f("https://h/a"), "hash 路由不得与路径式 URL 塌缩混淆"

    def test_fabricated_url_rejected_with_hints(self, tmp_path):
        """编造 URL（快照链接中未出现）被拒；引导文案 + 可点元素提示回喂 LLM。"""
        llm = FakeLLM([
            {"reason": "猜一个后台地址", "tool": "browser_navigate",
             "args": {"url": "https://demo.test/erp/user/login"}},
            _end_decision(),
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "done"
        nav = outcome.steps[1]
        assert nav["action"] == "browser_navigate"
        assert "拒绝" in nav["result"] and "疑似编造" in nav["result"]
        last_call = json.dumps(llm.calls[-1], ensure_ascii=False)
        assert "疑似编造" in last_call and "browser_click" in last_call
        assert "当前页面可点元素" in last_call
        assert "[e1] link 商品管理" in last_call
        assert outcome.details["metrics"]["nav_blocked"] == 1

    def test_seen_href_url_allowed(self, tmp_path):
        """快照链接中出现过的 href → navigate 正常放行。"""
        pages = _demo_pages()
        pages[ENTRY].elements[0]["href"] = FORM
        llm = FakeLLM([
            {"reason": "去商品表单", "tool": "browser_navigate", "args": {"url": FORM}},
            _end_decision(),
        ])
        browser = FakeBrowser(pages, ENTRY)
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: browser)
        assert outcome.stop_reason == "done"
        assert outcome.steps[1]["result"] == "ok"
        assert browser.current == FORM
        assert outcome.details["metrics"]["nav_blocked"] == 0

    def test_hash_route_href_allowed_and_fabricated_hash_rejected(self, tmp_path):
        """hash 路由：快照中见过的 hash href 放行；编造 hash（/#/other）被拒。"""
        llm = FakeLLM([
            {"reason": "去用户列表", "tool": "browser_navigate", "args": {"url": HASH_USERS}},
            {"reason": "编造另一个 hash 页", "tool": "browser_navigate",
             "args": {"url": "https://h/#/other"}},
            _end_decision(),
        ])
        browser = FakeBrowser(_hash_pages(), HASH_LOGIN)
        outcome = run_explore(HASH_LOGIN, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: browser)
        assert outcome.stop_reason == "done"
        assert outcome.steps[1]["result"] == "ok"
        assert browser.current == HASH_USERS
        nav2 = outcome.steps[2]
        assert nav2["action"] == "browser_navigate"
        assert "疑似编造" in nav2["result"]
        assert outcome.details["metrics"]["nav_blocked"] == 1


class TestExploreErrorRecover:
    """修复 2：404/错误页检测 + 自动回退（不在错误页上继续快照漫游）。"""

    def test_goto_failure_auto_back(self, tmp_path):
        """goto 返回 False（模拟 404）→ 自动 back，history 有回退说明。"""
        pages = _demo_pages()
        pages[ENTRY].elements[0]["href"] = FORM   # 白名单放行，让 goto 失败路径可达
        browser = RecordingBrowser(
            pages, ENTRY,
            goto_results={FORM: (False, "HTTP 404（页面不存在或服务端错误）")})
        llm = FakeLLM([
            {"reason": "去表单页", "tool": "browser_navigate", "args": {"url": FORM}},
            _end_decision(),
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: browser)
        assert outcome.stop_reason == "done"
        assert browser.goto_calls == [ENTRY, FORM], "入口页 1 次 + navigate 1 次"
        assert browser.back_calls == 1, "goto 失败必须自动返回上一页"
        assert browser.current == ENTRY
        nav = outcome.steps[1]
        assert nav["action"] == "browser_navigate"
        assert "已自动返回上一页" in nav["result"]
        last_call = json.dumps(llm.calls[-1], ensure_ascii=False)
        assert "目标页面不存在" in last_call and "HTTP 404" in last_call
        assert "请勿编造 URL" in last_call
        assert outcome.details["metrics"]["error_recovered"] == 1

    def test_click_error_page_auto_back(self, tmp_path):
        """click 成功但 error_hint 非空（模拟错误页）→ 自动 back + step 记失败。"""
        browser = RecordingBrowser(_demo_pages(), ENTRY, error_hint_text="HTTP 404")
        llm = FakeLLM([
            {"reason": "进商品管理", "tool": "browser_click", "args": {"ref": "e1"}},
            _end_decision(),
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: browser)
        assert outcome.stop_reason == "done"
        assert browser.back_calls == 1
        click = outcome.steps[1]
        assert click["action"] == "browser_click"
        assert "错误页" in click["result"] and "已自动返回上一页" in click["result"]
        last_call = json.dumps(llm.calls[-1], ensure_ascii=False)
        assert "目标页面不存在（HTTP 404）" in last_call
        assert outcome.details["metrics"]["error_recovered"] == 1

    def test_no_error_hint_method_no_crash(self, tmp_path):
        """FakeBrowser 无 error_hint 方法：navigate/click 全程鸭子类型防御不崩。"""
        pages = _demo_pages()
        pages[ENTRY].elements[0]["href"] = FORM
        llm = FakeLLM([
            {"reason": "去表单页", "tool": "browser_navigate", "args": {"url": FORM}},
            {"reason": "点保存按钮", "tool": "browser_click", "args": {"ref": "e2"}},
            _end_decision(),
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: FakeBrowser(pages, ENTRY))
        assert outcome.stop_reason == "done"
        assert outcome.steps[1]["result"] == "ok"
        assert outcome.steps[2]["result"] == "ok"
        m = outcome.details["metrics"]
        assert m["error_recovered"] == 0 and m["nav_blocked"] == 0

    def test_metrics_summary_contains_new_counters(self):
        """metrics.summary() 必须携带 nav_blocked / error_recovered 两个新计数。"""
        m = explorer_agent.ExploreMetrics().summary()
        assert m["nav_blocked"] == 0 and m["error_recovered"] == 0


# ---- 8. 探索交付率三项修复：预算保底强制交卷 / 拦截步不消耗预算 / 计划登录提示 ----
#
# 背景：真实任务 83a80eb0 的 30 步预算全花在浏览上（submit_cases 一次没调），
# max_steps 收敛 → 0 用例空手归；其中 6+ 步浪费在反复找登录页、7 步被护栏拦截烧掉。

class _BudgetAwareLLM:
    """正常决策按脚本吐出；检测到「预算已耗尽」强制交卷调用时按 force_raw 应答。

    区分依据：强制交卷的 system/user 消息固定含「预算已耗尽」，正常决策与
    预算警告注入（「即将耗尽」）均不含该字样。
    """

    def __init__(self, decisions: list[dict], force_raw: str = "（无法输出 JSON）"):
        self.decisions = list(decisions)
        self.force_raw = force_raw
        self.calls: list[list] = []
        self.force_calls = 0

    def chat(self, messages: list, **kwargs) -> str:
        self.calls.append(messages)
        content = "".join(str(m.get("content") or "") for m in messages)
        if "预算已耗尽" in content:
            self.force_calls += 1
            return self.force_raw
        return json.dumps(self.decisions.pop(0), ensure_ascii=False)


_SNAP = {"reason": "看页面", "tool": "browser_snapshot", "args": {}}


def _fab_nav(i: int = 0) -> dict:
    """编造 URL 决策：每次 URL 不同，避免命中震荡指纹硬拒（独立覆盖 nav_blocked 路径）。"""
    return {"reason": "编造URL", "tool": "browser_navigate",
            "args": {"url": f"https://demo.test/erp/user/login{i}"}}


class TestExploreBudget:
    """预算保底 + 拦截步免费 + 计划自动登录提示（交付率三项修复回归）。"""

    def test_budget_denial_blocks_non_submit_and_counts(self, tmp_path, monkeypatch):
        """remaining<=2 时非 submit 动作被拒：step 记失败、metrics.budget_denied=3。"""
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "4")
        llm = _BudgetAwareLLM([dict(_SNAP)] * 4, force_raw="（无法输出 JSON）")
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="预算拒绝", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "max_steps"
        m = outcome.details["metrics"]
        assert m["budget_denied"] == 3, "max_steps=4：第 1 步放行，第 2~4 步连续 3 次拒绝"
        assert len(llm.calls) == 5, "4 次正常决策 + 1 次强制交卷（解析失败）"
        # 被拒步留痕且标记失败
        denied = [s for s in outcome.steps if "预算将尽" in s["result"]]
        assert len(denied) == 3
        # history 中有同款提示（强制交卷上下文里可见）
        assert "探索预算即将耗尽" in json.dumps(llm.calls[-1], ensure_ascii=False)

    def test_forced_submit_produces_cases_when_budget_exhausted(self, tmp_path, monkeypatch):
        """max_steps 耗尽且 0 用例 → 强制交卷路径产出 cases，details.forced_submit=True。"""
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "4")
        force_json = json.dumps({
            "reason": "预算耗尽，沉淀已观察功能", "tool": "submit_cases",
            "args": {"cases": [dict(_GOOD_CASE)], "done": True},
        }, ensure_ascii=False)
        llm = _BudgetAwareLLM([dict(_SNAP)] * 4, force_raw=force_json)
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="强制交卷", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "max_steps", "不新增 stop_reason 枚举"
        assert len(outcome.cases) == 1
        assert outcome.cases[0]["title"] == _GOOD_CASE["title"]
        assert outcome.details["forced_submit"] is True
        assert llm.force_calls == 1, "强制交卷只追加一次 LLM 调用"
        # 步骤留痕含强制提交记录
        assert any(s["action"] == "submit_cases" and "预算耗尽强制提交" in s["reason"]
                   for s in outcome.steps)

    def test_forced_submit_parse_failure_does_not_crash(self, tmp_path, monkeypatch):
        """强制交卷解析失败 → 不崩、cases=0、stop_reason=max_steps、forced_submit=False。"""
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "4")
        llm = _BudgetAwareLLM([dict(_SNAP)] * 4, force_raw="我实在交不出用例")
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="解析失败", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "max_steps"
        assert outcome.cases == []
        assert outcome.details["forced_submit"] is False
        assert llm.force_calls == 1
        # 失败也要留痕
        assert any(s["action"] == "submit_cases" and "强制提交" in s["reason"]
                   for s in outcome.steps)

    def test_blocked_steps_do_not_consume_budget(self, tmp_path, monkeypatch):
        """编造 URL 拦截步不消耗预算：同样的 max_steps 下有效执行步数多于被拦步数。

        交替动作用 snapshot/screenshot/back 轮换（避免同动作重复触发震荡硬拒，
        单独覆盖 nav_blocked 拦截路径）。
        """
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "10")
        alts = [dict(_SNAP),
                {"reason": "截图存档", "tool": "browser_screenshot", "args": {}},
                {"reason": "后退", "tool": "browser_back", "args": {}}]
        decisions = ([d for i in range(6)
                      for d in (_fab_nav(i), dict(alts[i % 3]))]) + [_end_decision()]
        llm = _BudgetAwareLLM(decisions, force_raw="（无法输出 JSON）")
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="拦截免费", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        m = outcome.details["metrics"]
        assert m["nav_blocked"] == 6
        assert m["blocked_free"] == 6, "6 次拦截全部回退为免费步"
        assert m["budget_denied"] == 0, "预算充足，预算保底不介入"
        executed = [s for s in outcome.steps
                    if s["action"] in ("browser_snapshot", "browser_screenshot", "browser_back")]
        assert len(executed) == 6, "拦截免费让 6 个有效动作都在预算内执行"
        assert len(llm.calls) == 13, "13 次决策调用 > max_steps=10，证明拦截步未烧预算"
        assert outcome.stop_reason == "done"

    def test_blocked_free_cap_resumes_consumption(self, tmp_path, monkeypatch):
        """免费步累计达 10 后恢复消耗，且「拦截过多」提示只注入一次。"""
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "6")
        decisions = [_fab_nav(i) for i in range(16)]
        llm = _BudgetAwareLLM(decisions, force_raw="（无法输出 JSON）")
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="免费上限", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        m = outcome.details["metrics"]
        assert m["blocked_free"] == 10, "免费步硬上限 10"
        assert m["nav_blocked"] == 13, "10 次免费 + 3 次正常消耗；后 3 次先撞上预算保底"
        assert m["budget_denied"] == 3, "达上限恢复消耗后撞上预算保底（remaining<=2）"
        assert len(llm.calls) == 17, "10 免费步 + 3 正常消耗 + 3 预算拒绝 + 1 强制交卷"
        assert outcome.stop_reason == "max_steps"
        # 达上限时的提示注入且只注入一次（后续每次决策上下文里恰好出现 1 次）
        text_after_cap = json.dumps(llm.calls[10], ensure_ascii=False)
        assert "拦截过多" in text_after_cap
        assert text_after_cap.count("拦截过多") == 1

    def test_plan_context_auto_login_hint(self):
        """_build_plan_context(auto_login=True) 输出含自动登录/跳过提示；False 时不含。"""
        plan = {"flows": [
            {"name": "用户登录系统", "steps": ["输入账密", "点击登录"]},
            {"name": "商品管理", "steps": ["浏览商品列表"]},
        ]}
        ctx = explorer_agent._build_plan_context(plan, auto_login=True)
        assert "自动登录" in ctx and "跳过" in ctx and "业务流1：用户登录系统" in ctx
        ctx_no = explorer_agent._build_plan_context(plan, auto_login=False)
        assert "自动登录" not in ctx_no
        assert explorer_agent._build_plan_context(None, auto_login=True) == ""

    def test_budget_warning_injected_once(self, tmp_path, monkeypatch):
        """remaining==5 的预算警告只注入一次。"""
        monkeypatch.setenv("EXPLORE_MAX_STEPS", "7")
        llm = _BudgetAwareLLM([
            dict(_SNAP),        # 第 1 步，remaining=6
            _end_decision(),    # 第 2 步，remaining=5 → 注入提醒后立即交卷结束
        ], force_raw="（无法输出 JSON）")
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              goal="提醒一次", browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "done"
        assert llm.force_calls == 0
        text = json.dumps(llm.calls[-1], ensure_ascii=False)
        assert "探索预算即将耗尽" in text
        assert text.count("探索预算即将耗尽") == 1, "警告只注入一次"

    def test_metrics_summary_contains_budget_counters(self):
        """metrics.summary() 携带 budget_denied / blocked_free 新计数。"""
        m = explorer_agent.ExploreMetrics().summary()
        assert m["budget_denied"] == 0 and m["blocked_free"] == 0


# ---- 9. P3 用例路径编造校验：提取 / 宽松比对 / 探索链路接入 ----

class TestCasePathCheck:
    """用例文本路径 vs 真实访问 URL 集合的编造校验（可追溯 path_warnings）。"""

    def test_extract_case_paths_mixed_text(self):
        """混合文本：URL 取 path、独立 /path 片段、中文/标点边界；日期版本号不算路径。"""
        steps = [
            "访问 https://demo.test/system/config 查看配置",
            "打开 /store-goods/add 页面（/goods/list）",
            "无路径的普通步骤",
            "日期 2024/01/02 与版本号 v1/2 不算路径",
        ]
        paths = extract_case_paths(steps, "已登录后台 /admin-system")
        assert paths == ["/system/config", "/store-goods/add", "/goods/list", "/admin-system"]

    def test_extract_ignores_root_and_hash_only_urls(self):
        """纯「/」与 hash 路由 URL（fragment 忽略后无 path）不提取。"""
        assert extract_case_paths(["访问 https://demo.test/ 首页"]) == []
        assert extract_case_paths(["访问 https://h/#/system/config 页面"]) == []
        assert extract_case_paths([], "") == []

    def test_empty_real_paths_no_warning(self):
        """无页面事实源（None/空集合，如纯文档任务）→ 不校验不标记。"""
        case = {"steps": ["访问 /system/config"], "pre_condition": "", "expected": ""}
        assert check_case_paths(case, None) == []
        assert check_case_paths(case, set()) == []

    def test_fabricated_path_flagged_once(self):
        """编造路径 → warning 记录；同一路径在 steps/expected 重复出现只记一条。"""
        real = {"/admin-system", "/admin-system/user"}
        case = {"steps": ["访问 /system/config 查看配置"], "pre_condition": "已登录",
                "expected": "页面 /system/config 展示正常"}
        assert check_case_paths(case, real) == [
            "路径 /system/config 未在页面探索记录中出现"]

    def test_prefix_relation_not_flagged(self):
        """前缀段包含关系不误报：/store-goods vs /store-goods/add 双向都算相关。"""
        child = {"steps": ["访问 /store-goods/add 新增商品"], "pre_condition": "", "expected": ""}
        assert check_case_paths(child, {"/store-goods"}) == []
        parent = {"steps": ["访问 /store-goods 管理页"], "pre_condition": "", "expected": ""}
        assert check_case_paths(parent, {"/store-goods/add", "/store-goods/edit"}) == []

    def test_exact_match_no_warning(self):
        """完全匹配 → 不产出。"""
        case = {"steps": ["访问 /admin-system/user"], "pre_condition": "从 /admin-system 进入",
                "expected": ""}
        assert check_case_paths(case, {"/admin-system/user", "/admin-system"}) == []

    def test_run_explore_attaches_path_warnings(self, tmp_path):
        """接入冒烟：提交带编造路径的用例 → outcome.cases 里该 case 带 path_warnings。"""
        pages = _demo_pages()
        pages[ENTRY].elements[0]["href"] = FORM   # 快照 href → 真实 path /goods/new
        bad_case = dict(_GOOD_CASE, title="编造路径用例",
                        steps=["访问 https://demo.test/goods/new 打开表单",
                               "访问 /system/config 查看配置"])
        llm = FakeLLM([
            {"reason": "看首页", "tool": "browser_snapshot", "args": {}},
            {"reason": "进商品表单", "tool": "browser_click", "args": {"ref": "e1"}},
            {"reason": "结束", "tool": "submit_cases",
             "args": {"cases": [bad_case], "done": True}},
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: FakeBrowser(pages, ENTRY))
        assert outcome.stop_reason == "done"
        case = outcome.cases[0]
        # 真实路径（URL 与实际导航过的 /goods/new 相关）不标记；编造路径被标记
        assert case.get("path_warnings") == [
            "路径 /system/config 未在页面探索记录中出现"]

    def test_clean_case_has_no_path_warnings_key(self, tmp_path):
        """全部路径真实 → 不加 path_warnings key（下游感知不到该校验存在）。"""
        llm = FakeLLM([
            {"reason": "看首页", "tool": "browser_snapshot", "args": {}},
            {"reason": "结束", "tool": "submit_cases",
             "args": {"cases": [dict(_GOOD_CASE)], "done": True}},
        ])
        outcome = run_explore(ENTRY, out_dir=str(tmp_path), llm_client=llm,
                              browser_factory=lambda: FakeBrowser(_demo_pages(), ENTRY))
        assert outcome.stop_reason == "done"
        assert len(outcome.cases) == 1
        assert "path_warnings" not in outcome.cases[0]
