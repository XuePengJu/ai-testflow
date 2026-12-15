"""auto_runner 部分报告 + 自适应超时回归测试（真实故障 run 2d6c38e04950 修复）。

覆盖：
1. 超时场景：stdout 已解析 5 条（3 passed 2 failed）+ 超时被杀 → run 落 failed、
   progress=5、report 部分有效（total=28、skipped=23、error 含「超时」）
2. 正常场景：report.json 优先，stdout 进度解析不影响最终计数
3. 超时自适应：total=28 → timeout=min(max(600, 90×28), 1800)=1800

subprocess.Popen 用 FakeProc mock（stdout 逐行供给 pytest -v 风格输出），
run_execution 进程内直调（不走执行队列）。
"""
import io
import json
import threading
import time
import uuid

import pytest

from app.core import config
from app.core.config import OUTPUT_DIR
from app.core.db import SessionLocal
from app.models.automation import ExecutionRun
from app.services import auto_runner as ar

from test_auto_exec import _insert_task  # 复用基线夹具（pytest 顶层模块）

# ---- Fake subprocess ----


class _LineStream:
    """逐行产出 pytest -v 风格输出；hang=True 时产完后阻塞直到 kill()。"""

    def __init__(self, lines: list[str], killed: threading.Event, hang: bool):
        self._lines = lines
        self._killed = killed
        self._hang = hang

    def __iter__(self):
        return self

    def __next__(self) -> str:
        if self._lines:
            return self._lines.pop(0)
        if self._hang:
            while not self._killed.is_set():
                time.sleep(0.02)
        raise StopIteration


class FakeProc:
    """subprocess.Popen 替身：stdout 供给固定行，stderr 为空，wait 返回固定码。"""

    def __init__(self, lines: list[str], returncode: int = 0, hang: bool = False):
        self._killed = threading.Event()
        self._rc = returncode
        self.stdout = _LineStream(list(lines), self._killed, hang)
        self.stderr = io.StringIO("")

    def kill(self) -> None:
        self._killed.set()

    def wait(self, timeout=None) -> int:
        # hang 场景下 kill 已由超时哨兵触发，行流随之结束
        deadline = time.time() + 5
        while self._killed.is_set() is False and time.time() < deadline and self.stdout._hang:
            time.sleep(0.02)
        return self._rc


# ---- 28 条用例的样例任务（复刻真实故障规模）----


def _make_28_task(db) -> "object":
    cases = [{"case_id": f"TC-{i:03d}", "title": f"用例{i:03d}标题"} for i in range(1, 29)]
    return _insert_task(db, cases_json=json.dumps(cases, ensure_ascii=False))


def _make_auto_dir(db, task) -> "Path":
    auto = OUTPUT_DIR / task.user_data_dir(db) / task.id / "auto"
    auto.mkdir(parents=True, exist_ok=True)
    (auto / "conftest.py").write_text('"""最小 conftest。"""\n', encoding="utf-8")
    mapping = {f"test_tc_{i:03d}": f"TC-{i:03d}" for i in range(1, 29)}
    (auto / "mapping.json").write_text(json.dumps(mapping), encoding="utf-8")
    (auto / "test_cases_0.py").write_text('"""占位脚本（Popen 已 mock，不真实执行）。"""\n',
                                          encoding="utf-8")
    return auto


def _db_run(run_id: str) -> ExecutionRun:
    db = SessionLocal()
    try:
        return db.get(ExecutionRun, run_id)
    finally:
        db.close()


def _insert_run(db, task) -> ExecutionRun:
    run = ExecutionRun(
        id=uuid.uuid4().hex[:12], task_id=task.id, user_id=task.user_id,
        trigger="manual", status="pending", total=28,
        auto_dir=f"outputs/{task.user_data_dir(db)}/{task.id}/auto",
    )
    db.add(run)
    db.commit()
    return run


def _stdout_lines() -> list[str]:
    """5 条已跑完的 pytest -v 输出（3 passed 2 failed），其余 23 条卡住未出结果。"""
    return [
        "collected 28 items\n",
        "auto/test_cases_0.py::test_tc_001 用例001标题 PASSED [  3%]\n",
        "auto/test_cases_0.py::test_tc_002 用例002标题 PASSED [  7%]\n",
        "auto/test_cases_0.py::test_tc_003 用例003标题 PASSED [ 10%]\n",
        "auto/test_cases_0.py::test_tc_004 用例004标题 FAILED [ 14%]\n",
        "auto/test_cases_0.py::test_tc_005 用例005标题 FAILED [ 17%]\n",
    ]


# ---- 场景 1：超时 → 部分报告 ----


