from sqlalchemy import text, create_engine
from db import engines, get_engine
from utils.search import build_keyword_condition, filter_most_similar_papers
from pathlib import Path
import json

# 自定义库目录
CUSTOM_DB_DIR = Path(__file__).parent / "../../db/custom_libraries"
METADATA_FILE = CUSTOM_DB_DIR / "libraries_metadata.json"

def get_custom_libraries():
    """获取所有自定义库的信息"""
    if not METADATA_FILE.exists():
        return []
    try:
        return json.loads(METADATA_FILE.read_text(encoding='utf-8'))
    except Exception:
        return []

def query_papers(conf, year, page, size, keywords):
    offset = (page - 1) * size
    
    # 解析搜索条件，获取是否为引号搜索以及引号标题列表
    result = build_keyword_condition(keywords)
    if len(result) == 4:
        kw_sql, kw_params, is_quote_search, quoted_titles = result
    else:
        # 兼容旧格式（没有引号搜索信息）
        kw_sql, kw_params = result[0], result[1]
        is_quote_search, quoted_titles = False, []

    if conf == "all":
        all_papers = []
        
        # 1. 查询所有预定义会议的论文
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
                    d["conf"] = db_name.upper()  # 显示用的会议名
                    d["source_lib"] = db_name  # 真实的库ID（用于API调用）
                    all_papers.append(d)
        
        # 2. 查询所有自定义库的论文
        custom_libs = get_custom_libraries()
        for lib in custom_libs:
            lib_id = lib['id']
            lib_name = lib['name']
            db_path = CUSTOM_DB_DIR / f"{lib_id}.db"
            
            if not db_path.exists():
                continue
            
            try:
                lib_engine = create_engine(f"sqlite:///{db_path}", future=True)
                where_parts, params = ["1=1"], {}
                if year:
                    where_parts.append("year = :year")
                    params["year"] = year
                where_clause = " AND ".join(where_parts) + kw_sql
                params.update(kw_params)
                
                with lib_engine.connect() as conn:
                    # 自定义库查询（包含 conference、summary、theme 字段，与会议库一致）
                    sql_text = f"""
                    SELECT id, title, authors, abstract, pdf_url, year, conference, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                    """
                    
                    rows = conn.execute(text(sql_text), params).fetchall()
                    for r in rows:
                        d = dict(r._mapping)
                        # 优先显示论文的 conference 字段，如果没有则显示库名
                        conference_name = d.get('conference', '').strip()
                        if conference_name:
                            d["conf"] = conference_name.upper()  # 显示编辑的会议名
                        else:
                            d["conf"] = f"📚 {lib_name}"  # 如果没有会议名，显示库名
                        d["source_lib"] = lib_id  # 真实的库ID（用于API调用）
                        all_papers.append(d)
            except Exception as e:
                print(f"[查询自定义库失败] {lib_name}: {e}")
                continue
        
        all_papers.sort(key=lambda x: (-x["year"], x["id"]))
        
        # 如果是引号搜索，应用相似度筛选
        if is_quote_search and quoted_titles:
            all_papers = filter_most_similar_papers(all_papers, quoted_titles)
        
        total = len(all_papers)
        return total, all_papers[offset:offset+size]

    # 处理单个库（会议库或自定义库）
    # 首先检查是否是自定义库
    if conf.startswith('custom_'):
        # 自定义库处理
        custom_libs = get_custom_libraries()
        lib_info = None
        for lib in custom_libs:
            if lib['id'] == conf:
                lib_info = lib
                break
        
        if not lib_info:
            print(f"[query_papers] 自定义库未找到: {conf}")
            return 0, []
        
        db_path = CUSTOM_DB_DIR / f"{conf}.db"
        if not db_path.exists():
            print(f"[query_papers] 自定义库文件不存在: {db_path}")
            return 0, []
        
        try:
            engine = create_engine(f"sqlite:///{db_path}", future=True)
            where_parts, params = ["1=1"], {}
            if year:
                where_parts.append("year = :year")
                params["year"] = year
            where_clause = " AND ".join(where_parts) + kw_sql
            params.update(kw_params)
            
            with engine.connect() as conn:
                sql_text = f"""
                SELECT id, title, authors, abstract, pdf_url, year, conference, summary, theme
                FROM papers
                WHERE {where_clause}
                ORDER BY year DESC, id
                LIMIT :size OFFSET :offset
                """
                params["size"] = size
                params["offset"] = offset
                
                rows = conn.execute(text(sql_text), params).fetchall()
                count_sql = text(f"SELECT COUNT(*) FROM papers WHERE {where_clause}")
                count_params = {k:v for k,v in params.items() if k not in ("size","offset")}
                total = conn.execute(count_sql, count_params).scalar()
            
            papers = [dict(r._mapping) for r in rows]
            
            # 添加库信息
            for p in papers:
                conference_name = p.get('conference', '').strip()
                if conference_name:
                    p["conf"] = conference_name.upper()
                else:
                    p["conf"] = f"📚 {lib_info['name']}"
                p["source_lib"] = conf
            
            # 如果是引号搜索，应用相似度筛选
            if is_quote_search and quoted_titles:
                all_papers = papers  # 在分页前筛选
                all_papers = filter_most_similar_papers(all_papers, quoted_titles)
                # 重新分页
                total = len(all_papers)
                return total, all_papers[offset:offset+size]
            
            return total, papers
        except Exception as e:
            print(f"[query_papers] 查询自定义库失败: {e}")
            import traceback
            traceback.print_exc()
            return 0, []
    
    # 会议库处理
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
    
    papers = [dict(r._mapping) for r in rows]
    
    # 如果是引号搜索，应用相似度筛选（在分页之前）
    if is_quote_search and quoted_titles:
        # 需要重新查询所有结果（不带分页）来进行相似度筛选
        if 'published_date' in cols:
            all_sql = text(f"""
            SELECT id, title, authors, abstract, pdf_url, year, summary, theme, published_date
            FROM papers
            WHERE {where_clause}
            ORDER BY year DESC, id
        """)
        else:
            all_sql = text(f"""
            SELECT id, title, authors, abstract, pdf_url, year, summary, theme
            FROM papers
            WHERE {where_clause}
            ORDER BY year DESC, id
        """)
        all_params = {k:v for k,v in params.items() if k not in ("size","offset")}
        with engine.connect() as conn:
            try:
                all_rows = conn.execute(all_sql, all_params).fetchall()
            except Exception as e:
                msg = str(e)
                if 'no such column' in msg:
                    all_sql = text(f"""
                    SELECT id, title, authors, abstract, pdf_url, year, summary, theme
                    FROM papers
                    WHERE {where_clause}
                    ORDER BY year DESC, id
                """)
                    all_rows = conn.execute(all_sql, all_params).fetchall()
                else:
                    raise
        all_papers = [dict(r._mapping) for r in all_rows]
        filtered_papers = filter_most_similar_papers(all_papers, quoted_titles)
        total = len(filtered_papers)
        return total, filtered_papers[offset:offset+size]
    
    return total, papers


