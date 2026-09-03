#!/usr/bin/env python3
"""
爬取 2025-2026 年 ArXiv AI 相关论文（cs.LG / cs.CV / cs.AI / cs.NE / eess.IV），
按周分批查询 + 断点续爬，写入 arxiv.db。

用法:
    python crawl_2025_2026.py                # 爬取 2025 + 2026
    python crawl_2025_2026.py --year 2025    # 只爬 2025
    python crawl_2025_2026.py --dry-run      # 每个分类只爬 2 周（连通性验证）
"""
import argparse
import asyncio
import sys
from pathlib import Path

# 添加 backend 到路径（本文件位于 backend/scripts/tasks/，需向上追溯两层）
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.logging_config import setup_logging, get_logger

setup_logging()
logger = get_logger(__name__)

CATEGORIES = ["cs.LG", "cs.CV", "cs.AI", "cs.NE", "eess.IV"]


async def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl arXiv AI papers 2025-2026")
    parser.add_argument("--year", type=int, default=None, help="Only crawl this year (2025 or 2026)")
    parser.add_argument("--dry-run", action="store_true", help="Crawl only 2 weeks per category")
    parser.add_argument("--reset", action="store_true", help="Reset progress and start from scratch")
    args = parser.parse_args()

    from app.core.database import db_manager, init_arxiv_database
    db_manager.initialize()
    arxiv_engine = db_manager.get_engine("arxiv")
    if arxiv_engine:
        init_arxiv_database(arxiv_engine)

    # 允许通过环境变量调整请求间隔（秒），遇到 429 限流时调大更稳妥。
    import os
    import app.services.arxiv_crawler_service as crawler_module
    delay = float(os.environ.get("CRAWL_REQUEST_DELAY", "5"))
    crawler_module.REQUEST_DELAY = max(3.0, delay)
    logger.info(f"Request delay set to {crawler_module.REQUEST_DELAY}s (CRAWL_REQUEST_DELAY={delay})")

    from app.services.arxiv_crawler_service import get_crawler_service
    crawler = get_crawler_service()

    years = [args.year] if args.year else [2025, 2026]
    logger.info(f"Years to crawl: {years}, categories: {CATEGORIES}")
    logger.info(f"Dry run: {args.dry_run}, reset: {args.reset}")

    grand_total = 0
    for year in years:
        logger.info("=" * 60)
        logger.info(f"Starting crawl for year {year}")
        logger.info("=" * 60)
        results = await crawler.crawl_year(
            year=year,
            categories=CATEGORIES,
            dry_run=args.dry_run,
            reset=args.reset,
        )
        total = 0
        for category, count in results.items():
            logger.info(f"{category:<15} {count:>8,} new papers")
            total += count
        logger.info(f"{'YEAR TOTAL':<15} {total:>8,} new papers")
        grand_total += total

    logger.info("=" * 60)
    logger.info(f"ALL DONE. Grand total new papers: {grand_total:,}")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\nInterrupted by user. Progress has been saved.")
        sys.exit(0)
