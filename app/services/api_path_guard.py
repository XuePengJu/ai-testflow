"""接口用例「接口路径事实源」守卫（P2）。

背景（老板拍板）：接口用例绝不能瞎猜接口路径，必须按页面抓包或文档明确的
接口路径写。页面自动化已有 guard_urls 先例（app/workflow/agents/
scripter_agent.py），本模块把同样思路落到接口用例 / 接口自动化脚本链路。

三类能力：
1. 事实源解析：parse_openapi / build_api_whitelist —— 把 Swagger 2.0 /
   OpenAPI 3.x 文档（JSON 优先；YAML 在 pyyaml 可用时兜底）解析成
   {path: {method 集合}} 白名单；解析不出返回 None（= 无事实源）。
2. 用例校验：guard_api_cases —— 生成完成的用例里出现具体接口路径
   （`POST /api/xxx` 或裸 `/api/xxx` 形态）时：
   - 无事实源 → 统一占位替换为「（⚠ 接口路径待补充：未提供接口文档，禁止猜测）」
   - 有事实源 → 路径+方法都在白名单内放行；path 不在 → 占位替换；
     path 在但 method 不在 → 仅告警不替换（「方法不在文档定义」）
3. 脚本校验：guard_api_script —— Python requests/httpx 自动化脚本里的
   URL 字面量不在白名单 → 行尾追加 `# AITF-API-FIX：...` 注释标记；
   能在文档里找到最接近的真实路径则直接替换（difflib 近似匹配）。

所有替换/标记都会以 warning 列表形式返回（含用例名 / 字段 / 原路径），
由调用方写入步骤详情（StepLog.details）或日志，保证可追溯。
"""
from __future__ import annotations

import difflib
import json
import re

__all__ = [
    "PLACEHOLDER_NO_DOC",
    "PLACEHOLDER_NOT_IN_DOC",
    "parse_openapi",
    "build_api_whitelist",
    "guard_api_cases",
    "guard_api_script",
]

# 无事实源（没给接口文档）时的占位文案
PLACEHOLDER_NO_DOC = "（⚠ 接口路径待补充：未提供接口文档，禁止猜测）"
# 有事实源但路径不在文档定义中时的占位文案
PLACEHOLDER_NOT_IN_DOC = "（⚠ 接口路径待补充：不在接口文档定义中）"

# OpenAPI paths 下的合法 HTTP 方法（小写）
_HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}

# 事实源文档长度上限（防止超大文档拖慢 YAML 兜底解析）
_MAX_DOC_LEN = 2 * 1024 * 1024

# ============ 文本中接口路径形态识别 ============

# 形态一：HTTP 方法 + 路径，如 `POST /api/orders`、`GET /api/orders/{id}`
_METHOD_PATH_RE = re.compile(
    r"\b(GET|POST|PUT|DELETE|PATCH)\s+(/[A-Za-z0-9_\-.{}/]*)",
    re.IGNORECASE,
)

# 形态二：裸接口路径（必须以 /api/ 前缀开头且至少有一个后续段，
# 避免把「/login」「/订单列表」这类普通页面描述误判成接口路径）
_BARE_PATH_RE = re.compile(r"(?<![\w/])(/api(?:/[A-Za-z0-9_\-.{}]+)+)")

# 形态三：requests/httpx 自动化脚本里的 URL 字面量
#   requests.post("/api/orders") / httpx.get(url="/api/orders") 等
_SCRIPT_URL_RE = re.compile(
    r"(?P<prefix>(?:requests|httpx|client)\s*\.\s*"
    r"(?:get|post|put|delete|patch|head|options)\s*\(\s*(?:url\s*=\s*)?)"
    r"(?P<quote>['\"])(?P<path>/[^'\"]{1,300}?)(?P=quote)"
)

# 方法提取：从 `requests.post(` 前缀里拿 HTTP 动词
_METHOD_IN_PREFIX_RE = re.compile(
    r"\.\s*(get|post|put|delete|patch|head|options)\s*\(", re.IGNORECASE
)


# ============ 1. 事实源解析 ============

