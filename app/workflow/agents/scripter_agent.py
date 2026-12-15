"""ScripterAgent：把测试用例转写为可执行的 pytest + Playwright(Python) 脚本（M2 实现）。

设计要点（契约 docs/contract-m2-execution.md 1/5 + V5.0 文档 3.3.2）：
- 按 module 分批（每批 ≤8 条）→ 每批一次 LLM 调用产出一个 test_cases_{n}.py
- LLM 只产出测试函数体：文件头（docstring / import / BASE_URL）由代码统一拼装，
  保证 import 一致性与 ast 校验对象完整
- ast.parse 语法校验失败自动重试 1 次（重试 prompt 附语法错误信息）；仍失败该批记
  error 但不中断整链（失败批不落盘，避免污染 pytest 收集）
- conftest.py / mapping.json 由代码模板生成，不经 LLM

接入点兼容：engine.py 以 `run_scripter(pages_md, cases, out_dir)` 三参调用（M1 接入
形态），本实现沿用该签名并追加可选参数（client / progress_cb），不破坏现有流水线。
"""
import ast
import json
import logging
import re
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger("workflow.agents.scripter")

# 每批最多用例数（契约 1：按 module 分批 ≤8 条/批）
BATCH_SIZE = 8

# prompt 模板（app/workflow/agents/templates/scripter_case.txt，风格对齐 generator prompts）
_PROMPT_PATH = Path(__file__).parent / "templates" / "scripter_case.txt"

# markdown 代码块围栏剥离（模型偶发输出 ```python ... ```）
_FENCE_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.S)

# URL 护栏：pages_md 里的真实页面行（`URL：https://...` 或 `URL: https://...`）
_URL_LINE_RE = re.compile(r"URL[:：]\s*(\S+)", re.I)
# URL 护栏：生成代码中的 goto 路径字面量（BASE_URL + "/path"）；V5.15.1 斜杠可选，
# 缺前导斜杠（BASE_URL + "purchase-order/add"）也要命中交给 _replace_path 修正
_GOTO_RE = re.compile(r'(BASE_URL\s*\+\s*)(["\'])(/?[^"\']*)\2')
# URL 护栏：替换行尾追加的标记注释
_URL_FIX_MARK = "  # AITF-URL-FIX：原路径不存在已替换"
# URL 护栏：f-string goto（f"{BASE_URL}/path"）中的字面量路径片段（V5.15.1 斜杠可选）
_GOTO_FSTRING_RE = re.compile(r'(goto\(\s*f)(["\'])\{BASE_URL\}(/?[^"\']*)\2')
# URL 护栏：完整 URL goto（page.goto("https://host/path")），仅校验替换 path 部分
_GOTO_FULL_RE = re.compile(r'(goto\(\s*)(["\'])(https?://[^"\']+)')

# 文案护栏：页面摘要里的真实元素行（`[e1] link 首页（选中）` / `- [e3] textbox 商品名称`，
# 也兼容 `导航「系统管理」` 这类 role 与文案间无空格的旧格式）
_ELEM_LINE_RE = re.compile(r"^\s*-?\s*\[e\d+\]\s+(.+?)\s*$", re.M)
# 文案护栏：元素行尾的「（选中）」标记（半角括号同样识别）
_ELEM_SELECTED_RE = re.compile(r"[（(]选中[)）]\s*$")
# 文案护栏：纳入校验的 get_by_xxx 家族
_GETBY_FUNCS = {"get_by_role", "get_by_label", "get_by_placeholder", "get_by_text"}
# V5.16.2 角色感知改写：label/placeholder/text API 的文案命中这些 role 的元素
# → 整调用改写为 get_by_role（get_by_label 匹配不到 button，真实故障：保存采购订单）
_ROLE_REWRITE_TARGETS = {"button", "link", "checkbox", "radio", "tab", "menuitem"}
# V5.16.2 表单字段名纠正的目标角色（给定文案包含真实字段标签 → 改名为真实标签）
_FORM_ROLES = {"textbox", "combobox", "searchbox", "textarea"}
# extract_element_roles 认识的 role（摘要行首词不在此集合视为旧格式，不收录）
_KNOWN_ROLES = {"button", "link", "textbox", "combobox", "checkbox", "radio",
                "tab", "menuitem", "searchbox", "textarea", "option", "switch"}

# 文件头模板：LLM 不写 import，由代码统一拼装（契约 1：文件顶部不写 import playwright）
_FILE_HEADER = '''"""AI 生成 Playwright 测试脚本（模块：{module}）。由 scripter_agent 自动产出，勿手工修改。"""
import os
import pytest
from playwright.sync_api import expect

BASE_URL = os.environ.get("AITF_BASE_URL", "http://localhost:3000")
'''

