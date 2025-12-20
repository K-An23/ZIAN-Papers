"""查询数据库中的主题"""
import sqlite3
import os

db_dir = 'd:/Workspace/self_tools/ZIAN_papers/db'
all_themes = set()

# 从所有数据库中收集主题
for db_file in os.listdir(db_dir):
    if db_file.endswith('.db'):
        db_path = os.path.join(db_dir, db_file)
        try:
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''")
            for row in cur.fetchall():
                if row[0]:
                    # 主题可能是逗号分隔的
                    for t in row[0].split(','):
                        t = t.strip()
                        if t:
                            all_themes.add(t)
            conn.close()
        except Exception as e:
            print(f'{db_file}: {e}')

print(f'数据库中共有 {len(all_themes)} 个主题:')
for t in sorted(all_themes):
    print(f'  - {t}')
