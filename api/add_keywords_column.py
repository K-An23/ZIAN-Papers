import sqlite3

db_path = '../db/arxiv.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 添加keywords字段
try:
    cursor.execute('ALTER TABLE papers ADD COLUMN keywords TEXT DEFAULT "[]"')
    print('成功添加keywords字段')
except sqlite3.OperationalError as e:
    print(f'字段可能已存在: {e}')

# 检查表结构
cursor.execute('PRAGMA table_info(papers)')
columns = cursor.fetchall()
print('Papers表结构:')
for col in columns:
    print(f'  {col[1]}: {col[2]}')

conn.commit()
conn.close()