# conftest.py 模板（契约 1：模板固化在代码里，不由 LLM 生成）
_CONFTEST_TEMPLATE = '''"""AITF 自动生成：pytest 全局配置（勿手工修改）。

- base_url：测试代码从环境变量 AITF_BASE_URL 读取被测系统地址
- 登录态：AITF_STORAGE_STATE 指向 storage_state.json 存在时，注入 browser context
- 失败截图：用例失败自动写入 AITF_SHOTS_DIR（文件名 = nodeid 安全化）
"""
import os
import re

import pytest

STORAGE_STATE = os.environ.get("AITF_STORAGE_STATE", "")
SHOTS_DIR = os.environ.get("AITF_SHOTS_DIR", "shots")

# V5.14.7：历史版本备份/缓存目录不参与收集（同名 test_cases_*.py 会因
# 无 __init__.py 按 basename 导入而「import file mismatch」整轮收集崩溃）
collect_ignore_glob = ["heal_backup*", "__pycache__"]


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    """AITF_STORAGE_STATE 存在时注入登录态（pytest-playwright 官方扩展点）。"""
    if STORAGE_STATE and os.path.exists(STORAGE_STATE):
        return {**browser_context_args, "storage_state": STORAGE_STATE}
    return browser_context_args


@pytest.fixture(autouse=True)
def _aitf_fast_fail(page):
    """快速失败：动作默认超时 8s、导航 15s（Playwright 默认 30s 太慢，
    坏定位器会逐条拖满 30s 导致整轮超时被杀）。"""
    page.set_default_timeout(8000)
    page.set_default_navigation_timeout(15000)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """用例失败自动截图到 AITF_SHOTS_DIR，文件名为 nodeid 安全化后的字符串。"""
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" and rep.failed:
        page = item.funcargs.get("page")
        if page is None:
            return
        try:
            os.makedirs(SHOTS_DIR, exist_ok=True)
            name = re.sub(r"[^A-Za-z0-9_.-]+", "_", item.nodeid)[-150:]
            page.screenshot(path=os.path.join(SHOTS_DIR, f"{name}.png"), full_page=True)
        except Exception:  # noqa: BLE001  截图失败不影响测试结果
            pass
'''


# ============ 用例归一化 ============

def _get(case, key: str, default=""):
    """兼容 TestCase 对象与 dict 的字段读取。"""
    if isinstance(case, dict):
        return case.get(key, default)
    return getattr(case, key, default)


def _normalize_cases(cases: list) -> list[dict]:
    """用例数组 → 统一 dict 列表；缺失 case_id 时按 TC-xxx 序号补齐（与 ensure_case_ids 规则一致）。"""
    out: list[dict] = []
    max_n = 0
    # 先扫一遍已有最大序号，避免与引擎末尾的 ensure_case_ids 结果冲突
    for c in cases:
        m = re.match(r"^TC-?0*(\d+)$", str(_get(c, "case_id") or "").strip())
        if m:
            max_n = max(max_n, int(m.group(1)))
    for c in cases:
        cid = str(_get(c, "case_id") or "").strip()
        if not cid:
            max_n += 1
            cid = f"TC-{max_n:03d}"
        steps = [str(s).strip() for s in (_get(c, "steps") or []) if str(s).strip()]
        expects = [str(s).strip() for s in (_get(c, "step_expectations") or []) if str(s).strip()]
        expected = str(_get(c, "expected") or "").strip()
        # 逐步预期缺失时兜底：单步挂整体预期，多步每步挂整体预期（冗余但信息完整）
        if not expects and steps:
            expects = [expected] if len(steps) == 1 else [expected] * len(steps)
        out.append({
            "case_id": cid,
            "title": str(_get(c, "title") or "").strip(),
            "module": str(_get(c, "module") or "").strip() or "通用",
            "case_type": str(_get(c, "case_type") or "").strip(),
            "priority": str(_get(c, "priority") or "").strip(),
            "pre_condition": str(_get(c, "pre_condition") or "").strip(),
            "steps": steps,
            "step_expectations": expects,
            "expected": expected,
            "test_data": str(_get(c, "test_data") or "").strip(),
        })
    return out


def _case_batches(cases: list[dict]) -> list[tuple[str, list[dict]]]:
    """按 module 保序分组，每组内切 BATCH_SIZE → [(module, 批用例), ...]。"""
    groups: dict[str, list[dict]] = {}
    for c in cases:
        groups.setdefault(c["module"], []).append(c)
    batches: list[tuple[str, list[dict]]] = []
    for module, group in groups.items():
        for i in range(0, len(group), BATCH_SIZE):
            batches.append((module, group[i:i + BATCH_SIZE]))
    return batches


# ============ LLM 调用与代码拼装 ============

def _resolve_llm_client() -> tuple[object | None, str]:
    """无外部注入 client 时自解析（引擎未向 scripter 传 client）。

    解析链：llm_service.resolve_effective（用户/平台默认/百炼 env 兜底）。
    失败返回 (None, "")，由调用方按「模型不可用」记 error，不中断整链。
    """
    try:
        from app.core.db import SessionLocal
        from app.services import llm_pool
        db = SessionLocal()
        try:
            # V5.0 P1：模型池优先（撞限流自动切换），池空回落单条生效配置
            client = llm_pool.build_client(db, None, "text")
            desc = llm_pool.describe_model(db, None, "text")
        finally:
            db.close()
        if client is not None:
            return client, desc
    except Exception as e:  # noqa: BLE001  LLM 解析失败不阻断，走 error 批
        logger.warning("scripter 解析 LLM 配置失败：%s", e)
    return None, ""


def _strip_fences(raw: str) -> str:
    """剥掉模型偶发输出的 markdown 围栏与首尾空白。"""
    text = (raw or "").strip()
    m = _FENCE_RE.search(text)
    if m:
        text = m.group(1).strip()
    return text


def _assemble_file(module: str, body: str) -> str:
    """文件头（代码生成）+ 测试函数体（LLM 产出）→ 完整测试文件。"""
    header = _FILE_HEADER.format(module=module)
    return header + "\n\n" + body.strip() + "\n"


