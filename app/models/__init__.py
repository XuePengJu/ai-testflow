"""模型包：在此 import 各模型模块，确保注册到 Base.metadata。

init_db()（app/core/db.py）create_all 前也会直接 import，这里兜底保证
任何「先 import app.models」的调用路径都能发现全部模型。
（合并：保留 testflow 自动化两表 + 同步 testgen 记忆/附件/用量/统计等模块）
"""
from app.models.automation import TestTarget  # noqa: F401  M1 全链路：被测系统
from app.models.automation import ExecutionRun  # noqa: F401  M2 执行引擎：自动化执行记录
from app.models.llm_pool import LLMModelPool  # noqa: F401  V5.0 P1：多模型池
from app.models.prompt_override import PromptOverride  # noqa: F401  V5.10：提示词自定义
import app.models.memory  # noqa: F401  V7.0 条目级记忆
import app.models.chat_file  # noqa: F401  P0 聊天附件
import app.models.job  # noqa: F401  P0 后台任务运行表
import app.models.llm_usage  # noqa: F401  V5.12 LLM 用量
import app.models.request_stat  # noqa: F401  V5.12 请求量统计
