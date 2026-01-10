from flask import Blueprint, request, jsonify
import os
from services.papers_service import query_papers, update_paper_summary, update_paper_theme, get_all_themes_with_count, get_papers_by_theme
from services.theme_keywords_service import get_keywords_for_theme, set_keywords_for_theme
from services.arxiv_service import search_arxiv, save_papers_to_db, init_arxiv_db, start_crawl_task, get_task_status, get_all_tasks
from services.extraction_service import extract_single_paper, batch_extract_theme_papers, publish_to_global_db
from services.extraction_db import (
    get_paper_extraction, update_paper_extraction, 
    get_all_phenomena, get_all_problem_solutions,
    merge_phenomena, merge_problem_solutions,
    delete_phenomenon, delete_problem_solution,
    create_phenomenon, create_problem_solution,
    update_phenomenon_content, update_phenomenon_papers, update_problem_solution_content,
    get_theme_analysis, update_theme_analysis
)
from services.metadata_stats_service import analyze_theme_metadata, group_papers_by_value
from utils.download_pdf import download_pdf
from utils.papers_conclusion import upload_file, run_workflow
from db import engines, DB_CONFIG
from sqlalchemy import create_engine
import json

bp = Blueprint("papers", __name__)

@bp.get("/papers")
def papers():
    conf     = request.args.get("conf", "iclr")
    year_str = request.args.get("year")
    page     = int(request.args.get("page", 1))
    size     = int(request.args.get("size", 9))
    keywords = request.args.get("keywords", "")
    year = int(year_str) if year_str else None

    total, papers = query_papers(conf, year, page, size, keywords)
    return jsonify({"total": total, "papers": papers})


