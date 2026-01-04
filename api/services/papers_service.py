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
                # 检查当前数据库的 papers 表是否包含 published_date 列
                try:
                    cols = [row[1] for row in conn.execute(text("PRAGMA table_info(papers)")).fetchall()]
                except Exception:
                    cols = []

                if 'published_date' in cols:
                    sql_text = f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme, published_date
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                    """
                else:
                    sql_text = f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                    """

                try:
                    rows = conn.execute(text(sql_text), params).fetchall()
                except Exception as e:
                    # 兼容：如果某些数据库缺少 published_date 列，降级为不包含该列的查询
                    msg = str(e)
                    if 'no such column' in msg or 'no such column: published_date' in msg:
                        fallback_sql = f"""
                        SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                        FROM papers
                        WHERE {where_clause}
                        ORDER BY year DESC, id
                        """
                        rows = conn.execute(text(fallback_sql), params).fetchall()
                    else:
                        raise
                for r in rows:
                    d = dict(r._mapping)
                    d["conf"] = db_name.upper()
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

    # 对单个数据库也先检查表结构，决定是否查询 published_date
    with engine.connect() as _conn:
        try:
            cols = [row[1] for row in _conn.execute(text("PRAGMA table_info(papers)")).fetchall()]
        except Exception:
            cols = []

    if 'published_date' in cols:
        sql = text(f"""
        SELECT id, title, authors, abstract, pdf_url, year, summary, theme, published_date
        FROM papers
        WHERE {where_clause}
        ORDER BY year DESC, id
        LIMIT :size OFFSET :offset
    """)
    else:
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
        try:
            rows = conn.execute(sql, params).fetchall()
        except Exception as e:
            msg = str(e)
            if 'no such column' in msg or 'no such column: published_date' in msg:
                # 回退到不包含 published_date 的查询
                if isinstance(sql, text):
                    # rebuild without published_date
                    fallback_sql = text(f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                    LIMIT :size OFFSET :offset
                """)
                else:
                    fallback_sql = text(f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                    LIMIT :size OFFSET :offset
                """)
                rows = conn.execute(fallback_sql, params).fetchall()
            else:
                raise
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
                        try:
                            cols = [row[1] for row in conn.execute(text("PRAGMA table_info(papers)")).fetchall()]
                        except Exception:
                            cols = []

                        # 构建查询字段列表
                        base_fields = ['id', 'title', 'authors', 'abstract', 'pdf_url', 'year', 'summary', 'theme']
                        if 'published_date' in cols:
                            base_fields.append('published_date')
                        if 'extraction_status' in cols:
                            base_fields.extend(['extraction_status', 'extraction_error', 'metadata_json', 'core_question', 'method_solutions_json', 'raw_summary_output', 'raw_method_output', 'general_phenomena'])
                        
                        fields_str = ', '.join(base_fields)
                        q = text(f"""
                            SELECT {fields_str}
                            FROM papers
                            WHERE theme = :theme
                            ORDER BY year DESC, id
                        """)

                        try:
                            rows = conn.execute(q, {"theme": theme}).fetchall()
                        except Exception as e:
                            msg = str(e)
                            if 'no such column' in msg:
                                # 回退到基本字段查询
                                fallback_q = text("""
                                SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                                FROM papers
                                WHERE theme = :theme
                                ORDER BY year DESC, id
                                """)
                                rows = conn.execute(fallback_q, {"theme": theme}).fetchall()
                            else:
                                raise

                        for r in rows:
                            d = dict(r._mapping)
                            d["conf"] = db_name.upper()
                            # 确保提取相关字段存在，即使数据库中没有这些列
                            if 'extraction_status' not in d:
                                d['extraction_status'] = 'pending'
                            if 'extraction_error' not in d:
                                d['extraction_error'] = ''
                            if 'metadata_json' not in d:
                                d['metadata_json'] = ''
                            if 'core_question' not in d:
                                d['core_question'] = ''
                            if 'method_solutions_json' not in d:
                                d['method_solutions_json'] = ''
                            if 'raw_summary_output' not in d:
                                d['raw_summary_output'] = ''
                            if 'raw_method_output' not in d:
                                d['raw_method_output'] = ''
                            if 'general_phenomena' not in d:
                                d['general_phenomena'] = ''
                            all_papers.append(d)
    except Exception as e:
        print(f"获取主题论文失败: {e}")
    
    return all_papers
