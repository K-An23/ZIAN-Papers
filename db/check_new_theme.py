import sqlite3
import os
from pathlib import Path

db_dir = Path(__file__).parent
all_themes = set()

# 自动扫描所有 .db 文件
for db_file in db_dir.glob("*.db"):
    try:
        conn = sqlite3.connect(str(db_file))
        cur = conn.cursor()
        # 检查是否有 papers 表和 theme 列
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='papers'")
        if cur.fetchone():
            cur.execute("PRAGMA table_info(papers)")
            columns = [col[1] for col in cur.fetchall()]
            if 'theme' in columns:
                cur.execute("SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''")
                for row in cur.fetchall():
                    all_themes.add(row[0])
        conn.close()
    except Exception as e:
        print(f"读取 {db_file.name} 失败: {e}")

print(f'数据库中的所有主题 (共 {len(all_themes)} 个):')
for t in sorted(all_themes):
    print(f'  - {t}')
