"""更新 arXiv 数据库结构"""
import sqlite3

conn = sqlite3.connect('d:/Workspace/self_tools/ZIAN_papers/db/arxiv.db')
cur = conn.cursor()

# 检查现有列
cur.execute('PRAGMA table_info(papers)')
columns = [col[1] for col in cur.fetchall()]
print('现有列:', columns)

# 添加 published_date 列（如果不存在）
if 'published_date' not in columns:
    cur.execute('ALTER TABLE papers ADD COLUMN published_date TEXT')
    print('已添加 published_date 列')
else:
    print('published_date 列已存在')

# 添加 crawl_date 列（记录爬取时间）
if 'crawl_date' not in columns:
    cur.execute('ALTER TABLE papers ADD COLUMN crawl_date TEXT')
    print('已添加 crawl_date 列')
else:
    print('crawl_date 列已存在')

conn.commit()

# 更新现有数据：根据 year 设置默认日期
cur.execute("""
    UPDATE papers 
    SET published_date = year || '-01-01'
    WHERE published_date IS NULL AND year IS NOT NULL
""")
updated = cur.rowcount
print(f'已更新 {updated} 条记录的 published_date')

conn.commit()
conn.close()
print('数据库更新完成')
