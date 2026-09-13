"""统一记录应用内后台任务的状态与日志。"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)


class BackgroundTaskService:
    """将所有可追踪后台任务持久化到显式目录，供系统配置页展示。"""

    _TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

    def __init__(self) -> None:
        self.root_dir = settings.base_dir / "logs" / "background_tasks"
        self.tasks_dir = self.root_dir / "tasks"
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.tasks_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def create_task(
        self,
        task_type: str,
        title: str,
        *,
        total: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
    ) -> str:
        """创建任务快照和对应日志文件，返回任务 ID。"""
        task_id = task_id or uuid.uuid4().hex[:16]
        now = datetime.now().isoformat()
        task = {
            "id": task_id,
            "type": task_type,
            "title": title,
            "status": "pending",
            "progress": 0,
            "processed": 0,
            "total": total,
            "succeeded": 0,
            "failed": 0,
            "skipped": 0,
            "message": "等待开始…",
            "current_item": None,
            "error": None,
            "cancel_requested": False,
            "metadata": metadata or {},
            "created_at": now,
            "started_at": None,
            "ended_at": None,
            "updated_at": now,
            "log_file": self._log_path(task_id).name,
        }
        self._write_task(task)
        self.log(task_id, "INFO", f"任务已创建：{title}")
        return task_id

    def update_task(self, task_id: str, **values: Any) -> Optional[Dict[str, Any]]:
        """更新任务状态并立即持久化，支持在处理每一项后调用。"""
        with self._lock:
            task = self._read_task(task_id)
            if task is None:
                return None
            task.update({key: value for key, value in values.items() if value is not None})
            if task.get("status") == "running" and not task.get("started_at"):
                task["started_at"] = datetime.now().isoformat()
            if task.get("status") in self._TERMINAL_STATUSES and not task.get("ended_at"):
                task["ended_at"] = datetime.now().isoformat()
            total = task.get("total")
            processed = task.get("processed", 0)
            if total and "progress" not in values:
                task["progress"] = min(100, int(processed * 100 / total))
            task["updated_at"] = datetime.now().isoformat()
            self._write_task(task)
            return task

    def complete(self, task_id: str, message: str = "任务完成") -> None:
        self.update_task(task_id, status="completed", progress=100, message=message)
        self.log(task_id, "INFO", message)

    def fail(self, task_id: str, error: str) -> None:
        self.update_task(task_id, status="failed", message=error, error=error)
        self.log(task_id, "ERROR", error)

    def cancel(self, task_id: str) -> Optional[Dict[str, Any]]:
        """请求取消一个正在运行/等待中的任务；实际停止由任务循环轮询 `is_cancel_requested` 后自行退出。"""
        with self._lock:
            task = self._read_task(task_id)
            if task is None:
                return None
            if task.get("status") in self._TERMINAL_STATUSES:
                return task
            task["cancel_requested"] = True
            task["updated_at"] = datetime.now().isoformat()
            self._write_task(task)
        self.log(task_id, "INFO", "已收到取消请求，任务将在处理完当前项后停止")
        return task

    def is_cancel_requested(self, task_id: str) -> bool:
        task = self._read_task(task_id)
        return bool(task and task.get("cancel_requested"))

    def cancelled(self, task_id: str, message: str = "任务已取消") -> None:
        self.update_task(task_id, status="cancelled", message=message)
        self.log(task_id, "INFO", message)

    def log(self, task_id: str, level: str, message: str) -> None:
        """追加单条任务日志；日志失败不得影响实际后台工作。"""
        try:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with self._log_path(task_id).open("a", encoding="utf-8") as handle:
                handle.write(f"{timestamp} | {level.upper():<7} | {message}\n")
        except OSError as exc:
            logger.warning(f"写入后台任务日志失败 [{task_id}]: {exc}")

    def list_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        tasks = [task for path in self.tasks_dir.glob("*.json") if (task := self._read_path(path))]
        return sorted(tasks, key=lambda task: task.get("created_at", ""), reverse=True)[:limit]

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._read_task(task_id)

    def find_active_task(self, task_type: str) -> Optional[Dict[str, Any]]:
        """查找指定类型中尚未结束的任务（最近创建的一个）。

        任务状态持久化在磁盘上，因此该查询既能发现本次进程内启动的任务，
        也能发现同一进程里由其它入口（定时任务 / 接口）启动的任务。
        """
        candidates = [
            task
            for task in self.list_tasks(limit=200)
            if task.get("type") == task_type
            and task.get("status") not in self._TERMINAL_STATUSES
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda task: task.get("created_at", ""))

    def get_logs(self, task_id: str, limit: int = 300) -> List[str]:
        path = self._log_path(task_id)
        if not path.exists():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]

    def _task_path(self, task_id: str) -> Path:
        return self.tasks_dir / f"{task_id}.json"

    def _log_path(self, task_id: str) -> Path:
        return self.root_dir / f"{task_id}.log"

    def _read_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._read_path(self._task_path(task_id))

    @staticmethod
    def _read_path(path: Path) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _write_task(self, task: Dict[str, Any]) -> None:
        path = self._task_path(task["id"])
        temp_path = path.with_suffix(".tmp")
        with self._lock:
            temp_path.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
            temp_path.replace(path)


_background_task_service = BackgroundTaskService()


def get_background_task_service() -> BackgroundTaskService:
    """获取进程内共享的后台任务可观测服务。"""
    return _background_task_service
