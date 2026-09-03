#!/usr/bin/env python3
"""
爬取2026年ArXiv论文数据
"""
import asyncio
import sys
from pathlib import Path

# 添加 backend 到路径（本文件位于 backend/scripts/tasks/，需向上追溯两层）
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services.arxiv_crawler_service import get_crawler_service
from app.logging_config import setup_logging, get_logger

# 设置日志
setup_logging()
logger = get_logger(__name__)


async def main():
    """主函数"""
    # 先初始化数据库
    from app.core.database import db_manager, init_arxiv_database
    db_manager.initialize()
    arxiv_engine = db_manager.get_engine("arxiv")
    if arxiv_engine:
        init_arxiv_database(arxiv_engine)

    crawler = get_crawler_service()

    # 检查参数
    dry_run = "--dry-run" in sys.argv
    reset = "--reset" in sys.argv

    if dry_run:
        logger.info("Running in DRY RUN mode (will only crawl 2 weeks per category)")

    if reset:
        logger.info("Reset mode: will clear progress and start from scratch")

    # 开始爬取2026年数据
    results = await crawler.crawl_year(
        year=2026,
        categories=["cs.LG", "cs.CV", "cs.AI", "cs.NE", "eess.IV"],
        dry_run=dry_run,
        reset=reset,
    )

    # 打印结果
    logger.info("=" * 60)
    logger.info("Crawl completed!")
    logger.info("=" * 60)
    total = 0
    for category, count in results.items():
        logger.info(f"{category:<15} {count:>8,} new papers")
        total += count
    logger.info("-" * 60)
    logger.info(f"{'TOTAL':<15} {total:>8,} new papers")
    logger.info("=" * 60)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\nInterrupted by user. Progress has been saved.")
        sys.exit(0)
