"""
ArXiv 批量爬虫服务 - 整合按周分批和断点续爬功能
支持按分类批量爬取全年数据
"""
import asyncio
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text

from app.config import BASE_DIR
from app.core.database import db_manager
from app.logging_config import get_logger

logger = get_logger(__name__)

# 进度文件保存路径
CRAWL_PROGRESS_DIR = BASE_DIR / "cache" / "crawl_progress"
CRAWL_PROGRESS_DIR.mkdir(parents=True, exist_ok=True)

# ArXiv 分类配置
CATEGORIES = ["cs.LG", "cs.CV", "cs.AI", "cs.NE", "eess.IV"]

# 配置
BATCH_SIZE = 500  # 每批次获取数量
REQUEST_DELAY = 5  # 请求间隔（秒）
MAX_RETRIES = 5  # 最大重试次数
MAX_RESULTS_PER_QUERY = 3000  # ArXiv API 上限


class ArxivCrawlerService:
    """
    ArXiv 批量爬虫服务

    特性：
    - 按周分批查询（规避 3000 条上限）
    - 断点续爬（进度保存到文件）
    - 多分类支持
    - 自动重试和限速处理
    """

    def __init__(self):
        self.ns = {
            "atom": "http://www.w3.org/2005/Atom",
            "arxiv": "http://arxiv.org/schemas/atom",
            "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
        }
        self.base_url = "https://export.arxiv.org/api/query"

    def _get_weekly_ranges(self, year: int) -> List[Tuple[str, str]]:
        """
        将一年按周切分，返回 [(date_from_str, date_to_str), ...]
        格式: YYYYMMDD
        """
        ranges = []
        start = date(year, 1, 1)
        end = date(year, 12, 31)
        cur = start

        while cur <= end:
            week_end = min(cur + timedelta(days=6), end)
            ranges.append((
                cur.strftime("%Y%m%d"),
                week_end.strftime("%Y%m%d"),
            ))
            cur = week_end + timedelta(days=1)

        return ranges

    def _load_progress(self, year: int) -> Dict:
        """加载爬取进度"""
        progress_file = CRAWL_PROGRESS_DIR / f"crawl_progress_{year}.json"
        if progress_file.exists():
            try:
                with open(progress_file, "r") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to load progress: {e}")
        return {}

    def _save_progress(self, year: int, progress: Dict) -> None:
        """保存爬取进度"""
        progress_file = CRAWL_PROGRESS_DIR / f"crawl_progress_{year}.json"
        try:
            with open(progress_file, "w") as f:
                json.dump(progress, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save progress: {e}")

    def _parse_feed(self, xml_text: str) -> Tuple[int, List[Dict]]:
        """解析 ArXiv API 返回的 Atom XML"""
        root = ET.fromstring(xml_text)

        total_el = root.find("opensearch:totalResults", self.ns)
        total = int(total_el.text) if total_el is not None else 0

        papers = []
        for entry in root.findall("atom:entry", self.ns):
            try:
                paper = self._parse_entry(entry)
                if paper:
                    papers.append(paper)
            except Exception as e:
                logger.warning(f"Failed to parse entry: {e}")

        return total, papers

    def _parse_entry(self, entry: ET.Element) -> Optional[Dict]:
        """解析单个条目"""
        raw_id = entry.findtext("atom:id", default="", namespaces=self.ns)
        arxiv_id = raw_id.split("/abs/")[-1].strip()

        # 去掉版本号 v1, v2 等
        if arxiv_id and "v" in arxiv_id:
            parts = arxiv_id.rsplit("v", 1)
            if len(parts) == 2 and parts[1].isdigit():
                arxiv_id = parts[0]

        title = entry.findtext("atom:title", default="", namespaces=self.ns)
        title = " ".join(title.split())

        abstract = entry.findtext("atom:summary", default="", namespaces=self.ns)
        abstract = " ".join(abstract.split())

        authors = [
            a.findtext("atom:name", default="", namespaces=self.ns)
            for a in entry.findall("atom:author", self.ns)
        ]

        published = entry.findtext("atom:published", default="", namespaces=self.ns)
        updated = entry.findtext("atom:updated", default="", namespaces=self.ns)

        # 分类
        primary_cat = ""
        all_cats = []
        for cat_el in entry.findall("atom:category", self.ns):
            term = cat_el.get("term", "")
            if term:
                all_cats.append(term)
            if not primary_cat and term:
                primary_cat = term

        # 链接
        pdf_url = ""
        abs_url = ""
        for link in entry.findall("atom:link", self.ns):
            rel = link.get("rel", "")
            title_ = link.get("title", "")
            href = link.get("href", "")
            if title_ == "pdf":
                pdf_url = href
            elif rel == "alternate":
                abs_url = href

        doi = entry.findtext("arxiv:doi", default="", namespaces=self.ns) or ""
        journal_ref = entry.findtext("arxiv:journal_ref", default="", namespaces=self.ns) or ""
        comment = entry.findtext("arxiv:comment", default="", namespaces=self.ns) or ""

        return {
            "arxiv_id": arxiv_id,
            "title": title,
            "authors": json.dumps(authors, ensure_ascii=False),
            "abstract": abstract,
            "primary_cat": primary_cat,
            "all_categories": json.dumps(all_cats, ensure_ascii=False),
            "submitted_date": published[:10] if published else "",
            "updated_date": updated[:10] if updated else "",
            "pdf_url": pdf_url,
            "abs_url": abs_url,
            "doi": doi,
            "journal_ref": journal_ref,
            "comment": comment,
        }

    async def _fetch_batch(
        self,
        category: str,
        date_from: str,
        date_to: str,
        start: int,
        max_results: int,
    ) -> Tuple[int, List[Dict]]:
        """
        获取一批论文
        返回: (总数, 论文列表)
        """
        url = (
            f"{self.base_url}"
            f"?search_query=cat:{category}+AND+submittedDate:[{date_from}0000+TO+{date_to}2359]"
            f"&start={start}&max_results={max_results}"
            f"&sortBy=submittedDate&sortOrder=ascending"
        )

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                loop = asyncio.get_event_loop()
                data = await loop.run_in_executor(None, self._sync_fetch, url)
                return self._parse_feed(data.decode('utf-8'))

            except urllib.error.HTTPError as e:
                if e.code == 429:
                    wait = 60 * attempt
                    logger.warning(f"[429] Rate limited, waiting {wait}s...")
                    await asyncio.sleep(wait)
                else:
                    logger.warning(f"[HTTP {e.code}] Retry {attempt}/{MAX_RETRIES}...")
                    await asyncio.sleep(15 * attempt)
            except Exception as e:
                logger.warning(f"[Error] {e}, retry {attempt}/{MAX_RETRIES}...")
                await asyncio.sleep(15 * attempt)

        raise RuntimeError(f"Failed after {MAX_RETRIES} attempts")

    def _sync_fetch(self, url: str) -> bytes:
        """同步获取数据"""
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ZIAN-Papers-Crawler/2.0 (Academic Research)"},
        )
        with urllib.request.urlopen(req, context=ctx, timeout=120) as response:
            return response.read()

    async def _crawl_week(
        self,
        category: str,
        date_from: str,
        date_to: str,
        year: int,
        progress: Dict,
    ) -> int:
        """
        爬取单个分类的单个周
        返回: 新增论文数量
        """
        week_key = f"{category}_{date_from}_{date_to}"

        if progress.get(week_key + "_done"):
            return 0  # 已完成，跳过

        start = progress.get(week_key, 0)
        total_inserted = 0

        try:
            # 获取第一批次
            total, papers = await self._fetch_batch(
                category, date_from, date_to, start, BATCH_SIZE
            )

            if total == 0:
                progress[week_key + "_done"] = True
                self._save_progress(year, progress)
                return 0

            if total >= MAX_RESULTS_PER_QUERY:
                logger.warning(
                    f"[{category}] {date_from}-{date_to} exceeds 3000 limit ({total} papers)"
                )

            # 插入论文
            inserted = await self._insert_papers(papers)
            await self._log_crawl(category, week_key, start, len(papers), total)

            start += len(papers)
            progress[week_key] = start
            self._save_progress(year, progress)
            total_inserted += inserted

            # 继续获取剩余批次
            while start < total and start < MAX_RESULTS_PER_QUERY:
                await asyncio.sleep(REQUEST_DELAY)

                batch_total, papers = await self._fetch_batch(
                    category, date_from, date_to, start, BATCH_SIZE
                )

                if not papers:
                    break

                inserted = await self._insert_papers(papers)
                await self._log_crawl(category, week_key, start, len(papers), batch_total)

                start += len(papers)
                progress[week_key] = start
                self._save_progress(year, progress)
                total_inserted += inserted

            progress[week_key + "_done"] = True
            self._save_progress(year, progress)

        except Exception as e:
            logger.error(f"Failed to crawl {category} {date_from}-{date_to}: {e}")
            raise

        return total_inserted

    def _insert_papers_sync(self, papers: List[Dict]) -> int:
        """插入论文到数据库（同步实现，供线程池调用）"""
        engine = db_manager.get_engine("arxiv")
        if not engine:
            raise Exception("ArXiv database not configured")

        inserted = 0

        with engine.connect() as conn:
            for paper in papers:
                try:
                    conn.execute(
                        text("""
                            INSERT OR IGNORE INTO papers
                                (id, title, authors, abstract, pdf_url, year, published_date,
                                 theme, summary, keywords, conference)
                            VALUES
                                (:arxiv_id, :title, :authors, :abstract, :pdf_url,
                                 :year, :submitted_date, '', '', :primary_cat, 'arxiv')
                        """),
                        {
                            **paper,
                            "year": int(paper["submitted_date"][:4]) if paper["submitted_date"] else None,
                        },
                    )
                    if conn.execute(text("SELECT changes()")).fetchone()[0] > 0:
                        inserted += 1
                except Exception as e:
                    logger.warning(f"Failed to insert paper {paper.get('arxiv_id')}: {e}")

            conn.commit()

        return inserted

    async def _insert_papers(self, papers: List[Dict]) -> int:
        """插入论文到数据库。

        该方法虽运行在后台爬取任务中而非直接的 HTTP 请求路径上，但爬取
        任务与 FastAPI 共用同一事件循环（通过 asyncio.create_task 调度），
        批量插入耗时较长时仍会阻塞其他并发请求，因此放到线程池执行。
        """
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._insert_papers_sync, papers)

    def _log_crawl_sync(
        self, category: str, week_key: str, offset: int, fetched: int, total: int
    ) -> None:
        """记录爬取日志（同步实现，供线程池调用）"""
        engine = db_manager.get_engine("arxiv")
        if not engine:
            return

        try:
            with engine.connect() as conn:
                conn.execute(
                    text("""
                        INSERT INTO crawl_log (category, week_key, offset, fetched, total)
                        VALUES (:category, :week_key, :offset, :fetched, :total)
                    """),
                    {
                        "category": category,
                        "week_key": week_key,
                        "offset": offset,
                        "fetched": fetched,
                        "total": total,
                    },
                )
                conn.commit()
        except Exception as e:
            logger.warning(f"Failed to log crawl: {e}")

    async def _log_crawl(
        self, category: str, week_key: str, offset: int, fetched: int, total: int
    ) -> None:
        """记录爬取日志（放线程池执行，避免阻塞事件循环）"""
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None, self._log_crawl_sync, category, week_key, offset, fetched, total
        )

    async def crawl_category(
        self,
        category: str,
        year: int,
        progress: Dict,
        dry_run: bool = False,
    ) -> int:
        """
        爬取单个分类（全年）
        返回: 新增论文总数
        """
        logger.info(f"[{category}] Starting crawl for year {year}")

        weekly_ranges = self._get_weekly_ranges(year)
        total_new = 0

        for i, (date_from, date_to) in enumerate(weekly_ranges):
            week_key = f"{category}_{date_from}_{date_to}"

            if progress.get(week_key + "_done"):
                continue  # 跳过已完成的周

            try:
                new = await self._crawl_week(category, date_from, date_to, year, progress)
                total_new += new

                if new > 0:
                    logger.info(
                        f"[{category}] Week {i+1}/{len(weekly_ranges)} "
                        f"({date_from}-{date_to}): +{new} papers"
                    )

                await asyncio.sleep(REQUEST_DELAY)

            except KeyboardInterrupt:
                raise
            except Exception as e:
                logger.error(f"[{category}] Failed to crawl {date_from}-{date_to}: {e}")
                continue

            if dry_run and i >= 1:  # dry_run 只爬前 2 周
                logger.info(f"[{category}] Dry run mode, stopping after 2 weeks")
                break

        logger.info(f"[{category}] Completed, total new papers: {total_new}")
        return total_new

    async def crawl_year(
        self,
        year: int = 2026,
        categories: Optional[List[str]] = None,
        dry_run: bool = False,
        reset: bool = False,
    ) -> Dict[str, int]:
        """
        爬取指定年份的所有分类

        Args:
            year: 年份
            categories: 分类列表（默认使用所有分类）
            dry_run: 试运行模式（只爬少量数据）
            reset: 是否重置进度

        Returns:
            每个分类的新增数量
        """
        if categories is None:
            categories = CATEGORIES

        # 初始化数据库表
        self._init_crawl_tables()

        # 加载或重置进度
        if reset:
            progress = {}
            logger.info("Progress reset")
        else:
            progress = self._load_progress(year)
            logger.info(f"Loaded progress: {len(progress)} entries")

        results = {}

        logger.info(f"Starting crawl for year {year}")
        logger.info(f"Categories: {', '.join(categories)}")
        logger.info(f"Dry run: {dry_run}")

        for category in categories:
            try:
                count = await self.crawl_category(category, year, progress, dry_run)
                results[category] = count
            except KeyboardInterrupt:
                logger.info("Interrupted, progress saved")
                break
            except Exception as e:
                logger.error(f"Failed to crawl {category}: {e}")
                results[category] = 0

        # 保存最终进度
        self._save_progress(year, progress)

        # 打印统计
        await self._print_stats()

        return results

    def _init_crawl_tables(self) -> None:
        """初始化爬取相关表"""
        engine = db_manager.get_engine("arxiv")
        if not engine:
            raise Exception("ArXiv database not configured")

        with engine.connect() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS crawl_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT,
                    week_key TEXT,
                    offset INTEGER,
                    fetched INTEGER,
                    total INTEGER,
                    ts TEXT DEFAULT (datetime('now'))
                )
            """))
            conn.commit()

    async def _print_stats(self) -> None:
        """打印统计信息"""
        engine = db_manager.get_engine("arxiv")
        if not engine:
            return

        with engine.connect() as conn:
            total = conn.execute(text("SELECT COUNT(*) FROM papers")).fetchone()[0]
            logger.info(f"Total papers in database: {total:,}")

            logger.info("By primary category:")
            for row in conn.execute(text("""
                SELECT keywords, COUNT(*) as cnt FROM papers
                WHERE keywords IS NOT NULL AND keywords != ''
                GROUP BY keywords ORDER BY cnt DESC
            """)):
                logger.info(f"  {row[0]:<15} {row[1]:>8,} papers")

            logger.info("By year:")
            for row in conn.execute(text("""
                SELECT year, COUNT(*) as cnt FROM papers
                WHERE year IS NOT NULL
                GROUP BY year ORDER BY year DESC
            """)):
                logger.info(f"  {row[0]}: {row[1]:,} papers")


# 服务单例
_crawler_service: Optional[ArxivCrawlerService] = None


def get_crawler_service() -> ArxivCrawlerService:
    """获取爬虫服务实例"""
    global _crawler_service
    if _crawler_service is None:
        _crawler_service = ArxivCrawlerService()
    return _crawler_service
