"""
arXiv 论文爬取服务
使用 arXiv API 根据关键词和年份检索论文
支持分页爬取所有结果 + 后台异步执行
"""
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List, Dict, Tuple, Optional, Callable
from sqlalchemy import text
import time
import ssl
import threading
import uuid


# ============ 任务管理 ============

class CrawlTaskManager:
    """爬取任务管理器"""
    
    def __init__(self):
        self.tasks: Dict[str, dict] = {}
        self.lock = threading.Lock()
    
    def create_task(self, keywords: str, year: int) -> str:
        """创建新任务，返回任务ID"""
        task_id = str(uuid.uuid4())[:8]
        with self.lock:
            self.tasks[task_id] = {
                "id": task_id,
                "keywords": keywords,
                "year": year,
                "status": "pending",  # pending, running, completed, failed
                "progress": 0,
                "total_found": 0,
                "added": 0,
                "skipped": 0,
                "current_batch": 0,
                "message": "等待开始...",
                "start_time": None,
                "end_time": None,
                "error": None
            }
        return task_id
    
    def update_task(self, task_id: str, **kwargs):
        """更新任务状态"""
        with self.lock:
            if task_id in self.tasks:
                self.tasks[task_id].update(kwargs)
    
    def get_task(self, task_id: str) -> Optional[dict]:
        """获取任务状态"""
        with self.lock:
            return self.tasks.get(task_id, {}).copy() if task_id in self.tasks else None
    
    def get_all_tasks(self) -> List[dict]:
        """获取所有任务"""
        with self.lock:
            return [t.copy() for t in self.tasks.values()]
    
    def cleanup_old_tasks(self, max_age_hours: int = 24):
        """清理超过指定时间的已完成任务"""
        now = datetime.now()
        with self.lock:
            to_remove = []
            for task_id, task in self.tasks.items():
                if task["end_time"]:
                    age = (now - task["end_time"]).total_seconds() / 3600
                    if age > max_age_hours:
                        to_remove.append(task_id)
            for task_id in to_remove:
                del self.tasks[task_id]


# 全局任务管理器
task_manager = CrawlTaskManager()


# ============ 关键词解析 ============

def parse_keywords(keywords) -> str:
    """
    解析关键词字符串，支持分号(;)表示AND，逗号(,)表示OR
    
    例如:
        "LLM;reasoning" -> (all:LLM AND all:reasoning)
        "LLM,GPT" -> (all:LLM OR all:GPT)
        "LLM;reasoning,inference" -> ((all:LLM) AND (all:reasoning OR all:inference))
        "transformer attention" -> (all:transformer AND all:attention)  # 空格也表示AND
    """
    # 支持列表（多组 OR）或字符串
    if not keywords:
        return "all:*"

    def parse_one(kw: str) -> str:
        kw = kw.strip()
        if not kw:
            return ""
        if ';' in kw:
            and_parts = [p.strip() for p in kw.split(';') if p.strip()]
            parsed_parts = []
            for part in and_parts:
                if ',' in part:
                    or_terms = [t.strip() for t in part.split(',') if t.strip()]
                    or_query = "+OR+".join([f"all:{t}" for t in or_terms])
                    parsed_parts.append(f"({or_query})")
                else:
                    words = part.split()
                    if len(words) > 1:
                        and_query = "+AND+".join([f"all:{w}" for w in words])
                        parsed_parts.append(f"({and_query})")
                    else:
                        parsed_parts.append(f"all:{part}")
            return "+AND+".join(parsed_parts)
        elif ',' in kw:
            or_terms = [t.strip() for t in kw.split(',') if t.strip()]
            return "+OR+".join([f"all:{t}" for t in or_terms])
        else:
            words = kw.split()
            return "+AND+".join([f"all:{w}" for w in words])

    if isinstance(keywords, list):
        parts = [p for p in (parse_one(str(k)) for k in keywords) if p]
        if not parts:
            return "all:*"
        if len(parts) == 1:
            return parts[0]
        # 多组之间 OR
        return "+OR+".join([f"({p})" for p in parts])
    else:
        return parse_one(str(keywords))


# ============ arXiv API 请求 ============

def create_ssl_context():
    """创建不验证SSL的上下文"""
    ssl_context = ssl.create_default_context()
    ssl_context.check_hostname = False
    ssl_context.verify_mode = ssl.CERT_NONE
    return ssl_context


