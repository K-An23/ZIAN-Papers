import json
import re
from pathlib import Path
from typing import Optional, Dict, List

KEYWORDS_FILE = Path(__file__).parent / "../../db/theme_keywords.json"
CRAWL_STATUS_FILE = Path(__file__).parent / "../../db/crawl_status.json"


def _load_all() -> Dict[str, List[str]]:
    if KEYWORDS_FILE.exists():
        try:
            with open(KEYWORDS_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                # Ensure all values are lists of strings
                cleaned = {}
                for k, v in data.items():
                    if isinstance(v, list):
                        cleaned[k] = [str(x) for x in v]
                    elif v is None:
                        cleaned[k] = []
                    else:
                        cleaned[k] = [str(v)]
                return cleaned
        except Exception:
            return {}
    return {}


def _save_all(data: Dict[str, List[str]]):
    KEYWORDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(KEYWORDS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _phrase_to_group(phrase: str) -> Optional[str]:
    """将用户输入的短语转换为内部关键词组表示：按空格切分并去除标点，使用分号连接"""
    if not phrase:
        return None
    # 去除标点，保留字母数字和空格
    cleaned = re.sub(r"[^\w\s]", " ", str(phrase))
    parts = [p for p in cleaned.split() if p]
    if not parts:
        return None
    return ";".join(parts)


def get_keywords_for_theme(theme: str) -> Optional[List[str]]:
    if not theme:
        return None
    data = _load_all()
    # 首先尝试精确匹配
    if theme in data:
        return data.get(theme)

    # 否则做不区分大小写的查找，返回第一个匹配的值
    theme_lower = theme.lower()
    for k, v in data.items():
        try:
            if k.lower() == theme_lower:
                return v
        except Exception:
            continue

    # 回退：从 crawl_status.json 中读取已记录的关键词（如果有），大小写不敏感匹配
    try:
        if CRAWL_STATUS_FILE.exists():
            with open(CRAWL_STATUS_FILE, 'r', encoding='utf-8') as f:
                status = json.load(f) or {}
                themes = status.get('themes', {}) or {}
                for k, info in themes.items():
                    try:
                        if k and k.lower() == theme_lower:
                            v = info.get('keywords')
                            if isinstance(v, list):
                                return [str(x) for x in v]
                            elif v:
                                return [str(v)]
                    except Exception:
                        continue
    except Exception:
        pass

    return None


def set_keywords_for_theme(theme: str, keywords: Optional[object]):
    """接受单个短语（字符串）或短语列表（list），后端负责切分并以关键词组列表保存。
    如果 keywords 为 falsy（None 或空字符串或空列表），则删除该主题的条目。
    """
    data = _load_all()

    if not keywords:
        if theme in data:
            del data[theme]
        _save_all(data)
        return

    groups: List[str] = []
    # 支持传入列表或包含逗号/换行分隔的字符串
    if isinstance(keywords, list):
        inputs = keywords
    else:
        if isinstance(keywords, str) and ("\n" in keywords or "," in keywords):
            parts = re.split(r"[,\n]+", keywords)
            inputs = [p.strip() for p in parts if p.strip()]
        else:
            inputs = [keywords]

    for item in inputs:
        g = _phrase_to_group(item)
        if g:
            groups.append(g)

    # 保存时对主题名字进行不区分大小写的合并：
    # 如果已有同名（大小写不同）的键，则替换那个键，避免出现重复键
    existing_key = None
    theme_lower = theme.lower() if isinstance(theme, str) else None
    if theme_lower:
        for k in list(data.keys()):
            try:
                if k.lower() == theme_lower:
                    existing_key = k
                    break
            except Exception:
                continue

    if groups:
        key_to_use = existing_key or theme
        data[key_to_use] = groups
        # 如果使用了不同大小写的现有键且用户传入的 theme 与之不同，
        # 并且 key_to_use != theme，则确保没有残留的重复键（删除其他大小写变体）
        if existing_key and existing_key != theme:
            # 如果用户选择了新的大小写形式，删除旧键
            try:
                if existing_key in data and existing_key != key_to_use:
                    del data[existing_key]
            except Exception:
                pass
    else:
        # 删除时也要支持大小写不敏感匹配
        if existing_key and existing_key in data:
            del data[existing_key]
        elif theme in data:
            del data[theme]

    _save_all(data)


def get_all_keywords() -> Dict[str, List[str]]:
    return _load_all()