def update_paper_summary(conf: str, paper_id: str, summary: str) -> bool:
    """
    更新论文的总结字段（支持会议库和自定义库）
    """
    print(f"[update_paper_summary] conf={conf}, paper_id={paper_id}, summary_len={len(summary)}")
    
    # 检查是否是自定义库（ID格式：custom_timestamp_hash）
    if conf.startswith('custom_'):
        print(f"[update_paper_summary] 检测到自定义库: {conf}")
        try:
            from services.custom_library_service import custom_library_manager
            # 自定义库也使用summary字段（与会议库一致）
            custom_library_manager.update_paper(conf, paper_id, {'summary': summary})
            print(f"[update_paper_summary] 自定义库更新成功")
            return True
        except Exception as e:
            print(f"[update_paper_summary] 更新自定义库summary失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    # 会议库的逻辑
    print(f"[update_paper_summary] 处理会议库: {conf}")
    engine = get_engine(conf.lower())
    if not engine:
        print(f"[update_paper_summary] 未找到引擎: {conf}")
        return False
    
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("UPDATE papers SET summary = :summary WHERE id = :id"),
                {"summary": summary, "id": paper_id}
            )
            conn.commit()
            success = result.rowcount > 0
            print(f"[update_paper_summary] 会议库更新结果: {success}")
            return success
    except Exception as e:
        print(f"[update_paper_summary] 更新summary失败: {e}")
        import traceback
        traceback.print_exc()
        return False


def update_paper_theme(conf: str, paper_id: str, theme: str) -> bool:
    """
    更新论文的主题标签字段（支持会议库和自定义库）
    """
    print(f"[update_paper_theme] conf={conf}, paper_id={paper_id}, theme={theme}")
    
    # 检查是否是自定义库（ID格式：custom_timestamp_hash）
    if conf.startswith('custom_'):
        print(f"[update_paper_theme] 检测到自定义库: {conf}")
        try:
            from services.custom_library_service import custom_library_manager
            # 自定义库也使用theme字段（与会议库一致）
            custom_library_manager.update_paper(conf, paper_id, {'theme': theme})
            print(f"[update_paper_theme] 自定义库更新成功")
            return True
        except Exception as e:
            print(f"[update_paper_theme] 更新自定义库theme失败: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    # 会议库的逻辑
    print(f"[update_paper_theme] 处理会议库: {conf}")
    engine = get_engine(conf.lower())
    if not engine:
        print(f"[update_paper_theme] 未找到引擎: {conf}")
        return False
    
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("UPDATE papers SET theme = :theme WHERE id = :id"),
                {"theme": theme, "id": paper_id}
            )
            conn.commit()
            success = result.rowcount > 0
            print(f"[update_paper_theme] 会议库更新结果: {success}")
            return success
    except Exception as e:
        print(f"[update_paper_theme] 更新theme失败: {e}")
        import traceback
        traceback.print_exc()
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