def _prune_extra_tests(body: str, expected: set[str]) -> tuple[str, list[str]]:
    """剔除 LLM 多产出/重复定义的测试函数（真实故障 run 04aa82cc1dab：

    tc_002~005 在两个文件各定义一次 → pytest 收集 32 条而 mapping 仅 28，
    通过率/总数全对不上）。保留首个定义；不在 expected 集的函数整段删除。
    返回 (清理后代码, 剔除名单)；语法解析失败原样返回（交给既有语法重试链）。
    """
    try:
        tree = ast.parse(body)
    except SyntaxError:
        return body, []
    spans: list[tuple[str, int, int]] = []  # (函数名, 起始行 0-based, 结束行含)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name.startswith("test_"):
            spans.append((node.name, node.lineno - 1, node.end_lineno or node.lineno))
    if not spans:
        return body, []
    drop: set[int] = set()
    removed: list[str] = []
    seen: set[str] = set()
    for name, s, e in spans:
        if name not in expected:
            drop.update(range(s, e))
            removed.append(f"{name}（不在本批用例集）")
        elif name in seen:
            drop.update(range(s, e))
            removed.append(f"{name}（重复定义）")
        else:
            seen.add(name)
    if not drop:
        return body, []
    lines = body.splitlines(keepends=True)
    return "".join(l for i, l in enumerate(lines) if i not in drop), removed


def extract_real_paths(pages_md: str) -> list[str]:
    """从页面结构摘要提取真实页面的 path 集合（`URL：` 行，保序去重）。

    摘要无任何 URL（纯文档任务无探索）时返回空列表，调用方应跳过护栏校验。
    """
    paths: list[str] = []
    for m in _URL_LINE_RE.finditer(pages_md or ""):
        path = urlparse(m.group(1)).path or "/"
        if path not in paths:
            paths.append(path)
    return paths


def extract_real_texts(pages_md: str) -> set[str]:
    """从页面结构摘要提取真实元素文案集合（`[eN] role 文案` 行）。

    行格式如 `[e1] link 首页（选中）`、`- [e3] textbox 商品名称`：
    文案 = role 之后到行尾的内容，去掉「（选中）」尾巴；若被成对「」包裹
    （如 `导航「系统管理」`）则剥掉引号。摘要无元素行时返回空集合，
    调用方应跳过文案护栏校验。
    """
    texts: set[str] = set()
    for m in _ELEM_LINE_RE.finditer(pages_md or ""):
        rest = m.group(1)
        # 文案 = role 之后的内容：role 与文案以空白分隔（`link 首页`）；
        # 无空格的旧格式（`导航「系统管理」`）取「」内文案，无「」时整段视作文案
        parts = rest.split(None, 1)
        text = parts[1].strip() if len(parts) > 1 else rest.strip()
        text = _ELEM_SELECTED_RE.sub("", text).strip()
        quoted = re.search(r"「([^」]+)」", text)
        if quoted:
            text = quoted.group(1).strip()
        if text:
            texts.add(text)
    return texts


def extract_element_roles(pages_md: str) -> dict[str, str]:
    """[eN] 行 → {真实文案: role}（V5.16.2 角色感知护栏用）。

    仅收录行首 role 在 _KNOWN_ROLES 集合内的行（「导航「系统管理」」这类旧格式
    无英文 role，不收录，避免把「导航」误当角色）；同文案后写覆盖。
    """
    elements: dict[str, str] = {}
    for m in _ELEM_LINE_RE.finditer(pages_md or ""):
        rest = m.group(1)
        parts = rest.split(None, 1)
        if len(parts) < 2:
            continue
        role = parts[0].strip().lower()
        if role not in _KNOWN_ROLES:
            continue
        text = _ELEM_SELECTED_RE.sub("", parts[1].strip()).strip()
        quoted = re.search(r"「([^」]+)」", text)
        if quoted:
            text = quoted.group(1).strip()
        if text:
            elements[text] = role
    return elements


def _first_segment(path: str) -> str:
    """path 的首个路径段（/store-goods/add → store-goods；/ → 空串）。"""
    parts = (path or "").strip("/").split("/")
    return parts[0] if parts and parts[0] else ""


