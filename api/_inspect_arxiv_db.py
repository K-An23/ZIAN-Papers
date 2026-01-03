import sqlite3,sys
path = r'D:/Workspace/self_tools/ZIAN_papers/db/arxiv.db'
try:
    conn = sqlite3.connect(path)
except Exception as e:
    print('CONNECT_ERROR', e)
    sys.exit(1)
cur = conn.cursor()
print('TABLES:')
for row in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
    print('-', row[0])

print('\nPRAGMA table_info(papers):')
for row in cur.execute("PRAGMA table_info(papers)"):
    print(row)

print('\nSAMPLE ROW COUNT:')
try:
    cnt = cur.execute('SELECT COUNT(*) FROM papers').fetchone()[0]
    print(cnt)
except Exception as e:
    print('COUNT_ERROR', e)

conn.close()
