"""V5.11.2 诊断：复现 explore→parser→generator 链路 qwen-plus 返回 0 用例的解析失败。

在服务器上用项目 venv 运行：cwd=/root/ai-testflow
  /root/ai-testflow/venv/bin/python scripts/diag-v5112-parse.py
复用平台管道（llm_pool.build_client + CaseGenerator + parse_cases_detailed），
打印模型原始输出与逐条结构校验错误。
"""
import sys, os, json
sys.path.insert(0, "/root/ai-testflow")
sys.path.insert(0, "/root/ai-testflow/generator_core")
os.chdir("/root/ai-testflow")

from dotenv import load_dotenv
load_dotenv("/root/ai-testflow/.env")

from app.core.db import SessionLocal
from app.models.user import User
from app.services import llm_pool

db = SessionLocal()
owner = db.query(User).filter(User.username == "admin").first()
client = llm_pool.build_client(db, owner, "text")
print("client:", type(client).__name__ if client else None)

from src.generator.case_generator import CaseGenerator, parse_cases_detailed
from src.models.testcase import RequirementUnit, TestCase
from src.utils import jsonx

unit = RequirementUnit(
    name="账号或密码错误时提示失败",
    kind="module",
    description=("DBERP 后台登录页（/login）：输入正确账号密码可登录成功；"
                 "账号或密码错误时页面提示登录失败。页面探索发现：错误提示、"
                 "安全验证（CSRF）等逻辑，适合设计异常/反向用例。"),
    params=["账号或密码错误时提示失败"],
    constraints="",
)

gen = CaseGenerator(client=client, roles=["qa"])
prompt = gen._build_prompt(unit, "qa")
print("=== calling model ===")
text = client.generate(prompt)
print("=== RAW len=%d ===" % len(text))
print(text[:3600])
print("=== diag ===")
cases, diag = parse_cases_detailed(text)
print(diag)

raw_list = jsonx.find_dict_list(text, jsonx.CASE_KEYS)
print("raw items:", 0 if raw_list is None else len(raw_list))
for i, item in enumerate(raw_list or []):
    try:
        TestCase(**CaseGenerator._normalize(item))
        print(f"item[{i}] OK  keys={sorted(item.keys())}")
    except Exception as e:
        print(f"item[{i}] FAIL keys={sorted(item.keys()) if isinstance(item, dict) else type(item)}")
        print("   ", str(e)[:500])