def test_timeout_keeps_partial_results(client, accounts, db_session, monkeypatch):
    """stdout 已解析 5 条 + 超时被杀 → failed + progress=5 + 部分报告（28 条 skipped 23）。"""
    task = _make_28_task(db_session)
    auto = _make_auto_dir(db_session, task)
    run = _insert_run(db_session, task)

    # 超时压到 0.3s：stdout 产完 5 行后挂住 → 哨兵 kill → 走部分报告分支
    monkeypatch.setattr(ar, "_effective_timeout", lambda total: 0.3)

    def _fake_popen(cmd, **kwargs):
        assert "--timeout=45" in cmd and "--timeout-method=thread" in cmd
        assert "-v" in cmd
        return FakeProc(_stdout_lines(), returncode=-9, hang=True)

    monkeypatch.setattr(ar.subprocess, "Popen", _fake_popen)

    ar.run_execution(run.id)

    run_db = _db_run(run.id)
    assert run_db.status == "failed"
    assert "超时" in (run_db.error or "")
    assert run_db.progress == 5
    assert run_db.total == 28
    assert (run_db.passed, run_db.failed, run_db.skipped) == (3, 2, 23)

    report = json.loads(run_db.report_json)
    s = report["summary"]
    assert (s["total"], s["passed"], s["failed"], s["skipped"]) == (28, 3, 2, 23)
    assert s["duration_ms"] > 0
    by_id = {c["case_id"]: c for c in report["cases"]}
    assert by_id["TC-001"]["outcome"] == "passed"
    assert by_id["TC-004"]["outcome"] == "failed"
    assert by_id["TC-004"]["error"]
    # 未跑完的 23 条一律 skipped + 明确 error 文案
    for i in range(6, 29):
        assert by_id[f"TC-{i:03d}"]["outcome"] == "skipped"
        assert "执行超时未跑完" in (by_id[f"TC-{i:03d}"]["error"] or "")


# ---- 场景 2：正常结束 report.json 优先 ----


def test_normal_finish_prefers_report_json(client, accounts, db_session, monkeypatch):
    """正常结束：最终计数以 report.json 为准，stdout 解析只用于过程进度。"""
    task = _make_28_task(db_session)
    auto = _make_auto_dir(db_session, task)
    run = _insert_run(db_session, task)

    # report.json 故意与 stdout 口径不同：tc_003 实际 skipped（非 passed）、tc_004 实际 passed
    # （tests 列表实为 3 passed / 2 skipped，summary 与 _parse_report 重算口径一致）
    report_json = {
        "summary": {"total": 28, "passed": 3, "failed": 0, "skipped": 25, "duration": 2.5},
        "tests": [
            {"nodeid": "auto/test_cases_0.py::test_tc_001", "outcome": "passed",
             "setup": {"duration": 0.1}, "call": {"duration": 0.2}},
            {"nodeid": "auto/test_cases_0.py::test_tc_002", "outcome": "passed",
             "setup": {"duration": 0.1}, "call": {"duration": 0.2}},
            {"nodeid": "auto/test_cases_0.py::test_tc_003", "outcome": "skipped"},
            {"nodeid": "auto/test_cases_0.py::test_tc_004", "outcome": "passed",
             "setup": {"duration": 0.1}, "call": {"duration": 0.3}},
            {"nodeid": "auto/test_cases_0.py::test_tc_005", "outcome": "skipped"},
        ],
    }
    (auto / "report.json").write_text(json.dumps(report_json), encoding="utf-8")

    # stdout 口径（旧/错）：3 passed 2 failed → 最终必须被 report.json 覆盖
    monkeypatch.setattr(
        ar.subprocess, "Popen",
        lambda cmd, **kw: FakeProc(_stdout_lines(), returncode=0, hang=False))

    ar.run_execution(run.id)

    run_db = _db_run(run.id)
    assert run_db.status == "completed", run_db.error
    assert run_db.error is None
    # report.json 真值：3 passed / 0 failed / 25 skipped（stdout 的 3 passed 2 failed 被覆盖）
    assert (run_db.passed, run_db.failed, run_db.skipped) == (3, 0, 25)
    assert run_db.progress == 28 and run_db.total == 28
    report = json.loads(run_db.report_json)
    by_id = {c["case_id"]: c for c in report["cases"]}
    assert by_id["TC-004"]["outcome"] == "passed"   # stdout 说是 failed，report.json 为准
    assert by_id["TC-005"]["outcome"] == "skipped"
    assert report["summary"]["duration_ms"] == 2500


# ---- 场景 3：超时自适应 ----


def test_effective_timeout_adaptive(monkeypatch):
    """timeout = max(基础 600, 90×用例数) 夹上限 1800：28 条 → 1800。"""
    assert ar._effective_timeout(28) == 1800      # 90×28=2520 → 夹到 1800
    assert ar._effective_timeout(3) == 600        # 90×3=270 → 保底 600
    assert ar._effective_timeout(0) == 600
    assert ar._effective_timeout(100) == 1800
    # 基础超时可被环境配置调小，此时按用例数起作用
    monkeypatch.setattr(config, "AUTO_EXEC_TIMEOUT", 100)
    assert ar._effective_timeout(3) == 270
    assert ar._effective_timeout(28) == 1800
