"""多主题共存的分隔符编解码工具（方案甲，见 MULTI_THEME_SUPPORT_PLAN.md）。

`papers.theme` 是单值 TEXT 字段，为支持一篇论文归属多个主题，
本项目采用「分隔符多值存储」而非新建关联表：`theme` 存 `"主题A|主题B"`，
所有涉及主题读写的服务（theme_service / theme_ingest_service / paper_service /
crawl_scheduler / dashboard_service）统一通过本模块的函数操作，
避免各处手写字符串拼接导致行为不一致或遗漏边界情况。

设计要点：
    - 分隔符 `|` 不允许出现在主题名中（写入前应校验，见 `validate_theme_name`）；
    - 匹配需用哨兵包裹避免前缀误伤：`"记忆安全"` 不应命中 `"记忆安全评测"`；
    - 现存数据无 `|`，单主题是多主题的退化情形，天然向后兼容，无需数据迁移。
"""
from __future__ import annotations

from typing import List

THEME_SEP = "|"


def validate_theme_name(theme: str) -> str:
    """校验主题名合法性（不含分隔符、非空白），返回去除首尾空白后的主题名。"""
    cleaned = (theme or "").strip()
    if not cleaned:
        raise ValueError("主题名称不能为空")
    if THEME_SEP in cleaned:
        raise ValueError(f"主题名称不能包含分隔符 '{THEME_SEP}'")
    return cleaned


def split_themes(raw: str) -> List[str]:
    """将存储值拆分为主题列表，自动去除空片段（兼容历史脏数据）。"""
    if not raw:
        return []
    return [part for part in raw.split(THEME_SEP) if part]


def join_themes(themes: List[str]) -> str:
    """将主题列表合并为存储值；保持插入顺序，自动去重。"""
    seen: List[str] = []
    for theme in themes:
        if theme and theme not in seen:
            seen.append(theme)
    return THEME_SEP.join(seen)


def add_theme(raw: str, theme: str) -> str:
    """幂等追加一个主题；若已存在则原样返回（不产生重复标签）。"""
    theme = (theme or "").strip()
    if not theme:
        return raw or ""
    parts = split_themes(raw)
    if theme not in parts:
        parts.append(theme)
    return join_themes(parts)


def remove_theme(raw: str, theme: str) -> str:
    """从存储值中摘除指定主题片段，保留同一论文的其他主题标签。"""
    theme = (theme or "").strip()
    parts = [part for part in split_themes(raw) if part != theme]
    return join_themes(parts)


def rename_theme_in(raw: str, old_theme: str, new_theme: str) -> str:
    """将存储值中的某个主题片段替换为新名称，不影响该论文的其他主题标签。"""
    parts = split_themes(raw)
    renamed = [new_theme if part == old_theme else part for part in parts]
    return join_themes(renamed)


def has_theme(raw: str, theme: str) -> bool:
    """判断存储值中是否包含指定主题（哨兵精确匹配，非子串包含）。"""
    return theme in split_themes(raw)


def theme_match_sql(column: str, param_name: str) -> str:
    """生成分隔符安全的 SQL LIKE 匹配片段：查询时动态给列值前后各包一个哨兵分隔符，
    避免 "记忆安全" 误伤 "记忆安全评测" 这类前缀子串；存储值本身不需要预先包哨兵，
    旧的单值数据（不含分隔符）会被天然识别为多值的退化情形，无需数据迁移。

    用法示例（与 `theme_match_param()` 配合使用）：
        sql = f"SELECT * FROM papers WHERE {theme_match_sql('theme', 'theme')}"
        conn.execute(text(sql), {"theme": theme_match_param(theme_name)})
    """
    return f"('{THEME_SEP}' || COALESCE({column}, '') || '{THEME_SEP}') LIKE :{param_name}"


def theme_match_param(theme: str) -> str:
    """生成与 `theme_match_sql()` 配套的 LIKE 参数值（哨兵包裹）。"""
    return f"%{THEME_SEP}{theme}{THEME_SEP}%"