def fetch_arxiv_batch(query: str, start: int, batch_size: int = 200) -> Tuple[List[Dict], int]:
    """
    获取一批 arXiv 论文
    
    Args:
        query: arXiv 查询字符串
        start: 起始位置
        batch_size: 每批数量
    
    Returns:
        (论文列表, 总结果数)
    """
    base_url = "http://export.arxiv.org/api/query"
    url = f"{base_url}?search_query={query}&start={start}&max_results={batch_size}&sortBy=submittedDate&sortOrder=descending"
    
    papers = []
    total_results = 0
    
    ssl_context = create_ssl_context()
    
    with urllib.request.urlopen(url, timeout=120, context=ssl_context) as response:
        xml_data = response.read().decode('utf-8')
    
    root = ET.fromstring(xml_data)
    
    ns = {
        'atom': 'http://www.w3.org/2005/Atom',
        'opensearch': 'http://a9.com/-/spec/opensearch/1.1/',
        'arxiv': 'http://arxiv.org/schemas/atom'
    }
    
    # 获取总结果数
    total_elem = root.find('opensearch:totalResults', ns)
    if total_elem is not None:
        total_results = int(total_elem.text)
    
    for entry in root.findall('atom:entry', ns):
        try:
            arxiv_id = entry.find('atom:id', ns).text.split('/abs/')[-1]
            title = entry.find('atom:title', ns).text.strip().replace('\n', ' ')
            
            abstract_elem = entry.find('atom:summary', ns)
            abstract = abstract_elem.text.strip().replace('\n', ' ') if abstract_elem is not None else ""
            
            authors = []
            for author in entry.findall('atom:author', ns):
                name = author.find('atom:name', ns)
                if name is not None:
                    authors.append(name.text)
            authors_str = ", ".join(authors)
            
            pdf_url = ""
            for link in entry.findall('atom:link', ns):
                if link.get('type') == 'application/pdf':
                    pdf_url = link.get('href')
                    break
            if not pdf_url:
                pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
            
            published = entry.find('atom:published', ns).text
            paper_year = int(published[:4]) if published else 0
            # 提取完整日期 (YYYY-MM-DD)
            published_date = published[:10] if published else None
            
            papers.append({
                "id": arxiv_id,
                "title": title,
                "authors": authors_str,
                "abstract": abstract,
                "pdf_url": pdf_url,
                "year": paper_year,
                "published_date": published_date
            })
        except Exception as e:
            print(f"解析论文条目失败: {e}")
            continue
    
    return papers, total_results


def search_arxiv_all(keywords: str, year: int, 
                     progress_callback: Optional[Callable] = None) -> List[Dict]:
    """
    分页获取所有满足条件的 arXiv 论文
    
    Args:
        keywords: 搜索关键词
        year: 目标年份
        progress_callback: 进度回调函数 (current, total, message)
    
    Returns:
        所有论文列表
    """
    search_terms = parse_keywords(keywords)
    date_start = f"{year}0101"
    date_end = f"{year}1231"
    date_filter = f"submittedDate:[{date_start}+TO+{date_end}]"
    query = f"({search_terms})+AND+{date_filter}"
    
    print(f"[arXiv] 开始分页爬取，查询: {query}")
    
    all_papers = []
    start = 0
    batch_size = 200  # 每批200篇
    total_results = None
    batch_num = 0
    max_total = 30000  # arXiv API 硬限制
    
    while True:
        batch_num += 1
        
        if progress_callback:
            if total_results:
                progress_callback(len(all_papers), min(total_results, max_total), 
                                f"正在获取第 {batch_num} 批 (已获取 {len(all_papers)} 篇)...")
            else:
                progress_callback(0, 0, f"正在获取第 {batch_num} 批...")
        
        try:
            papers, total = fetch_arxiv_batch(query, start, batch_size)
            
            if total_results is None:
                total_results = total
                print(f"[arXiv] 总共找到 {total_results} 篇论文")
                if progress_callback:
                    progress_callback(0, min(total_results, max_total), 
                                    f"找到 {total_results} 篇论文，开始下载...")
            
            if not papers:
                print(f"[arXiv] 第 {batch_num} 批返回空结果，结束")
                break
            
            all_papers.extend(papers)
            print(f"[arXiv] 第 {batch_num} 批获取 {len(papers)} 篇，累计 {len(all_papers)} 篇")
            
            # 检查是否已获取全部
            if len(all_papers) >= total_results:
                print(f"[arXiv] 已获取全部 {len(all_papers)} 篇")
                break
            
            # 检查是否达到 API 限制
            if start + batch_size >= max_total:
                print(f"[arXiv] 达到 arXiv API 限制 ({max_total})，停止")
                break
            
            start += batch_size
            
            # 遵循 arXiv 速率限制：每次请求间隔 3 秒
            time.sleep(3)
            
        except Exception as e:
            print(f"[arXiv] 第 {batch_num} 批请求失败: {e}")
            # 失败后等待更长时间再重试
            time.sleep(10)
            # 如果已经有数据，继续；否则抛出异常
            if all_papers:
                break
            else:
                raise e
    
    if progress_callback:
        progress_callback(len(all_papers), len(all_papers), f"获取完成，共 {len(all_papers)} 篇")
    
    return all_papers


