"""
为现有主题爬取历史数据 (2020-2025)
"""
import sys
import os
sys.path.insert(0, 'd:/Workspace/self_tools/ZIAN_papers/api')

from services.arxiv_service import (
    search_arxiv_all, save_papers_to_db, init_arxiv_db,
    get_all_conference_titles, parse_keywords
)
from db import engines, DB_CONFIG
from sqlalchemy import create_engine
import re
import time

# 确保 arxiv 数据库引擎存在
if "arxiv" not in engines:
    arxiv_path = DB_CONFIG.get("arxiv")
    if arxiv_path:
        engines["arxiv"] = create_engine(f"sqlite:///{arxiv_path}", future=True)

arxiv_engine = engines.get("arxiv")
if not arxiv_engine:
    print("错误: arxiv 数据库未配置")
    sys.exit(1)

# 初始化数据库
init_arxiv_db(arxiv_engine)

# 获取会议论文标题用于去重
print("正在加载会议论文标题用于去重...")
existing_titles = get_all_conference_titles(engines)
print(f"已加载 {len(existing_titles)} 个会议论文标题")

# 现有主题
themes = [
    "VLM Adversarial",
    "VLM Agent Jailbreak", 
    "Defense: VLM Adv",
    "VLM jailbreak"
]

def theme_to_keywords(theme):
    """主题转关键词"""
    cleaned = re.sub(r'[^\w\s]', '', theme)
    words = cleaned.split()
    return ";".join(words)

# 爬取每个主题
for theme in themes:
    keywords = theme_to_keywords(theme)
    print(f"\n{'='*60}")
    print(f"主题: {theme}")
    print(f"关键词: {keywords}")
    print('='*60)
    
    total_added = 0
    
    for year in range(2020, 2026):
        print(f"\n正在爬取 {year} 年...")
        try:
            papers = search_arxiv_all(keywords, year)
            if papers:
                added, skipped_arxiv, skipped_conf = save_papers_to_db(
                    papers, arxiv_engine,
                    existing_titles=existing_titles
                )
                total_added += added
                print(f"  {year}年: 找到 {len(papers)} 篇，新增 {added} 篇，arXiv跳过 {skipped_arxiv}，会议跳过 {skipped_conf}")
            else:
                print(f"  {year}年: 未找到论文")
        except Exception as e:
            print(f"  {year}年: 爬取失败 - {e}")
        
        # 年份之间暂停
        time.sleep(2)
    
    print(f"\n主题 '{theme}' 完成，共新增 {total_added} 篇论文")
    time.sleep(3)

print("\n\n" + "="*60)
print("所有主题爬取完成！")
print("="*60)
