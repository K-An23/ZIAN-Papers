#!/usr/bin/env python3
"""
ICLR 2019-2023 已接收论文 → SQLite
只保存，不过滤、不下载
"""
import openreview
from tqdm import tqdm
from sqlalchemy import create_engine, Column, String, Integer, Text
from sqlalchemy.orm import declarative_base, sessionmaker

DB_NAME = "acl"
# -----------------------------------------------建立数据库连接-----------------------------------------------
# 1. 换成你的绝对路径，避免连错库
DB_PATH = rf"D:\Workspace\self_tools\ZIAN_papers\db\{DB_NAME}.db"   # ← 改这里
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False, future=True)

Base = declarative_base()

# # 2. 模型定义
class Paper(Base):
    __tablename__ = 'papers'
    id        = Column(String(64), primary_key=True)
    title     = Column(Text)
    authors   = Column(Text)
    abstract  = Column(Text)
    TLDR      = Column(Text)
    primary_area = Column(Text)
    keywords  = Column(Text)
    pdf_url   = Column(String(512))
    year      = Column(Integer, index=True)


# 3. 一次性建表（重复运行不会炸）
Base.metadata.create_all(engine)

# 4. 会话工厂（抓取脚本复用）
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

# 5. 依赖注入（FastAPI/Flask 可复用）
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# -----------------------------------------------爬取论文-----------------------------------------------

def fetch_accepted(year: int):
    """返回该年已接收原始 note"""
    import json
    with open(f"D:\\Workspace\\self_tools\\ZIAN_papers\\cache\\{DB_NAME}_fetch\\{DB_NAME}{year}_papers.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    return data

def save_year(year: int):
    session = SessionLocal()
    notes = fetch_accepted(year)
    for n in tqdm(notes, desc=f"{DB_NAME.upper()} {year}"):
        session.merge(Paper(
            id       = n["paper_id"],
            title    = n["title"],
            authors  = n["authors"],
            abstract = n["abstract"],
            TLDR     = n.get("TLDR", "") or n.get("TL;DR", ""),
            primary_area = n.get("primary_area", ""),
            keywords  = ", ".join(n.get("keywords", [])),
            pdf_url  = n["pdf_url"],
            year     = year
        ))
    session.commit()
    session.close()

if __name__ == '__main__':
    for y in range(2020, 2026):   # 2020-2025
        save_year(y)
    # for y in range(2019, 2026):
    #     notes = fetch_accepted(y)
    #     print(f"ICLR {y}: {len(notes)} accepted papers")