def search_arxiv(keywords: str, year: int, max_results: int = 100) -> List[Dict]:
    """
    从 arXiv 搜索论文（简单版，单次请求）
    保留此函数以兼容旧代码
    """
    search_terms = parse_keywords(keywords)
    date_start = f"{year}0101"
    date_end = f"{year}1231"
    date_filter = f"submittedDate:[{date_start}+TO+{date_end}]"
    query = f"({search_terms})+AND+{date_filter}"
    
    papers, _ = fetch_arxiv_batch(query, 0, max_results)
    return papers


# ============ 数据库操作 ============

def normalize_title(title: str) -> str:
    """
    标准化论文标题用于比较
    - 转小写
    - 移除多余空格
    - 移除特殊字符
    """
    import re
    if not title:
        return ""
    # 转小写，移除多余空格
    normalized = title.lower().strip()
    # 移除特殊字符，只保留字母数字和空格
    normalized = re.sub(r'[^a-z0-9\s]', '', normalized)
    # 多个空格合并为一个
    normalized = re.sub(r'\s+', ' ', normalized)
    return normalized


def get_all_conference_titles(engines_dict: dict) -> set:
    """
    获取所有会议论文数据库中的标题集合（标准化后）
    
    Args:
        engines_dict: 数据库引擎字典 {name: engine}
    
    Returns:
        所有标题的集合（已标准化）
    """
    all_titles = set()
    conference_dbs = ['iclr', 'neurips', 'icml', 'aaai', 'cvpr', 'iccv', 'eccv', 'colm', 'acl']
    
    for db_name in conference_dbs:
        if db_name not in engines_dict:
            continue
        try:
            engine = engines_dict[db_name]
            with engine.connect() as conn:
                result = conn.execute(text("SELECT title FROM papers"))
                for row in result:
                    if row[0]:
                        all_titles.add(normalize_title(row[0]))
        except Exception as e:
            print(f"[arXiv] 读取 {db_name} 数据库标题失败: {e}")
            continue
    
    return all_titles


