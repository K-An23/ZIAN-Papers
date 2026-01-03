from flask import Blueprint, request, jsonify
import os
from services.papers_service import query_papers, update_paper_summary, update_paper_theme, get_all_themes_with_count, get_papers_by_theme
from services.theme_keywords_service import get_keywords_for_theme, set_keywords_for_theme
from services.arxiv_service import search_arxiv, save_papers_to_db, init_arxiv_db, start_crawl_task, get_task_status, get_all_tasks
from utils.download_pdf import download_pdf
from utils.papers_conclusion import upload_file, run_workflow
from db import engines, DB_CONFIG
from sqlalchemy import create_engine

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
    请求体: {"keywords": "关键词", "year": 2024}
    返回: {"success": true/false, "task_id": "任务ID"}
    """
    data = request.get_json()
    keywords = data.get("keywords", "")
    year = data.get("year")
    
    if not keywords:
        return jsonify({"success": False, "message": "请输入搜索关键词"})
    
    if not year:
        return jsonify({"success": False, "message": "请选择年份"})
    
    try:
        year = int(year)
    except ValueError:
        return jsonify({"success": False, "message": "年份格式错误"})
    
    try:
        # 获取或创建 arxiv 数据库引擎
        if "arxiv" not in engines:
            arxiv_path = DB_CONFIG.get("arxiv")
            if not arxiv_path:
                return jsonify({"success": False, "message": "arxiv 数据库未配置"})
            engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)
        
        engine = engines["arxiv"]
        
        # 启动后台任务（传入所有引擎用于跨库去重）
        task_id = start_crawl_task(keywords, year, engine, engines_dict=engines)
        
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