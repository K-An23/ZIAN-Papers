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
    
    def create_task(self, keywords: str, years: any = None) -> str:
        """创建新任务，返回任务ID
        
        Args:
            keywords: 搜索关键词
            years: 年份，可以是单个年份(int)或年份列表(list)或None(精确标题搜索)
        """
        task_id = str(uuid.uuid4())[:8]
        with self.lock:
            self.tasks[task_id] = {
                "id": task_id,
                "keywords": keywords,
                "years": years if isinstance(years, list) else ([years] if years else []),
                "status": "pending",  # pending, running, completed, failed
                "progress": 0,
                "total_found": 0,
                "added": 0,
                "skipped": 0,
                "current_batch": 0,
                "message": "等待开始...",
                "start_time": None,
                "end_time": None,
                "error": None,
                "year_details": {},  # 每个年份的详细结果 {year: {found: x, added: y, skipped: z}}
                "search_mode": None,  # "exact_title" 或 "keyword"
                "papers": []  # 存储检索到的论文标题列表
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

def extract_quoted_strings(text: str) -> tuple:
    """
    提取引号括住的字符串，并返回剩余文本
    
    Args:
        text: 输入文本，如 '"Title 1", keyword, "Title 2"'
    
    Returns:
        (quoted_list, remaining_text)
        - quoted_list: 引号括住的内容列表
        - remaining_text: 移除引号内容后的文本
    
    示例:
        '"Title with, comma", keyword' -> (['Title with, comma'], 'keyword')
    """
    import re
    
    # 检测使用的引号类型，优先使用主要类型
    # 避免英文和中文引号交叉匹配导致重复
    matches = []
    remaining = text
    
    # 统计各种引号的数量
    en_quote_count = text.count('"')
    cn_quote_count = text.count('"') + text.count('"')
    
    # 根据引号数量选择合适的模式
    if en_quote_count >= cn_quote_count:
        # 主要使用英文双引号 "text"
        pattern = r'"([^"]+)"'
        matches = re.findall(pattern, text)
        remaining = re.sub(pattern, '', remaining)
    else:
        # 主要使用中文引号 "text" 或 "text"
        # 同时匹配左右中文引号
        pattern = r'[""]([^""]+)[""]'
        matches = re.findall(pattern, text)
        remaining = re.sub(pattern, '', remaining)
    
    # 清理多余的逗号和分号
    remaining = re.sub(r'[,;]+', lambda m: m.group()[0] if len(m.group()) > 0 else '', remaining)
    remaining = remaining.strip().strip(',;').strip()
    
    return matches, remaining


def parse_keywords(keywords) -> str:
    """
    解析关键词字符串，支持分号(;)表示AND，逗号(,)表示OR，引号("")表示精确标题
    
    语法规则：
    1. **引号语法（推荐）**：用 "" 或 "" 括住的内容视为精确论文标题
       - 引号内的逗号、分号等不会被解析为分隔符
       - 多个引号标题之间用逗号分隔表示OR关系
    
    2. **关键词语法**：
       - 分号(;) 表示 AND
       - 逗号(,) 表示 OR
       - 空格表示 AND
    
    3. **自动检测**（无引号时）：
       - 如果文本很长（>50字符且>5个词），视为单个标题
       - 如果逗号分隔的多个部分都很长，视为标题列表
    
    示例:
        '"Title with, comma here"' -> ti:"Title with, comma here"
        '"Title 1", "Title 2"' -> (ti:"Title 1") OR (ti:"Title 2")
        '"Long title", keyword1, keyword2' -> (ti:"Long title") OR all:keyword1 OR all:keyword2
        'LLM;reasoning' -> (all:LLM AND all:reasoning)
        'LLM,GPT' -> (all:LLM OR all:GPT)
    """
    # 支持列表（多组 OR）或字符串
    if not keywords:
        return "all:*"

    def parse_one(kw: str) -> str:
        kw = kw.strip()
        if not kw:
            return ""
        
        # Step 1: 提取引号括住的内容
        quoted_titles, remaining = extract_quoted_strings(kw)
        
        all_queries = []
        
        # Step 2: 处理引号括住的标题（精确匹配）
        for title in quoted_titles:
            title = title.strip()
            if title:
                all_queries.append(f'ti:"{title}"')
        
        # Step 3: 处理剩余的关键词部分
        if remaining:
            # 检测是否为逗号分隔的精确标题列表（兼容旧逻辑）
            if ',' in remaining and ';' not in remaining:
                parts = [p.strip() for p in remaining.split(',') if p.strip()]
                # 检查是否大部分部分都像标题
                title_like_count = sum(1 for p in parts if len(p) > 40 and len(p.split()) > 4)
                if title_like_count >= len(parts) * 0.5:  # 至少一半像标题
                    # 这是精确标题列表，使用OR关系
                    for p in parts:
                        all_queries.append(f'ti:"{p}"')
                else:
                    # 关键词OR
                    for term in parts:
                        term = term.strip()
                        if term:
                            all_queries.append(f"all:{term}")
            # 智能检测是否为单个完整论文标题
            elif len(remaining) > 50 and len(remaining.split()) > 5 and ';' not in remaining:
                all_queries.append(f'ti:"{remaining}"')
            # 支持分号AND，逗号OR
            elif ';' in remaining:
                and_parts = [p.strip() for p in remaining.split(';') if p.strip()]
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
                if parsed_parts:
                    all_queries.append("+AND+".join(parsed_parts))
            elif ',' in remaining:
                or_terms = [t.strip() for t in remaining.split(',') if t.strip()]
                for term in or_terms:
                    all_queries.append(f"all:{term}")
            else:
                words = remaining.split()
                if words:
                    all_queries.append("+AND+".join([f"all:{w}" for w in words]))
        
        # Step 4: 合并所有查询（引号标题和关键词之间用OR连接）
        if not all_queries:
            return ""
        if len(all_queries) == 1:
            return all_queries[0]
        return "+OR+".join([f"({q})" for q in all_queries])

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
    encoded_query = urllib.parse.quote(query)
    url = f"{base_url}?search_query={encoded_query}&start={start}&max_results={batch_size}&sortBy=submittedDate&sortOrder=descending"
    # print(url)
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
    # 如果关键词包含多个词且看起来像标题，使用标题搜索
    if len(keywords.split()) > 3:
        search_terms = f'ti:"{keywords}"'
    else:
        search_terms = parse_keywords(keywords)
    
    date_start = f"{year}0101"
    date_end = f"{year}1231"
    date_filter = f"submittedDate:[{date_start} TO {date_end}]"
    query = f"({search_terms}) AND {date_filter}"
    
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
    # 如果关键词包含多个词且看起来像标题，使用标题搜索
    if len(keywords.split()) > 3:
        search_terms = f'ti:"{keywords}"'
    else:
        search_terms = parse_keywords(keywords)
    
    date_start = f"{year}0101"
    date_end = f"{year}1231"
    date_filter = f"submittedDate:[{date_start} TO {date_end}]"
    query = f"({search_terms}) AND {date_filter}"
    
    papers, _ = fetch_arxiv_batch(query, 0, max_results)
    return papers


def search_arxiv_exact_titles(titles: List[str], progress_callback: Optional[Callable] = None) -> List[Dict]:
    """
    精确搜索指定的论文标题列表（不受年份限制）
    
    Args:
        titles: 论文标题列表
        progress_callback: 进度回调函数
    
    Returns:
        所有找到的论文列表
    """
    all_papers = []
    
    for i, title in enumerate(titles):
        title = title.strip()
        if not title:
            continue
        
        if progress_callback:
            progress_callback(i, len(titles), f"正在搜索标题 {i+1}/{len(titles)}...")
        
        # 使用标题精确搜索（不加年份限制）
        # 注意: arXiv API 的 ti: 搜索对大小写不敏感
        query = f'ti:"{title}"'
        print(f"[arXiv] 精确标题搜索: {query}")
        
        try:
            papers, total = fetch_arxiv_batch(query, 0, 10)  # 精确标题通常只有1-2篇
            if papers:
                print(f"[arXiv] 找到 {len(papers)} 篇匹配论文")
                all_papers.extend(papers)
            else:
                print(f"[arXiv] 未找到标题匹配的论文: {title[:50]}...")
            
            # 遵守速率限制
            if i < len(titles) - 1:
                time.sleep(3)
        except Exception as e:
            print(f"[arXiv] 搜索标题失败 '{title[:50]}...': {e}")
            time.sleep(10)
    
    if progress_callback:
        progress_callback(len(titles), len(titles), f"精确标题搜索完成，共找到 {len(all_papers)} 篇")
    
    return all_papers


def search_arxiv_multi_years(keywords: str, years: List[int], 
                             progress_callback: Optional[Callable] = None) -> Tuple[List[Dict], Dict[int, Dict]]:
    """
    搜索多个年份的 arXiv 论文
    
    Args:
        keywords: 搜索关键词
        years: 年份列表
        progress_callback: 进度回调函数 (current_year_idx, total_years, message)
    
    Returns:
        (所有论文列表, 年份详情字典 {year: {found: x, papers: [...]}})
    """
    all_papers = []
    year_details = {}
    
    for i, year in enumerate(years):
        if progress_callback:
            progress_callback(i, len(years), f"正在爬取 {year} 年论文...")
        
        print(f"[arXiv] 开始爬取 {year} 年论文")
        
        try:
            # 使用search_arxiv_all获取该年份所有论文
            def year_progress(current, total, msg):
                if progress_callback:
                    overall_msg = f"[{year}] {msg}"
                    progress_callback(i, len(years), overall_msg)
            
            papers = search_arxiv_all(keywords, year, progress_callback=year_progress)
            
            year_details[year] = {
                "found": len(papers),
                "papers": papers
            }
            
            all_papers.extend(papers)
            print(f"[arXiv] {year} 年完成，找到 {len(papers)} 篇")
            
        except Exception as e:
            print(f"[arXiv] {year} 年爬取失败: {e}")
            year_details[year] = {
                "found": 0,
                "papers": [],
                "error": str(e)
            }
    
    if progress_callback:
        progress_callback(len(years), len(years), 
                         f"所有年份爬取完成，共找到 {len(all_papers)} 篇")
    
    return all_papers, year_details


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

def detect_search_mode(keywords: str) -> tuple:
    """
    检测搜索模式
    
    Returns:
        (search_mode, parsed_data)
        - "exact_title": 精确标题搜索, parsed_data = [title1, title2, ...]
        - "keyword": 关键词搜索, parsed_data = keywords_string
    """
    import re
    keywords = keywords.strip()
    
    # 优先检测是否包含引号（引号语法）
    pattern_en = r'"[^"]+"'  # 英文双引号
    pattern_cn = r'"[^"]+"'  # 中文双引号
    has_quotes = bool(re.search(pattern_en, keywords)) or bool(re.search(pattern_cn, keywords))
    
    if has_quotes:
        # 提取引号内容
        quoted_titles, remaining = extract_quoted_strings(keywords)
        if quoted_titles:
            # 如果有引号标题，使用精确标题模式
            return "exact_title", quoted_titles
    
    # 检测是否为逗号分隔的精确标题列表（旧逻辑，保持兼容）
    if ',' in keywords and ';' not in keywords:
        parts = [p.strip() for p in keywords.split(',') if p.strip()]
        # 检查是否大部分部分都像标题（长度>40且词数>4）
        title_like_count = sum(1 for p in parts if len(p) > 40 and len(p.split()) > 4)
        if title_like_count >= len(parts) * 0.5:  # 至少一半像标题
            return "exact_title", parts
    
    return "keyword", keywords


def run_crawl_task(task_id: str, keywords: str, years: any, engine, engines_dict: dict = None):
    """
    在后台线程中执行爬取任务
    
    Args:
        task_id: 任务ID
        keywords: 搜索关键词
        years: 年份，可以是单个年份(int)或年份列表(list)或None(精确标题搜索)
        engine: arXiv 数据库引擎
        engines_dict: 所有数据库引擎字典（用于跨库去重）
    """
    try:
        task_manager.update_task(task_id, 
                                 status="running", 
                                 start_time=datetime.now(),
                                 message="正在分析搜索模式...")
        
        # 初始化数据库
        init_arxiv_db(engine)
        
        # 检测搜索模式
        search_mode, parsed_data = detect_search_mode(keywords)
        task_manager.update_task(task_id, search_mode=search_mode)
        
        papers = []
        year_details = {}
        
        if search_mode == "exact_title":
            # 精确标题搜索模式（不受年份限制）
            print(f"[arXiv] 使用精确标题搜索模式，共 {len(parsed_data)} 个标题")
            task_manager.update_task(task_id, 
                                     message=f"精确标题搜索模式，共 {len(parsed_data)} 个标题...")
            
            def title_progress(current, total, msg):
                progress = int(current / total * 40) if total > 0 else 0
                task_manager.update_task(task_id, 
                                        progress=progress,
                                        message=msg)
            
            papers = search_arxiv_exact_titles(parsed_data, progress_callback=title_progress)
            year_details["exact_titles"] = {
                "found": len(papers),
                "titles_searched": len(parsed_data)
            }
            
        elif isinstance(years, list) and len(years) > 0:
            # 多年份关键词搜索
            print(f"[arXiv] 多年份关键词搜索: {years}")
            task_manager.update_task(task_id, 
                                     message=f"关键词搜索，年份范围: {min(years)}-{max(years)}...")
            
            def multi_year_progress(current_year_idx, total_years, msg):
                # 爬取阶段占40%
                progress = int(current_year_idx / total_years * 40) if total_years > 0 else 0
                task_manager.update_task(task_id,
                                        progress=progress,
                                        message=msg)
            
            papers, year_details = search_arxiv_multi_years(keywords, years, 
                                                            progress_callback=multi_year_progress)
        else:
            # 单年份搜索（兼容旧逻辑）
            year = years if isinstance(years, int) else (years[0] if years else 2024)
            print(f"[arXiv] 单年份关键词搜索: {year}")
            
            def single_progress(current, total, msg):
                progress = int(current / total * 40) if total > 0 else 0
                task_manager.update_task(task_id, 
                                        progress=progress,
                                        total_found=total,
                                        message=msg)
            
            papers = search_arxiv_all(keywords, year, progress_callback=single_progress)
            year_details[year] = {"found": len(papers)}
        
        if not papers:
            task_manager.update_task(task_id,
                                     status="completed",
                                     end_time=datetime.now(),
                                     progress=100,
                                     year_details=year_details,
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
        
        # 更新年份详情中的保存信息
        if search_mode == "exact_title":
            year_details["exact_titles"]["added"] = added
            year_details["exact_titles"]["skipped"] = skipped_arxiv + skipped_conf
        elif isinstance(years, list):
            # 为每个年份分配保存统计（简化处理，实际按比例分配）
            for year in year_details:
                if isinstance(year, int):
                    year_papers = year_details[year].get("papers", [])
                    year_count = len(year_papers)
                    if len(papers) > 0:
                        year_added = int(added * year_count / len(papers))
                        year_skipped = int((skipped_arxiv + skipped_conf) * year_count / len(papers))
                    else:
                        year_added = 0
                        year_skipped = 0
                    year_details[year]["added"] = year_added
                    year_details[year]["skipped"] = year_skipped
        
        # 更新任务状态
        total_skipped = skipped_arxiv + skipped_conf
        message = f"完成！新增 {added} 篇"
        if skipped_arxiv > 0:
            message += f"，arXiv库已存在 {skipped_arxiv} 篇"
        if skipped_conf > 0:
            message += f"，会议库已存在 {skipped_conf} 篇"
        
        # 提取论文标题列表
        paper_titles = [{"title": p.get("title", ""), "year": p.get("year", "")} for p in papers]
        
        task_manager.update_task(task_id,
                                 status="completed",
                                 end_time=datetime.now(),
                                 progress=100,
                                 added=added,
                                 skipped=total_skipped,
                                 skipped_arxiv=skipped_arxiv,
                                 skipped_conference=skipped_conf,
                                 total_found=len(papers),
                                 year_details=year_details,
                                 papers=paper_titles,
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


def start_crawl_task(keywords: str, years: any = None, engine = None, engines_dict: dict = None) -> str:
    """
    启动后台爬取任务
    
    Args:
        keywords: 搜索关键词
        years: 年份，可以是单个年份(int)或年份列表(list)或None(精确标题搜索，自动检测)
        engine: arXiv 数据库引擎
        engines_dict: 所有数据库引擎字典（用于跨库去重）
    
    Returns:
        任务ID
    """
    task_id = task_manager.create_task(keywords, years)
    
    thread = threading.Thread(
        target=run_crawl_task,
        args=(task_id, keywords, years, engine, engines_dict),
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


# ============ 测试函数 ============

def test_arxiv_search_specific_paper():
    """
    测试特定论文的搜索功能
    用于排查为什么有些论文在原网站搜得到但在项目中搜不到
    """
    # 测试论文：Towards Transferable Adversarial Attacks on Vision Transformers
    test_title = "Towards Transferable Adversarial Attacks on Vision Transformers"
    
    print("=" * 80)
    print("测试 arXiv 搜索功能")
    print(f"目标论文: {test_title}")
    print("=" * 80)
    
    # 1. 测试关键词解析
    parsed = parse_keywords(test_title)
    print(f"原始关键词: {test_title}")
    print(f"解析后查询: {parsed}")
    
    # 2. 测试不同年份的搜索
    test_years = [2020, 2021, 2022, 2023, 2024]
    
    for year in test_years:
        print(f"\n--- 测试年份 {year} ---")
        
        # 构建查询（模拟 search_arxiv 函数）
        date_start = f"{year}0101"
        date_end = f"{year}1231"
        date_filter = f"submittedDate:[{date_start}+TO+{date_end}]"
        query = f"({parsed})+AND+{date_filter}"
        
        print(f"完整查询: {query}")
        
        try:
            # 尝试获取前10篇结果
            papers, total = fetch_arxiv_batch(query, 0, 10)
            print(f"找到论文总数: {total}")
            print(f"返回论文数量: {len(papers)}")
            
            # 检查是否找到目标论文
            found_target = False
            for paper in papers:
                if test_title.lower() in paper['title'].lower():
                    print(f"✓ 找到目标论文!")
                    print(f"  ID: {paper['id']}")
                    print(f"  标题: {paper['title']}")
                    print(f"  年份: {paper['year']}")
                    print(f"  发布日期: {paper['published_date']}")
                    found_target = True
                    break
            
            if not found_target:
                print("✗ 未找到目标论文")
                # 显示前几篇论文标题作为参考
                if papers:
                    print("前几篇搜索结果:")
                    for i, paper in enumerate(papers[:3]):
                        print(f"  {i+1}. {paper['title'][:80]}...")
        
        except Exception as e:
            print(f"搜索失败: {e}")
    
    # 3. 测试更宽松的搜索（不限制年份）
    print(f"\n--- 测试不限制年份 ---")
    try:
        # 移除年份过滤
        query_no_year = f"({parsed})"
        print(f"查询（无年份限制）: {query_no_year}")
        
        papers, total = fetch_arxiv_batch(query_no_year, 0, 10)
        print(f"找到论文总数: {total}")
        print(f"返回论文数量: {len(papers)}")
        
        found_target = False
        for paper in papers:
            if test_title.lower() in paper['title'].lower():
                print(f"✓ 找到目标论文!")
                print(f"  ID: {paper['id']}")
                print(f"  标题: {paper['title']}")
                print(f"  年份: {paper['year']}")
                print(f"  发布日期: {paper['published_date']}")
                found_target = True
                break
        
        if not found_target:
            print("✗ 未找到目标论文")
    
    except Exception as e:
        print(f"无年份搜索失败: {e}")
    
    # 4. 测试使用标题字段搜索
    print(f"\n--- 测试标题字段搜索 ---")
    try:
        # 使用 ti: 标题搜索，正确格式
        title_query = f'ti:"{test_title}"'
        print(f"标题查询: {title_query}")
        
        papers, total = fetch_arxiv_batch(title_query, 0, 10)
        print(f"找到论文总数: {total}")
        print(f"返回论文数量: {len(papers)}")
        
        if papers:
            for paper in papers:
                print(f"✓ 找到论文: {paper['title']}")
                print(f"  ID: {paper['id']}")
                print(f"  年份: {paper['year']}")
        else:
            print("✗ 未找到任何论文")
    
    except Exception as e:
        print(f"标题搜索失败: {e}")
    
    # 5. 测试标题+年份组合搜索（用户提供的有效格式）
    print(f"\n--- 测试标题+年份组合搜索 ---")
    test_year = 2021  # 根据用户示例
    try:
        date_start = f"{test_year}0101"
        date_end = f"{test_year}1231"
        combined_query = f'(ti:"{test_title}") AND submittedDate:[{date_start} TO {date_end}]'
        print(f"组合查询: {combined_query}")
        
        papers, total = fetch_arxiv_batch(combined_query, 0, 10)
        print(f"找到论文总数: {total}")
        print(f"返回论文数量: {len(papers)}")
        
        if papers:
            for paper in papers:
                print(f"✓ 找到论文: {paper['title']}")
                print(f"  ID: {paper['id']}")
                print(f"  年份: {paper['year']}")
                print(f"  发布日期: {paper['published_date']}")
        else:
            print("✗ 未找到任何论文")
    
    except Exception as e:
        print(f"组合搜索失败: {e}")
    
    print("\n" + "=" * 80)
    print("测试完成")
    print("=" * 80)


# 如果直接运行此文件，执行测试
if __name__ == "__main__":
    test_arxiv_search_specific_paper()
