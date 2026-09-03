"""
日志配置
使用 Loguru 替代标准库 logging
"""
import io
import sys
from typing import Any, Dict

from loguru import logger

from app.config import settings, LOG_DIR


def _utf8_safe_stream(stream: Any) -> Any:
    """Windows 控制台/管道可能以 GBK 编码输出，日志含非 GBK 字符（如 ²）时
    写控制台会抛 UnicodeEncodeError 并可能导致进程崩溃。
    这里将非 UTF-8 流包装为 UTF-8 + backslashreplace 容错输出。"""
    encoding = getattr(stream, "encoding", None) or ""
    if "utf" in encoding.lower():
        return stream
    try:
        buffer = getattr(stream, "buffer", None)
        if buffer is None:
            return stream
        return io.TextIOWrapper(
            buffer, encoding="utf-8", errors="backslashreplace", line_buffering=True
        )
    except Exception:
        return stream


def setup_logging() -> None:
    """配置日志系统"""
    # 移除默认的处理器
    logger.remove()

    # 添加控制台输出（UTF-8 容错，避免 Windows GBK 编码崩溃）
    logger.add(
        _utf8_safe_stream(sys.stdout),
        level=settings.log_level,
        format=settings.log_format,
        colorize=True,
        backtrace=settings.debug,
        diagnose=settings.debug,
    )

    # 添加文件输出
    log_file = LOG_DIR / "app.log"
    logger.add(
        log_file,
        level=settings.log_level,
        format=settings.log_format,
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        encoding="utf-8",
        errors="backslashreplace",
        backtrace=True,
        diagnose=True,
    )

    # 错误日志单独存储
    error_log_file = LOG_DIR / "error.log"
    logger.add(
        error_log_file,
        level="ERROR",
        format=settings.log_format,
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        encoding="utf-8",
        errors="backslashreplace",
        backtrace=True,
        diagnose=True,
    )

    logger.info(f"Logging configured with level: {settings.log_level}")


def get_logger(name: str = "") -> Any:
    """获取带上下文的 logger"""
    return logger.bind(name=name)


# 拦截标准库日志
class InterceptHandler:
    """将标准库日志拦截到 loguru"""

    def write(self, message: str) -> None:
        if message.strip():
            logger.opt(depth=1, exception=False).info(message.strip())

    def flush(self) -> None:
        pass
