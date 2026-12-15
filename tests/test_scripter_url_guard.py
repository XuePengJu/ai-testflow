"""scripter URL 护栏回归测试（真实故障 run 2d6c38e04950 修复 1）。

覆盖：
1. 生成代码含编造路径 + pages_md 有真实 URL → 替换为同段/入口 URL 且带 AITF-URL-FIX 注释
2. pages_md 无 URL（空探索/纯文档任务）→ 不动代码
3. 真实路径 → 原样保留
"""
from app.workflow.agents.scripter_agent import (
    _guard_element_texts,
    extract_element_roles,
    extract_real_paths,
    extract_real_texts,
    guard_urls,
)

PAGES_MD = """# 被测系统页面结构摘要

## 首页
URL：https://erp.example.com/home
- [e1] 导航「系统管理」
- [e2] 按钮「保存」

## 系统管理
URL：https://erp.example.com/admin-system
- [e3] 输入框「系统名称」

## 商品列表
URL：https://erp.example.com/store-goods
- [e4] 按钮「新增」

## 商品新增
URL：https://erp.example.com/store-goods/add
- [e5] 按钮「提交」
"""

CODE_FABRICATED = '''def test_tc_001(page):
    """编造了路径的用例"""
    page.goto(BASE_URL + "/system/config")
    page.goto(BASE_URL + "/store-goods/edit")
    page.get_by_label("系统名称").fill("x")
    page.goto(BASE_URL + "/admin-system")
'''

CODE_REAL = '''def test_tc_001(page):
    """全部真实路径的用例"""
    page.goto(BASE_URL + "/home")
    page.goto(BASE_URL + "/store-goods/add")
'''


def test_extract_real_paths():
    """URL：行提取 path，保序去重；无 URL 返回空列表。"""
    assert extract_real_paths(PAGES_MD) == [
        "/home", "/admin-system", "/store-goods", "/store-goods/add"]
    assert extract_real_paths("## 纯文档任务摘要，无探索\n- [e1] 按钮「提交」") == []
    assert extract_real_paths("") == []
    assert extract_real_paths(None) == []
    # 半角冒号 / 尾部斜杠也认
    assert extract_real_paths("URL: https://a.com/x/\nURL：https://a.com/x/") == ["/x/"]


def test_guard_replaces_fabricated_paths():
    """编造路径：无同段 → 入口 URL；有同段 → 同段真实路径；均带 AITF-URL-FIX 注释。"""
    out = guard_urls(CODE_FABRICATED, PAGES_MD)
    lines = out.splitlines()

    # /system/config：摘要无 system 段 → 替换为入口 /home + 标记注释
    fix_line = next(l for l in lines if '"/home"' in l and "goto" in l)
    assert "AITF-URL-FIX" in fix_line
    assert "/system/config" not in out

    # /store-goods/edit：摘要有同段 /store-goods → 替换为 /store-goods + 标记注释
    seg_line = next(l for l in lines if '"/store-goods"' in l)
    assert "AITF-URL-FIX" in seg_line
    assert "/store-goods/edit" not in out

    # 真实路径 /admin-system：原样保留、不加注释
    real_line = next(l for l in lines if "/admin-system" in l)
    assert "AITF-URL-FIX" not in real_line


def test_guard_skips_when_no_urls():
    """pages_md 无 URL（空探索）→ 代码原样返回，不拦不改。"""
    code = 'page.goto(BASE_URL + "/any/path")\n'
    assert guard_urls(code, "无 URL 的摘要") == code
    assert guard_urls(code, "") == code


def test_guard_keeps_real_paths():
    """全部真实路径 → 原样保留，无任何标记。"""
    out = guard_urls(CODE_REAL, PAGES_MD)
    assert out == CODE_REAL
    assert "AITF-URL-FIX" not in out