@bp.get("/paper_detail")
def paper_detail():
    """
    获取单篇论文的详细信息（包括最新的提取结果）
    参数: paper_id, conf
    """
    paper_id = request.args.get("paper_id")
    conf = request.args.get("conf", "arxiv")
    
    if not paper_id:
        return jsonify({"success": False, "message": "缺少 paper_id 参数"})
    
    try:
        from sqlalchemy import text
        from db import get_engine
        
        # 检查是否是自定义库
        if conf.startswith('custom_'):
            from services.custom_library_service import custom_library_manager
            try:
                # 使用自定义库管理器获取论文
                Session = custom_library_manager.get_session(conf)
                if not Session:
                    return jsonify({"success": False, "message": "自定义库不存在"})
                
                session = Session()
                try:
                    paper = session.execute(
                        text("SELECT * FROM papers WHERE id = :id"),
                        {"id": paper_id}
                    ).fetchone()
                    
                    if paper:
                        paper_dict = dict(paper._mapping)
                        return jsonify({"success": True, "paper": paper_dict})
                    else:
                        return jsonify({"success": False, "message": "论文不存在"})
                finally:
                    session.close()
            except Exception as e:
                return jsonify({"success": False, "message": str(e)})
        else:
            # 会议库
            engine = get_engine(conf)
            if not engine:
                return jsonify({"success": False, "message": f"数据库 {conf} 不存在"})
            
            with engine.connect() as conn:
                paper = conn.execute(
                    text("SELECT * FROM papers WHERE id = :id"),
                    {"id": paper_id}
                ).fetchone()
                
                if paper:
                    paper_dict = dict(paper._mapping)
                    return jsonify({"success": True, "paper": paper_dict})
                else:
                    return jsonify({"success": False, "message": "论文不存在"})
    
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.get("/search-papers")
def search_papers_by_title():
    """搜索论文标题（支持所有会议，多关键词搜索，支持引号精确匹配）
    
    语法:
    - 用引号括住的内容会进行精确标题匹配，如: "Title with, comma"
    - 多个引号标题用逗号分隔表示OR，如: "Title 1", "Title 2"
    - 不带引号的关键词进行模糊搜索
    - 可以混合使用: "Exact Title", keyword1, keyword2
    """
    query = request.args.get("query", "").strip()
    limit = int(request.args.get("limit", 10))
    exact = request.args.get("exact", "false").lower() == "true"  # 是否精确匹配
    
    if not query:
        return jsonify({"success": True, "papers": []})
    
    results = []
    
    # 检查是否包含引号（英文或中文）
    import re
    pattern_en = r'"[^"]+"'  # 英文双引号
    pattern_cn = r'"[^"]+"'  # 中文双引号
    has_quotes = bool(re.search(pattern_en, query)) or bool(re.search(pattern_cn, query))
    
    # 如果有引号，提取引号内容作为精确搜索
    if has_quotes:
        from services.arxiv_service import extract_quoted_strings
        quoted_titles, remaining_keywords = extract_quoted_strings(query)
        
        # 调试日志
        print(f"[搜索] 检测到引号语法")
        print(f"[搜索] 提取的标题: {quoted_titles}")
        print(f"[搜索] 剩余关键词: {remaining_keywords}")
        
        # 搜索引号括住的标题（精确匹配）
        for title in quoted_titles:
            title = title.strip()
            if not title:
                continue
            for conf_name, engine in engines.items():
                if not engine:
                    continue
                try:
                    from sqlalchemy import text, inspect
                    
                    inspector = inspect(engine)
                    columns = [col['name'] for col in inspector.get_columns('papers')]
                    has_conf = 'conf' in columns
                    
                    if has_conf:
                        sql = text("""
                            SELECT id, title, authors, year, pdf_url, summary, conf
                            FROM papers
                            WHERE title = :title
                            LIMIT 1
                        """)
                    else:
                        sql = text("""
                            SELECT id, title, authors, year, pdf_url, summary
                            FROM papers
                            WHERE title = :title
                            LIMIT 1
                        """)
                    
                    with engine.connect() as conn:
                        rows = conn.execute(sql, {"title": title}).fetchall()
                        for row in rows:
                            paper = {
                                "id": row[0],
                                "title": row[1],
                                "authors": row[2],
                                "year": row[3],
                                "pdf_url": row[4],
                                "summary": row[5],
                                "conf": row[6] if has_conf else conf_name
                            }
                            results.append(paper)
                except Exception as e:
                    print(f"[API] 精确搜索 {conf_name} 标题 '{title}' 时出错: {e}")
                    continue
        
        # 搜索剩余关键词（模糊匹配）
        if remaining_keywords:
            keywords = [kw.strip().lower() for kw in remaining_keywords.split() if kw.strip()]
            if keywords:
                for conf_name, engine in engines.items():
                    if not engine:
                        continue
                    try:
                        from sqlalchemy import text, inspect
                        inspector = inspect(engine)
                        columns = [col['name'] for col in inspector.get_columns('papers')]
                        has_conf = 'conf' in columns
                        
                        where_clauses = ["LOWER(title) LIKE :kw" + str(i) for i in range(len(keywords))]
                        where_sql = " AND ".join(where_clauses)
                        
                        if has_conf:
                            sql = text(f"""
                                SELECT id, title, authors, year, pdf_url, summary, conf
                                FROM papers
                                WHERE {where_sql}
                                LIMIT :limit
                            """)
                        else:
                            sql = text(f"""
                                SELECT id, title, authors, year, pdf_url, summary
                                FROM papers
                                WHERE {where_sql}
                                LIMIT :limit
                            """)
                        
                        params = {f"kw{i}": f"%{kw}%" for i, kw in enumerate(keywords)}
                        params["limit"] = limit
                        
                        with engine.connect() as conn:
                            rows = conn.execute(sql, params).fetchall()
                            for row in rows:
                                paper = {
                                    "id": row[0],
                                    "title": row[1],
                                    "authors": row[2],
                                    "year": row[3],
                                    "pdf_url": row[4],
                                    "summary": row[5],
                                    "conf": row[6] if has_conf else conf_name
                                }
                                # 避免重复
                                if not any(p['id'] == paper['id'] and p['conf'] == paper['conf'] for p in results):
                                    results.append(paper)
                    except Exception as e:
                        print(f"[API] 模糊搜索 {conf_name} 时出错: {e}")
                        continue
        
        # 如果已经通过引号搜索找到了结果，或者没有剩余关键词，直接返回
        # 避免继续执行后面的模糊搜索逻辑
        return jsonify({"success": True, "papers": results[:limit]})
    
    # 精确匹配模式（旧逻辑，保持兼容）
    if exact:
        for conf_name, engine in engines.items():
            if not engine:
                continue
            try:
                from sqlalchemy import text, inspect
                
                inspector = inspect(engine)
                columns = [col['name'] for col in inspector.get_columns('papers')]
                has_conf = 'conf' in columns
                
                if has_conf:
                    sql = text("""
                        SELECT id, title, authors, year, pdf_url, summary, conf
                        FROM papers
                        WHERE title = :title
                        LIMIT 1
                    """)
                else:
                    sql = text("""
                        SELECT id, title, authors, year, pdf_url, summary
                        FROM papers
                        WHERE title = :title
                        LIMIT 1
                    """)
                
                with engine.connect() as conn:
                    rows = conn.execute(sql, {"title": query}).fetchall()
                    for row in rows:
                        paper = {
                            "id": row[0],
                            "title": row[1],
                            "authors": row[2],
                            "year": row[3],
                            "pdf_url": row[4],
                            "summary": row[5],
                            "conf": row[6] if has_conf else conf_name
                        }
                        results.append(paper)
            except Exception as e:
                print(f"[API] 精确搜索 {conf_name} 时出错: {e}")
                continue
        
        return jsonify({"success": True, "papers": results})
    
    # 多关键词模糊搜索模式
    keywords = [kw.strip().lower() for kw in query.split() if kw.strip()]
    if not keywords:
        return jsonify({"success": True, "papers": []})
    
    # 搜索所有数据库，每个数据库取更多结果
    per_db_limit = max(limit * 2, 20)  # 每个数据库至少取20条
    for conf_name, engine in engines.items():
        if not engine:
            continue
        try:
            from sqlalchemy import text, inspect
            
            # 检查表是否有conf字段
            inspector = inspect(engine)
            columns = [col['name'] for col in inspector.get_columns('papers')]
            has_conf = 'conf' in columns
            
            # 构建多关键词搜索条件 (OR逻辑)
            conditions = " OR ".join([f"LOWER(title) LIKE :kw{i}" for i in range(len(keywords))])
            
            # 根据表结构构建SQL
            if has_conf:
                sql = text(f"""
                    SELECT id, title, authors, year, pdf_url, summary, conf
                    FROM papers
                    WHERE {conditions}
                    LIMIT :limit
                """)
            else:
                sql = text(f"""
                    SELECT id, title, authors, year, pdf_url, summary
                    FROM papers
                    WHERE {conditions}
                    LIMIT :limit
                """)
            
            # 构建参数字典
            params = {"limit": per_db_limit}
            for i, kw in enumerate(keywords):
                params[f"kw{i}"] = f"%{kw}%"
            
            with engine.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
                for row in rows:
                    paper = {
                        "id": row[0],
                        "title": row[1],
                        "authors": row[2],
                        "year": row[3],
                        "pdf_url": row[4],
                        "summary": row[5],
                        "conf": row[6] if has_conf else conf_name
                    }
                    results.append(paper)
        except Exception as e:
            print(f"[API] 搜索 {conf_name} 时出错: {e}")
            continue
    
    # 限制总结果数量
    results = results[:limit]
    return jsonify({"success": True, "papers": results})


