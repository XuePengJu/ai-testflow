"""tests for app/services/api_path_guard.py（P2 接口路径事实源守卫）。

覆盖：
1. parse_openapi：OpenAPI 3 JSON / Swagger 2.0 / YAML 样例解析；坏文本返回 None
2. build_api_whitelist：sources 元信息
3. guard_api_cases：
   - 无事实源：编造接口路径被占位替换 + warning 计数
   - 有事实源：白名单内放行；path 不在白名单被替换；path 在 method 不在出 warning
   - 纯文本用例（无任何路径形态）不受影响
4. guard_api_script：requests/httpx URL 字面量标记 / 替换 / 无事实源标记
"""
import json

from app.services.api_path_guard import (
    PLACEHOLDER_NO_DOC,
    PLACEHOLDER_NOT_IN_DOC,
    build_api_whitelist,
    guard_api_cases,
    guard_api_script,
    parse_openapi,
)

# ============ 样例事实源文档 ============

_OPENAPI3_SPEC = {
    "openapi": "3.0.1",
    "info": {"title": "订单服务", "version": "1.0"},
    "paths": {
        "/api/orders": {
            "post": {"summary": "创建订单"},
            "get": {"summary": "订单列表"},
        },
        "/api/orders/{id}": {
            "get": {"summary": "订单详情"},
            "delete": {"summary": "删除订单"},
        },
    },
}

_SWAGGER2_SPEC = {
    "swagger": "2.0",
    "info": {"title": "老服务", "version": "1.0"},
    "paths": {
        "/api/refund/create": {"post": {"summary": "发起退款"}},
    },
}

_OPENAPI3_JSON = json.dumps(_OPENAPI3_SPEC, ensure_ascii=False)
_SWAGGER2_JSON = json.dumps(_SWAGGER2_SPEC, ensure_ascii=False)
_OPENAPI3_YAML = """\
openapi: 3.0.1
info:
  title: 订单服务
  version: "1.0"
paths:
  /api/orders:
    post:
      summary: 创建订单
"""


# ============ parse_openapi ============

def test_parse_openapi_openapi3_json():
    paths = parse_openapi(_OPENAPI3_JSON)
    assert paths is not None
    assert paths["/api/orders"] == {"post", "get"}
    assert paths["/api/orders/{id}"] == {"get", "delete"}


def test_parse_openapi_swagger2_json():
    paths = parse_openapi(_SWAGGER2_JSON)
    assert paths == {"/api/refund/create": {"post"}}


def test_parse_openapi_yaml():
    paths = parse_openapi(_OPENAPI3_YAML)
    assert paths is not None
    assert paths["/api/orders"] == {"post"}


def test_parse_openapi_bad_text_returns_none():
    # 纯文本需求 / 空串 / JSON 坏文 / 无 paths 的合法 JSON 都算「无事实源」
    assert parse_openapi("") is None
    assert parse_openapi("这是一段普通的需求描述文字，没有任何接口定义。") is None
    assert parse_openapi('{"openapi": "3.0.1", "paths": "not-a-dict"}') is None
    assert parse_openapi('{"openapi": "3.0.1", "paths": {}}') is None
    assert parse_openapi("{oops, 不是合法 JSON") is None


# ============ build_api_whitelist ============

def test_build_api_whitelist_meta():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    assert wl is not None
    assert wl["format"] == "openapi3"
    assert wl["path_count"] == 2
    assert wl["method_count"] == 4
    assert set(wl["paths"]["/api/orders"]) == {"post", "get"}


def test_build_api_whitelist_bad_doc_returns_none():
    assert build_api_whitelist("普通需求文本，无接口定义") is None
    assert build_api_whitelist("") is None


# ============ guard_api_cases：无事实源 ============

def test_guard_no_doc_fabricated_path_replaced():
    cases = [{
        "title": "编造路径下单",
        "steps": ["POST /api/order/create 提交订单", "检查返回结果"],
        "expected": "调用 /api/pay/refund 退款成功",
    }]
    out, warnings = guard_api_cases(cases, None)
    assert out is cases  # 原地改写并返回同一列表
    # steps 里的编造路径被占位替换
    assert PLACEHOLDER_NO_DOC in out[0]["steps"][0]
    assert "/api/order/create" not in out[0]["steps"][0]
    # 无路径形态的步骤保持原样
    assert out[0]["steps"][1] == "检查返回结果"
    # expected 里的裸路径同样被替换
    assert PLACEHOLDER_NO_DOC in out[0]["expected"]
    assert "/api/pay/refund" not in out[0]["expected"]
    # warning 计数：steps[0] 一处 + expected 一处
    assert len(warnings) == 2
    assert all(w["kind"] == "no_doc" for w in warnings)
    assert {w["field"] for w in warnings} == {"steps[0]", "expected"}


def test_guard_no_doc_method_path_without_api_prefix_replaced():
    # 「方法+路径」形态不以 /api/ 开头也要识别（如内部网关路径）
    cases = [{"title": "c", "steps": ["POST /orders/batch 批量下单"], "expected": ""}]
    out, warnings = guard_api_cases(cases, None)
    assert PLACEHOLDER_NO_DOC in out[0]["steps"][0]
    assert len(warnings) == 1


# ============ guard_api_cases：有事实源 ============

