"""检查 arxiv 数据库中实际有哪些年份的论文"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))

import logging
logging.disable(logging.WARNING)

from app.core.database import db_manager
from sqlalchemy import text

db_manager.initialize()

for name, engine in db_manager.engines.items():
    try:
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT year, COUNT(*) as cnt FROM papers "
                "WHERE year IS NOT NULL GROUP BY year ORDER BY year DESC LIMIT 20"
            )).fetchall()
            print(f"[{name}] year distribution (top 20):")
            for row in rows:
                print(f"  {row[0]}: {row[1]} papers")
    except Exception as e:
        print(f"[{name}] ERROR: {e}")

print("DONE")