def test_guard_mixed_quotes_and_spacing():
    """单引号与带空格的 BASE_URL + 写法同样命中。"""
    code = "page.goto(BASE_URL+'/ghost/path')\n"
    out = guard_urls(code, PAGES_MD)
    assert 'BASE_URL+\'/home\'' in out
    assert "AITF-URL-FIX" in out


# ============ P1 增强：元素文案护栏 + URL 护栏补漏 ============

# 元素文案护栏用的摘要：[eN] 行含英文 role、「（选中）」尾巴
ELEMS_MD = """# 被测系统页面结构摘要

## 系统信息
URL：https://erp.example.com/system
- [e1] textbox 系统基本信息
- [e2] button 保存配置（选中）
- [e3] link 首页
"""


def test_extract_real_texts():
    """[eN] 行提取真实文案：role 之后到行尾，去（选中）尾巴；空摘要返回空集。"""
    assert extract_real_texts(ELEMS_MD) == {"系统基本信息", "保存配置", "首页"}
    # 「」包裹的旧格式摘要同样认（剥引号）
    assert extract_real_texts("- [e1] 导航「系统管理」\n") == {"系统管理"}
    assert extract_real_texts("## 纯文档任务摘要，无元素行\nURL：https://a.com/x") == set()
    assert extract_real_texts("") == set()
    assert extract_real_texts(None) == set()


def test_guard_element_texts_replaces_fabricated():
    """编造文案：公共前缀/包含关系 → 替换为真实文案；真实文案完全放行。"""
    code = (
        'def test_tc_001(page):\n'
        '    page.goto(BASE_URL + "/system")\n'
        '    page.get_by_label("系统名称").fill("x")\n'          # 与「系统基本信息」共享前缀「系统」→ 替换
        '    page.get_by_role("dialog").get_by_label("系统名称")\n'  # 链式 locator 同样命中
        '    page.get_by_placeholder("系统名称").fill("y")\n'     # placeholder 家族同样替换
        '    page.get_by_role("button", name="保存配置").click()\n'  # 完全相等 → 放行
        '    expect(page.get_by_text("首页")).to_be_visible()\n'  # 完全相等 → 放行
    )
    out, warnings = _guard_element_texts(code, ELEMS_MD)
    assert warnings == []
    assert out.count('"系统基本信息"') == 3
    assert '"系统名称"' not in out
    assert 'name="保存配置"' in out
    assert '"首页"' in out
    # 替换后代码仍可解析（其余断言依赖 parse 不抛异常）
    import ast
    ast.parse(out)


def test_guard_element_texts_substring_allowed():
    """子串合法放行：name="保存" ⊂ 真实文案「保存配置」→ 代码不动、无 warnings。"""
    code = 'def test_tc_001(page):\n    page.get_by_role("button", name="保存").click()\n'
    out, warnings = _guard_element_texts(code, ELEMS_MD)
    assert out == code
    assert warnings == []


def test_guard_element_texts_unmatchable_keeps_and_warns():
    """完全无法匹配：代码原样保留，warnings 记录 get_by_xxx("文本") @ 行号。"""
    code = (
        'def test_tc_001(page):\n'
        '    page.get_by_label("查无此物的控件").fill("x")\n'
    )
    out, warnings = _guard_element_texts(code, ELEMS_MD)
    assert out == code
    assert len(warnings) == 1
    assert 'get_by_label("查无此物的控件")' in warnings[0]
    assert "@ 行2" in warnings[0]


def test_guard_element_texts_skips_when_no_elems():
    """pages_md 无 [eN] 元素行 → 全部原样放行、无 warnings。"""
    code = 'def test_tc_001(page):\n    page.get_by_label("任意文案").fill("x")\n'
    for md in ("## 只有 URL 的摘要\nURL：https://a.com/x", "", None):
        out, warnings = _guard_element_texts(code, md)
        assert out == code
        assert warnings == []


