"""轻量级滑动窗口限流器，用于保护有严格 RPM 限制的模型调用。"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict


class SlidingWindowRateLimiter:
    """基于滑动窗口的线程安全限流器。

    仅用于进程内保护调用节奏，不做跨进程/跨实例的分布式限流。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: Dict[str, Deque[float]] = {}

    def acquire(self, key: str, limit_per_minute: int, timeout: float = 60.0) -> bool:
        """获取一次调用配额；成功返回 True，超时未获取到返回 False。

        Args:
            key: 限流维度标识（通常为模型名）。
            limit_per_minute: 每 60 秒允许的最大请求次数。
            timeout: 最长等待时间（秒），避免无限阻塞调用方。
        """
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                window = self._windows.setdefault(key, deque())
                now = time.monotonic()
                while window and now - window[0] >= 60.0:
                    window.popleft()
                if len(window) < limit_per_minute:
                    window.append(now)
                    return True
                wait_seconds = 60.0 - (now - window[0])
            if time.monotonic() + wait_seconds > deadline:
                return False
            time.sleep(min(wait_seconds, 1.0))


_rate_limiter = SlidingWindowRateLimiter()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """获取全局共享的滑动窗口限流器单例。"""
    return _rate_limiter
