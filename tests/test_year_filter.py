"""测试年份选择功能 — Item 23"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'backend'))

import logging
logging.disable(logging.WARNING)

from app.core.database import db_manager
from sqlalchemy import text

db_manager.initialize()

print("=" * 60)
print("[1] 检查后端 get_libraries() 返回的年份列表")
print("=" * 60)

libraries = db_manager.get_libraries()
for lib in libraries:
    yrs = lib.get('years', [])
    print(f"  {lib['id']}: paper_count={lib['paper_count']}, years={yrs}")

arxiv_lib = next((l for l in libraries if l['id'] == 'arxiv'), None)
if arxiv_lib:
    years = arxiv_lib.get('years', [])
    assert 2025 in years, "arxiv 应包含 2025 年"
    print(f"  ✅ arxiv 包含 2025 年")
print()

print("=" * 60)
print("[2] 数据库直接查询年份过滤")
print("=" * 60)

engine = db_manager.get_engine("arxiv")
with engine.connect() as conn:
    # 2025 年论文数
    count_2025 = conn.execute(text("SELECT COUNT(*) FROM papers WHERE year = 2025")).scalar()
    print(f"  arxiv 2025 年论文数: {count_2025}")
    assert count_2025 > 0, "2025 年应没有论文"

    # 2024 年论文数
    count_2024 = conn.execute(text("SELECT COUNT(*) FROM papers WHERE year = 2024")).scalar()
    print(f"  arxiv 2024 年论文数: {count_2024}")

    # 验证年份过滤只返回对应年份
    sample = conn.execute(text("SELECT year FROM papers WHERE year = 2025 LIMIT 5")).fetchall()
    for s in sample:
        assert s[0] == 2025
    print(f"  ✅ year=2025 过滤返回的论文年份均为 2025")

    sample = conn.execute(text("SELECT year FROM papers WHERE year = 2024 LIMIT 5")).fetchall()
    for s in sample:
        assert s[0] == 2024
    print(f"  ✅ year=2024 过滤返回的论文年份均为 2024")
print()

print("=" * 60)
print("[3] 测试 API 端点 GET /api/v1/papers/libraries")
print("=" * 60)

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

resp = client.get("/api/v1/papers/libraries")
assert resp.status_code == 200
body = resp.json()
assert body["success"] is True
libs = body["data"]
arxiv_api = next((l for l in libs if l['id'] == 'arxiv'), None)
if arxiv_api:
    yrs = arxiv_api.get('years', [])
    print(f"  ✅ API 返回 arxiv years: {yrs}")
    assert 2025 in yrs
print()

print("=" * 60)
print("[4] 测试 API 搜索 + 年份过滤")
print("=" * 60)

resp = client.get("/api/v1/papers/search?conference=arxiv&year=2025&size=3")
assert resp.status_code == 200
body = resp.json()
data = body["data"]
total = data.get("total", 0) if isinstance(data, dict) else 0
items = data.get("items", []) if isinstance(data, dict) else []
print(f"  ✅ 2025 年搜索结果: total={total}, items={len(items)}")
if items:
    for p in items[:3]:
        yr = p.get('year', '?')
        title = (p.get('title') or '')[:50]
        print(f"    - [{yr}] {title}")
        assert yr == 2025, f"论文年份应为 2025, 实际: {yr}"
    print(f"  ✅ 所有返回论文年份均为 2025")
print()

print("🎉 全部测试通过！")