def test_guard_full_url_replaces_fabricated_path():
    """完整 URL goto：编造 path → 保持协议+host，仅替换 path 部分。"""
    code = 'page.goto("https://erp.example.com/ghost/config")\n'
    out = guard_urls(code, PAGES_MD)
    assert '"https://erp.example.com/home"' in out
    assert "/ghost/config" not in out
    assert "AITF-URL-FIX" in out


def test_guard_full_url_keeps_real_path():
    """完整 URL goto：真实 path → 原样保留。"""
    code = 'page.goto("https://erp.example.com/store-goods/add")\n'
    assert guard_urls(code, PAGES_MD) == code


def test_guard_fstring_goto_replaces_fabricated_path():
    """f-string goto：f"{BASE_URL}/编造路径" → 字面量片段替换为真实路径。"""
    code = 'page.goto(f"{BASE_URL}/ghost/edit")\n'
    out = guard_urls(code, PAGES_MD)
    assert 'f"{BASE_URL}/home"' in out
    assert "/ghost/edit" not in out
    assert "AITF-URL-FIX" in out


def test_guard_fstring_goto_keeps_real_path():
    """f-string goto：真实路径 → 原样保留。"""
    code = 'page.goto(f"{BASE_URL}/store-goods")\n'
    assert guard_urls(code, PAGES_MD) == code


# ============ V5.15.1：缺前导斜杠修正（真实故障 run @任务「5」）============

def test_guard_concat_adds_leading_slash():
    """concat goto：BASE_URL + "purchase-order/add" 缺前导斜杠但路径真实 → 补为 /purchase-order/add。"""
    code = 'page.goto(BASE_URL + "purchase-order/add")\n'
    out = guard_urls(code, PAGES_MD.replace("/store-goods/add", "/purchase-order/add"))
    assert 'BASE_URL + "/purchase-order/add"' in out
    assert '"purchase-order/add"' not in out
    assert "AITF-URL-FIX" in out


def test_guard_concat_leading_slash_fabricated_falls_back():
    """缺斜杠且补上后仍是编造路径 → 走常规替换（同段/入口）。"""
    code = 'page.goto(BASE_URL + "ghost/edit")\n'
    out = guard_urls(code, PAGES_MD)
    assert '"ghost/edit"' not in out
    assert "AITF-URL-FIX" in out


def test_guard_fstring_adds_leading_slash():
    """f-string goto：f"{BASE_URL}store-goods" 缺斜杠 → 补为 f"{BASE_URL}/store-goods"。"""
    code = 'page.goto(f"{BASE_URL}store-goods")\n'
    out = guard_urls(code, PAGES_MD)
    assert 'f"{BASE_URL}/store-goods"' in out
    assert 'f"{BASE_URL}store-goods"' not in out
    assert "AITF-URL-FIX" in out


def test_guard_with_slash_untouched():
    """带斜杠的真实路径不受影响（回归确认不误改）。"""
    code = 'page.goto(BASE_URL + "/store-goods/add")\n'
    assert guard_urls(code, PAGES_MD) == code


# ============ V5.16.2：角色感知改写 + 表单字段名纠正 ============

ROLES_MD = """# 被测系统页面结构摘要

## 添加采购订单
URL：https://erp.example.com/purchase-order/add
- [e1] textbox 采购单号
- [e2] textbox 供应商联系方式
- [e3] combobox 供应商
- [e4] combobox 付款方式
- [e13] button 保存采购订单
- [e14] button 点击添加商品
- [e15] link 首页
"""


def test_guard_role_rewrite_label_to_button():
    """get_by_label 命中按钮文案 → 整调用改写为 get_by_role（get_by_label 匹配不到 button）。"""
    code = 'def test_tc_001(page):\n    page.get_by_label("保存采购订单").click()\n'
    out, warnings = _guard_element_texts(code, ROLES_MD)
    assert warnings == []
    assert 'page.get_by_role("button", name="保存采购订单")' in out
    assert "get_by_label" not in out
    import ast
    ast.parse(out)


