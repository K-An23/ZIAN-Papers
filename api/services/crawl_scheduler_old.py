"""
arXiv 自动爬取调度服务
- 检测新主题，自动爬取2020-当前年份的论文
- 每日定时增量爬取
- 补漏机制
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from pathlib import Path

# 状态文件路径
STATUS_FILE = Path(__file__).parent / "../../db/crawl_status.json"


class CrawlScheduler:
    """爬取调度器"""
    
    def __init__(self, engines_dict: dict, arxiv_engine):
        self.engines_dict = engines_dict
        self.arxiv_engine = arxiv_engine
        self.status = self._load_status()
        self.running = False
        self.scheduler_thread = None
        self.current_task = None  # 当前正在执行的任务
        self.today_stats = {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "tasks": [],  # [{theme, keywords, type, count, status}]
            "total_added": 0,
            "last_update": None
        }
        self.lock = threading.Lock()
    
    def _load_status(self) -> dict:
        """加载爬取状态"""
        if STATUS_FILE.exists():
            try:
                with open(STATUS_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                pass
        return {
            "themes": {},  # {theme_name: {history_done: bool, last_crawl_date: str, keywords: str}}
            "last_daily_crawl": None,  # 上次每日爬取日期
            "total_crawled": 0
        }
    
    def _save_status(self):
        """保存爬取状态"""
        try:
            STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(STATUS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.status, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Scheduler] 保存状态失败: {e}")
    
    def _theme_to_keywords(self, theme: str) -> str:
        """
        将主题名称转换为搜索关键词
        例如: "VLM Adversarial" -> "VLM;Adversarial"
        """
        # 移除标点符号（保留字母数字和空格）
        cleaned = re.sub(r'[^\w\s]', '', theme)
        # 按空格分割并用分号连接
        words = cleaned.split()
        return ";".join(words)
    
    def _get_all_themes(self) -> List[str]:
        """从所有数据库中获取已存在的主题"""
        from sqlalchemy import text
        
        all_themes = set()
        
        # 遍历所有数据库引擎
        for db_name, engine in self.engines_dict.items():
            if db_name == 'arxiv':
                continue  # arXiv 是目标库，不从中读取主题
            try:
                with engine.connect() as conn:
                    result = conn.execute(text("SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''"))
                    for row in result:
                        if row[0]:
                            # 主题可能是逗号分隔的
                            for t in row[0].split(','):
                                t = t.strip()
                                if t:
                                    all_themes.add(t)
            except Exception as e:
                print(f"[Scheduler] 读取 {db_name} 主题失败: {e}")
                continue
        
        # 标准化主题名称（去除重复）
        normalized_themes = {}
        for theme in all_themes:
            key = theme.lower().strip()
            if key not in normalized_themes:
                normalized_themes[key] = theme
        
        return list(normalized_themes.values())
    
    def _get_missing_dates(self, last_date_str: str) -> List[str]:
        """获取从 last_date 到今天之间缺失的日期列表"""
        if not last_date_str:
            return []
        
        try:
            last_date = datetime.strptime(last_date_str, "%Y-%m-%d")
            today = datetime.now()
            
            missing = []
            current = last_date + timedelta(days=1)
            while current.date() < today.date():
                missing.append(current.strftime("%Y-%m-%d"))
                current += timedelta(days=1)
            
            return missing
        except:
            return []
    
    def _reset_today_stats(self):
        """重置今日统计（如果日期变化）"""
        today = datetime.now().strftime("%Y-%m-%d")
        if self.today_stats["date"] != today:
            self.today_stats = {
                "date": today,
                "tasks": [],
                "total_added": 0,
                "last_update": None
            }
    
    def _add_task_stat(self, theme: str, keywords: str, task_type: str, 
                       count: int, status: str, year_range: str = None):
        """添加任务统计"""
        with self.lock:
            self._reset_today_stats()
            task_info = {
                "theme": theme,
                "keywords": keywords,
                "type": task_type,  # "history" or "daily"
                "count": count,
                "status": status,
                "year_range": year_range,
                "time": datetime.now().strftime("%H:%M:%S")
            }
            self.today_stats["tasks"].append(task_info)
            if status == "completed":
                self.today_stats["total_added"] += count
            self.today_stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    def get_today_stats(self) -> dict:
        """获取今日统计"""
        with self.lock:
            self._reset_today_stats()
            return self.today_stats.copy()
    
    def get_status(self) -> dict:
        """获取调度器状态"""
        with self.lock:
            return {
                "running": self.running,
                "current_task": self.current_task,
                "themes_status": self.status.get("themes", {}),
                "last_daily_crawl": self.status.get("last_daily_crawl"),
                "today_stats": self.get_today_stats()
            }
    
    def _crawl_theme_history(self, theme: str, keywords: str):
        """爬取主题的历史数据（2020-当前年份）"""
        from services.arxiv_service import (
            search_arxiv_all, save_papers_to_db, init_arxiv_db,
            get_all_conference_titles
        )
        
        current_year = datetime.now().year
        start_year = 2020
        total_added = 0
        
        self.current_task = {
            "theme": theme,
            "type": "history",
            "year_range": f"{start_year}-{current_year}",
            "status": "running",
            "progress": 0
        }
        
        self._add_task_stat(theme, keywords, "history", 0, "running", 
                           f"{start_year}-{current_year}")
        
        print(f"[Scheduler] 开始爬取主题 '{theme}' 的历史数据 ({start_year}-{current_year})")
        
        try:
            # 获取会议论文标题用于去重
            existing_titles = get_all_conference_titles(self.engines_dict)
            init_arxiv_db(self.arxiv_engine)
            
            # 逐年爬取
            for year in range(start_year, current_year + 1):
                self.current_task["current_year"] = year
                self.current_task["progress"] = int((year - start_year) / (current_year - start_year + 1) * 100)
                
                print(f"[Scheduler] 爬取 {theme} - {year}年")
                
                try:
                    papers = search_arxiv_all(keywords, year)
                    if papers:
                        added, _, _ = save_papers_to_db(
                            papers, self.arxiv_engine,
                            existing_titles=existing_titles
                        )
                        total_added += added
                        print(f"[Scheduler] {theme} {year}年: 新增 {added} 篇")
                except Exception as e:
                    print(f"[Scheduler] {theme} {year}年爬取失败: {e}")
                
                # 年份之间稍微暂停
                time.sleep(2)
            
            # 更新状态
            with self.lock:
                self.status["themes"][theme] = {
                    "history_done": True,
                    "last_crawl_date": datetime.now().strftime("%Y-%m-%d"),
                    "keywords": keywords
                }
                self.status["total_crawled"] = self.status.get("total_crawled", 0) + total_added
                self._save_status()
            
            self._add_task_stat(theme, keywords, "history", total_added, "completed",
                               f"{start_year}-{current_year}")
            
            print(f"[Scheduler] 主题 '{theme}' 历史数据爬取完成，共新增 {total_added} 篇")
            
        except Exception as e:
            print(f"[Scheduler] 主题 '{theme}' 历史爬取失败: {e}")
            self._add_task_stat(theme, keywords, "history", 0, f"failed: {e}",
                               f"{start_year}-{current_year}")
        
        self.current_task = None
    
    def _crawl_theme_daily(self, theme: str, keywords: str, target_date: str = None):
        """爬取主题的每日增量"""
        from services.arxiv_service import (
            fetch_arxiv_batch, save_papers_to_db, init_arxiv_db,
            get_all_conference_titles, parse_keywords
        )
        
        if target_date is None:
            target_date = datetime.now().strftime("%Y-%m-%d")
        
        year = int(target_date[:4])
        
        self.current_task = {
            "theme": theme,
            "type": "daily",
            "date": target_date,
            "status": "running"
        }
        
        self._add_task_stat(theme, keywords, "daily", 0, "running", target_date)
        
        print(f"[Scheduler] 每日爬取 '{theme}' - {target_date}")
        
        try:
            existing_titles = get_all_conference_titles(self.engines_dict)
            init_arxiv_db(self.arxiv_engine)
            
            # 构建查询：指定日期
            search_terms = parse_keywords(keywords)
            # 搜索最近的论文（arXiv 按提交时间排序）
            query = f"({search_terms})+AND+submittedDate:[{target_date.replace('-', '')}0000+TO+{target_date.replace('-', '')}2359]"
            
            papers, total = fetch_arxiv_batch(query, 0, 500)  # 每日最多500篇
            
            added = 0
            if papers:
                added, _, _ = save_papers_to_db(
                    papers, self.arxiv_engine,
                    existing_titles=existing_titles
                )
            
            # 更新状态
            with self.lock:
                if theme in self.status["themes"]:
                    self.status["themes"][theme]["last_crawl_date"] = target_date
                self._save_status()
            
            self._add_task_stat(theme, keywords, "daily", added, "completed", target_date)
            print(f"[Scheduler] '{theme}' {target_date}: 新增 {added} 篇")
            
        except Exception as e:
            print(f"[Scheduler] '{theme}' 每日爬取失败: {e}")
            self._add_task_stat(theme, keywords, "daily", 0, f"failed: {e}", target_date)
        
        self.current_task = None
    
    def _scheduler_loop(self):
        """调度器主循环"""
        print("[Scheduler] 调度器启动")
        
        while self.running:
            try:
                self._check_and_crawl()
            except Exception as e:
                print(f"[Scheduler] 调度器错误: {e}")
            
            # 每5分钟检查一次
            for _ in range(30):  # 5分钟 = 30 * 10秒
                if not self.running:
                    break
                time.sleep(10)
        
        print("[Scheduler] 调度器停止")
    
    def _check_and_crawl(self):
        """检查并执行爬取任务"""
        themes = self._get_all_themes()
        if not themes:
            return
        
        today = datetime.now().strftime("%Y-%m-%d")
        
        for theme in themes:
            if not self.running:
                break
            
            keywords = self._theme_to_keywords(theme)
            theme_status = self.status.get("themes", {}).get(theme, {})
            
            # 1. 新主题：需要爬取历史数据
            if not theme_status.get("history_done"):
                print(f"[Scheduler] 检测到新主题: {theme}")
                self._crawl_theme_history(theme, keywords)
                continue
            
            # 2. 补漏：检查是否有缺失的日期
            last_crawl = theme_status.get("last_crawl_date")
            missing_dates = self._get_missing_dates(last_crawl)
            
            for date in missing_dates:
                if not self.running:
                    break
                print(f"[Scheduler] 补漏: {theme} - {date}")
                self._crawl_theme_daily(theme, keywords, date)
                time.sleep(5)  # 日期之间暂停
            
            # 3. 今日爬取
            if theme_status.get("last_crawl_date") != today:
                self._crawl_theme_daily(theme, keywords, today)
                time.sleep(5)
        
        # 更新最后每日爬取时间
        with self.lock:
            self.status["last_daily_crawl"] = today
            self._save_status()
    
    def start(self):
        """启动调度器"""
        if self.running:
            return
        
        self.running = True
        self.scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self.scheduler_thread.start()
        print("[Scheduler] 调度器已启动")
    
    def stop(self):
        """停止调度器"""
        self.running = False
        if self.scheduler_thread:
            self.scheduler_thread.join(timeout=5)
        print("[Scheduler] 调度器已停止")
    
    def trigger_crawl(self, theme: str = None):
        """手动触发爬取"""
        if theme:
            keywords = self._theme_to_keywords(theme)
            theme_status = self.status.get("themes", {}).get(theme, {})
            
            if not theme_status.get("history_done"):
                threading.Thread(
                    target=self._crawl_theme_history,
                    args=(theme, keywords),
                    daemon=True
                ).start()
            else:
                today = datetime.now().strftime("%Y-%m-%d")
                threading.Thread(
                    target=self._crawl_theme_daily,
                    args=(theme, keywords, today),
                    daemon=True
                ).start()
        else:
            # 触发完整检查
            threading.Thread(target=self._check_and_crawl, daemon=True).start()


# 全局调度器实例
_scheduler: Optional[CrawlScheduler] = None


def get_scheduler() -> Optional[CrawlScheduler]:
    """获取调度器实例"""
    return _scheduler


def init_scheduler(engines_dict: dict, arxiv_engine):
    """初始化调度器"""
    global _scheduler
    if _scheduler is None:
        _scheduler = CrawlScheduler(engines_dict, arxiv_engine)
    return _scheduler
