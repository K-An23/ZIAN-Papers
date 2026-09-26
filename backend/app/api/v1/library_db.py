"""会议论文库数据库文件导入 API。

页面上的「导入数据库」功能对应的三个端点：

* ``GET  /api/v1/library-db/{lib_id}/info``      —— 目标库信息（含数据库文件绝对路径）
* ``POST /api/v1/library-db/{lib_id}/validate``  —— 仅做格式检查，不落任何数据
* ``POST /api/v1/library-db/{lib_id}/import``    —— 检查通过则覆盖导入，否则返回失败报告

本文件所有路由均为同步 ``def``：内部是上传文件的磁盘 IO 与 SQLite 只读校验，
FastAPI 会把同步路由放进线程池执行，避免阻塞事件循环。
"""
from typing import Any, Dict

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.models.common import APIResponse
from app.logging_config import get_logger
from app.services.library_db_service import (
    InvalidLibraryIdError,
    LibraryNotFoundError,
    import_database_file,
    describe_library,
    resolve_library_target,
    stage_upload,
    validate_database_file,
)

logger = get_logger(__name__)

router = APIRouter()


def _resolve_or_http_error(lib_id: str):
    """把库解析异常翻译成合适的 HTTP 状态码。"""
    try:
        return resolve_library_target(lib_id)
    except InvalidLibraryIdError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except LibraryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{lib_id}/info", response_model=APIResponse[Dict[str, Any]])
def get_library_db_info(lib_id: str):
    """返回该论文库对应的数据库文件信息（绝对路径、当前论文数、备份目录等）。"""
    _resolve_or_http_error(lib_id)
    return APIResponse(data=describe_library(lib_id))


@router.post("/{lib_id}/validate", response_model=APIResponse[Dict[str, Any]])
def validate_library_db_file(lib_id: str, file: UploadFile = File(...)):
    """只做格式检查：上传文件被写入临时文件校验后立即删除，不会改动任何库文件。

    即使检查不通过也返回 200，用 ``success=False`` + 完整报告（errors/warnings/stats）
    表达结果，方便前端一次性渲染全部问题。
    """
    target = _resolve_or_http_error(lib_id)
    staged_path = None
    try:
        staged_path = stage_upload(target, file.file)
        report = validate_database_file(
            staged_path, file_name=file.filename, library_id=target.library_id
        )
        report["target"] = {
            "library_id": target.library_id,
            "display_name": target.display_name,
            "is_custom": target.is_custom,
            "db_path": str(target.db_path),
        }
        report["imported"] = False
        if report["valid"]:
            return APIResponse(data=report, message="格式检查通过，可以导入")
        return APIResponse(
            success=False,
            code="FORMAT_CHECK_FAILED",
            message="格式检查未通过：" + (report["errors"][0]["message"] if report["errors"] else "未知原因"),
            data=report,
        )
    finally:
        if staged_path is not None and staged_path.exists():
            staged_path.unlink(missing_ok=True)


@router.post("/{lib_id}/import", response_model=APIResponse[Dict[str, Any]])
def import_library_db_file(lib_id: str, file: UploadFile = File(...)):
    """导入数据库文件：格式检查全部通过才覆盖替换该库文件，否则返回错误提示。

    替换前会自动备份原文件（默认 ``<db 目录>/backups``），并释放旧引擎句柄后重建。
    """
    _resolve_or_http_error(lib_id)
    try:
        report = import_database_file(lib_id, file.file, file_name=file.filename)
    except (InvalidLibraryIdError, LibraryNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        logger.exception("导入论文库数据库文件失败: %s", lib_id)
        raise HTTPException(status_code=500, detail=f"写入数据库文件失败：{exc}") from exc

    if not report.get("valid"):
        first_error = report["errors"][0]["message"] if report.get("errors") else "未知原因"
        return APIResponse(
            success=False,
            code="FORMAT_CHECK_FAILED",
            message=f"格式检查未通过，未导入任何数据：{first_error}",
            data=report,
        )

    outcome = report.get("outcome") or {}
    backup_note = f"，原文件已备份到 {outcome['backup_path']}" if outcome.get("backup_path") else ""
    return APIResponse(
        data=report,
        message=(
            f"导入成功：{outcome.get('paper_count', 0)} 篇论文已写入"
            f"{report['target']['display_name']}库{backup_note}"
        ),
    )
