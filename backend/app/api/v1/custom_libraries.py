"""
自定义论文库相关 API 路由

注意：本文件下所有路由均为 `def`（同步）而非 `async def`。
FastAPI 对同步路由函数会自动放入线程池执行，而 `library_service` 内部
全部是同步的文件 IO（metadata.json 读写）与 SQLite 查询，如果声明为
`async def` 却直接调用这些同步方法，会在事件循环线程里执行阻塞操作，
拖慢整个后端对其他请求的响应。保持 `def` 可以让 FastAPI 安全地
把它们调度到线程池，避免阻塞事件循环。
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from app.models.common import APIResponse
from app.models.library import (
    LibraryCreate,
    LibraryPaperCreate,
    LibraryPaperUpdate,
    LibraryUpdate,
)
from app.services.library_service import get_library_service

router = APIRouter()


@router.get("", response_model=APIResponse[Dict[str, Any]])
def list_libraries():
    """获取所有自定义论文库列表。"""
    service = get_library_service()
    libraries = service.get_libraries()
    return APIResponse(data={"libraries": libraries})


@router.post("", response_model=APIResponse[Dict[str, Any]])
def create_library(payload: LibraryCreate):
    """创建新的自定义论文库。"""
    service = get_library_service()
    try:
        lib_id = service.create_library(payload.name, payload.description)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    library = service.get_library(lib_id)
    return APIResponse(data={"library": library, "id": lib_id}, message="创建成功")


@router.put("/{lib_id}", response_model=APIResponse[Dict[str, Any]])
def update_library(lib_id: str, payload: LibraryUpdate):
    """重命名自定义论文库或更新其描述。

    预设会议库（arxiv/cvpr/iclr 等）不在 libraries_metadata.json 中，
    不允许通过此端点修改名称，返回 403。
    """
    service = get_library_service()
    # 预设库不在 metadata 中，直接拒绝
    if not service.get_library(lib_id):
        # 判断是否为预设库（存在于 db_manager 但不在 metadata 中）
        from app.core.database import db_manager
        db_manager.initialize()
        preset_ids = {lid for lid in db_manager.engines}
        if lib_id in preset_ids:
            raise HTTPException(
                status_code=403,
                detail="预设会议库不允许修改名称",
            )
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    try:
        library = service.rename_library(lib_id, payload.name, payload.description)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not library:
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    return APIResponse(data=library, message="更新成功")


@router.delete("/{lib_id}", response_model=APIResponse[Dict[str, str]])
def delete_library(lib_id: str):
    """删除自定义论文库（含数据库文件）。

    预设会议库不允许删除，返回 403。
    """
    service = get_library_service()
    if not service.get_library(lib_id):
        from app.core.database import db_manager
        db_manager.initialize()
        preset_ids = {lid for lid in db_manager.engines}
        if lib_id in preset_ids:
            raise HTTPException(
                status_code=403,
                detail="预设会议库不允许删除",
            )
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    success = service.delete_library(lib_id)
    if not success:
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    return APIResponse(data={"id": lib_id}, message="删除成功")


@router.get("/{lib_id}/papers", response_model=APIResponse[Dict[str, Any]])
def get_library_papers(
    lib_id: str,
    page: int = Query(1, ge=1, description="页码"),
    pageSize: int = Query(9, ge=1, le=100, description="每页数量"),
    keywords: Optional[str] = Query(None, description="搜索关键词"),
):
    """分页获取自定义论文库内的论文。"""
    service = get_library_service()
    if not service.get_library(lib_id):
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    result = service.get_papers(lib_id, page=page, page_size=pageSize, keywords=keywords)
    return APIResponse(data=result)


@router.post("/{lib_id}/papers", response_model=APIResponse[Dict[str, str]])
def add_library_paper(lib_id: str, payload: LibraryPaperCreate):
    """向自定义论文库添加一篇论文。"""
    service = get_library_service()
    if not service.get_library(lib_id):
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    success = service.add_paper(lib_id, payload.model_dump(exclude_unset=True))
    if not success:
        raise HTTPException(status_code=400, detail="添加论文失败")
    return APIResponse(data={"id": payload.id or ""}, message="添加成功")


@router.put("/{lib_id}/papers/{paper_id}", response_model=APIResponse[Dict[str, str]])
def update_library_paper(lib_id: str, paper_id: str, payload: LibraryPaperUpdate):
    """更新自定义论文库内单篇论文的信息。"""
    service = get_library_service()
    if not service.get_library(lib_id):
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    success = service.update_paper(lib_id, paper_id, payload.model_dump(exclude_unset=True))
    if not success:
        raise HTTPException(status_code=404, detail="论文不存在或未提供有效更新字段")
    return APIResponse(data={"id": paper_id}, message="更新成功")


@router.delete("/{lib_id}/papers/{paper_id}", response_model=APIResponse[Dict[str, str]])
def remove_library_paper(lib_id: str, paper_id: str):
    """从自定义论文库中移除一篇论文。

    仅移除该库内的记录，不会影响其他论文库（如 arXiv 主库）中的同名论文。
    """
    service = get_library_service()
    if not service.get_library(lib_id):
        raise HTTPException(status_code=404, detail="自定义论文库不存在")
    success = service.remove_paper(lib_id, paper_id)
    if not success:
        raise HTTPException(status_code=404, detail="论文不存在于该库中")
    return APIResponse(data={"id": paper_id}, message="论文已移除")
