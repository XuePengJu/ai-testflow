"""V5.16「重新生成脚本」端点回归测试（POST /api/tasks/{id}/regen-auto）。

覆盖：
1. 主链路：explore/pages.md 存在 → 作为 pages_md 事实源传入 scripter（monkeypatch 不真调 LLM），
   响应 files/errors/cases/pages_guarded 正确
2. 400：任务无用例（cases_json 空）
3. 409：已有 pending/running 执行（避免边跑边覆盖脚本文件）
"""
import json
import uuid

from app.core.config import OUTPUT_DIR
from app.models.automation import ExecutionRun
from app.models.task import Task
from app.models.user import User

CASES = json.dumps([
    {"case_id": "TC-001", "title": "登录成功 -> 跳转首页"},
    {"case_id": "TC-002", "title": "错误密码 -> 提示错误"},
], ensure_ascii=False)

PAGES_MD = "# 被测系统页面结构摘要\n\n## 首页\nURL：https://erp.example.com/home\n"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _alice(db) -> User:
    return db.query(User).filter(User.username == "alice").one()


def _insert_task(db, cases_json: str = CASES) -> Task:
    task = Task(
        id=uuid.uuid4().hex[:12], name="重生成验收任务", kind="e2e",
        source_type="url", input_ref="https://demo.example.com",
        formats="xlsx,json", roles='["qa"]', status="completed",
        user_id=_alice(db).id, cases_json=cases_json,
    )
    db.add(task)
    db.commit()
    return task


def _fake_scripter(monkeypatch, capture: dict) -> None:
    """把 scripter_agent.run_scripter 换成桩：记录入参、返回固定产物元信息。"""
    from app.workflow.agents import scripter_agent

    def _run(pages_md, cases, out_dir, client=None, progress_cb=None):
        capture["pages_md"] = pages_md
        capture["cases"] = len(cases)
        capture["out_dir"] = out_dir
        return (
            f"{out_dir}/auto",
            "2 个用例 → 1 个脚本文件",
            json.dumps({"files": [{"file": "test_cases_0.py"}],
                        "errors": [], "cases_count": 2}, ensure_ascii=False),
        )

    monkeypatch.setattr(scripter_agent, "run_scripter", _run)


def test_regen_auto_reads_explore_pages_md(client, accounts, db_session, monkeypatch):
    """explore/pages.md 存在 → 作为 pages_md 传入 scripter；响应字段正确。"""
    token = accounts["user"]["token"]
    task = _insert_task(db_session)
    exp = OUTPUT_DIR / task.user_data_dir(db_session) / task.id / "explore"
    exp.mkdir(parents=True, exist_ok=True)
    (exp / "pages.md").write_text(PAGES_MD, encoding="utf-8")

    capture: dict = {}
    _fake_scripter(monkeypatch, capture)

    r = client.post(f"/api/tasks/{task.id}/regen-auto", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["files"] == 1 and body["errors"] == 0 and body["cases"] == 2
    assert body["pages_guarded"] is True
    assert capture["pages_md"] == PAGES_MD
    assert capture["cases"] == 2
    assert capture["out_dir"].endswith(task.id)


def test_regen_auto_empty_pages_md_falls_back(client, accounts, db_session, monkeypatch):
    """无任何摘要（旧任务兜底）→ pages_md 为空串仍可生成，pages_guarded=false。"""
    token = accounts["user"]["token"]
    task = _insert_task(db_session)
    capture: dict = {}
    _fake_scripter(monkeypatch, capture)

    r = client.post(f"/api/tasks/{task.id}/regen-auto", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pages_guarded"] is False
    assert capture["pages_md"] == ""


def test_regen_auto_400_when_no_cases(client, accounts, db_session):
    token = accounts["user"]["token"]
    task = _insert_task(db_session, cases_json="[]")
    r = client.post(f"/api/tasks/{task.id}/regen-auto", headers=_auth(token))
    assert r.status_code == 400


def test_regen_auto_409_when_running(client, accounts, db_session):
    token = accounts["user"]["token"]
    task = _insert_task(db_session)
    db_session.add(ExecutionRun(
        id=uuid.uuid4().hex[:12], task_id=task.id, user_id=task.user_id,
        trigger="manual", status="running", total=2,
        auto_dir=f"outputs/{task.user_data_dir(db_session)}/{task.id}/auto"))
    db_session.commit()
    r = client.post(f"/api/tasks/{task.id}/regen-auto", headers=_auth(token))
    assert r.status_code == 409