def save_papers_to_db(papers: List[Dict], engine, 
                      progress_callback: Optional[Callable] = None,
                      existing_titles: Optional[set] = None) -> Tuple[int, int, int]:
    """
    将论文保存到数据库（追加模式，跳过已存在的论文）
    
    Args:
        papers: 论文列表
        engine: arXiv 数据库引擎
        progress_callback: 进度回调函数
        existing_titles: 会议论文标题集合（已标准化），用于去重
    
    Returns:
        (新增数量, arxiv库已存在数量, 会议库已存在数量)
    """
    added = 0
    skipped_arxiv = 0
    skipped_conference = 0
    total = len(papers)
    
    with engine.connect() as conn:
        for i, paper in enumerate(papers):
            try:
                # 1. 检查 arXiv 数据库是否已存在（按ID）
                check_sql = text("SELECT id FROM papers WHERE id = :id")
                result = conn.execute(check_sql, {"id": paper["id"]})
                
                if result.fetchone():
                    skipped_arxiv += 1
                    continue
                
                # 2. 检查会议数据库是否已存在（按标题）
                if existing_titles:
                    paper_title_normalized = normalize_title(paper.get("title", ""))
                    if paper_title_normalized and paper_title_normalized in existing_titles:
                        skipped_conference += 1
                        continue
                
                # 3. 插入新论文
                insert_sql = text("""
                    INSERT INTO papers (id, title, authors, abstract, pdf_url, year, summary, theme, published_date, crawl_date)
                    VALUES (:id, :title, :authors, :abstract, :pdf_url, :year, '', '', :published_date, :crawl_date)
                """)
                
                conn.execute(insert_sql, {
                    "id": paper["id"],
                    "title": paper["title"],
                    "authors": paper["authors"],
                    "abstract": paper["abstract"],
                    "pdf_url": paper["pdf_url"],
                    "year": paper["year"],
                    "published_date": paper.get("published_date"),
                    "crawl_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                })
                added += 1
                
                # 每100篇提交一次并更新进度
                if (i + 1) % 100 == 0:
                    conn.commit()
                    if progress_callback:
                        progress_callback(i + 1, total, f"正在保存... ({i + 1}/{total})")
                
            except Exception as e:
                print(f"保存论文失败 {paper.get('id', 'unknown')}: {e}")
                continue
        
        conn.commit()
    
    return added, skipped_arxiv, skipped_conference


def init_arxiv_db(engine):
    """初始化 arXiv 数据库表结构"""
    create_table_sql = text("""
        CREATE TABLE IF NOT EXISTS papers (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            authors TEXT,
            abstract TEXT,
            pdf_url TEXT,
            year INTEGER,
            summary TEXT DEFAULT '',
            theme TEXT DEFAULT '',
            published_date TEXT,
            crawl_date TEXT
        )
    """)
    
    with engine.connect() as conn:
        conn.execute(create_table_sql)
        
        # 确保列存在（兼容旧数据库）
        try:
            conn.execute(text("SELECT published_date FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN published_date TEXT"))
        
        try:
            conn.execute(text("SELECT crawl_date FROM papers LIMIT 1"))
        except:
            conn.execute(text("ALTER TABLE papers ADD COLUMN crawl_date TEXT"))
        
        conn.commit()


# ============ 后台任务执行 ============

def run_crawl_task(task_id: str, keywords: str, year: int, engine, engines_dict: dict = None):
    """
    在后台线程中执行爬取任务
    
    Args:
        task_id: 任务ID
        keywords: 搜索关键词
        year: 目标年份
        engine: arXiv 数据库引擎
        engines_dict: 所有数据库引擎字典（用于跨库去重）
    """
    def update_progress(current, total, message):
        if total > 0:
            progress = int(current / total * 40)  # 爬取阶段占40%
        else:
            progress = 0
        task_manager.update_task(task_id, 
                                 progress=progress, 
                                 total_found=total,
                                 message=message)
    
    try:
        task_manager.update_task(task_id, 
                                 status="running", 
                                 start_time=datetime.now(),
                                 message="正在连接 arXiv API...")
        
        # 初始化数据库
        init_arxiv_db(engine)
        
        # 分页获取所有论文
        papers = search_arxiv_all(keywords, year, progress_callback=update_progress)
        
        if not papers:
            task_manager.update_task(task_id,
                                     status="completed",
                                     end_time=datetime.now(),
                                     progress=100,
                                     message="未找到满足条件的论文")
            return
        
        # 获取会议论文标题用于去重
        task_manager.update_task(task_id, 
                                 progress=40,
                                 message="正在加载会议论文标题进行去重...")
        
        existing_titles = None
        if engines_dict:
            existing_titles = get_all_conference_titles(engines_dict)
            print(f"[arXiv] 已加载 {len(existing_titles)} 个会议论文标题用于去重")
            task_manager.update_task(task_id, 
                                     progress=45,
                                     message=f"已加载 {len(existing_titles)} 个会议标题，开始保存...")
        
        task_manager.update_task(task_id, 
                                 progress=45,
                                 message=f"正在保存 {len(papers)} 篇论文到数据库...")
        
        # 保存到数据库（带跨库去重）
        def save_progress(current, total, message):
            # 保存阶段占后55%的进度（45% -> 100%）
            save_progress_pct = int(current / total * 55) if total > 0 else 0
            task_manager.update_task(task_id,
                                     progress=45 + save_progress_pct,
                                     message=message)
        
        added, skipped_arxiv, skipped_conf = save_papers_to_db(
            papers, engine, 
            progress_callback=save_progress,
            existing_titles=existing_titles
        )
        
        # 更新任务状态
        total_skipped = skipped_arxiv + skipped_conf
        message = f"完成！新增 {added} 篇"
        if skipped_arxiv > 0:
            message += f"，arXiv库已存在 {skipped_arxiv} 篇"
        if skipped_conf > 0:
            message += f"，会议库已存在 {skipped_conf} 篇"
        
        task_manager.update_task(task_id,
                                 status="completed",
                                 end_time=datetime.now(),
                                 progress=100,
                                 added=added,
                                 skipped=total_skipped,
                                 skipped_arxiv=skipped_arxiv,
                                 skipped_conference=skipped_conf,
                                 total_found=len(papers),
                                 message=message)
        
        print(f"[arXiv] 任务 {task_id} 完成: 新增 {added}，arXiv跳过 {skipped_arxiv}，会议跳过 {skipped_conf}")
        
    except Exception as e:
        error_msg = str(e)
        print(f"[arXiv] 任务 {task_id} 失败: {error_msg}")
        task_manager.update_task(task_id,
                                 status="failed",
                                 end_time=datetime.now(),
                                 error=error_msg,
                                 message=f"爬取失败: {error_msg}")


def start_crawl_task(keywords: str, year: int, engine, engines_dict: dict = None) -> str:
    """
    启动后台爬取任务
    
    Args:
        keywords: 搜索关键词
        year: 目标年份
        engine: arXiv 数据库引擎
        engines_dict: 所有数据库引擎字典（用于跨库去重）
    
    Returns:
        任务ID
    """
    task_id = task_manager.create_task(keywords, year)
    
    thread = threading.Thread(
        target=run_crawl_task,
        args=(task_id, keywords, year, engine, engines_dict),
        daemon=True
    )
    thread.start()
    
    return task_id


def get_task_status(task_id: str) -> Optional[dict]:
    """获取任务状态"""
    return task_manager.get_task(task_id)


def get_all_tasks() -> List[dict]:
    """获取所有任务"""
    return task_manager.get_all_tasks()
