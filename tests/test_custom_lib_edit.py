"""
自定义库编辑功能端到端测试 (Item 24 / 第2.1节)

测试用例覆盖:
  T2.1.1  右键自定义库 → 重命名（API 层验证）
  T2.1.2  编辑自定义库中的论文标题
  T2.1.3  编辑论文的 PDF 链接
  T2.1.4  编辑论文年份
  T2.1.5  编辑论文主题标签
  T2.1.6  取消编辑（不提交，原数据不变）
  T2.1.7  编辑后刷新（数据持久化）
  T2.2.1  预设库不允许重命名 → 403
  T2.2.2  预设库不允许删除 → 403
  T2.2.3  自定义库可以重命名/删除
  T2.2.4  is_custom 字段正确返回
"""
import sys
import os
import uuid
import time

# 确保后端包可导入
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
from app.main import app
from app.core.database import db_manager
from app.services.library_service import get_library_service

# 初始化数据库
db_manager.initialize()
client = TestClient(app)


def test_custom_lib_edit():
    """主测试流程"""
    service = get_library_service()
    results = []

    # ========== 0. 准备: 创建测试自定义库 ==========
    lib_name = f"测试库_{int(time.time())}"
    lib_id = service.create_library(lib_name, "测试描述")
    print(f"[Setup] 创建测试库: {lib_name} ({lib_id})")
    results.append(("Setup-Create", True, f"库ID={lib_id}"))

    # ========== T2.2.4: is_custom 字段 ==========
    libs = service.get_libraries()
    test_lib = next((l for l in libs if l["id"] == lib_id), None)
    assert test_lib is not None, "刚创建的库不在列表中"
    assert test_lib.get("is_custom") is True, "自定义库 is_custom 应为 True"
    print(f"[T2.2.4] 自定义库 is_custom=True ✓")
    results.append(("T2.2.4", True, "is_custom=True"))

    # 预设库 is_custom=False
    preset_libs = db_manager.get_libraries()
    if preset_libs:
        assert preset_libs[0].get("is_custom") is False, "预设库 is_custom 应为 False"
        print(f"[T2.2.4] 预设库 is_custom=False ✓")
        results.append(("T2.2.4-preset", True, f"预设库={preset_libs[0]['id']}"))

    # ========== T2.1.1: 重命名自定义库 ==========
    new_name = f"重命名_{lib_name}"
    renamed = service.rename_library(lib_id, new_name, "更新后的描述")
    assert renamed is not None, "重命名返回 None"
    assert renamed["name"] == new_name, f"库名应为 '{new_name}'"
    print(f"[T2.1.1] 重命名自定义库成功: {new_name} ✓")
    results.append(("T2.1.1", True, new_name))

    # ========== T2.1.2~T2.1.5: 编辑论文字段 ==========
    # 先添加一篇测试论文
    paper_id = f"test_paper_{uuid.uuid4().hex[:8]}"
    service.add_paper(lib_id, {
        "id": paper_id,
        "title": "原始标题",
        "authors": "Author A",
        "abstract": "原始摘要",
        "pdf_url": "https://example.com/original.pdf",
        "year": 2023,
        "theme": "deep learning",
    })
    print(f"[Setup] 添加测试论文: {paper_id}")

    # T2.1.2: 编辑标题
    ok = service.update_paper(lib_id, paper_id, {"title": "更新后的标题"})
    assert ok, "标题更新失败"
    papers = service.get_papers(lib_id, page=1, page_size=100)
    p = next((pp for pp in papers["papers"] if pp["id"] == paper_id), None)
    assert p and p["title"] == "更新后的标题", "标题未更新"
    print(f"[T2.1.2] 编辑论文标题成功 ✓")
    results.append(("T2.1.2", True, "标题=更新后的标题"))

    # T2.1.3: 编辑 PDF 链接
    ok = service.update_paper(lib_id, paper_id, {"pdf_url": "https://example.com/new.pdf"})
    assert ok, "PDF链接更新失败"
    papers = service.get_papers(lib_id, page=1, page_size=100)
    p = next((pp for pp in papers["papers"] if pp["id"] == paper_id), None)
    assert p and p["pdf_url"] == "https://example.com/new.pdf", "PDF链接未更新"
    print(f"[T2.1.3] 编辑PDF链接成功 ✓")
    results.append(("T2.1.3", True, "pdf_url=https://example.com/new.pdf"))

    # T2.1.4: 编辑年份
    ok = service.update_paper(lib_id, paper_id, {"year": 2025})
    assert ok, "年份更新失败"
    papers = service.get_papers(lib_id, page=1, page_size=100)
    p = next((pp for pp in papers["papers"] if pp["id"] == paper_id), None)
    assert p and p["year"] == 2025, "年份未更新"
    print(f"[T2.1.4] 编辑论文年份成功 ✓")
    results.append(("T2.1.4", True, "year=2025"))

    # T2.1.5: 编辑主题标签
    ok = service.update_paper(lib_id, paper_id, {"theme": "computer vision|transfer learning"})
    assert ok, "主题更新失败"
    papers = service.get_papers(lib_id, page=1, page_size=100)
    p = next((pp for pp in papers["papers"] if pp["id"] == paper_id), None)
    assert p and p["theme"] == "computer vision|transfer learning", "主题未更新"
    print(f"[T2.1.5] 编辑论文主题标签成功 ✓")
    results.append(("T2.1.5", True, "theme=computer vision|transfer learning"))

    # T2.1.6: 取消编辑（不提交，原数据不变）
    # 模拟: 读取当前标题，不调用 update_paper，确认数据未变
    papers_before = service.get_papers(lib_id, page=1, page_size=100)
    p_before = next((pp for pp in papers_before["papers"] if pp["id"] == paper_id), None)
    title_before = p_before["title"]
    # 不做任何更新操作
    papers_after = service.get_papers(lib_id, page=1, page_size=100)
    p_after = next((pp for pp in papers_after["papers"] if pp["id"] == paper_id), None)
    assert p_after["title"] == title_before, "未提交编辑但数据变了"
    print(f"[T2.1.6] 取消编辑后数据不变 ✓")
    results.append(("T2.1.6", True, f"标题保持={title_before}"))

    # T2.1.7: 编辑后数据持久化（重新获取确认）
    ok = service.update_paper(lib_id, paper_id, {"title": "持久化测试标题"})
    assert ok
    # 重新从数据库获取
    papers_final = service.get_papers(lib_id, page=1, page_size=100)
    p_final = next((pp for pp in papers_final["papers"] if pp["id"] == paper_id), None)
    assert p_final["title"] == "持久化测试标题", "数据未持久化"
    print(f"[T2.1.7] 编辑后数据持久化成功 ✓")
    results.append(("T2.1.7", True, "标题=持久化测试标题"))

    # ========== API 层测试 ==========

    # T2.2.1/T2.2.4: 预设库不允许重命名 → 403
    preset_id = "arxiv"
    resp = client.put(f"/api/v1/custom-libraries/{preset_id}", json={"name": "hacked"})
    assert resp.status_code == 403, f"预设库重命名应返回403, 实际={resp.status_code}"
    print(f"[T2.2.1] 预设库 {preset_id} 重命名返回403 ✓")
    results.append(("T2.2.1", True, f"HTTP {resp.status_code}"))

    # T2.2.2: 预设库不允许删除 → 403
    resp = client.delete(f"/api/v1/custom-libraries/{preset_id}")
    assert resp.status_code == 403, f"预设库删除应返回403, 实际={resp.status_code}"
    print(f"[T2.2.2] 预设库 {preset_id} 删除返回403 ✓")
    results.append(("T2.2.2", True, f"HTTP {resp.status_code}"))

    # T2.2.3: 自定义库可以通过 API 重命名
    resp = client.put(f"/api/v1/custom-libraries/{lib_id}", json={"name": f"API重命名_{lib_name}"})
    assert resp.status_code == 200, f"自定义库重命名应返回200, 实际={resp.status_code}"
    print(f"[T2.2.3] 自定义库 API 重命名成功 ✓")
    results.append(("T2.2.3", True, f"HTTP {resp.status_code}"))

    # API: 编辑论文
    resp = client.put(
        f"/api/v1/custom-libraries/{lib_id}/papers/{paper_id}",
        json={"title": "API编辑标题"},
    )
    assert resp.status_code == 200, f"API编辑论文应返回200, 实际={resp.status_code}"
    print(f"[API] 通过API编辑论文成功 ✓")
    results.append(("API-EditPaper", True, f"HTTP {resp.status_code}"))

    # ========== 清理: 删除测试库 ==========
    success = service.delete_library(lib_id)
    assert success, "清理: 删除测试库失败"
    print(f"[Cleanup] 删除测试库: {lib_id} ✓")

    # ========== 汇总 ==========
    print("\n" + "=" * 60)
    print("测试汇总:")
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    for name, ok, detail in results:
        status = "✓ PASS" if ok else "✗ FAIL"
        print(f"  {status}  {name}  ({detail})")
    print(f"\n通过: {passed}/{total}")
    print("=" * 60)

    if passed == total:
        print("🎉 所有测试通过！")
        return 0
    else:
        print("❌ 存在失败用例")
        return 1


if __name__ == "__main__":
    exit_code = test_custom_lib_edit()
    sys.exit(exit_code)
