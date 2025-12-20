import sqlite3
import os

db_dir = 'd:/Workspace/self_tools/ZIAN_papers/db'
dbs = ['iclr.db', 'neurips.db', 'icml.db', 'cvpr.db', 'aaai.db']

for db_file in dbs:
    path = os.path.join(db_dir, db_file)
    if os.path.exists(path):
        conn = sqlite3.connect(path)
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT theme FROM papers WHERE theme IS NOT NULL AND theme != ''")
        themes = cur.fetchall()
        if themes:
            print(f'{db_file}:')
            for t in themes[:5]:
                print(f'  - {t[0][:80] if t[0] else ""}')
        else:
            print(f'{db_file}: 无主题')
        conn.close()
