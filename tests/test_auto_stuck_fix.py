"""V5.14.5 回归：自动化执行卡死三连修复。

真实故障 run 04aa82cc1dab（2026-09-30 13:08）：
1. auto_healer._load_pages_summary 用 f.name（dict 无此属性）→ 自愈启动即 AttributeError
2. 自愈异常把 DB session 打成失败事务态 → 兜底 _finish 提交失败 → run 永卡 running
3. scripter 旧脚本未清理 → tc_002~005 重复定义 → pytest 收集 32 条 ≠ mapping 28
"""
import json

from app.services.auto_healer import _load_pages_summary
from app.workflow.agents.scripter_agent import _prune_extra_tests


class TestLoadPagesSummaryDictFields:
    """自愈页面摘要：fields 是 dict 列表，不得再用属性访问（AttributeError 原样复现）。"""

    def test_dict_fields_rendered_no_crash(self, tmp_path):
        pages = [{
            "title": "系统设置", "url": "https://erp.agentest.vip/admin-system",
            "forms": [{"fields": [
                {"name": "系统名称", "type": "input"},
                {"name": "公司名称", "type": "input"},
                {"no_name": True},          # 无 name 字段的 dict：被过滤不崩
                "not-a-dict",               # 非 dict 元素：被过滤不崩
            ]}],
            "buttons": ["保存配置"],
        }]
        (tmp_path / "pages.json").write_text(
            json.dumps(pages, ensure_ascii=False), encoding="utf-8")
        summary = _load_pages_summary(tmp_path)
        assert "系统名称" in summary and "公司名称" in summary
        assert "AttributeError" not in summary

    def test_no_pages_json_returns_hint(self, tmp_path):
        assert "无页面结构快照" in _load_pages_summary(tmp_path)


class TestPruneExtraTests:
    """scripter 函数名一致性：重复定义保留首个，编造函数整段剔除，语法错原样放行。"""

    def test_duplicate_defs_keep_first(self):
        body = (
            "def test_tc_001(page):\n    assert True\n\n\n"
            "def test_tc_001(page):\n    assert False\n"
        )
        out, removed = _prune_extra_tests(body, {"test_tc_001"})
        assert removed == ["test_tc_001（重复定义）"]
        assert out.count("def test_tc_001") == 1
        assert "assert False" not in out

    def test_extra_func_removed(self):
        body = (
            "def test_tc_001(page):\n    assert True\n\n\n"
            "def test_tc_999(page):\n    assert False\n"
        )
        out, removed = _prune_extra_tests(body, {"test_tc_001"})
        assert removed == ["test_tc_999（不在本批用例集）"]
        assert "test_tc_999" not in out
        assert "test_tc_001" in out

    def test_expected_all_kept(self):
        body = (
            "def test_tc_001(page):\n    assert True\n\n\n"
            "def test_tc_002(page):\n    assert True\n"
        )
        out, removed = _prune_extra_tests(body, {"test_tc_001", "test_tc_002"})
        assert removed == []
        assert out.count("def test_") == 2

    def test_syntax_error_passthrough(self):
        bad = "def broken(:\n    pass\n"
        out, removed = _prune_extra_tests(bad, set())
        assert out == bad and removed == []