@bp.post("/summarize")
def summarize_paper():
    """
    对单篇论文进行总结
    请求体: {"pdf_url": "...", "title": "...", "paper_id": "...", "conf": "..."}
    返回: {"success": true/false, "summary": "...", "message": "..."}
    """
    data = request.get_json()
    pdf_url = data.get("pdf_url")
    title = data.get("title", "unknown")
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    user = "ZIAN"
    
    if not pdf_url:
        return jsonify({"success": False, "step": "validate", "message": "缺少pdf_url参数"})
    
    # 第一步：下载PDF
    try:
        file_path = download_pdf(pdf_url)
        if not file_path:
            return jsonify({"success": False, "step": "download", "message": "PDF下载失败"})
    except Exception as e:
        return jsonify({"success": False, "step": "download", "message": f"下载异常: {str(e)}"})
    
    # 第二步：上传文件到工作流
    try:
        file_id = upload_file(file_path, user)
        if not file_id:
            # 删除已下载的PDF
            try:
                os.remove(file_path)
            except:
                pass
            return jsonify({"success": False, "step": "upload", "message": "文件上传失败"})
    except Exception as e:
        try:
            os.remove(file_path)
        except:
            pass
        return jsonify({"success": False, "step": "upload", "message": f"上传异常: {str(e)}"})
    
    # 第三步：运行工作流进行总结
    try:
        result = run_workflow(file_id, user)
        
        # 尝试提取总结结果
        try:
            summary = result['data']['outputs']['text']
            # 总结成功，删除缓存的PDF
            try:
                os.remove(file_path)
            except:
                pass
            
            # 将总结写入数据库
            if paper_id and conf:
                update_paper_summary(conf, paper_id, summary)
            
            return jsonify({"success": True, "step": "complete", "summary": summary})
        except (KeyError, TypeError):
            # 结果格式不对
            try:
                os.remove(file_path)
            except:
                pass
            return jsonify({"success": False, "step": "summarize", "message": "总结结果格式异常", "raw_result": str(result)})
    except Exception as e:
        try:
            os.remove(file_path)
        except:
            pass
        return jsonify({"success": False, "step": "summarize", "message": f"总结异常: {str(e)}"})


@bp.post("/update_summary")
def update_summary():
    """
    更新论文总结（用于编辑保存）
    请求体: {"paper_id": "...", "conf": "...", "summary": "..."}
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    summary = data.get("summary", "")
    
    if not paper_id or not conf:
        return jsonify({"success": False, "message": "缺少paper_id或conf参数"})
    
    success = update_paper_summary(conf, paper_id, summary)
    if success:
        return jsonify({"success": True, "message": "更新成功"})
    else:
        return jsonify({"success": False, "message": "更新失败"})


@bp.post("/delete_summary")
def delete_summary():
    """
    删除论文总结
    请求体: {"paper_id": "...", "conf": "..."}
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    
    if not paper_id or not conf:
        return jsonify({"success": False, "message": "缺少paper_id或conf参数"})
    
    # 将summary设为空字符串
    success = update_paper_summary(conf, paper_id, "")
    if success:
        return jsonify({"success": True, "message": "删除成功"})
    else:
        return jsonify({"success": False, "message": "删除失败"})


