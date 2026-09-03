"""
多主题分隔符编解码单元测试
验证 theme_tags 模块的所有函数
"""
import pytest

from app.core.theme_tags import (
    THEME_SEP,
    add_theme,
    has_theme,
    join_themes,
    remove_theme,
    rename_theme_in,
    split_themes,
    theme_match_param,
    theme_match_sql,
    validate_theme_name,
)


class TestValidateThemeName:
    """主题名校验"""

    def test_valid_name(self):
        assert validate_theme_name("注意力机制") == "注意力机制"

    def test_strips_whitespace(self):
        assert validate_theme_name("  注意力机制  ") == "注意力机制"

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="不能为空"):
            validate_theme_name("")

    def test_separator_raises(self):
        with pytest.raises(ValueError, match="分隔符"):
            validate_theme_name(f"主题A{THEME_SEP}主题B")

    def test_none_raises(self):
        with pytest.raises(ValueError):
            validate_theme_name(None)  # type: ignore


class TestSplitThemes:
    """主题拆分"""

    def test_single_theme(self):
        assert split_themes("注意力机制") == ["注意力机制"]

    def test_multiple_themes(self):
        result = split_themes("注意力机制|Transformer")
        assert result == ["注意力机制", "Transformer"]

    def test_empty_string(self):
        assert split_themes("") == []

    def test_none_string(self):
        """None 返回空列表"""
        assert split_themes(None) == []  # type: ignore

    def test_with_empty_parts(self):
        """兼容历史脏数据：空片段被过滤"""
        result = split_themes("主题A|||主题B|")
        assert result == ["主题A", "主题B"]


class TestJoinThemes:
    """主题合并"""

    def test_single(self):
        assert join_themes(["主题A"]) == "主题A"

    def test_multiple(self):
        assert join_themes(["主题A", "主题B"]) == "主题A|主题B"

    def test_dedup(self):
        """自动去重"""
        assert join_themes(["主题A", "主题A", "主题B"]) == "主题A|主题B"

    def test_preserves_order(self):
        """保持插入顺序"""
        assert join_themes(["B", "A", "C"]) == "B|A|C"

    def test_empty_list(self):
        assert join_themes([]) == ""

    def test_filters_empty(self):
        assert join_themes(["", "主题A", None]) == "主题A"  # type: ignore


class TestAddTheme:
    """主题追加（幂等）"""

    def test_add_new(self):
        assert add_theme("主题A", "主题B") == "主题A|主题B"

    def test_add_existing(self):
        """已存在则不重复"""
        assert add_theme("主题A|主题B", "主题A") == "主题A|主题B"

    def test_add_to_empty(self):
        assert add_theme("", "主题A") == "主题A"

    def test_add_empty_theme(self):
        """添加空主题不改变原值"""
        assert add_theme("主题A", "") == "主题A"


class TestRemoveTheme:
    """主题摘除"""

    def test_remove_one(self):
        assert remove_theme("主题A|主题B", "主题A") == "主题B"

    def test_remove_all(self):
        assert remove_theme("主题A", "主题A") == ""

    def test_remove_nonexistent(self):
        assert remove_theme("主题A|主题B", "主题C") == "主题A|主题B"

    def test_remove_from_empty(self):
        assert remove_theme("", "主题A") == ""


class TestRenameThemeIn:
    """主题重命名"""

    def test_rename(self):
        assert rename_theme_in("旧名|其他", "旧名", "新名") == "新名|其他"

    def test_rename_single(self):
        assert rename_theme_in("旧名", "旧名", "新名") == "新名"

    def test_rename_nonexistent(self):
        assert rename_theme_in("主题A", "不存在", "新名") == "主题A"


class TestHasTheme:
    """主题包含判断（精确匹配）"""

    def test_has(self):
        assert has_theme("主题A|主题B", "主题A") is True

    def test_not_has(self):
        assert has_theme("主题A|主题B", "主题C") is False

    def test_prefix_not_match(self):
        """"记忆安全" 不应命中 "记忆安全评测" """
        assert has_theme("记忆安全评测", "记忆安全") is False

    def test_empty_string(self):
        assert has_theme("", "主题A") is False


class TestThemeSqlHelpers:
    """SQL 辅助函数"""

    def test_theme_match_sql(self):
        sql = theme_match_sql("theme", "theme_param")
        assert "|' || COALESCE(theme, '') || '|'" in sql
        assert ":theme_param" in sql

    def test_theme_match_param(self):
        param = theme_match_param("注意力机制")
        assert param == f"%{THEME_SEP}注意力机制{THEME_SEP}%"

    def test_sql_param_combination(self):
        """SQL + 参数组合使用时哨兵一致"""
        sql = theme_match_sql("p.theme", "t")
        param = theme_match_param("主题A")
        assert f"'{THEME_SEP}'" in sql
        assert THEME_SEP in param