def test_guard_role_rewrite_substring_and_chain():
    """文案是按钮名的子串（添加商品 ⊂ 点击添加商品）→ 用完整真实按钮名改写；链式保留接收者。"""
    code = ('def test_tc_001(page):\n'
            '    page.get_by_label("添加商品").click()\n'
            '    page.locator("#f").get_by_text("首页").click()\n')
    out, warnings = _guard_element_texts(code, ROLES_MD)
    assert warnings == []
    assert 'page.get_by_role("button", name="点击添加商品")' in out
    # ast.unparse 会把接收者字符串输出为单引号（locator('#f')），只断言结构
    assert "page.locator(" in out and 'get_by_role("link", name="首页")' in out
    import ast
    ast.parse(out)


def test_guard_form_field_name_correction():
    """给定文案包含真实表单字段标签（选择供应商 ⊃ 供应商）→ 改名为真实标签。"""
    code = 'def test_tc_001(page):\n    page.get_by_label("选择供应商").click()\n'
    out, warnings = _guard_element_texts(code, ROLES_MD)
    assert warnings == []
    assert 'page.get_by_label("供应商")' in out
    assert '"选择供应商"' not in out
    import ast
    ast.parse(out)


def test_guard_form_fields_untouched():
    """真实表单字段（textbox/combobox 精确命中）不误改；get_by_role 调用不参与改写。"""
    code = ('def test_tc_001(page):\n'
            '    page.get_by_label("采购单号").fill("P001")\n'
            '    page.get_by_role("combobox", name="付款方式").select_option("应付账款")\n')
    assert _guard_element_texts(code, ROLES_MD) == (code, [])


def test_extract_element_roles():
    """[eN] 行 → 文案到 role 的映射；未知 role（旧格式）不收录。"""
    assert extract_element_roles(ROLES_MD) == {
        "采购单号": "textbox", "供应商联系方式": "textbox", "供应商": "combobox",
        "付款方式": "combobox", "保存采购订单": "button", "点击添加商品": "button",
        "首页": "link",
    }
    assert extract_element_roles("- [e1] 导航「系统管理」\n") == {}
    assert extract_element_roles("") == {}
    assert extract_element_roles(None) == {}


# ============ V5.16.2：定位器 lint（Page 级 API / text= xpath= / 编造下拉选项）============

OPT_MD = ROLES_MD + """
- [e9] combobox 供应商
  选项：选择供应商
- [e10] combobox 付款方式
  选项：付款方式 | 应付账款 | 现金付款 | 预付款
"""


def test_lint_rejects_page_level_apis():
    """page.fill/click/select_option 等 Page 级 API → 拒绝并指行号（真实故障 run @任务「5」）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = ('def test_tc_001(page):\n'
            '    page.fill("text=采购单号", "P001")\n')
    err = _lint_locators(code, OPT_MD)
    assert err and "page.fill" in err and "第 2 行" in err
    err2 = _lint_locators('def t(page):\n    page.select_option("text=付款方式")\n', OPT_MD)
    assert err2 and "page.select_option" in err2


def test_lint_rejects_text_and_xpath_selectors():
    from app.workflow.agents.scripter_agent import _lint_locators
    for sel in ("text=保存采购订单", "xpath=//button[1]"):
        err = _lint_locators(f'def t(page):\n    page.locator("{sel}").click()\n', OPT_MD)
        assert err and "已禁用" in err, sel


def test_lint_rejects_fabricated_option():
    """select_option 的选项不在摘要「选项：」行 → 拒绝（编造「供应商A」必拦）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = 'def t(page):\n    page.get_by_label("供应商").select_option("供应商A")\n'
    err = _lint_locators(code, OPT_MD)
    assert err and "供应商A" in err and "真实选项" in err


