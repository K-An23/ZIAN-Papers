"""系统监控 API：真实 CPU/内存/磁盘/网络状态采样，以及后端日志文件的真实读取。

系统状态使用 psutil 实时采样，不做任何硬编码或随机模拟；
日志接口直接读取 app.logging_config 中配置输出的 backend/logs/app.log 文件真实内容。
"""
import asyncio
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import psutil
from fastapi import APIRouter, Query
from sqlalchemy import text

from app.config import DB_DIR, LOG_DIR
from app.core.database import db_manager
from app.models.common import APIResponse
from app.models.system import LogEntryView, SystemLogsView, SystemStatusView

router = APIRouter()

_BYTES_PER_GB = 1024 ** 3
_BYTES_PER_KB = 1024

# 与 app.logging_config 中 loguru 的输出格式保持一致：
# "2026-07-26 20:01:30 | INFO     | app.module:func:42 - message"
_LOG_LINE_PATTERN = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s*\|\s*"
    r"(?P<level>[A-Z]+)\s*\|\s*(?P<source>[^-]*?)\s*-\s*(?P<message>.*)$"
)

# loguru 级别 -> 前端展示的日志分类
_LEVEL_MAP = {
    "DEBUG": "info",
    "INFO": "info",
    "SUCCESS": "success",
    "WARNING": "warning",
    "ERROR": "error",
    "CRITICAL": "error",
}


def _sample_system_status() -> SystemStatusView:
    """同步采样系统资源状态（CPU 0.3s + 网络速率窗口 0.2s，累计约 0.5 秒阻塞）。

    该函数必须在线程池中调用，不能直接在事件循环协程里执行。
    """
    cpu_percent = psutil.cpu_percent(interval=0.3)

    memory = psutil.virtual_memory()

    disk_target = DB_DIR if DB_DIR.exists() else Path("/")
    disk = psutil.disk_usage(str(disk_target))

    net_before = psutil.net_io_counters()
    sample_start = datetime.now()
    # 采样窗口很短，配合上面 CPU 采样已消耗的时间，这里再等待极短间隔以获得速率差值
    time.sleep(0.2)
    net_after = psutil.net_io_counters()
    elapsed = max((datetime.now() - sample_start).total_seconds(), 0.001)

    sent_rate_kb = max(net_after.bytes_sent - net_before.bytes_sent, 0) / elapsed / _BYTES_PER_KB
    recv_rate_kb = max(net_after.bytes_recv - net_before.bytes_recv, 0) / elapsed / _BYTES_PER_KB

    return SystemStatusView(
        cpu_percent=round(cpu_percent, 1),
        memory_percent=round(memory.percent, 1),
        memory_used_gb=round(memory.used / _BYTES_PER_GB, 2),
        memory_total_gb=round(memory.total / _BYTES_PER_GB, 2),
        disk_percent=round(disk.percent, 1),
        disk_used_gb=round(disk.used / _BYTES_PER_GB, 2),
        disk_total_gb=round(disk.total / _BYTES_PER_GB, 2),
        network_sent_rate_kb=round(sent_rate_kb, 1),
        network_recv_rate_kb=round(recv_rate_kb, 1),
        sampled_at=datetime.now().isoformat(),
    )


@router.get("/status", response_model=APIResponse[SystemStatusView])
async def get_system_status():
    """返回真实的系统资源使用状态（CPU / 内存 / 磁盘 / 网络）。

    采样过程累计约 0.5 秒同步阻塞（psutil.cpu_percent + 网络速率采样窗口），
    该接口常被监控面板周期性轮询，若直接在事件循环中执行会造成后端
    规律性的全局卡顿，因此放到线程池执行。
    """
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, _sample_system_status)
    return APIResponse(data=data)


def _parse_log_line(line: str) -> Optional[LogEntryView]:
    """解析一行 loguru 格式日志；解析失败时返回 None（例如异常堆栈的续行）。"""
    match = _LOG_LINE_PATTERN.match(line.strip())
    if not match:
        return None
    level = _LEVEL_MAP.get(match.group("level").upper(), "info")
    return LogEntryView(
        timestamp=match.group("timestamp"),
        level=level,
        message=f"{match.group('message')}",
    )


_LOG_TAIL_READ_BYTES = 2 * 1024 * 1024  # 日志接口只读取文件末尾最多 2MB，避免大文件撑爆内存


def _read_log_tail_sync(log_file: Path) -> Tuple[List[str], int]:
    """同步读取日志文件末尾内容（供线程池调用）。

    通过文件大小 seek 到末尾固定字节数再读取，而不是 `read_text()` 整份加载，
    避免日志文件长期未轮转、体积增长到数百 MB 时一次性读入内存导致的
    内存占用峰值和长时间阻塞。返回 (末尾若干行文本, 估算的总行数)。
    """
    file_size = log_file.stat().st_size
    with open(log_file, "rb") as f:
        if file_size > _LOG_TAIL_READ_BYTES:
            f.seek(file_size - _LOG_TAIL_READ_BYTES)
            # 丢弃第一行（很可能是从行中间截断的不完整内容）
            f.readline()
        raw_bytes = f.read()

    text_content = raw_bytes.decode("utf-8", errors="ignore")
    lines = text_content.splitlines()
    # 文件超过读取窗口时，总行数无法精确得知，用估算值提示前端“还有更早内容未展示”
    total_lines_scanned = len(lines) if file_size <= _LOG_TAIL_READ_BYTES else -1
    return lines, total_lines_scanned


@router.get("/logs", response_model=APIResponse[SystemLogsView])
async def get_system_logs(
    levels: Optional[str] = Query(
        default=None, description="逗号分隔的级别过滤，如 info,success,warning,error；不传则不过滤"
    ),
    limit: int = Query(default=50, ge=1, le=500, description="最多返回的日志条数"),
):
    """读取后端真实日志文件（backend/logs/app.log）的最近内容。

    该接口常被前端周期性轮询；日志文件可能随运行时间增长到较大体积，
    直接 `read_text()` 整份加载会造成同步阻塞和内存占用峰值，因此改为
    只读取文件末尾固定字节数，并放到线程池执行避免阻塞事件循环。
    """
    log_file = LOG_DIR / "app.log"
    allowed_levels = None
    if levels:
        allowed_levels = {item.strip().lower() for item in levels.split(",") if item.strip()}

    entries: List[LogEntryView] = []
    total_lines_scanned = 0

    if log_file.exists():
        loop = asyncio.get_running_loop()
        tail_lines, total_lines_scanned = await loop.run_in_executor(
            None, _read_log_tail_sync, log_file
        )

        for line in tail_lines:
            parsed = _parse_log_line(line)
            if parsed is None:
                continue
            if allowed_levels and parsed.level not in allowed_levels:
                continue
            entries.append(parsed)

        entries = entries[-limit:]

    return APIResponse(
        data=SystemLogsView(
            entries=entries,
            source_file=str(log_file.name),
            total_lines_scanned=total_lines_scanned,
        )
    )


@router.get("/db-schema", response_model=APIResponse[Dict[str, Any]])
async def get_db_schema():
    """返回所有已注册数据库的表结构、记录数、索引和触发器信息。

    用于验证数据库外接迁移后的完整性，以及排查表结构差异。
    调用 db_manager.print_schema() 获取完整结构。
    """
    result = db_manager.print_schema()
    return APIResponse(data=result, message=f"共 {len(result)} 个数据库")