def guard_urls(code: str, pages_md: str) -> str:
    """URL 护栏：把 LLM 编造的 goto 路径替换为页面结构摘要中的真实路径。

    覆盖三类写法（P1 增强）：
    - `BASE_URL + "/path"` 拼接字面量
    - `f"{BASE_URL}/path"` f-string 字面量片段
    - `page.goto("https://host/path")` 完整 URL（保持协议+host 不动，仅替换 path）

    规则：
    - 摘要中不存在该路径 → 优先替换为「首个 path 段相同」的真实路径；
      没有同段路径 → 替换为摘要中的入口路径（第一个 URL 的 path）
    - 替换行尾追加 `# AITF-URL-FIX：原路径不存在已替换` 注释，替换情况记日志
    - pages_md 无任何 URL 时原样返回（不拦）
    """
    real = extract_real_paths(pages_md)
    if not real:
        return code
    real_set = set(real)
    entry = real[0]
    fixed_paths: list[str] = []
    changed = {"n": 0}  # 当前行替换计数（_GOTO_RE.subn 只说明匹配数，不含是否改动）

    def _pick(path: str) -> str:
        """编造路径的替换目标：同段真实路径优先，否则入口路径。"""
        seg = _first_segment(path)
        if seg:
            same = next((p for p in real if p != "/" and _first_segment(p) == seg), "")
            if same:
                return same
        return entry

    def _replace_path(path: str) -> tuple[str | None, str]:
        """path 真实 → (None, "")；编造/缺前导斜杠 → (修正后 path, "原 → 新" 描述)。

        V5.15.1 补前导斜杠：`BASE_URL + "purchase-order/add"` 拼出
        `https://hostpurchase-order/add`（真实故障 run @任务「5」），路径语义正确
        但缺 `/` 会让页面停在 about:blank——缺斜杠即使路径真实也要修正。
        """
        if path in ("",):
            return None, ""  # BASE_URL + "" 之类的空串不动
        if not path.startswith("/"):
            norm = "/" + path
            if norm in real_set:
                return norm, f"{path} → {norm}（补前导斜杠）"
            path = norm
        if path in real_set:
            return None, ""
        replacement = _pick(path)
        return replacement, f"{path} → {replacement}"

    def _fix_concat(match: re.Match) -> str:
        prefix, quote, path = match.group(1), match.group(2), match.group(3)
        replacement, desc = _replace_path(path)
        if replacement is None:
            return match.group(0)
        changed["n"] += 1
        fixed_paths.append(desc)
        return f"{prefix}{quote}{replacement}{quote}"

    def _fix_fstring(match: re.Match) -> str:
        prefix, quote, path = match.group(1), match.group(2), match.group(3)
        replacement, desc = _replace_path(path)
        if replacement is None:
            return match.group(0)
        changed["n"] += 1
        fixed_paths.append(desc)
        return f"{prefix}{quote}{{BASE_URL}}{replacement}{quote}"

    def _fix_full(match: re.Match) -> str:
        prefix, quote, url = match.group(1), match.group(2), match.group(3)
        parsed = urlparse(url)
        replacement, desc = _replace_path(parsed.path or "/")
        if replacement is None:
            return match.group(0)
        changed["n"] += 1
        fixed_paths.append(desc)
        rebuilt = f"{parsed.scheme}://{parsed.netloc}{replacement}"
        if parsed.query:
            rebuilt += "?" + parsed.query
        if parsed.fragment:
            rebuilt += "#" + parsed.fragment
        return f"{prefix}{quote}{rebuilt}{quote}"

    out_lines: list[str] = []
    for line in code.splitlines():
        changed["n"] = 0
        new_line = _GOTO_RE.sub(_fix_concat, line)
        new_line = _GOTO_FSTRING_RE.sub(_fix_fstring, new_line)
        new_line = _GOTO_FULL_RE.sub(_fix_full, new_line)
        if changed["n"]:
            new_line += _URL_FIX_MARK
        out_lines.append(new_line)
    if fixed_paths:
        logger.info("URL 护栏替换 %d 处：%s", len(fixed_paths), "；".join(fixed_paths))
    result = "\n".join(out_lines)
    # splitlines/join 会吞掉末尾换行，保真还原
    return result + "\n" if code.endswith("\n") else result


def _common_prefix_len(a: str, b: str) -> int:
    """两字符串的公共前缀长度（逐字符比较，避免引入 os.path）。"""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _byte_col_to_char(line: str, byte_col: int) -> int:
    """ast 节点的 col_offset/end_col_offset 是 UTF-8 字节偏移，
    中英文混排时与 str 行内字符下标不一致，这里转成字符偏移用于行内切片。
    （真实故障：`get_by_label("系统名称")` 中文文案按字节切片切坏字符串。）"""
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", errors="ignore"))


