"""
自定义论文库服务层单元测试
验证创建、删除、重命名、添加论文、分页查询等
"""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.services.library_service import LibraryService


class TestLibraryCRUD:
    """自定义库 CRUD 测试"""

    def test_create_library(self, library_service: LibraryService):
        """创建库"""
        lib_id = library_service.create_library("Test Lib", "Description")
        assert lib_id.startswith("custom_")
        lib = library_service.get_library(lib_id)
        assert lib is not None
        assert lib["name"] == "Test Lib"
        assert lib["description"] == "Description"
        # 清理
        library_service.delete_library(lib_id)

    def test_create_duplicate_name(self, library_service: LibraryService):
        """重名创建失败"""
        lib_id = library_service.create_library("Dup Lib")
        with pytest.raises(ValueError, match="已存在"):
            library_service.create_library("Dup Lib")
        library_service.delete_library(lib_id)

    def test_rename_library(self, library_service: LibraryService):
        """重命名库"""
        lib_id = library_service.create_library("Rename Me")
        result = library_service.rename_library(lib_id, name="Renamed", description="New desc")
        assert result["name"] == "Renamed"
        assert result["description"] == "New desc"
        library_service.delete_library(lib_id)

    def test_rename_to_existing_name(self, library_service: LibraryService):
        """重命名为已有名称失败"""
        lib_id1 = library_service.create_library("Name A")
        lib_id2 = library_service.create_library("Name B")
        with pytest.raises(ValueError, match="已存在"):
            library_service.rename_library(lib_id2, name="Name A")
        library_service.delete_library(lib_id1)
        library_service.delete_library(lib_id2)

    def test_rename_nonexistent(self, library_service: LibraryService):
        """重命名不存在的库"""
        result = library_service.rename_library("nonexistent", name="X")
        assert result is None

    def test_delete_library(self, library_service: LibraryService):
        """删除库"""
        lib_id = library_service.create_library("To Delete")
        assert library_service.delete_library(lib_id) is True
        assert library_service.get_library(lib_id) is None
        # db 文件应被删除
        db_path = library_service.libs_dir / f"{lib_id}.db"
        assert not db_path.exists()

    def test_delete_nonexistent(self, library_service: LibraryService):
        """删除不存在的库"""
        assert library_service.delete_library("nonexistent") is False

    def test_get_libraries(self, library_service: LibraryService):
        """获取库列表"""
        lib_id = library_service.create_library("List Test")
        libs = library_service.get_libraries()
        assert len(libs) >= 1
        assert all(lib["is_custom"] is True for lib in libs)
        library_service.delete_library(lib_id)


class TestLibraryEngine:
    """引擎管理测试"""

    def test_get_engine_valid_id(self, library_service: LibraryService):
        """合法 lib_id 获取引擎"""
        lib_id = library_service.create_library("Engine Test")
        engine = library_service.get_engine(lib_id)
        assert engine is not None
        library_service.delete_library(lib_id)

    def test_get_engine_invalid_id(self, library_service: LibraryService):
        """非法字符 lib_id 被拒绝"""
        engine = library_service.get_engine("../../etc/passwd")
        assert engine is None

    def test_get_engine_nonexistent(self, library_service: LibraryService):
        """不存在的库返回 None"""
        engine = library_service.get_engine("custom_nonexistent_12345678")
        assert engine is None

    def test_engine_caching(self, library_service: LibraryService):
        """引擎缓存"""
        lib_id = library_service.create_library("Cache Test")
        engine1 = library_service.get_engine(lib_id)
        engine2 = library_service.get_engine(lib_id)
        assert engine1 is engine2  # 同一实例
        library_service.delete_library(lib_id)


class TestLibraryPapers:
    """库内论文管理测试"""

    @pytest.fixture
    def test_library(self, library_service: LibraryService):
        """创建测试用库并返回 lib_id"""
        lib_id = library_service.create_library("Paper Test Lib")
        yield lib_id
        library_service.delete_library(lib_id)

    def test_add_paper(self, library_service: LibraryService, test_library: str):
        """添加论文"""
        success = library_service.add_paper(test_library, {
            "id": "lib_test_001",
            "title": "Test Paper",
            "authors": "Author A",
            "abstract": "Abstract",
            "year": 2024,
        })
        assert success is True
        lib = library_service.get_library(test_library)
        assert lib["paper_count"] == 1

    def test_add_paper_auto_id(self, library_service: LibraryService, test_library: str):
        """自动生成 ID"""
        success = library_service.add_paper(test_library, {
            "title": "No ID Paper",
            "year": 2024,
        })
        assert success is True

    def test_add_paper_replace_existing(self, library_service: LibraryService, test_library: str):
        """INSERT OR REPLACE 覆盖已有论文"""
        library_service.add_paper(test_library, {"id": "dup_001", "title": "Original"})
        library_service.add_paper(test_library, {"id": "dup_001", "title": "Replaced"})
        result = library_service.get_papers(test_library)
        assert result["total"] == 1
        assert result["papers"][0]["title"] == "Replaced"

    def test_get_papers_pagination(self, library_service: LibraryService, test_library: str):
        """分页获取论文"""
        for i in range(15):
            library_service.add_paper(test_library, {
                "id": f"page_{i:03d}",
                "title": f"Paper {i}",
                "year": 2020 + i,
            })
        result = library_service.get_papers(test_library, page=1, page_size=9)
        assert result["total"] == 15
        assert len(result["papers"]) == 9

        result_page2 = library_service.get_papers(test_library, page=2, page_size=9)
        assert len(result_page2["papers"]) == 6

    def test_get_papers_with_keywords(self, library_service: LibraryService, test_library: str):
        """关键词搜索"""
        library_service.add_paper(test_library, {
            "id": "kw_001", "title": "Machine Learning", "abstract": "ML basics",
        })
        library_service.add_paper(test_library, {
            "id": "kw_002", "title": "Deep Learning", "abstract": "DL basics",
        })
        result = library_service.get_papers(test_library, keywords="machine")
        assert result["total"] == 1
        assert result["papers"][0]["id"] == "kw_001"

    def test_update_paper(self, library_service: LibraryService, test_library: str):
        """更新论文"""
        library_service.add_paper(test_library, {"id": "upd_001", "title": "Original"})
        success = library_service.update_paper(test_library, "upd_001", {"title": "Updated"})
        assert success is True
        result = library_service.get_papers(test_library)
        assert result["papers"][0]["title"] == "Updated"

    def test_update_paper_disallowed_field(self, library_service: LibraryService, test_library: str):
        """不允许更新的字段被过滤"""
        library_service.add_paper(test_library, {"id": "upd_002", "title": "Keep"})
        # id 不在 allowed_fields 中
        success = library_service.update_paper(test_library, "upd_002", {"id": "hacked"})
        assert success is False

    def test_remove_paper(self, library_service: LibraryService, test_library: str):
        """移除论文"""
        library_service.add_paper(test_library, {"id": "rm_001", "title": "To Remove"})
        success = library_service.remove_paper(test_library, "rm_001")
        assert success is True
        result = library_service.get_papers(test_library)
        assert result["total"] == 0

    def test_remove_nonexistent_paper(self, library_service: LibraryService, test_library: str):
        """移除不存在的论文"""
        success = library_service.remove_paper(test_library, "nonexistent")
        assert success is False
