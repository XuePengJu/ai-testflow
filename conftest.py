"""pytest 全局配置：把日志/数据目录重定向到隔离位置，并关闭后台调度器。

背景：
1) M10.1：main.py 在 import 时调用 setup_logging()，默认相对路径 logs/——pytest 阶段
   import app.main 会把启动标记写进真实日志；此文件在任何测试模块 import 之前设置
   AITF_LOG_DIR，测试日志统一落 /tmp/aitf-test-logs/。
2) 同步 ai-testgen 的记忆/调度子系统后：lifespan 会启动 APScheduler（每晚记忆提炼）、
   访问统计 flusher、演示重建等后台线程；多个 TestClient 反复起停会造成跨用例的全局
   副作用与竞态（表现为「单文件跑全绿、合并跑一堆 FAILED」）。故测试环境：
   - AITF_ROOT_DIR → 临时目录（数据库/向量/上传不污染真实 app.db）
   - DB_TYPE=sqlite + DATABASE_URL 清空（强制本地库，绝不连真实 MySQL）
   - AITF_SCHEDULER=0（不启动 APScheduler 记忆提炼等后台任务，消除跨用例干扰）
   全部用 setdefault，允许显式 env 覆盖（需要测调度/加密的用例自行开启）。
"""
import os
import tempfile

os.environ.setdefault("AITF_LOG_DIR", "/tmp/aitf-test-logs")
os.environ.setdefault("AITF_ROOT_DIR", tempfile.mkdtemp(prefix="aitf_test_"))
os.environ.setdefault("DB_TYPE", "sqlite")
os.environ.setdefault("DATABASE_URL", "")
os.environ.setdefault("JWT_SECRET", "test-secret-for-pytest")
os.environ.setdefault("ENV", "dev")
os.environ.setdefault("DASHSCOPE_API_KEY", "")
os.environ.setdefault("AITF_ALLOW_DEMO", "1")   # 无真实模型/网络时走 mock，避免外部调用挂起
os.environ.setdefault("API_ENCRYPT", "0")       # 存量用例走明文；加密场景由 test_crypto monkeypatch 开启
os.environ.setdefault("AITF_SCHEDULER", "0")