def _guard_element_texts(code: str, pages_md: str) -> tuple[str, list[str]]:
    """元素文案护栏：把 LLM 编造的 get_by_xxx 文案替换为摘要中的真实文案。

    规则：
    - 仅检查 get_by_role / get_by_label / get_by_placeholder / get_by_text 调用
      （含 locator 链式，ast 层为 Attribute 调用取 func.attr 判断），文案取
      name=/label=/text= 关键字参数或首个位置参数（get_by_role 为第 2 个）的字符串字面量
    - 匹配规则（宽松防误伤）：文案与任一真实文案完全相等或互为子串 → 合法放行
    - 编造处理：优先替换为「包含该编造文本的最短真实文案」；无包含关系但与某真实
      文案有 ≥2 字公共前缀 → 替换为公共前缀最长者（同长取更短，如「系统名称」→
      「系统基本信息」）；仍找不到 → 代码不动，记入 warnings
      （格式 `get_by_xxx("编造文本") @ 行N`），由调用方 log.warning 汇总
    - 字符串节点按 (lineno, col_offset, end_col_offset) 行级切片替换引号内内容，
      天然保持代码格式；替换后仍校验 ast.parse（失败则回退原代码）
    - pages_md 无真实文案（extract 结果空）时原样返回不拦

    返回 (清理后代码, warnings 列表)。
    """
    real = extract_real_texts(pages_md)
    if not real:
        return code, []
    _elem_roles = extract_element_roles(pages_md)
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, []
    # (lineno, end_lineno, col, end_col, 新文本, mode)；mode "q"=保留引号换内容，"raw"=整段替换
    edits: list[tuple[int, int, int, int, str, str]] = []
    warnings: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            name = func.attr
        elif isinstance(func, ast.Name):
            name = func.id
        else:
            continue
        if name not in _GETBY_FUNCS:
            continue
        # 文案来源：关键字参数 name=/label=/text= 优先，否则位置参数兜底
        const = None
        for kw in node.keywords:
            if kw.arg in ("name", "label", "text") \
                    and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                const = kw.value
                break
        if const is None:
            idx = 1 if name == "get_by_role" else 0
            if len(node.args) > idx:
                cand = node.args[idx]
                if isinstance(cand, ast.Constant) and isinstance(cand.value, str):
                    const = cand
        if const is None or not const.value:
            continue
        text = const.value
        # 宽松匹配：完全相等或互为子串即合法（如「保存」⊂「保存配置」）
        if any(text == r or text in r or r in text for r in real):
            # V5.16.2 角色感知改写（仅 label/placeholder/text 家族）：文案命中的
            # 是按钮/链接类元素 → 整调用改写为 get_by_role（get_by_label 匹配不到
            # button，真实故障：get_by_label("保存采购订单") 原样落盘运行必挂）
            if name in ("get_by_label", "get_by_placeholder", "get_by_text"):
                btn = max((r for r in real
                           if (text == r or text in r)
                           and _elem_roles.get(r, "") in _ROLE_REWRITE_TARGETS),
                          key=len, default="")
                if btn:
                    role = _elem_roles[btn]
                    recv = ""
                    if isinstance(func, ast.Attribute) and func.value is not None:
                        recv = ast.unparse(func.value) + "."
                    edits.append((node.lineno, node.end_lineno or node.lineno,
                                  node.col_offset, node.end_col_offset,
                                  f'{recv}get_by_role("{role}", name="{btn}")', "raw"))
                    continue
            # V5.16.2 表单字段名纠正：给定文案包含真实表单字段标签
            # （真实故障：get_by_label("选择供应商")——可见标签是「供应商」，
            #   「选择供应商」只是下拉占位项，get_by_label 反向子串匹配不到）
            if name in ("get_by_label", "get_by_placeholder"):
                fields = [r for r in real
                          if r != text and r in text
                          and _elem_roles.get(r, "") in _FORM_ROLES]
                if fields:
                    r = max(fields, key=len)
                    edits.append((const.lineno, const.end_lineno or const.lineno,
                                  const.col_offset, const.end_col_offset, r, "q"))
                    continue
            continue
        # 编造：包含它的最短真实文案优先（互为子串规则下通常已放行，此处兜底）
        containing = [r for r in real if text in r]
        if containing:
            replacement = min(containing, key=len)
        else:
            # 退化：公共前缀 ≥2 字的真实文案中最长者（同长取更短）
            best_len, best = 0, ""
            for r in real:
                n = _common_prefix_len(text, r)
                if n > best_len or (n == best_len and best and len(r) < len(best)):
                    best_len, best = n, r
            replacement = best if best_len >= 2 else None
        if replacement is None:
            warnings.append(f'{name}("{text}") @ 行{const.lineno}')
            continue
        edits.append((const.lineno, const.end_lineno or const.lineno,
                      const.col_offset, const.end_col_offset, replacement, "q"))
    if not edits:
        return code, warnings
    lines = code.splitlines(keepends=True)
    # 倒序替换保证前面编辑不影响后面节点的行列偏移
    for lineno, end_lineno, col, ecol, new_text, mode in sorted(edits, reverse=True):
        if end_lineno != lineno:
            continue  # 多行字符串不在此护栏范围（Playwright 定位器实际不会出现）
        line = lines[lineno - 1]
        col = _byte_col_to_char(line, col)
        ecol = _byte_col_to_char(line, ecol)
        seg = line[col:ecol]
        if mode == "raw":
            # 整调用替换（角色感知改写）：直接换 span，无引号语义
            if not seg:
                continue
            lines[lineno - 1] = line[:col] + new_text + line[ecol:]
        else:
            if len(seg) < 2:
                continue  # 引号包裹异常，跳过防误伤
            # col 指向开引号、ecol 在闭引号之后：保留首尾引号仅换内容
            lines[lineno - 1] = line[:col] + seg[0] + new_text + seg[-1] + line[ecol:]
    result = "".join(lines)
    try:
        ast.parse(result)
    except SyntaxError:  # 理论不可达（仅换字符串字面量），防御性回退
        return code, warnings
    return result, warnings


# 定位器 lint：禁止的 Page 级定位 API（Playwright 无 page.select_option 等，
# 且这些旧式 API 的选择器字符串绕过文案护栏，真实故障 run @任务「5」0/10）
_PAGE_LOCATOR_APIS = {"fill", "click", "dblclick", "check", "uncheck", "hover",
                      "select_option", "set_input_files", "tap", "drag_and_drop"}


def _extract_allowed_options(pages_md: str) -> set[str]:
    """摘要「选项：a | b | c」辅助行 → 全部合法下拉选项文案（无辅助行返回空集）。"""
    opts: set[str] = set()
    for m in re.finditer(r"选项：(.+)", pages_md or ""):
        for part in m.group(1).split("|"):
            part = part.strip()
            if part:
                opts.add(part)
    return opts


