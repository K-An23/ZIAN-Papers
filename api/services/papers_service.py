from sqlalchemy import text
from db import engines, get_engine
from utils.search import build_keyword_condition

def query_papers(conf, year, page, size, keywords):
    offset = (page - 1) * size
    kw_sql, kw_params = build_keyword_condition(keywords)

    if conf == "all":
        all_papers = []
        for db_name, engine in engines.items():
            where_parts, params = ["1=1"], {}
            if year:
                where_parts.append("year = :year")
                params["year"] = year
            where_clause = " AND ".join(where_parts) + kw_sql
            params.update(kw_params)
            with engine.connect() as conn:
                rows = conn.execute(text(f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                """), params).fetchall()
                for r in rows:
                    d = dict(r._mapping); d["conf"] = db_name.upper()
                    all_papers.append(d)
        all_papers.sort(key=lambda x: (-x["year"], x["id"]))
        total = len(all_papers)
        return total, all_papers[offset:offset+size]

    engine = get_engine(conf)
    where_parts, params = ["1=1"], {"size": size, "offset": offset}
    if year:
        where_parts.append("year = :year"); params["year"] = year
    where_clause = " AND ".join(where_parts) + kw_sql
    params.update(kw_params)

    sql = text(f"""
        SELECT id, title, authors, abstract, pdf_url, year, summary, theme
        FROM papers
        WHERE {where_clause}
        ORDER BY year DESC, id
        LIMIT :size OFFSET :offset
    """)
    count_sql = text(f"SELECT COUNT(*) FROM papers WHERE {where_clause}")
    count_params = {k:v for k,v in params.items() if k not in ("size","offset")}
    with engine.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        total = conn.execute(count_sql, count_params).scalar()
    return total, [dict(r._mapping) for r in rows]


def update_paper_summary(conf: str, paper_id: str, summary: str) -> bool:
    """
    更新论文的总结字段
    """
    engine = get_engine(conf.lower())
    if not engine:
        return False
    
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("UPDATE papers SET summary = :summary WHERE id = :id"),
                {"summary": summary, "id": paper_id}
            )
            conn.commit()
            return result.rowcount > 0
    except Exception as e:
        print(f"更新summary失败: {e}")
        return False


def update_paper_theme(conf: str, paper_id: str, theme: str) -> bool:
    """
    更新论文的主题标签字段
    """
    engine = get_engine(conf.lower())
    if not engine:
        return False
    
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("UPDATE papers SET theme = :theme WHERE id = :id"),
                {"theme": theme, "id": paper_id}
            )
            conn.commit()
            return result.rowcount > 0
    except Exception as e:
        print(f"更新theme失败: {e}")
        return False


def get_all_themes():
    """
    获取所有不同的主题（从所有数据库中）
    """
    all_themes = set()
    
    try:
        for db_name, engine in engines.items():
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''")
                ).fetchall()
                for r in rows:
                    theme = r[0]
                    if theme and theme.strip():
                        all_themes.add(theme.strip())
    except Exception as e:
        print(f"获取主题失败: {e}")
    
    return sorted(list(all_themes))


def get_all_themes_with_count():
    """
    获取所有不同的主题及其论文数量（从所有数据库中）
    """
    theme_counts = {}
    
    try:
        for db_name, engine in engines.items():
            with engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT theme, COUNT(*) as cnt FROM papers WHERE theme IS NOT NULL AND theme != '' GROUP BY theme")
                ).fetchall()
                for r in rows:
                    theme = r[0]
                    count = r[1]
                    if theme and theme.strip():
                        theme_name = theme.strip()
                        if theme_name in theme_counts:
                            theme_counts[theme_name] += count
                        else:
                            theme_counts[theme_name] = count
    except Exception as e:
        print(f"获取主题失败: {e}")
    
    # 转换为列表格式
    result = [{"name": name, "count": count} for name, count in theme_counts.items()]
    result.sort(key=lambda x: x["name"])
    return result


def get_papers_by_theme(theme: str):
    """
    获取指定主题的所有论文（从所有数据库中）
    """
    all_papers = []
    
    try:
        for db_name, engine in engines.items():
            with engine.connect() as conn:
                rows = conn.execute(
                    text("""
                        SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                        FROM papers
                        WHERE theme = :theme
                        ORDER BY year DESC, id
                    """),
                    {"theme": theme}
                ).fetchall()
                
                for r in rows:
                    d = dict(r._mapping)
                    d["conf"] = db_name.upper()
                    all_papers.append(d)
    except Exception as e:
        print(f"获取主题论文失败: {e}")
    
    return all_papers