def _load_spec(text: str) -> dict | None:
    """把文档文本加载成 dict：JSON 优先，失败尝试 YAML（pyyaml 可用时）。

    任何失败（非 dict、解析异常、无 pyyaml）都返回 None —— 调用方按
    「无事实源」处理，绝不抛异常。
    """
    if not text or not text.strip():
        return None
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        # JSON 解析失败 → YAML 兜底（pyyaml 缺失时直接按无事实源处理）
        try:
            import yaml  # 延迟导入：无 pyyaml 环境仍可处理 JSON 文档
        except ImportError:
            return None
        try:
            data = yaml.safe_load(text[:_MAX_DOC_LEN])
        except Exception:  # noqa: BLE001  YAML 语法坏 → 无事实源
            return None
    return data if isinstance(data, dict) else None


def parse_openapi(text: str) -> dict[str, set[str]] | None:
    """解析 Swagger 2.0 / OpenAPI 3.x 文档 → {path: {method 小写集合}}。

    兼容 JSON 与 YAML 文本（YAML 需要 pyyaml，环境里没有时只支持 JSON）。
    文本不是合法的接口文档（无 paths 或解析失败）返回 None。
    """
    spec = _load_spec(text)
    if spec is None:
        return None
    paths = spec.get("paths")
    if not isinstance(paths, dict) or not paths:
        return None
    result: dict[str, set[str]] = {}
    for p, ops in paths.items():
        if not isinstance(p, str) or not isinstance(ops, dict):
            continue
        methods = {
            str(m).strip().lower()
            for m in ops
            if isinstance(m, str) and m.strip().lower() in _HTTP_METHODS
        }
        if methods:
            result[p.strip()] = methods
    return result or None


def build_api_whitelist(doc_text: str) -> dict | None:
    """包装 parse_openapi，附 sources 元信息；解析不出返回 None。

    返回结构：{"paths": {path: {methods}}, "format": "openapi3|swagger2|unknown",
              "path_count": n, "method_count": n}
    """
    text = (doc_text or "")[:_MAX_DOC_LEN]
    paths = parse_openapi(text)
    if paths is None:
        return None
    spec = _load_spec(text) or {}
    if str(spec.get("openapi", "")).startswith("3"):
        fmt = "openapi3"
    elif str(spec.get("swagger", "")).startswith("2"):
        fmt = "swagger2"
    else:
        fmt = "unknown"
    return {
        "paths": paths,
        "format": fmt,
        "path_count": len(paths),
        "method_count": sum(len(v) for v in paths.values()),
    }


# ============ 路径匹配 ============

def _normalize_whitelist(whitelist) -> dict[str, set[str]] | None:
    """归一化白名单：兼容 build_api_whitelist 输出与 parse_openapi 裸输出。

    返回 {path(去尾斜杠): {method 小写}}；空/非法返回 None（= 无事实源）。
    """
    if not whitelist:
        return None
    raw = whitelist
    if isinstance(whitelist, dict) and isinstance(whitelist.get("paths"), dict):
        raw = whitelist["paths"]
    if not isinstance(raw, dict) or not raw:
        return None
    norm: dict[str, set[str]] = {}
    for p, methods in raw.items():
        if not isinstance(p, str):
            continue
        if isinstance(methods, str):
            methods = {methods}
        ms = {str(m).strip().lower() for m in (methods or ()) if str(m).strip()}
        norm[p.strip().rstrip("/") or "/"] = ms
    return norm or None


def _template_match(pattern: str, path: str) -> bool:
    """路径模板匹配：白名单里的 {param} 段可匹配路径里的任意非空段。

    如 `/api/orders/{id}` 匹配 `/api/orders/123`；段数必须一致。
    """
    p_segs = pattern.strip("/").split("/") if pattern.strip("/") else [""]
    c_segs = path.strip("/").split("/") if path.strip("/") else [""]
    if len(p_segs) != len(c_segs):
        return False
    for ps, cs in zip(p_segs, c_segs):
        if ps.startswith("{") and ps.endswith("}"):
            continue
        if ps != cs:
            return False
    return True


def _path_methods(path: str, wl_paths: dict[str, set[str]]) -> set[str] | None:
    """查路径在白名单里允许的方法集合；不在返回 None。

    依次尝试：精确匹配 → 大小写不敏感匹配 → {param} 模板匹配。
    """
    p = (path or "").strip().rstrip("/") or "/"
    if p in wl_paths:
        return wl_paths[p]
    pl = p.lower()
    for key, methods in wl_paths.items():
        if key.lower() == pl:
            return methods
    for key, methods in wl_paths.items():
        if _template_match(key, p):
            return methods
    return None


