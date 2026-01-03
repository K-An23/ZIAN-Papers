import sqlite3, json, sys
path = r'D:/Workspace/self_tools/ZIAN_papers/db/arxiv.db'
target = '2501.02029v1'
try:
    conn = sqlite3.connect(path)
except Exception as e:
    print('CONNECT_ERROR', e)
    sys.exit(1)
cur = conn.cursor()
cols = [r[1] for r in cur.execute("PRAGMA table_info(papers)")]
rows = cur.execute('SELECT * FROM papers WHERE id = ?', (target,)).fetchall()
if not rows:
    print('NOT_FOUND')
else:
    out = [dict(zip(cols, row)) for row in rows]
    print(json.dumps(out, ensure_ascii=False, indent=2))
conn.close()