def test_guard_whitelisted_case_passes_untouched():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    cases = [{
        "title": "创建订单",
        "steps": ["POST /api/orders 创建订单", "GET /api/orders/1001 查询订单详情"],
        "expected": "订单创建成功，GET /api/orders 可查到新订单",
    }]
    out, warnings = guard_api_cases(cases, wl)
    # 白名单内（含 {id} 模板匹配具体 ID）→ 全部放行，文本零改动
    assert out[0]["steps"] == ["POST /api/orders 创建订单",
                               "GET /api/orders/1001 查询订单详情"]
    assert "/api/orders" in out[0]["expected"]
    assert warnings == []


def test_guard_path_not_in_doc_replaced():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    cases = [{
        "title": "发起退款",
        "steps": ["POST /api/pay/refund 发起退款"],
        "expected": "",
    }]
    out, warnings = guard_api_cases(cases, wl)
    assert PLACEHOLDER_NOT_IN_DOC in out[0]["steps"][0]
    assert "/api/pay/refund" not in out[0]["steps"][0]
    assert len(warnings) == 1
    assert warnings[0]["kind"] == "path_not_found"


def test_guard_method_not_in_doc_warns_without_replacement():
    wl = build_api_whitelist(_OPENAPI3_JSON)  # /api/orders 只有 post/get
    cases = [{
        "title": "删除订单走错方法",
        "steps": ["PUT /api/orders 更新订单"],
        "expected": "",
    }]
    out, warnings = guard_api_cases(cases, wl)
    # path 在文档但 method 不在 → 文本保持原样，仅告警
    assert out[0]["steps"][0] == "PUT /api/orders 更新订单"
    assert len(warnings) == 1
    assert warnings[0]["kind"] == "method_mismatch"
    assert "PUT" in warnings[0]["message"]
    assert "get/post" in warnings[0]["message"]


# ============ guard_api_cases：纯文本用例不受影响 ============

def test_guard_plain_cases_untouched():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    plain = [{
        "title": "页面流程",
        "steps": ["打开订单页面，点击提交按钮", "核对列表第一行数据"],
        "expected": "页面提示操作成功，列表出现新记录",
        "pre_condition": "已登录后台",
    }]
    snapshot = json.dumps(plain, ensure_ascii=False)
    out, warnings = guard_api_cases(plain, wl)
    assert json.dumps(out, ensure_ascii=False) == snapshot
    assert warnings == []

    out2, warnings2 = guard_api_cases(plain, None)  # 无事实源也不该动纯文本
    assert json.dumps(out2, ensure_ascii=False) == snapshot
    assert warnings2 == []


# ============ guard_api_cases：TestCase 对象兼容 ============

def test_guard_supports_pydantic_case_objects():
    from src.models.testcase import TestCase

    case = TestCase(title="编造路径下单", case_type="正向",
                    steps=["POST /api/order/create 提交订单"],
                    expected="下单成功")
    out, warnings = guard_api_cases([case], None)
    assert out[0] is case
    assert PLACEHOLDER_NO_DOC in case.steps[0]
    assert len(warnings) == 1
    assert warnings[0]["case"] == "编造路径下单"


# ============ guard_api_script ============

def test_guard_script_marks_unknown_path():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    code = (
        "import requests\n"
        "resp = requests.post('/api/pay/hack', json={'a': 1})\n"
    )
    new_code, warnings = guard_api_script(code, wl)
    assert "# AITF-API-FIX：" in new_code
    assert "/api/pay/hack" in new_code  # 找不到接近路径 → 只标记不替换
    assert len(warnings) == 1
    assert warnings[0]["kind"] == "path_not_found"
    assert warnings[0]["line"] == 2


def test_guard_script_whitelisted_call_untouched():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    code = "resp = requests.post('/api/orders', json={})\n"
    new_code, warnings = guard_api_script(code, wl)
    assert new_code == code
    assert warnings == []


def test_guard_script_method_mismatch_marked_not_replaced():
    wl = build_api_whitelist(_OPENAPI3_JSON)  # /api/orders/{id} 只有 get/delete
    code = 'resp = requests.post("/api/orders/1001", json={})\n'
    new_code, warnings = guard_api_script(code, wl)
    assert new_code == code.rstrip("\n") + (
        "  # AITF-API-FIX：POST /api/orders/1001 的方法不在接口文档定义"
        "（文档允许：delete/get）\n")
    assert warnings[0]["kind"] == "method_mismatch"


def test_guard_script_closest_path_replaced():
    wl = build_api_whitelist(_OPENAPI3_JSON)
    code = 'resp = requests.post("/api/order", json={})\n'
    new_code, warnings = guard_api_script(code, wl)
    # difflib 找到最接近的真实路径 /api/orders → 直接替换 + 标记
    assert 'requests.post("/api/orders"' in new_code
    assert "# AITF-API-FIX：" in new_code
    assert warnings[0]["replaced_with"] == "/api/orders"


def test_guard_script_no_doc_marks_all_urls():
    code = (
        "import httpx\n"
        "r1 = httpx.get('/api/orders')\n"
        "r2 = httpx.post(url='/api/refund', json={})\n"
    )
    new_code, warnings = guard_api_script(code, None)
    assert new_code.count("# AITF-API-FIX：") == 2
    assert len(warnings) == 2
    assert all(w["kind"] == "no_doc" for w in warnings)


def test_guard_script_idempotent():
    code = "r = requests.get('/api/orders')\n"
    once, _ = guard_api_script(code, None)
    twice, warnings = guard_api_script(once, None)
    assert twice == once
    assert warnings == []