def _closest_real_path(path: str, wl_paths: dict[str, set[str]] | None) -> str | None:
    """在白名单里找与 path 最接近的真实路径（difflib，cutoff 0.6）。"""
    if not wl_paths:
        return None
    matches = difflib.get_close_matches(path, list(wl_paths.keys()), n=1, cutoff=0.6)
    return matches[0] if matches else None


# ============ 2. 用例路径校验 ============

def _strip_tail_dot(path: str) -> tuple[str, str]:
    """剥掉路径尾部误捕获的句号（如「POST /api/orders.」句尾点不属于路径）。

    返回 (路径, 尾巴)——尾巴会拼回替换结果里，保证句子完整。
    """
    if path.endswith("."):
        return path[:-1], "."
    return path, ""


def _decide(path: str, method: str | None, wl_paths: dict[str, set[str]] | None):
    """判定一个「方法+路径」出现形态的处理动作。

    返回 None（放行）或 (kind, message, placeholder)：
      - no_doc         ：无事实源，禁止猜测 → 占位替换
      - path_not_found ：路径不在接口文档 → 占位替换
      - method_mismatch：路径在但方法不在文档定义 → 仅告警不替换
    """
    if wl_paths is None:
        return ("no_doc", "未提供接口文档，禁止猜测具体接口路径", PLACEHOLDER_NO_DOC)
    methods = _path_methods(path, wl_paths)
    if methods is None:
        return ("path_not_found", f"路径 {path} 不在接口文档定义中",
                PLACEHOLDER_NOT_IN_DOC)
    if method and method.lower() not in methods:
        return ("method_mismatch",
                f"{method.upper()} {path} 的方法不在接口文档定义"
                f"（文档允许：{'/'.join(sorted(methods))}）",
                None)
    return None


def _guard_text(text: str, wl_paths: dict[str, set[str]] | None):
    """扫描一段文本中的接口路径形态，按事实源约束改写。

    返回 (新文本, hits)；hits 为 [(kind, message), ...]（顺序 = 出现顺序）。
    先扫「方法+路径」形态，再扫剩余文本里的裸 /api/ 路径形态。
    """
    hits: list[tuple[str, str]] = []
    if not text:
        return text, hits
    if "/api/" not in text and not _METHOD_PATH_RE.search(text):
        # 快速短路：既无 /api/ 痕迹也无「方法+路径」形态的文本不可能含接口路径
        return text, hits

    def _sub_method(m: re.Match) -> str:
        method, raw_path = m.group(1), m.group(2)
        path, tail = _strip_tail_dot(raw_path)
        decision = _decide(path, method, wl_paths)
        if decision is None:
            return m.group(0)
        kind, msg, placeholder = decision
        hits.append((kind, msg))
        if kind == "method_mismatch":
            return m.group(0)  # 仅告警，文本保持原样
        return placeholder + tail

    def _sub_bare(m: re.Match) -> str:
        path, tail = _strip_tail_dot(m.group(1))
        decision = _decide(path, None, wl_paths)
        if decision is None:
            return m.group(0)
        kind, msg, placeholder = decision
        hits.append((kind, msg))
        if kind == "method_mismatch":
            return m.group(0)
        return placeholder + tail

    new_text = _METHOD_PATH_RE.sub(_sub_method, text)
    new_text = _BARE_PATH_RE.sub(_sub_bare, new_text)
    return new_text, hits


def _case_field(case, key: str):
    """兼容 dict 用例与 TestCase/Pydantic 对象的字段读取。"""
    if isinstance(case, dict):
        return case.get(key)
    return getattr(case, key, None)


def _set_case_field(case, key: str, value) -> None:
    if isinstance(case, dict):
        case[key] = value
    else:
        setattr(case, key, value)