def test_lint_allows_semantic_locators_and_real_options():
    """get_by_* 链式 + 真实选项 + css= locator → 全部放行；语法错误交既有链路（返回空串）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = ('def test_tc_001(page):\n'
            '    page.get_by_label("采购单号").fill("P001")\n'
            '    page.get_by_label("付款方式").select_option("应付账款")\n'
            '    page.locator("css=#keep").click()\n')
    assert _lint_locators(code, OPT_MD) == ""
    assert _lint_locators("def broken(:\n", OPT_MD) == ""


# ============ V5.16.2：.first 护栏（严格模式多元素命中）============

def test_add_first_guard_appends_to_actions():
    """get_by_* 动作链自动补 .first；已写 .first / locator(css=) / 变量调用不动。"""
    from app.workflow.agents.scripter_agent import _add_first_guard
    code = (
        'def test_tc_001(page):\n'
        '    page.get_by_role("button", name="保存采购订单").click()\n'
        '    page.get_by_label("采购单号").fill("P001")\n'
        '    page.get_by_label("供应商").first.select_option("供应商")\n'
        '    page.locator("css=#keep").click()\n'
        '    box = page.get_by_label("备注")\n'
        '    box.fill("x")\n'
    )
    out = _add_first_guard(code)
    assert 'page.get_by_role("button", name="保存采购订单").first.click()' in out
    assert 'page.get_by_label("采购单号").first.fill("P001")' in out
    assert '.first.select_option' in out          # 已有 .first 不重复
    assert 'page.locator("css=#keep").click()' in out   # css= 链不受影响
    assert 'box.fill("x")' in out                 # 变量接收者不动
    import ast
    ast.parse(out)


def test_add_first_guard_expect_visible():
    """expect(get_by_text(...)).to_be_visible() → .first 插入 expect 内部。"""
    from app.workflow.agents.scripter_agent import _add_first_guard
    code = 'expect(page.get_by_text("保存成功")).to_be_visible()\n'
    out = _add_first_guard(code)
    assert 'expect(page.get_by_text("保存成功").first).to_be_visible()' in out
    import ast
    ast.parse("def t(page):\n    " + out)


def test_add_first_guard_noop():
    """无 get_by_* 动作 → 原样返回（引用相等，不触发重解析）。"""
    from app.workflow.agents.scripter_agent import _add_first_guard
    code = 'page.locator("css=#a").click()\n'
    assert _add_first_guard(code) == code


# ============ V5.16.3：锚点场景禁 get_by_label/get_by_placeholder ============

ANCHOR_MD = """## 页面：https://erp.example.com/purchase-order/add
URL：https://erp.example.com/purchase-order/add
定位约定：本页面表单控件均无 <label> 关联，get_by_label / get_by_placeholder 无法命中；
定位一律使用元素行给出的「定位锚点」；
下拉选择一律用 select_option(label="选项显示文本")。
[e1] textbox 采购单号
  定位锚点：page.locator('input[name="pOrderSn"]')
  当前值：P00220261001172210（页面预填，勿断言为空）
[e9] combobox 供应商
  定位锚点：page.locator('select[name="supplierId"]')
  选项：选择供应商 | 深圳华信电子有限公司 - S-9008-1
"""


def test_lint_anchor_scenario_rejects_get_by_label():
    """摘要带「定位锚点」时 get_by_label/get_by_placeholder 拒绝（真实故障：DBERP 无 label）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = 'def t(page):\n    page.get_by_label("采购单号").fill("P001")\n'
    err = _lint_locators(code, ANCHOR_MD)
    assert err and "get_by_label" in err and "定位锚点" in err
    err2 = _lint_locators('def t(page):\n    page.get_by_placeholder("采购单号").fill("P")\n', ANCHOR_MD)
    assert err2 and "get_by_placeholder" in err2


