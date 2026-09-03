"""检查数据库 theme 字段数据情况"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))

from app.core.database import db_manager
from sqlalchemy import text
import logging
logging.disable(logging.WARNING)

db_manager.initialize()
print(f"engines: {list(db_manager.engines.keys())}")

for name, engine in db_manager.engines.items():
    try:
        with engine.connect() as conn:
            total = conn.execute(text("SELECT COUNT(*) FROM papers")).scalar()
            with_theme = conn.execute(text("SELECT COUNT(*) FROM papers WHERE theme IS NOT NULL AND theme != ''")).scalar()
            multi = conn.execute(text("SELECT COUNT(*) FROM papers WHERE theme LIKE '%|%' OR theme LIKE '%;%' OR theme LIKE '%,%'")).scalar()
            sample = conn.execute(text("SELECT theme FROM papers WHERE theme IS NOT NULL AND theme != '' LIMIT 10")).fetchall()
            print(f"[{name}] total={total}, with_theme={with_theme}, multi={multi}")
            for s in sample:
                print(f"  theme: {s[0][:120]}")
    except Exception as e:
        print(f"[{name}] ERROR: {e}")

print("DONE")