def guard_api_cases(cases: list[dict], whitelist: dict | None):
    """接口用例「接口路径事实源」校验（原地改写并返回同一列表）。

    cases：用例列表，兼容 dict 与 TestCase 对象；扫描 steps 与 expected
          两个字段里出现的具体接口路径形态。
    whitelist：build_api_whitelist 的输出（或 parse_openapi 的裸输出）；
          None = 无事实源 → 所有具体接口路径占位替换。

    返回 (cases, warnings)；warnings 每条：
      {"case": 用例标题, "field": "steps[i]|expected", "kind": no_doc|
       path_not_found|method_mismatch, "message": 说明}
    """
    wl_paths = _normalize_whitelist(whitelist)
    warnings: list[dict] = []
    for i, case in enumerate(cases):
        label = str(_case_field(case, "title") or "").strip() or f"用例#{i + 1}"

        steps = _case_field(case, "steps")
        if isinstance(steps, list):
            new_steps = list(steps)
            changed = False
            for j, step in enumerate(steps):
                if not isinstance(step, str) or not step.strip():
                    continue
                new_text, hits = _guard_text(step, wl_paths)
                for kind, msg in hits:
                    warnings.append({"case": label, "field": f"steps[{j}]",
                                     "kind": kind, "message": msg})
                if hits and new_text != step:
                    new_steps[j] = new_text
                    changed = True
            if changed:
                _set_case_field(case, "steps", new_steps)

        expected = _case_field(case, "expected")
        if isinstance(expected, str) and expected.strip():
            new_text, hits = _guard_text(expected, wl_paths)
            for kind, msg in hits:
                warnings.append({"case": label, "field": "expected",
                                 "kind": kind, "message": msg})
            if hits and new_text != expected:
                _set_case_field(case, "expected", new_text)
    return cases, warnings


# ============ 3. 接口自动化脚本路径校验 ============

def guard_api_script(code: str, whitelist: dict | None):
    """Python requests/httpx 接口自动化脚本的 URL 字面量校验。

    逐行扫描 `requests.post("/api/xxx")` / `httpx.get(url="/api/xxx")` 等调用：
      - 路径在白名单且方法也允许 → 原样保留
      - 路径在白名单但方法不允许 → 行尾追加 `# AITF-API-FIX：方法不在接口文档定义...`
      - 路径不在白名单 → 能在文档里找到最接近的真实路径则直接替换，
        否则行尾追加 `# AITF-API-FIX：路径不在接口文档中`
      - whitelist 为 None（无事实源）→ 一律追加标记注释

    已带 AITF-API-FIX 标记的行跳过（幂等，可重复执行）。
    返回 (新代码, warnings)；warnings 每条：
      {"line": 行号, "path": 原路径, "kind": ..., "message": ...,
       "replaced_with": 替换后的路径（仅替换时有）}
    """
    if not code or not code.strip():
        return code, []
    wl_paths = _normalize_whitelist(whitelist)
    warnings: list[dict] = []
    out_lines: list[str] = []

    for lineno, line in enumerate(code.splitlines(keepends=True), 1):
        newline = "\n" if line.endswith("\n") else ""
        body = line[:-1] if newline else line
        # 幂等：已标记过的行不再重复扫描
        if "AITF-API-FIX" in body:
            out_lines.append(line)
            continue
        before = len(warnings)

        def _repl(m: re.Match) -> str:
            path = m.group("path")
            method = None
            mp = _METHOD_IN_PREFIX_RE.search(m.group("prefix"))
            if mp:
                method = mp.group(1).lower()
            decision = _decide(path, method, wl_paths)
            if decision is None:
                return m.group(0)
            kind, msg, _placeholder = decision
            warnings.append({"line": lineno, "path": path,
                             "kind": kind, "message": msg})
            if kind == "method_mismatch":
                return m.group(0)  # 路径本身合法，只标记不替换
            real = _closest_real_path(path, wl_paths)
            if real and real != path:
                warnings[-1]["replaced_with"] = real
                return f"{m.group('prefix')}{m.group('quote')}{real}{m.group('quote')}"
            return m.group(0)

        new_body = _SCRIPT_URL_RE.sub(_repl, body)
        if len(warnings) > before:
            first_msg = warnings[before]["message"]
            new_body = new_body.rstrip() + f"  # AITF-API-FIX：{first_msg}"
        out_lines.append(new_body + newline)

    return "".join(out_lines), warnings