def test_lint_anchor_scenario_allows_name_locator():
    """锚点定位 + select_option(label=) + 真实选项 → 放行。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = (
        'def test_tc_005(page):\n'
        '    page.goto(BASE_URL + "/purchase-order/add")\n'
        '    page.locator(\'input[name="pOrderSn"]\').fill("P001")\n'
        '    page.locator(\'select[name="supplierId"]\').select_option(label="深圳华信电子有限公司 - S-9008-1")\n'
    )
    assert _lint_locators(code, ANCHOR_MD) == ""


def test_lint_no_anchor_keeps_get_by_label_allowed():
    """无锚点摘要（普通页面）get_by_label 仍放行（不误伤语义定位场景）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = 'def t(page):\n    page.get_by_label("采购单号").fill("P001")\n'
    assert _lint_locators(code, "## 页面\n[e1] textbox 采购单号\n") == ""


# ============ V5.16.3：has-text locator 补 .first + 锚点场景 select_option 强制 label= ============

def test_add_first_guard_has_text_locator():
    """locator("button:has-text(...)") 动作链自动补 .first；css= locator 不受影响。"""
    from app.workflow.agents.scripter_agent import _add_first_guard
    code = (
        'def test_tc_001(page):\n'
        '    page.locator("button:has-text(\\"保存采购订单\\")").click()\n'
        "    page.locator('button:has-text(\"添加商品\")').fill(\"x\")\n"
        '    page.locator("css=#unique").click()\n'
        '    page.locator("button:has-text(\\"保存\\")").first.click()\n'
    )
    out = _add_first_guard(code)
    assert 'page.locator("button:has-text(\\"保存采购订单\\")").first.click()' in out
    assert "page.locator('button:has-text(\"添加商品\")').first.fill" in out
    assert 'page.locator("css=#unique").click()' in out          # 唯一 css 不动
    assert '.first.click()' in out and out.count(".first.") >= 3  # 已有 .first 不重复
    import ast
    ast.parse(out)


def test_lint_anchor_rejects_positional_select_option():
    """锚点场景 select_option 位置字符串参数 → 拒绝并要求 label=（value 是内部 id）。"""
    from app.workflow.agents.scripter_agent import _lint_locators
    code = 'def t(page):\n    page.locator(\'select[name="supplierId"]\').select_option("深圳华信电子有限公司 - S-9008-1")\n'
    err = _lint_locators(code, ANCHOR_MD)
    assert err and "label=" in err and "位置参数" in err
    ok = 'def t(page):\n    page.locator(\'select[name="supplierId"]\').select_option(label="深圳华信电子有限公司 - S-9008-1")\n'
    assert _lint_locators(ok, ANCHOR_MD) == ""


# ============ V5.16.3：has-text 编造文案护栏 ============

def test_guard_has_text_replaces_fabricated():
    """has-text 内编造文案 → 真实短文案收紧/替换；真实文案不动。"""
    from app.workflow.agents.scripter_agent import _guard_has_text
    md = ROLES_MD + "\n- [e16] button 添加\n"
    code = (
        'def test_tc_003(page):\n'
        '    page.locator(\'button:has-text("添加采购订单")\').first.click()\n'
        '    page.locator("button:has-text(\\"保存采购订单\\")").first.click()\n'
    )
    out, warnings = _guard_has_text(code, md)
    assert 'has-text("添加")' in out          # 「添加采购订单」⊃ 真实「添加」→ 收紧
    assert 'has-text(\\"保存采购订单\\")' in out  # 真实文案原样
    assert warnings == []
    import ast
    ast.parse(out)


def test_guard_has_text_no_real_match_warns():
    """编造且无公共前缀 → 原样保留并记 warning（不误杀）。"""
    from app.workflow.agents.scripter_agent import _guard_has_text
    code = 'page.locator("button:has-text(\\"完全无关按钮\\")").click()\n'
    out, warnings = _guard_has_text(code, ROLES_MD)
    assert "完全无关按钮" in out
    assert len(warnings) == 1
