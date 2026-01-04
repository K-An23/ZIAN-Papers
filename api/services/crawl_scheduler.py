"""
arXiv 自动爬取调度服务 v2
- 启动时不自动爬取
- 新主题添加时才触发历史爬取 (2020-当前年份)
- 每日定时爬取（可配置时间，默认 02:00）
- 补漏机制
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set
from pathlib import Path
from sqlalchemy import text

# 状态文件路径
STATUS_FILE = Path(__file__).parent / "../../db/crawl_status.json"
TODAY_STATS_FILE = Path(__file__).parent / "../../db/today_stats.json"

# 定时爬取时间（24小时制）
DAILY_CRAWL_HOUR = 2  # 默认 凌晨2点
DAILY_CRAWL_MINUTE = 0


class CrawlScheduler:
    """爬取调度器"""
    
    def __init__(self, engines_dict: dict, arxiv_engine):
        self.engines_dict = engines_dict
        self.arxiv_engine = arxiv_engine
        self.status = self._load_status()
        self.running = False
        self.scheduler_thread = None
        self.current_task = None
        self.known_themes: Set[str] = set()  # 已知主题集合（仅包含数据库中实际存在的主题）
        self.today_stats = self._load_today_stats()
        self.lock = threading.Lock()
        
        # 定时爬取时间配置（从status文件加载或使用默认值）
        configured_time = self.status.get("daily_crawl_time")
        if configured_time and ":" in configured_time:
            try:
                h, m = configured_time.split(":")[:2]
                self.daily_crawl_hour = int(h)
                self.daily_crawl_minute = int(m)
                print(f"[Scheduler] 从配置加载定时时间: {self.daily_crawl_hour:02d}:{self.daily_crawl_minute:02d}")
            except:
                self.daily_crawl_hour = DAILY_CRAWL_HOUR
                self.daily_crawl_minute = DAILY_CRAWL_MINUTE
        else:
            self.daily_crawl_hour = DAILY_CRAWL_HOUR
            self.daily_crawl_minute = DAILY_CRAWL_MINUTE
        
        # 初始化已知主题：从数据库中实际存在的主题加载
        # 注意：不再从 status 文件加载，因为 status 可能包含输错的主题
        self._init_known_themes()
    
    def _init_known_themes(self):
        """从数据库初始化已知主题（只包含数据库中实际存在的主题）"""
        try:
            db_themes = self._get_db_themes()
            self.known_themes = db_themes.copy()
            print(f"[Scheduler] 从数据库加载 {len(self.known_themes)} 个已知主题: {self.known_themes}")
            
            # 清理 status 中不存在于数据库的主题
            self._cleanup_status_themes(db_themes)
        except Exception as e:
            print(f"[Scheduler] 初始化已知主题失败: {e}")
            self.known_themes = set()
    
    def _sync_known_themes_from_db(self):
        """从数据库同步已知主题（当发现数据库有新主题时调用）"""
        try:
            db_themes = self._get_db_themes()
            self.known_themes = db_themes.copy()
        except Exception as e:
            print(f"[Scheduler] 同步已知主题失败: {e}")
    
    def _cleanup_status_themes(self, db_themes: Set[str]):
        """清理 status 中不存在于数据库的主题（输错的主题）"""
        db_themes_lower = {t.lower() for t in db_themes}
        themes_to_remove = []
        
        for theme in self.status.get("themes", {}).keys():
            if theme.lower() not in db_themes_lower:
                themes_to_remove.append(theme)
        
        if themes_to_remove:
            print(f"[Scheduler] 清理无效主题: {themes_to_remove}")
            for theme in themes_to_remove:
                del self.status["themes"][theme]
            self._save_status()
    
    def _load_status(self) -> dict:
        """加载爬取状态"""
        if STATUS_FILE.exists():
            try:
                with open(STATUS_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except:
                pass
        return {
            "themes": {},
            "last_daily_crawl": None,
            "last_daily_crawl_time": None,
            "total_crawled": 0
        }
    
    def _load_today_stats(self) -> dict:
        """从文件加载今日统计"""
        today = datetime.now().strftime("%Y-%m-%d")
        default_stats = {
            "date": today,
            "tasks": [],
            "total_added": 0,
            "last_update": None
        }
        
        if TODAY_STATS_FILE.exists():
            try:
                with open(TODAY_STATS_FILE, 'r', encoding='utf-8') as f:
                    stats = json.load(f)
                    # 如果是今天的数据，返回它
                    if stats.get("date") == today:
                        return stats
            except:
                pass
        
        return default_stats
    
    def _save_today_stats(self):
        """保存今日统计到文件"""
        try:
            TODAY_STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(TODAY_STATS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.today_stats, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Scheduler] 保存今日统计失败: {e}")
    
    def _save_status(self):
        """保存爬取状态"""
        try:
            STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(STATUS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.status, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Scheduler] 保存状态失败: {e}")
    
    def _theme_to_keywords(self, theme: str) -> str:
        """主题转搜索关键词"""
        cleaned = re.sub(r'[^\w\s]', '', theme)
        words = cleaned.split()
        return ";".join(words)

    def _get_effective_keywords(self, theme: str):
        """获取用于爬取/搜索的最终关键词组列表：
        返回 List[str]，每项为一组（组内使用分号表示 AND），组与组之间为 OR
        优先级：持久化的主题关键词 -> status 中保存的 keywords -> 由主题生成的关键词
        """
        try:
            from services.theme_keywords_service import get_keywords_for_theme
        except Exception:
            get_keywords_for_theme = None

        # 1. 持久化存储中的关键词
        if get_keywords_for_theme:
            try:
                stored = get_keywords_for_theme(theme)
                if stored:
                    # stored 应为 List[str]
                    return [str(x) for x in stored]
            except Exception:
                pass

        # 2. status 文件中已有的 keywords
        try:
            s = self.status.get("themes", {}).get(theme, {})
            if s and s.get("keywords"):
                v = s.get("keywords")
                # 如果是字符串，转为单元素列表；如果是列表，确保字符串化
                if isinstance(v, list):
                    return [str(x) for x in v]
                else:
                    return [str(v)]
        except Exception:
            pass

        # 3. 回退到根据主题生成的关键词
        return [self._theme_to_keywords(theme)]
    
    def _get_db_themes(self) -> Set[str]:
        """从所有数据库获取所有主题"""
        themes = set()
        
        # 遍历所有已注册的数据库引擎（包括 arxiv）
        for db_name, engine in self.engines_dict.items():
            try:
                with engine.connect() as conn:
                    # 先检查是否有 theme 列
                    try:
                        result = conn.execute(text(
                            "SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''"
                        ))
                        for row in result:
                            if row[0]:
                                themes.add(row[0])
                    except:
                        pass  # 该数据库可能没有 theme 列
            except Exception as e:
                print(f"[Scheduler] 读取 {db_name} 主题失败: {e}")
        
        return themes
    
    def _reset_today_stats(self):
        """重置今日统计"""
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
                "type": task_type,
                "count": count,
                "status": status,
                "year_range": year_range,
                "time": datetime.now().strftime("%H:%M:%S")
            }
            self.today_stats["tasks"].append(task_info)
            if status == "completed":
                self.today_stats["total_added"] += count
            self.today_stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_today_stats()
    
    def _update_task_stat_completed(self, theme: str, final_count: int, clear_current_task: bool = True):
        """更新任务统计为已完成状态，并设置最终数量"""
        with self.lock:
            self._reset_today_stats()
            # 找到该主题的 running 任务，更新为 completed
            for task in self.today_stats["tasks"]:
                if task["theme"] == theme and task["status"] == "running":
                    task["status"] = "completed"
                    task["count"] = final_count
                    break
            # 更新总计
            self.today_stats["total_added"] = sum(
                t["count"] for t in self.today_stats["tasks"] if t["status"] == "completed"
            )
            self.today_stats["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_today_stats()
            
            # 原子性地清除 current_task，避免中间状态
            if clear_current_task:
                self.current_task = None
    
    def get_today_stats(self) -> dict:
        """获取今日统计"""
        with self.lock:
            self._reset_today_stats()
            # 返回深拷贝避免并发修改问题
            return {
                "date": self.today_stats["date"],
                "tasks": [t.copy() for t in self.today_stats["tasks"]],
                "total_added": self.today_stats["total_added"],
                "last_update": self.today_stats["last_update"]
            }
    
    def get_status(self) -> dict:
        """获取调度器状态"""
        with self.lock:
            # 复制 current_task 以避免引用问题
            current_task_copy = None
            if self.current_task:
                current_task_copy = self.current_task.copy()
            
            return {
                "running": self.running,
                "current_task": current_task_copy,
                "themes_status": self.status.get("themes", {}),
                "last_daily_crawl": self.status.get("last_daily_crawl"),
                "last_daily_crawl_time": self.status.get("last_daily_crawl_time"),
                "next_daily_crawl": f"{self.daily_crawl_hour:02d}:{self.daily_crawl_minute:02d}",
                "today_stats": self._get_today_stats_locked(),
                "known_themes_count": len(self.known_themes)
            }
    
    def _get_today_stats_locked(self) -> dict:
        """获取今日统计（调用时必须已持有锁）"""
        self._reset_today_stats()
        # 返回深拷贝
        return {
            "date": self.today_stats["date"],
            "tasks": [t.copy() for t in self.today_stats["tasks"]],
            "total_added": self.today_stats["total_added"],
            "last_update": self.today_stats["last_update"]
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
        year_count = current_year - start_year + 1
        
        # 使用 with self.lock 更新 current_task
        with self.lock:
            self.current_task = {
                "theme": theme,
                "type": "history",
                "year_range": f"{start_year}-{current_year}",
                "status": "running",
                "progress": 0,
                "current_year": start_year,
                "total_added": 0
            }
        
        self._add_task_stat(theme, keywords, "history", 0, "running",
                           f"{start_year}-{current_year}")
        
        print(f"[Scheduler] 新主题历史爬取: '{theme}' ({start_year}-{current_year})")
        
        try:
            existing_titles = get_all_conference_titles(self.engines_dict)
            init_arxiv_db(self.arxiv_engine)
            
            for idx, year in enumerate(range(start_year, current_year + 1)):
                progress = int((idx + 1) / year_count * 100)
                
                # 线程安全更新 current_task
                with self.lock:
                    if self.current_task:
                        self.current_task["current_year"] = year
                        self.current_task["progress"] = progress
                        self.current_task["total_added"] = total_added
                
                print(f"[Scheduler] 爬取 {theme} - {year}年 ({progress}%)")
                
                try:
                    papers = search_arxiv_all(keywords, year)
                    if papers:
                        added, _, _ = save_papers_to_db(
                            papers, self.arxiv_engine,
                            existing_titles=existing_titles
                        )
                        total_added += added
                        print(f"[Scheduler] {theme} {year}年: 新增 {added} 篇 (累计: {total_added})")
                        
                        # 更新 current_task 中的累计数
                        with self.lock:
                            if self.current_task:
                                self.current_task["total_added"] = total_added
                except Exception as e:
                    print(f"[Scheduler] {theme} {year}年爬取失败: {e}")
                
                time.sleep(2)
            
            # 爬取完成后，从数据库同步 known_themes
            # 只有数据库中实际存在该主题时，才会被添加到 known_themes
            self._sync_known_themes_from_db()
            
            # 无论是否有新增论文，都在 status 中记录该主题的关键词与最后爬取日期，
            # 因为用户可能明确建立了该主题并提供了关键词，不应被历史爬取结果所覆盖。
            with self.lock:
                self.status["themes"][theme] = {
                    "history_done": True,
                    "last_crawl_date": datetime.now().strftime("%Y-%m-%d"),
                    "keywords": keywords,
                    "added": total_added
                }
                self.status["total_crawled"] = self.status.get("total_crawled", 0) + total_added
                self._save_status()

            if total_added > 0:
                print(f"[Scheduler] 主题 '{theme}' 历史爬取完成，共新增 {total_added} 篇")
            else:
                print(f"[Scheduler] 主题 '{theme}' 历史爬取完成，但没有找到任何论文（可能是输入错误），已保存主题与关键词")
            
            # 更新今日统计 - 完成时设置最终数据并清除 current_task（原子操作）
            self._update_task_stat_completed(theme, total_added, clear_current_task=True)
            
        except Exception as e:
            print(f"[Scheduler] 主题 '{theme}' 历史爬取失败: {e}")
            self._add_task_stat(theme, keywords, "history", 0, f"failed: {e}",
                               f"{start_year}-{current_year}")
            with self.lock:
                self.current_task = None
    
    def _crawl_theme_daily(self, theme: str, keywords: str, target_date: str = None):
        """爬取主题的每日增量"""
        from services.arxiv_service import (
            fetch_arxiv_batch, save_papers_to_db, init_arxiv_db,
            get_all_conference_titles, parse_keywords
        )
        
        if target_date is None:
            target_date = datetime.now().strftime("%Y-%m-%d")
        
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
            
            search_terms = parse_keywords(keywords)
            date_formatted = target_date.replace('-', '')
            query = f"({search_terms})+AND+submittedDate:[{date_formatted}0000+TO+{date_formatted}2359]"
            
            papers, total = fetch_arxiv_batch(query, 0, 500)
            
            added = 0
            if papers:
                added, _, _ = save_papers_to_db(
                    papers, self.arxiv_engine,
                    existing_titles=existing_titles
                )
            
            with self.lock:
                if theme in self.status["themes"]:
                    self.status["themes"][theme]["last_crawl_date"] = target_date
                self._save_status()
            
            # 更新任务统计并清除 current_task（原子操作）
            self._update_task_stat_completed(theme, added, clear_current_task=True)
            print(f"[Scheduler] '{theme}' {target_date}: 找到 {len(papers) if papers else 0} 篇，新增 {added} 篇")
            
        except Exception as e:
            print(f"[Scheduler] '{theme}' 每日爬取失败: {e}")
            self._add_task_stat(theme, keywords, "daily", 0, f"failed: {e}", target_date)
            with self.lock:
                self.current_task = None
    
    def _check_new_themes(self):
        """检查是否有新主题，有则触发历史爬取（异步）"""
        db_themes = self._get_db_themes()
        new_themes = db_themes - self.known_themes
        
        for theme in new_themes:
            if not self.running:
                break
            
            keywords = self._get_effective_keywords(theme)
            print(f"[Scheduler] 发现新主题: {theme} (关键词: {keywords})")
            
            # 异步触发历史爬取，不阻塞调度器
            crawl_thread = threading.Thread(
                target=self._crawl_theme_history,
                args=(theme, keywords),
                daemon=True
            )
            crawl_thread.start()
            
            # 更新已知主题列表
            self.known_themes.add(theme)
    
    def _do_daily_crawl(self):
        """执行每日定时爬取"""
        today = datetime.now().strftime("%Y-%m-%d")
        
        # 检查今天是否已经按照当前调度时间爬取过
        scheduled = None
        try:
            scheduled = self.status.get("daily_crawl_time")
        except Exception:
            scheduled = None

        last_run_ts = self.status.get("last_daily_crawl_time")
        if last_run_ts and scheduled:
            try:
                # last_run_ts 格式: "YYYY-MM-DD HH:MM:SS"，比较日期和时:分
                parts = last_run_ts.split()
                if len(parts) >= 2:
                    last_date = parts[0]
                    last_time = parts[1]
                    last_hm = ":".join(last_time.split(":")[:2])
                    if last_date == today and last_hm == str(scheduled):
                        # 已在今天按该调度时间执行过，跳过
                        return
            except Exception:
                pass
        else:
            # 如果没有 last_run 或没有 scheduled 字段，保留原有基于 last_daily_crawl 的逻辑
            if self.status.get("last_daily_crawl") == today:
                return
        
        print(f"[Scheduler] 开始每日定时爬取 ({today})")
        
        # 爬取所有已知主题的今日增量
        for theme in list(self.known_themes):
            if not self.running:
                break
            
            theme_status = self.status.get("themes", {}).get(theme, {})
            if not theme_status.get("history_done"):
                continue
            
            keywords = self._get_effective_keywords(theme)
            
            # 补漏：检查缺失日期
            last_crawl = theme_status.get("last_crawl_date")
            if last_crawl and last_crawl != today:
                try:
                    last_date = datetime.strptime(last_crawl, "%Y-%m-%d")
                    current = last_date + timedelta(days=1)
                    while current.strftime("%Y-%m-%d") < today:
                        if not self.running:
                            break
                        missing_date = current.strftime("%Y-%m-%d")
                        print(f"[Scheduler] 补漏: {theme} - {missing_date}")
                        self._crawl_theme_daily(theme, keywords, missing_date)
                        current += timedelta(days=1)
                        time.sleep(3)
                except:
                    pass
            
            # 今日爬取
            self._crawl_theme_daily(theme, keywords, today)
            time.sleep(3)
        
        # 更新状态
        with self.lock:
            self.status["last_daily_crawl"] = today
            self.status["last_daily_crawl_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._save_status()
        
        print(f"[Scheduler] 每日定时爬取完成")
    
    def _is_crawl_time(self) -> bool:
        """检查是否到达定时爬取时间"""
        now = datetime.now()
        # 优先使用 status 中配置的 daily_crawl_time（格式 "HH:MM"）
        try:
            configured = self.status.get("daily_crawl_time")
            if configured:
                parts = str(configured).split(":")
                if len(parts) == 2:
                    h = int(parts[0])
                    m = int(parts[1])
                    return now.hour == h and now.minute == m
        except Exception:
            pass

        return now.hour == self.daily_crawl_hour and now.minute == self.daily_crawl_minute

    def get_schedule(self):
        """返回当前的每日抓取时间字符串 'HH:MM'，优先返回 status 配置"""
        try:
            configured = self.status.get("daily_crawl_time")
            if configured:
                return str(configured)
        except Exception:
            pass
        return f"{self.daily_crawl_hour:02d}:{self.daily_crawl_minute:02d}"

    def set_schedule(self, hour: int, minute: int):
        """设置每日抓取时间并持久化到 status"""
        try:
            hh = int(hour)
            mm = int(minute)
            if hh < 0 or hh > 23 or mm < 0 or mm > 59:
                return False
            with self.lock:
                # 更新实例变量
                self.daily_crawl_hour = hh
                self.daily_crawl_minute = mm
                # 保存到status文件
                self.status["daily_crawl_time"] = f"{hh:02d}:{mm:02d}"
                self._save_status()
            print(f"[Scheduler] 设置每日抓取时间为: {hh:02d}:{mm:02d}")
            return True
        except Exception:
            return False
    
    def _scheduler_loop(self):
        """调度器主循环"""
        print("[Scheduler] 调度器启动（仅监控模式，不自动爬取历史）")
        
        last_check_minute = -1
        
        while self.running:
            try:
                now = datetime.now()
                current_minute = now.hour * 60 + now.minute
                
                # 每分钟只检查一次
                if current_minute != last_check_minute:
                    last_check_minute = current_minute
                    
                    # 1. 检查新主题（每5分钟）
                    if now.minute % 5 == 0:
                        self._check_new_themes()
                    
                    # 2. 检查是否到达定时爬取时间
                    if self._is_crawl_time():
                        self._do_daily_crawl()
                
            except Exception as e:
                print(f"[Scheduler] 调度器错误: {e}")
            
            # 每30秒检查一次
            for _ in range(3):
                if not self.running:
                    break
                time.sleep(10)
        
        print("[Scheduler] 调度器停止")
    
    def start(self):
        """启动调度器"""
        if self.running:
            return
        
        self.running = True
        self.scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self.scheduler_thread.start()
        print("[Scheduler] 调度器已启动")
        
        # 启动时立即检查新主题（在独立线程中，不阻塞）
        threading.Thread(target=self._check_new_themes, daemon=True).start()
        print("[Scheduler] 已触发新主题检查")
    
    def stop(self):
        """停止调度器"""
        self.running = False
        if self.scheduler_thread:
            self.scheduler_thread.join(timeout=5)
        print("[Scheduler] 调度器已停止")
    
    def mark_themes_as_done(self, themes: List[str]):
        """
        将指定主题标记为已完成历史爬取（用于初始化现有主题）
        注意：只标记数据库中实际存在的主题
        """
        db_themes = self._get_db_themes()
        db_themes_lower = {t.lower() for t in db_themes}
        
        valid_themes = []
        with self.lock:
            for theme in themes:
                # 只标记数据库中实际存在的主题
                if theme.lower() in db_themes_lower:
                    keywords = self._get_effective_keywords(theme)
                    self.status["themes"][theme] = {
                        "history_done": True,
                        "last_crawl_date": datetime.now().strftime("%Y-%m-%d"),
                        "keywords": keywords
                    }
                    valid_themes.append(theme)
                else:
                    print(f"[Scheduler] 跳过不存在于数据库的主题: {theme}")
            self._save_status()
        
        # 重新从数据库同步 known_themes
        self._sync_known_themes_from_db()
        print(f"[Scheduler] 已标记 {len(valid_themes)} 个主题为已完成")
        print(f"[Scheduler] known_themes 当前内容: {self.known_themes}")
    
    def trigger_history_crawl(self, theme: str):
        """手动触发某主题的历史爬取"""
        keywords = self._get_effective_keywords(theme)
        # 注意：不在这里添加到 known_themes
        # 只有当爬取完成且数据库中确实存在该主题时，才会被添加
        threading.Thread(
            target=self._crawl_theme_history,
            args=(theme, keywords),
            daemon=True
        ).start()
        return True
    
    def is_new_theme(self, theme: str) -> bool:
        """
        检查主题是否是新的（未进行过历史爬取）
        
        Args:
            theme: 主题名称
            
        Returns:
            True 如果是新主题，False 如果已存在
        """
        if not theme or not theme.strip():
            return False
        
        theme_normalized = theme.strip()
            
        with self.lock:
            # 检查是否在已知主题集合中（大小写不敏感）
            known_themes_lower = {t.lower() for t in self.known_themes}
            if theme_normalized.lower() in known_themes_lower:
                print(f"[Scheduler] 主题 '{theme}' 已在 known_themes 中")
                return False
            
            # 检查是否在 status 中已标记为完成（大小写不敏感）
            status_themes = self.status.get("themes", {})
            for existing_theme, info in status_themes.items():
                if existing_theme.lower() == theme_normalized.lower() and info.get("history_done"):
                    print(f"[Scheduler] 主题 '{theme}' 已在 status 中标记为完成")
                    return False
        
        # 检查是否在数据库中已存在（使用 _get_db_themes）
        db_themes = self._get_db_themes()
        db_themes_lower = {t.lower() for t in db_themes}
        if theme_normalized.lower() in db_themes_lower:
            # 主题已在数据库中存在，这不是新主题
            # 同步更新 known_themes（因为数据库是真实来源）
            print(f"[Scheduler] 主题 '{theme}' 已在数据库中存在")
            self._sync_known_themes_from_db()
            return False
            
        print(f"[Scheduler] 主题 '{theme}' 是新主题（数据库中不存在）")
        return True
    
    def trigger_if_new_theme(self, theme: str) -> bool:
        """
        检查主题是否是新的，如果是则触发历史爬取
        
        Args:
            theme: 主题名称
            
        Returns:
            True 如果是新主题并已触发爬取，False 如果已存在
        """
        if not self.is_new_theme(theme):
            return False
        
        # 是新主题，触发历史爬取
        print(f"[Scheduler] 检测到新主题: {theme}，触发历史爬取")
        self.trigger_history_crawl(theme)
        return True
    
    def trigger_daily_crawl(self):
        """手动触发每日爬取"""
        # 重置 last_daily_crawl 以允许重新爬取
        with self.lock:
            self.status["last_daily_crawl"] = None
            self._save_status()
        threading.Thread(target=self._do_daily_crawl, daemon=True).start()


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