@bp.post("/manual_content")
def save_manual_content():
    """
    保存手动编辑的内容（实验现象和问题-解决手段）
    请求体: {"paper_id": "...", "conf": "...", "manual_phenomena": "...", "manual_solutions": "..."}
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    manual_phenomena = data.get("manual_phenomena", "")
    manual_solutions = data.get("manual_solutions", "")
    
    if not paper_id or not conf:
        return jsonify({"success": False, "message": "缺少paper_id或conf参数"})
    
    engine = engines.get(conf)
    if not engine:
        return jsonify({"success": False, "message": f"不支持的数据库: {conf}"})
    
    try:
        # 确保字段存在
        from sqlalchemy import text
        with engine.connect() as conn:
            # 检查manual_phenomena字段
            try:
                conn.execute(text("SELECT manual_phenomena FROM papers LIMIT 1"))
            except:
                conn.execute(text("ALTER TABLE papers ADD COLUMN manual_phenomena TEXT DEFAULT ''"))
                conn.commit()
            
            # 检查manual_solutions字段
            try:
                conn.execute(text("SELECT manual_solutions FROM papers LIMIT 1"))
            except:
                conn.execute(text("ALTER TABLE papers ADD COLUMN manual_solutions TEXT DEFAULT ''"))
                conn.commit()
            
            # 更新数据
            conn.execute(
                text("""
                    UPDATE papers 
                    SET manual_phenomena = :phenomena, manual_solutions = :solutions
                    WHERE id = :paper_id
                """),
                {
                    "phenomena": manual_phenomena,
                    "solutions": manual_solutions,
                    "paper_id": paper_id
                }
            )
            conn.commit()
        
        return jsonify({"success": True, "message": "保存成功"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/extraction/publish_manual")
def publish_manual():
    """
    发布手动编辑的内容到全局数据库
    请求体: {"paper_id": "...", "paper_title": "...", "conf": "...", 
             "manual_phenomena": "...", "manual_solutions": "...", "force": false}
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    paper_title = data.get("paper_title")
    conf = data.get("conf", "").lower()
    manual_phenomena = data.get("manual_phenomena", "")
    manual_solutions = data.get("manual_solutions", "")
    force = data.get("force", False)
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        from sqlalchemy import text
        import json
        
        # 解析手动内容
        phenomena_list = []
        if manual_phenomena.strip():
            # 按行分割，每行是一个现象
            phenomena_list = [line.strip() for line in manual_phenomena.strip().split('\n') if line.strip()]
        
        solutions_dict = {}
        if manual_solutions.strip():
            try:
                solutions_dict = json.loads(manual_solutions)
            except:
                return jsonify({"success": False, "message": "问题-解决手段格式错误，请使用JSON格式"})
        
        with arxiv_engine.connect() as conn:
            # 如果force=True，先删除已有记录
            if force:
                conn.execute(
                    text("DELETE FROM general_phenomena WHERE paper_ids LIKE :paper_id"),
                    {"paper_id": f"%{paper_id}%"}
                )
                conn.execute(
                    text("DELETE FROM problem_solutions WHERE solutions LIKE :paper_id"),
                    {"paper_id": f"%{paper_id}%"}
                )
                conn.commit()
            
            # 插入实验现象（标记为手动编辑）
            for phenomenon in phenomena_list:
                conn.execute(
                    text("""
                        INSERT INTO general_phenomena (content, paper_ids, paper_titles, source, created_at, updated_at)
                        VALUES (:content, :paper_ids, :paper_titles, :source, datetime('now'), datetime('now'))
                    """),
                    {
                        "content": phenomenon,
                        "paper_ids": paper_id,
                        "paper_titles": paper_title,
                        "source": "manual"  # 标记为手动编辑
                    }
                )
            
            # 插入问题-解决手段（标记为手动编辑）
            for problem, solution in solutions_dict.items():
                conn.execute(
                    text("""
                        INSERT INTO problem_solutions (problem, solutions, source, created_at, updated_at)
                        VALUES (:problem, :solutions, :source, datetime('now'), datetime('now'))
                    """),
                    {
                        "problem": problem,
                        "solutions": json.dumps({paper_id: {"solution": solution, "title": paper_title}}),
                        "source": "manual"  # 标记为手动编辑
                    }
                )
            
            conn.commit()
        
        return jsonify({"success": True, "message": "发布成功"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.put("/papers/<paper_id>")
def update_paper_conference(paper_id):
    """
    更新论文的会议名称
    请求体: {"conf": "...", "conference": "..."}
    """
    data = request.get_json()
    conf = data.get("conf", "").lower()
    conference = data.get("conference", "")
    
    if not conf:
        return jsonify({"success": False, "message": "缺少conf参数"})
    
    try:
        engine = engines.get(conf)
        if not engine:
            return jsonify({"success": False, "message": f"未知的数据库: {conf}"})
        
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(
                text("UPDATE papers SET conference = :conference WHERE id = :paper_id"),
                {"conference": conference, "paper_id": paper_id}
            )
            conn.commit()
        
        return jsonify({"success": True, "message": "更新成功"})
    except Exception as e:
        print(f"[API] 更新会议名失败: {e}")
        return jsonify({"success": False, "message": str(e)})


@bp.post("/update_theme")
def update_theme():
    """
    更新论文主题标签
    请求体: {"paper_id": "...", "conf": "...", "theme": "..."}
    返回是否是新主题，前端决定是否触发爬取
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    theme = data.get("theme", "")
    
    if not paper_id or not conf:
        return jsonify({"success": False, "message": "缺少paper_id或conf参数"})
    
    # 先检查是否是新主题（在保存到数据库之前！）
    is_new_theme = False
    if theme:
        from services.crawl_scheduler import get_scheduler
        scheduler = get_scheduler()
        print(f"[API] update_theme: theme='{theme}', scheduler={scheduler is not None}")
        if scheduler:
            is_new_theme = scheduler.is_new_theme(theme)
            print(f"[API] is_new_theme 结果: {is_new_theme}")
        else:
            print("[API] 警告: scheduler 为 None!")
    
    # 再保存到数据库
    success = update_paper_theme(conf, paper_id, theme)
    if success:
        resp = {
            "success": True,
            "message": "更新成功",
            "is_new_theme": is_new_theme,
            "theme": theme
        }
        # 如果是新主题，返回一个默认的关键词建议数组，前端可在弹窗中预填
        if is_new_theme:
            try:
                # 使用主题名作为默认短语预填（前端会让用户编辑/拆分）
                resp["default_keywords"] = [theme]
            except Exception:
                resp["default_keywords"] = [theme]

        return jsonify(resp)
    else:
        return jsonify({"success": False, "message": "更新失败"})


@bp.get("/themes")
def get_themes():
    """
    获取所有主题列表（包含每个主题的论文数量）
    返回: {"success": true/false, "themes": [{"name": "主题1", "count": 10}, ...], "total_papers": 50}
    """
    try:
        themes_with_count = get_all_themes_with_count()
        # 为每个主题附加持久化的关键词列表（如果有）
        for t in themes_with_count:
            try:
                kw = get_keywords_for_theme(t.get("name"))
                t["keywords"] = kw or []
            except:
                t["keywords"] = []
        total_papers = sum(t["count"] for t in themes_with_count)
        return jsonify({
            "success": True, 
            "themes": themes_with_count,
            "total_papers": total_papers
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"获取主题失败: {str(e)}"})


@bp.post("/theme/keywords")
def update_theme_keywords():
    """设置或清除某个主题的持久化关键词
    请求体: {"theme": "主题名称", "keywords": "关键词字符串（遵循 ; AND , OR 规则）"}
    """
    data = request.get_json() or {}
    theme = data.get("theme")
    keywords = data.get("keywords")

    if not theme:
        return jsonify({"success": False, "message": "缺少 theme 参数"})

    # keywords 可为字符串（单短语），数组（短语列表），或已格式化的组列表
    try:
        if isinstance(keywords, str):
            # 单短语，转为单元素列表
            kws = [keywords]
        elif isinstance(keywords, list):
            kws = keywords
        else:
            kws = None

        set_keywords_for_theme(theme, kws)
        stored = get_keywords_for_theme(theme) or []
        return jsonify({"success": True, "message": "保存成功", "theme": theme, "keywords": stored})
    except Exception as e:
        return jsonify({"success": False, "message": f"保存失败: {str(e)}"})


@bp.post("/theme/keywords_and_trigger")
def update_theme_keywords_and_trigger():
    """保存某主题的持久化关键词并立即触发该主题的历史爬取（异步）。
    请求体: {"theme": "主题名称", "keywords": [...]}"""
    data = request.get_json() or {}
    theme = data.get("theme")
    keywords = data.get("keywords")

    if not theme:
        return jsonify({"success": False, "message": "缺少 theme 参数"})

    try:
        if isinstance(keywords, str):
            kws = [keywords]
        elif isinstance(keywords, list):
            kws = keywords
        else:
            kws = None

        # 保存到持久化文件
        set_keywords_for_theme(theme, kws)
        stored = get_keywords_for_theme(theme) or []

        # 尝试触发调度器的历史爬取
        from services.crawl_scheduler import get_scheduler
        scheduler = get_scheduler()
        if scheduler:
            scheduler.trigger_history_crawl(theme)
            return jsonify({"success": True, "message": "已保存关键词并触发历史爬取", "theme": theme, "keywords": stored})
        else:
            return jsonify({"success": True, "message": "已保存关键词，但调度器未初始化，未触发爬取", "theme": theme, "keywords": stored})
    except Exception as e:
        return jsonify({"success": False, "message": f"保存或触发失败: {str(e)}"})

@bp.get("/theme_papers")
def get_theme_papers():
    """
    获取指定主题的所有论文
    参数: ?theme=主题名称
    返回: {"success": true/false, "papers": [...]}
    """
    theme_name = request.args.get("theme", "")
    if not theme_name:
        return jsonify({"success": False, "message": "缺少theme参数"})
    
    try:
        papers = get_papers_by_theme(theme_name)
        return jsonify({"success": True, "papers": papers})
    except Exception as e:
        return jsonify({"success": False, "message": f"获取主题论文失败: {str(e)}"})


@bp.post("/theme_summary")
def generate_theme_summary():
    """
    生成主题的 AI 总结（分析各年的研究问题和趋势）
    请求体: {"theme": "主题名称", "papers": [{...}, {...}]}
    返回: {"success": true/false, "summary": "..."}
    """
    data = request.get_json()
    theme_name = data.get("theme", "")
    papers = data.get("papers", [])
    
    if not theme_name or not papers:
        return jsonify({"success": False, "message": "缺少theme或papers参数"})
    
    try:
        # 按年份分组论文
        papers_by_year = {}
        for paper in papers:
            year = paper.get("year", "未知年份")
            if year not in papers_by_year:
                papers_by_year[year] = []
            papers_by_year[year].append(paper)
        
        # 生成总结提示词
        summary_prompt = f"请分析以下关于'{theme_name}'主题的论文，分别总结每一年的研究问题和研究趋势：\n\n"
        
        for year in sorted(papers_by_year.keys(), reverse=True):
            year_papers = papers_by_year[year]
            summary_prompt += f"【{year}年】({len(year_papers)}篇论文)\n"
            for i, paper in enumerate(year_papers[:5], 1):  # 限制每年最多5篇
                title = paper.get("title", "未知标题")
                abstract = paper.get("abstract", "")[:200]
                summary_prompt += f"{i}. {title}\n   摘要: {abstract}...\n"
            if len(year_papers) > 5:
                summary_prompt += f"... 还有 {len(year_papers) - 5} 篇论文\n"
            summary_prompt += "\n"
        
        summary_prompt += "请输出：\n"
        summary_prompt += "1. 每年的主要研究问题（用列表形式）\n"
        summary_prompt += "2. 技术演进趋势（描述从早年到最近的变化）\n"
        summary_prompt += "3. 未来研究方向建议\n"
        
        # 调用本地模型或 API 进行总结
        # 这里先返回一个占位符，等待实际的 AI 总结实现
        summary = f"## {theme_name} 主题分析总结\n\n"
        summary += f"分析了共计 {len(papers)} 篇论文，跨越 {len(papers_by_year)} 个年份。\n\n"
        summary += "### 年度研究问题分析\n"
        
        for year in sorted(papers_by_year.keys(), reverse=True):
            year_papers = papers_by_year[year]
            summary += f"**{year}年**: 共{len(year_papers)}篇论文\n"
        
        summary += "\n### 趋势分析\n"
        summary += f"该主题论文数量从 {min(len(v) for v in papers_by_year.values())} 篇到 {max(len(v) for v in papers_by_year.values())} 篇不等。\n"
        
        return jsonify({"success": True, "summary": summary})
    except Exception as e:
        return jsonify({"success": False, "message": f"生成总结失败: {str(e)}"})


# ============ arXiv 爬取功能 ============

@bp.post("/arxiv/search")
def arxiv_search():
    """
    从 arXiv 搜索论文（预览，不保存）
    请求体: {"keywords": "关键词", "year": 2024, "max_results": 100}
    返回: {"success": true/false, "papers": [...], "count": 数量}
    """
    data = request.get_json()
    keywords = data.get("keywords", "")
    year = data.get("year")
    max_results = data.get("max_results", 100)
    
    if not keywords:
        return jsonify({"success": False, "message": "请输入搜索关键词"})
    
    if not year:
        return jsonify({"success": False, "message": "请选择年份"})
    
    try:
        year = int(year)
        max_results = int(max_results)  # 不再限制最大数量，由用户决定
    except ValueError:
        return jsonify({"success": False, "message": "年份格式错误"})
    
    try:
        papers = search_arxiv(keywords, year, max_results)
        return jsonify({
            "success": True,
            "papers": papers,
            "count": len(papers),
            "keywords": keywords,
            "year": year
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"搜索失败: {str(e)}"})


@bp.post("/arxiv/save")
def arxiv_save():
    """
    将搜索到的论文保存到 arxiv.db（追加模式）
    请求体: {"papers": [...论文列表]}
    返回: {"success": true/false, "added": 新增数量, "skipped": 跳过数量}
    """
    data = request.get_json()
    papers = data.get("papers", [])
    
    if not papers:
        return jsonify({"success": False, "message": "没有论文需要保存"})
    
    try:
        # 获取或创建 arxiv 数据库引擎
        if "arxiv" not in engines:
            arxiv_path = DB_CONFIG.get("arxiv")
            if not arxiv_path:
                return jsonify({"success": False, "message": "arxiv 数据库未配置"})
            engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)
        
        engine = engines["arxiv"]
        
        # 初始化数据库表
        init_arxiv_db(engine)
        
        # 保存论文
        added, skipped = save_papers_to_db(papers, engine)
        
        return jsonify({
            "success": True,
            "added": added,
            "skipped": skipped,
            "total": len(papers),
            "message": f"成功保存 {added} 篇论文，{skipped} 篇已存在"
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"保存失败: {str(e)}"})


@bp.post("/arxiv/crawl")
def arxiv_crawl():
    """
    一键搜索并保存 arXiv 论文
    请求体: {"keywords": "关键词", "year": 2024, "max_results": 100}
    返回: {"success": true/false, "added": 新增, "skipped": 已存在, "searched": 搜索到的数量}
    """
    data = request.get_json()
    keywords = data.get("keywords", "")
    year = data.get("year")
    max_results = data.get("max_results", 100)
    
    if not keywords:
        return jsonify({"success": False, "message": "请输入搜索关键词"})
    
    if not year:
        return jsonify({"success": False, "message": "请选择年份"})
    
    try:
        year = int(year)
        max_results = int(max_results)  # 不限制数量，由用户决定
    except ValueError:
        return jsonify({"success": False, "message": "年份格式错误"})
    
    try:
        # 第一步：搜索
        papers = search_arxiv(keywords, year, max_results)
        
        if not papers:
            return jsonify({
                "success": True,
                "searched": 0,
                "added": 0,
                "skipped": 0,
                "message": "未找到符合条件的论文"
            })
        
        # 第二步：保存
        if "arxiv" not in engines:
            arxiv_path = DB_CONFIG.get("arxiv")
            if not arxiv_path:
                return jsonify({"success": False, "message": "arxiv 数据库未配置"})
            engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)
        
        engine = engines["arxiv"]
        init_arxiv_db(engine)
        added, skipped = save_papers_to_db(papers, engine)
        
        return jsonify({
            "success": True,
            "searched": len(papers),
            "added": added,
            "skipped": skipped,
            "message": f"搜索到 {len(papers)} 篇，新增 {added} 篇，{skipped} 篇已存在"
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"爬取失败: {str(e)}"})


@bp.post("/arxiv/crawl_all")
def arxiv_crawl_all():
    """
    后台爬取所有满足条件的 arXiv 论文（异步执行）
    
    支持两种模式：
    1. 关键词模式：爬取2020-2025年的论文（不需要指定年份）
    2. 精确标题模式：搜索逗号分隔的论文标题列表（不受年份限制）
    
    请求体示例：
    - 关键词模式: {"keywords": "LLM;reasoning"}
    - 精确标题模式: {"keywords": "Title 1, Title 2"}
    
    返回: {"success": true/false, "task_id": "任务ID"}
    """
    data = request.get_json()
    keywords = data.get("keywords", "")
    
    if not keywords:
        return jsonify({"success": False, "message": "请输入搜索关键词或论文标题"})
    
    try:
        # 获取或创建 arxiv 数据库引擎
        if "arxiv" not in engines:
            arxiv_path = DB_CONFIG.get("arxiv")
            if not arxiv_path:
                return jsonify({"success": False, "message": "arxiv 数据库未配置"})
            engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)
        
        engine = engines["arxiv"]
        
        # 默认爬取2020-2025年（对于关键词搜索）
        # 如果是精确标题搜索，年份将被忽略
        years = [2020, 2021, 2022, 2023, 2024, 2025]
        
        # 启动后台任务（传入所有引擎用于跨库去重）
        task_id = start_crawl_task(keywords, years, engine, engines_dict=engines)
        
        return jsonify({
            "success": True,
            "task_id": task_id,
            "message": f"后台任务已启动，任务ID: {task_id}"
        })
    except Exception as e:
        return jsonify({"success": False, "message": f"启动任务失败: {str(e)}"})


@bp.get("/arxiv/task/<task_id>")
def arxiv_task_status(task_id):
    """
    查询爬取任务状态
    返回: {"success": true/false, "task": {...任务详情}}
    """
    task = get_task_status(task_id)
    if task:
        # 处理 datetime 对象序列化
        if task.get("start_time"):
            task["start_time"] = task["start_time"].isoformat()
        if task.get("end_time"):
            task["end_time"] = task["end_time"].isoformat()
        return jsonify({"success": True, "task": task})
    else:
        return jsonify({"success": False, "message": "任务不存在"})


@bp.get("/arxiv/tasks")
def arxiv_all_tasks():
    """
    获取所有爬取任务列表
    返回: {"success": true/false, "tasks": [...]}
    """
    tasks = get_all_tasks()
    # 处理 datetime 对象序列化
    for task in tasks:
        if task.get("start_time"):
            task["start_time"] = task["start_time"].isoformat()
        if task.get("end_time"):
            task["end_time"] = task["end_time"].isoformat()
    return jsonify({"success": True, "tasks": tasks})


# ============ 自动爬取调度器 API ============

@bp.get("/crawler/status")
def crawler_status():
    """
    获取自动爬取调度器状态
    返回: {"success": true/false, "status": {...}}
    """
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if scheduler:
        return jsonify({"success": True, "status": scheduler.get_status()})
    return jsonify({"success": False, "message": "调度器未初始化"})


@bp.get("/crawler/today")
def crawler_today_stats():
    """
    获取今日爬取统计
    返回: {"success": true/false, "stats": {...}}
    """
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if scheduler:
        return jsonify({"success": True, "stats": scheduler.get_today_stats()})
    return jsonify({"success": False, "message": "调度器未初始化"})


@bp.post("/crawler/trigger")
def crawler_trigger():
    """
    手动触发爬取
    请求体: 
      {"type": "daily"} - 触发每日爬取
      {"type": "history", "theme": "主题名"} - 触发某主题的历史爬取
    """
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if not scheduler:
        return jsonify({"success": False, "message": "调度器未初始化"})
    
    data = request.get_json() or {}
    trigger_type = data.get("type", "daily")
    theme = data.get("theme")
    
    if trigger_type == "history" and theme:
        scheduler.trigger_history_crawl(theme)
        return jsonify({"success": True, "message": f"已触发主题 '{theme}' 的历史爬取"})
    else:
        scheduler.trigger_daily_crawl()
        return jsonify({"success": True, "message": "已触发每日爬取"})


@bp.get("/crawler/themes")
def crawler_themes_status():
    """
    获取各主题的爬取状态
    返回: {"success": true/false, "themes": {...}}
    """
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if scheduler:
        return jsonify({
            "success": True, 
            "themes": scheduler.status.get("themes", {}),
            "last_daily_crawl": scheduler.status.get("last_daily_crawl")
        })
    return jsonify({"success": False, "message": "调度器未初始化"})


@bp.get('/crawler/schedule')
def crawler_get_schedule():
    """获取当前每日抓取时间配置（格式 HH:MM）"""
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if not scheduler:
        return jsonify({"success": False, "message": "调度器未初始化"})
    try:
        t = scheduler.get_schedule()
        parts = t.split(":") if t and isinstance(t, str) and ":" in t else [None, None]
        return jsonify({"success": True, "time": t, "hour": int(parts[0]) if parts[0] else None, "minute": int(parts[1]) if parts[1] else None})
    except Exception as e:
        return jsonify({"success": False, "message": f"获取失败: {str(e)}"})


@bp.post('/crawler/schedule')
def crawler_set_schedule():
    """设置每日抓取时间，接受 {"time":"HH:MM"} 或 {"hour":H, "minute":M} """
    from services.crawl_scheduler import get_scheduler
    scheduler = get_scheduler()
    if not scheduler:
        return jsonify({"success": False, "message": "调度器未初始化"})

    data = request.get_json() or {}
    time_str = data.get('time')
    hour = data.get('hour')
    minute = data.get('minute')

    try:
        if time_str and isinstance(time_str, str) and ':' in time_str:
            h_str, m_str = time_str.split(':')[:2]
            hour = int(h_str)
            minute = int(m_str)
        elif hour is None or minute is None:
            return jsonify({"success": False, "message": "缺少 time 或 hour/minute 参数"})

        print(f"[API] 请求设置爬取时间为: {hour}:{minute}, 调度器存在: {scheduler is not None}")
        ok = scheduler.set_schedule(int(hour), int(minute))
        if ok:
            print(f"[API] 已设置每日爬取时间为: {int(hour):02d}:{int(minute):02d}")
            return jsonify({"success": True, "time": f"{int(hour):02d}:{int(minute):02d}"})
        else:
            return jsonify({"success": False, "message": "无效的时间参数"})
    except Exception as e:
        return jsonify({"success": False, "message": f"设置失败: {str(e)}"})


# ============ 提取相关接口 ============

@bp.post("/extract/paper")
def extract_paper():
    """
    对单篇论文进行提取
    请求体: {"paper_id": "...", "conf": "...", "title": "...", "summary": "...", "pdf_url": "..."}
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    conf = data.get("conf", "").lower()
    title = data.get("title", "")
    summary = data.get("summary", "")
    pdf_url = data.get("pdf_url", "")
    
    if not all([paper_id, conf, summary, pdf_url]):
        return jsonify({"success": False, "message": "缺少必要参数"})
    
    engine = engines.get(conf)
    if not engine:
        return jsonify({"success": False, "message": f"不支持的数据库: {conf}"})
    
    result = extract_single_paper(engine, paper_id, title, summary, pdf_url)
    return jsonify(result)


@bp.post("/extract/theme")
def extract_theme():
    """
    批量提取主题下所有论文
    请求体: {"theme": "..."}
    """
    data = request.get_json()
    theme = data.get("theme")
    
    if not theme:
        return jsonify({"success": False, "message": "缺少主题参数"})
    
    result = batch_extract_theme_papers(engines, theme)
    return jsonify(result)


@bp.get("/extraction/<conf>/<paper_id>")
def get_extraction(conf, paper_id):
    """获取论文的提取结果"""
    engine = engines.get(conf.lower())
    if not engine:
        return jsonify({"success": False, "message": "不支持的数据库"})
    
    result = get_paper_extraction(engine, paper_id)
    if result:
        return jsonify({"success": True, "data": result})
    else:
        return jsonify({"success": False, "message": "未找到论文"})


@bp.post("/extraction/<conf>/<paper_id>")
def update_extraction(conf, paper_id):
    """
    更新论文的提取结果
    请求体: {"metadata_json": "...", "core_question": "...", "general_phenomena": "...", "method_solutions_json": "..."}
    """
    engine = engines.get(conf.lower())
    if not engine:
        return jsonify({"success": False, "message": "不支持的数据库"})
    
    data = request.get_json()
    metadata_json = data.get("metadata_json")
    core_question = data.get("core_question")
    general_phenomena = data.get("general_phenomena")
    method_solutions_json = data.get("method_solutions_json")
    
    try:
        update_paper_extraction(
            engine, paper_id,
            metadata_json=metadata_json,
            core_question=core_question,
            general_phenomena=general_phenomena,
            method_solutions_json=method_solutions_json
        )
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/extraction/publish")
def publish_extraction():
    """
    手动发布提取结果到全局数据库
    请求体: {"paper_id": "...", "paper_title": "...", "general_phenomena": [...], "method_solutions": {...}, "force": false}
    force: 是否强制覆盖已存在的记录
    """
    data = request.get_json()
    paper_id = data.get("paper_id")
    paper_title = data.get("paper_title")
    general_phenomena = data.get("general_phenomena", [])
    method_solutions = data.get("method_solutions", {})
    force = data.get("force", False)  # 是否强制覆盖
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        publish_to_global_db(arxiv_engine, paper_id, paper_title, general_phenomena, method_solutions, force)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.get("/extraction/check_published/<paper_id>")
def check_published(paper_id):
    """
    检查论文是否已发布到全局数据库
    返回: {"success": true, "published": true/false, "count": 记录数}
    """
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        from sqlalchemy import text
        
        with arxiv_engine.connect() as conn:
            # 检查实验现象表（paper_ids可能包含多个ID，用逗号分隔或JSON数组）
            phenomena_count = conn.execute(
                text("SELECT COUNT(*) FROM general_phenomena WHERE paper_ids LIKE :paper_id"),
                {"paper_id": f"%{paper_id}%"}
            ).scalar()
            
            # 检查问题-解决手段表（solutions是JSON，包含paper_id）
            solutions_count = conn.execute(
                text("SELECT COUNT(*) FROM problem_solutions WHERE solutions LIKE :paper_id"),
                {"paper_id": f"%{paper_id}%"}
            ).scalar()
            
            total_count = phenomena_count + solutions_count
            published = total_count > 0
            
            return jsonify({
                "success": True,
                "published": published,
                "count": total_count,
                "phenomena_count": phenomena_count,
                "solutions_count": solutions_count
            })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


# ============ 全局数据库接口 ============

@bp.get("/phenomena")
def get_phenomena():
    """获取所有实验现象"""
    search = request.args.get("search", "")
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        phenomena = get_all_phenomena(arxiv_engine, search if search else None)
        return jsonify({"success": True, "data": phenomena})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/phenomena")
def create_phenomenon_route():
    """创建新实验现象"""
    data = request.get_json()
    content = data.get("content")
    
    if not content:
        return jsonify({"success": False, "message": "缺少内容参数"})
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        phenomenon_id = create_phenomenon(arxiv_engine, content)
        return jsonify({"success": True, "id": phenomenon_id})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/phenomena/merge")
def merge_phenomena_route():
    """合并两个实验现象"""
    data = request.get_json()
    source_id = data.get("source_id")
    target_id = data.get("target_id")
    
    if not source_id or not target_id:
        return jsonify({"success": False, "message": "缺少参数"})
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        success = merge_phenomena(arxiv_engine, source_id, target_id)
        return jsonify({"success": success})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.delete("/phenomena/<phenomenon_id>")
def delete_phenomenon_route(phenomenon_id):
    """删除实验现象"""
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        delete_phenomenon(arxiv_engine, phenomenon_id)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/phenomena/<phenomenon_id>")
def update_phenomenon_route(phenomenon_id):
    """更新实验现象内容或论文来源"""
    data = request.get_json()
    content = data.get("content")
    paper_ids = data.get("paper_ids")
    paper_titles = data.get("paper_titles")
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        # 如果提供了content，更新内容
        if content is not None:
            update_phenomenon_content(arxiv_engine, phenomenon_id, content)
        
        # 如果提供了论文来源，更新论文来源
        if paper_ids is not None and paper_titles is not None:
            update_phenomenon_papers(arxiv_engine, phenomenon_id, paper_ids, paper_titles)
        
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.get("/problem-solutions")
def get_problem_solutions():
    """获取所有问题-解决手段"""
    search = request.args.get("search", "")
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        solutions = get_all_problem_solutions(arxiv_engine, search if search else None)
        return jsonify({"success": True, "data": solutions})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/problem-solutions")
def create_problem_solution_route():
    """创建新问题-解决方案"""
    data = request.get_json()
    problem = data.get("problem")
    solutions = data.get("solutions", [])
    
    if not problem:
        return jsonify({"success": False, "message": "缺少问题参数"})
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        solution_id = create_problem_solution(arxiv_engine, problem, solutions)
        return jsonify({"success": True, "id": solution_id})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/problem-solutions/merge")
def merge_solutions_route():
    """合并两个问题-解决手段"""
    data = request.get_json()
    source_id = data.get("source_id")
    target_id = data.get("target_id")
    
    if not source_id or not target_id:
        return jsonify({"success": False, "message": "缺少参数"})
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        success = merge_problem_solutions(arxiv_engine, source_id, target_id)
        return jsonify({"success": success})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.delete("/problem-solutions/<solution_id>")
def delete_solution_route(solution_id):
    """删除问题-解决手段"""
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        delete_problem_solution(arxiv_engine, solution_id)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/problem-solutions/<solution_id>")
def update_solution_route(solution_id):
    """更新问题-解决手段内容"""
    data = request.get_json()
    problem = data.get("problem")
    solutions = data.get("solutions")
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        update_problem_solution_content(arxiv_engine, solution_id, problem, solutions)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.get("/theme-analysis/<theme>")
def get_theme_analysis_route(theme):
    """获取主题趋势分析"""
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        analysis = get_theme_analysis(arxiv_engine, theme)
        return jsonify({"success": True, "data": analysis})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.post("/theme-analysis/<theme>")
def update_theme_analysis_route(theme):
    """更新主题趋势分析"""
    data = request.get_json()
    analysis_content = data.get("analysis_content", "")
    
    arxiv_engine = engines.get("arxiv")
    if not arxiv_engine:
        return jsonify({"success": False, "message": "arxiv 数据库未配置"})
    
    try:
        update_theme_analysis(arxiv_engine, theme, analysis_content)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@bp.get("/theme-metadata-stats/<theme>")
def get_theme_metadata_stats(theme):
    """获取主题的 metadata 统计分析"""
    try:
        stats = analyze_theme_metadata(engines, theme)
        return jsonify({"success": True, "data": stats})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})