def _lint_locators(code: str, pages_md: str) -> str:
    """定位器 lint（V5.16.2）：LLM 绕开 get_by_* 家族 / 编造下拉选项 → 带错重试。

    背景真实故障 run @任务「5」：提示词禁了 get_by_*,LLM 改写 page.fill("text=采购单号")
    与 page.select_option("text=供应商A")（前者非链式 API 绕过文案护栏、后者 Playwright
    根本没有 Page.select_option）→ 10/10 全灭。软约束已 28 连败，改为代码级拒绝+重试。

    规则（命中即拒，错误信息作为 prev_error 重新生成本批代码）：
    1. 禁止 Page 级定位 API：page.fill/click/select_option/… → 一律 get_by_xxx 链式
    2. 禁止 text=/xpath= 选择器字符串（绕过文案事实源；css= 按提示词规则仍允许）
    3. select_option 的选项文案必须是摘要「选项：」行出现过的真实选项；
       摘要标注 ⚠ 的空下拉（无可选项）本就不该出现在代码里，编造选项必拒
    4. 摘要含「定位锚点」行（页面无 <label> 关联，get_by_label/get_by_placeholder
       必然超时，真实故障 run @任务「5」第三轮 0/10 根因）→ 禁用 get_by_label/
       get_by_placeholder，一律用锚点 page.locator('input[name="…"]')；下拉用
       select_option(label="显示文本")
    摘要无「选项：」行时跳过规则 3（无事实源不拦）；无「定位锚点」时跳过规则 4。
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ""  # 语法错误交给既有链路，不重复报
    allowed = _extract_allowed_options(pages_md)
    has_anchor = "定位锚点" in (pages_md or "")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr = node.func.attr
        recv = node.func.value
        if has_anchor and attr in ("get_by_label", "get_by_placeholder"):
            return (f"第 {node.lineno} 行使用了 page.{attr}(...)——本页面表单控件无 <label>/placeholder "
                    f"关联，该定位器必然超时；必须使用摘要「定位锚点」给出的定位器，"
                    f'如 page.locator(\'input[name="…"]\')；下拉用 select_option(label="显示文本")')
        if isinstance(recv, ast.Name) and recv.id == "page" and attr in _PAGE_LOCATOR_APIS:
            hint = ("必须使用摘要「定位锚点」，如 page.locator('input[name=\"…\"]')"
                    if has_anchor else
                    "一律改用 page.get_by_label(...) / page.get_by_role(...) 等语义定位器链式调用，"
                    "例如 page.get_by_label(\"采购单号\").fill(\"P001\")")
            return (f"第 {node.lineno} 行使用了 page.{attr}(...)——Page 级定位 API 已禁用，{hint}")
        if attr == "locator" and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                low = arg.value.strip().lower()
                if low.startswith("xpath=") or low.startswith("text="):
                    return (f"第 {node.lineno} 行使用了 {arg.value.split('=')[0]}= 选择器——已禁用，"
                            "改用 page.get_by_label(...) / page.get_by_role(...) 语义定位")
        if attr == "select_option" and has_anchor and node.args:
            # 锚点场景 option value 是内部 id：位置参数按 value 匹配必然超时（真实故障）
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return (f'第 {node.lineno} 行 select_option("{first.value}") 用了位置参数——'
                        "option 的 value 是内部 id 不是显示文本，必须写 "
                        'select_option(label="选项显示文本")')
        if attr == "select_option" and allowed:
            vals = []
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    vals.append(a.value)
            for kw in node.keywords:
                if kw.arg in ("value", "label") and isinstance(kw.value, ast.Constant) \
                        and isinstance(kw.value.value, str):
                    vals.append(kw.value.value)
            for v in vals:
                if v not in allowed:
                    preview = "、".join(sorted(allowed))[:60]
                    return (f'第 {node.lineno} 行 select_option("{v}") 不是下拉的真实选项——'
                            f"只能使用页面结构摘要「选项：」行列出的选项（{preview}）；"
                            "标注 ⚠ 的空下拉（无可选项）一律跳过该步骤")
    return ""


# .first 护栏：get_by_* 之后的动作/断言自动补 .first（严格模式下多元素命中直接抛错，
# 真实故障 run @任务「5」：保存采购订单按钮页面上下两个、select2 占位文案命中 3 处）
_FIRST_ACTION_RE = re.compile(
    r'(\.get_by_(?:role|label|placeholder|text)\((?:[^()]|\([^()]*\))*\))'
    r'\.(?!first\b)(click|fill|dblclick|check|uncheck|hover|select_option|press|type|clear|set_input_files)\(')
_FIRST_EXPECT_RE = re.compile(
    r'(expect\((?:page\.)?get_by_(?:role|label|placeholder|text)\((?:[^()]|\([^()]*\))*\))\)(\.)')
# locator("…has-text(…)…") 文本匹配天然可能多元素命中（真实故障 run @任务「5」第 4 轮：
# locator("button:has-text(\"保存采购订单\")") strict mode violation）→ 动作链同样补 .first
# 注：(?:\\.)|(?!\2). 允许字符串内转义引号（\"）不截断匹配
_HAS_TEXT_ACTION_RE = re.compile(
    r'(locator\(\s*(["\'])(?:(?:\\.)|(?!\2).)*has-text\((?:(?:\\.)|(?!\2).)*\)\2\s*\))'
    r'\.(?!first\b)(click|fill|dblclick|check|uncheck|hover|select_option|press|type|clear)\(')
# has-text("…") 内部文案抽取（V5.16.3 文案护栏用；开/闭引号前的多余反斜杠 \\" 均兼容）
_HAS_TEXT_RE = re.compile(r'(has-text\(\s*(?:\\)?)(["\'])((?:(?:\\.)|(?!\2).)*?)(\\?)\2')


def _add_first_guard(code: str) -> str:
    """get_by_* 定位链的动作调用与 expect 断言自动补 .first。

    生成的冒烟/回归脚本可容忍 first-match 语义（探索器自身也全程 .first）；
    严格模式多元素命中是高频真实故障，值得用轻微语义放宽换取稳定性。
    已显式写 .first 的不改；正则只在 get_by_* 调用后插入， locator(css=) 链不受影响。
    """
    out = _FIRST_ACTION_RE.sub(r'\1.first.\2(', code)
    out = _FIRST_EXPECT_RE.sub(r'\1.first)\2', out)
    out = _HAS_TEXT_ACTION_RE.sub(r'\1.first.\3(', out)
    if out == code:
        return code
    try:
        ast.parse(out)
    except SyntaxError:  # 正则插入理论上不破坏语法，防御性回退
        return code
    return out


def _guard_has_text(code: str, pages_md: str) -> tuple[str, list[str]]:
    """has-text("…") 伪 CSS 选择器内的文案同样受事实源约束。

    真实故障 run @任务「5」第 5 轮：locator('button:has-text("添加采购订单")')——
    页面只有「添加」按钮，has-text 参数是字符串内部，ast 遍历管不到 → 文本级正则。
    匹配/替换规则与 _guard_element_texts 一致（宽松放行 + 包含/公共前缀替换）。
    """
    real = extract_real_texts(pages_md)
    if not real:
        return code, []
    warnings: list[str] = []

    def _repl(m: re.Match) -> str:
        text = m.group(3)
        if not text or any(text == r or text in r for r in real):
            return m.group(0)
        # 真实文案是编造文案的子串（「添加」⊂「添加采购订单」）→ 收紧为真实短文案；
        # 注意与 _guard_element_texts 不同：has-text 是子串匹配，写长词包住真实文案
        # 会命中错误元素，不能像 get_by_* 那样放行
        contained = [r for r in real if r in text]
        if contained:
            replacement = max(contained, key=len)
            return f'{m.group(1)}{m.group(2)}{replacement}{m.group(4)}{m.group(2)}'
        containing = [r for r in real if text in r]
        if containing:
            replacement = min(containing, key=len)
        else:
            best_len, best = 0, ""
            for r in real:
                n = _common_prefix_len(text, r)
                if n > best_len or (n == best_len and best and len(r) < len(best)):
                    best_len, best = n, r
            replacement = best if best_len >= 2 else None
        if replacement is None:
            warnings.append(f'has-text("{text}")')
            return m.group(0)
        return f'{m.group(1)}{m.group(2)}{replacement}{m.group(4)}{m.group(2)}'

    out = _HAS_TEXT_RE.sub(_repl, code)
    return out, warnings


def _gen_batch_code(client, module: str, batch: list[dict], pages_md: str, prev_error: str = "",
                    temperature: float = 0.2) -> str:
    """一次 LLM 调用产出一批测试函数体。prev_error 非空 = 重试（附语法/lint 错误信息）。"""
    prompt = _PROMPT_PATH.read_text(encoding="utf-8")
    cases_json = json.dumps(batch, ensure_ascii=False, indent=1)
    prompt = (prompt
              .replace("{pages_md}", (pages_md or "（无页面结构摘要，按用例语义选择定位器）").strip()[:6000])
              .replace("{module}", module)
              .replace("{count}", str(len(batch)))
              .replace("{cases_json}", cases_json))
    if prev_error:
        prompt += (
            f"\n\n【上一次输出违反了硬性约定，请严格按【硬性约定】修正后重新输出完整代码】\n"
            f"违规详情：{prev_error}\n"
            f"注意：只输出从 def test_ 开始的纯 Python 函数代码，不要围栏、不要解释。\n"
            f"特别提醒：元素定位与下拉选项只能来自【被测系统页面结构摘要】，用例数据里没有的"
            f"供应商/物流公司等名称绝不允许编造，没有数据的步骤直接跳过。"
        )
    return _strip_fences(_call_llm(client, prompt, temperature=temperature))


def _call_llm(client, prompt: str, temperature: float = 0.2) -> str:
    """统一 LLM 调用：优先 chat() 拉大输出预算，不可用则回退 generate()。

    thinking 模型的思考过程会占用输出 token 预算，默认 8192 常被思考耗尽
    导致正文 content 为空（实测 Qwen3 系列），故显式给到 32768。
    """
    messages = [{"role": "user", "content": prompt}]
    if hasattr(client, "chat"):
        try:
            return client.chat(messages, temperature=temperature, max_tokens=32768)
        except Exception:  # noqa: BLE001  大预算被端点拒绝等情况 → 默认参数重试
            return client.chat(messages)
    return client.generate(prompt)


# ============ 主入口 ============

def run_scripter(pages_md: str, cases: list, out_dir: str, client=None, progress_cb=None):
    """把结构化用例转写为 pytest + Playwright 脚本，写入 {out_dir}/auto/。

    入参：
        pages_md   ：被测系统页面结构摘要文本（crawler 步骤产物，辅助定位器选择）
        cases      ：用例数组（TestCase 对象或 dict，字段含 title/module/steps/expected 等）
        out_dir    ：任务输出目录（脚本落盘在其下 auto/ 子目录，契约 1）
        client     ：可选 LLM 客户端（需有 .generate(prompt)）；缺省时自解析
        progress_cb：可选回调 (done_batches, total_batches, module)，用于 StepLog 进度

    出参：(auto_dir, summary, details_json)
    """
    auto_dir = Path(out_dir) / "auto"
    auto_dir.mkdir(parents=True, exist_ok=True)

    norm = _normalize_cases(cases or [])
    batches = _case_batches(norm)
    total = len(norm)

    if total == 0:
        summary = "0 个用例 → 0 个脚本文件（无用例可生成）"
        return str(auto_dir), summary, json.dumps(
            {"auto_dir": str(auto_dir), "cases_count": 0, "files": [], "errors": []},
            ensure_ascii=False)

    if client is None:
        client, model_desc = _resolve_llm_client()
    else:
        model_desc = "外部注入客户端"
    if client is None:
        # 模型不可用：不产出任何脚本，整步记 failed（由引擎捕获），避免生成空壳产物
        msg = "未解析到可用 LLM 配置，无法生成自动化脚本（请到【模型设置】配置模型）"
        logger.error(msg)
        raise RuntimeError(msg)

    # conftest.py 固定产出（幂等覆盖）
    (auto_dir / "conftest.py").write_text(_CONFTEST_TEMPLATE, encoding="utf-8")

    # 旧脚本清理（重试/重新生成场景）：上一轮产物与新批次混排会产生重复函数名
    # （真实故障 run 04aa82cc1dab：tc_002~005 在两个文件各定义一次，
    #   pytest 收集 32 条而 mapping 仅 28，通过率/总数全对不上）
    stale = sorted(auto_dir.glob("test_cases_*.py"))
    for f in stale:
        f.unlink(missing_ok=True)
    (auto_dir / "report.json").unlink(missing_ok=True)
    if stale:
        logger.info("已清理上一轮旧脚本 %d 个文件后重新生成", len(stale))

    mapping: dict[str, str] = {}
    files_meta: list[dict] = []
    errors: list[dict] = []
    done_cases = 0

    for idx, (module, batch) in enumerate(batches):
        if progress_cb:
            try:
                progress_cb(idx, len(batches), module)
            except Exception:  # noqa: BLE001  进度回调失败不影响主流程
                pass

        code, syntax_err = "", ""
        for attempt in (1, 2, 3):  # 首次 + 语法/定位器 lint 失败重试 2 次（V5.16.2）
            # 第 3 次 temperature=0：同提示词下 LLM 服从性随机波动（实测忽好忽坏），
            # 前两次违规时降为确定性输出（V5.16.3）
            temp = 0.2 if attempt < 3 else 0.0
            try:
                code = _gen_batch_code(client, module, batch, pages_md, prev_error=syntax_err,
                                       temperature=temp)
            except Exception as e:  # noqa: BLE001  LLM 调用异常：重试一次后放弃
                syntax_err = f"LLM 调用异常：{e}"
                code = ""
            if not code.strip():
                # 空产出（模型剥掉 think 后可能为空）：视为失败，与语法错误同等对待
                syntax_err = syntax_err or "LLM 返回空内容"
            else:
                file_src = _assemble_file(module, code)
                try:
                    ast.parse(file_src)
                except SyntaxError as e:
                    syntax_err = f"line {e.lineno}: {e.msg}"
                    code = ""                 # 校验失败清空，不落盘坏文件
                    continue
                # V5.16.2 定位器 lint：Page 级 API / text= xpath= 选择器 / 编造下拉选项 → 带错重试
                lint_err = _lint_locators(code, pages_md)
                if lint_err:
                    syntax_err = lint_err
                    code = ""
                else:
                    syntax_err = ""           # 校验通过
                    break
        if not code:
            # 重试后仍失败：该批记 error 但不中断整链（契约 5）
            errors.append({
                "module": module,
                "case_ids": [c["case_id"] for c in batch],
                "error": syntax_err or "未知错误",
            })
            logger.error("脚本生成失败（module=%s，%d 条用例）：%s", module, len(batch), syntax_err)
            continue

        # URL 护栏：编造路径自动替换为页面摘要中的真实路径（落盘前最后一道防线）
        code = guard_urls(code, pages_md)

        # 元素文案护栏：编造的 get_by_xxx 文案自动替换为摘要真实文案（P1 增强）
        code, text_warnings = _guard_element_texts(code, pages_md)
        if text_warnings:
            logger.warning(
                "元素文案护栏：%d 处编造文案无法替换为真实文案，已保留原样（module=%s）：%s",
                len(text_warnings), module, "；".join(text_warnings))

        # V5.16.2 .first 护栏：严格模式多元素命中直接抛错（保存按钮×2 / select2 占位×3）
        code = _add_first_guard(code)

        # V5.16.3 has-text 文案护栏：locator("…has-text(\"编造\")…") 字符串内部同样校验
        code, ht_warnings = _guard_has_text(code, pages_md)
        if ht_warnings:
            logger.warning(
                "has-text 文案护栏：%d 处编造文案无法替换，已保留原样（module=%s）：%s",
                len(ht_warnings), module, "；".join(ht_warnings))

        # 函数名一致性：剔除 LLM 多产出/重复定义的测试函数（防止收集数 ≠ mapping 数）
        expected_funcs = {"test_" + c["case_id"].lower().replace("-", "_") for c in batch}
        code, pruned = _prune_extra_tests(code, expected_funcs)
        if pruned:
            logger.warning("脚本多余函数已剔除（module=%s）：%s", module, "、".join(pruned))

        file_name = f"test_cases_{len(files_meta)}.py"
        (auto_dir / file_name).write_text(_assemble_file(module, code), encoding="utf-8")
        file_cases = []
        for c in batch:
            func_name = "test_" + c["case_id"].lower().replace("-", "_")
            mapping[func_name] = c["case_id"]
            file_cases.append(c["case_id"])
        files_meta.append({"file": file_name, "module": module, "case_ids": file_cases})
        done_cases += len(batch)

    # mapping.json：{函数名 → 用例ID}（契约 1）
    (auto_dir / "mapping.json").write_text(
        json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")

    ok_files = len(files_meta)
    summary = f"AI 生成 Playwright 脚本：{total} 个用例 → {ok_files} 个脚本文件"
    if errors:
        lost = sum(len(e["case_ids"]) for e in errors)
        summary += f"（{lost} 条生成失败，详见步骤详情）"
    details = {
        "auto_dir": str(auto_dir),
        "cases_count": total,
        "generated_cases": done_cases,
        "files": files_meta,
        "mapping_count": len(mapping),
        "model": model_desc,
        "errors": errors,
    }
    return str(auto_dir), summary, json.dumps(details, ensure_ascii=False)
