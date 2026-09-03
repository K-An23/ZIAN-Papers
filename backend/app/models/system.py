"""系统监控相关 Pydantic 模型：真实 CPU/内存/磁盘/网络状态，以及后端日志读取。"""
from typing import List, Optional

from pydantic import BaseModel, Field


class SystemStatusView(BaseModel):
    """系统资源实时状态，数据来自 psutil 的真实采样。"""

    cpu_percent: float = Field(description="CPU 使用率（%），基于短时间采样")
    memory_percent: float = Field(description="内存使用率（%）")
    memory_used_gb: float = Field(description="已用内存（GB）")
    memory_total_gb: float = Field(description="总内存（GB）")
    disk_percent: float = Field(description="磁盘使用率（%），针对数据库所在磁盘分区")
    disk_used_gb: float = Field(description="已用磁盘空间（GB）")
    disk_total_gb: float = Field(description="磁盘总容量（GB）")
    network_sent_rate_kb: float = Field(description="网络发送速率（KB/s），基于采样间隔计算")
    network_recv_rate_kb: float = Field(description="网络接收速率（KB/s），基于采样间隔计算")
    sampled_at: str = Field(description="采样时间（ISO 格式）")


class LogEntryView(BaseModel):
    """单条后端日志。"""

    timestamp: Optional[str] = Field(default=None, description="日志时间戳，解析失败时为空")
    level: str = Field(description="日志级别：info/success/warning/error")
    message: str = Field(description="日志内容")


class SystemLogsView(BaseModel):
    """后端日志读取结果。"""

    entries: List[LogEntryView] = Field(description="日志条目，按时间正序排列")
    source_file: str = Field(description="日志来源文件名")
    total_lines_scanned: int = Field(description="本次扫描的原始行数")
