"""桌面 agent 总结产物读取服务（只读，不抓取、不调用 LLM）。

架构约定：抓取与 AI 总结全部由桌面端 agent（WorkBuddy）完成，本系统退化为纯展示层。
agent 将总结文件投递到 `settings.agent_summary_path`（默认 backend/cache/agent/summary），
本服务只负责读取并做防御性校验，供前端可视化使用。

文件布局（由 agent 维护）：
    summary/
    ├── trend_state.json          ★ 主看板：热点主题 + 热度变化
    ├── daily/YYYY-MM-DD.json     每日总结
    ├── weekly/YYYY-Www.json      周报
    └── monthly/YYYY-MM.json      月报

设计原则：所有读取都必须是"容错"的。文件可能缺失、可能正在被 agent 写入
（读到半截 JSON）、可能字段不全——这些情况一律返回结构化错误而不是抛异常，
避免一个坏文件让整个看板白屏。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)

# 文件名白名单校验：只允许严格的日期/周期格式，防止路径穿越（如 ../../etc/passwd）
_DAILY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WEEKLY_RE = re.compile(r"^\d{4}-W\d{2}$")
_MONTHLY_RE = re.compile(r"^\d{4}-\d{2}$")

_TREND_FILENAME = "trend_state.json"


class AgentSummaryService:
    """读取桌面 agent 投递的总结文件。"""

    def __init__(self) -> None:
        self.root = settings.agent_summary_path

    # ------------------------------------------------------------------
    # 基础读取
    # ------------------------------------------------------------------

    def _read_json(self, path: Path) -> Dict[str, Any]:
        """安全读取一个 JSON 文件。

        返回统一结构：{"ok": bool, "data": ..., "error": str, "path": str}
        绝不抛异常——文件缺失、损坏、正在写入都只反映为 ok=False。
        """
        result: Dict[str, Any] = {"ok": False, "data": None, "error": "", "path": str(path)}
        if not path.exists():
            result["error"] = "文件不存在（agent 尚未生成）"
            return result
        try:
            raw = path.read_text(encoding="utf-8-sig")  # 容忍 BOM
        except OSError as exc:
            result["error"] = f"读取失败：{exc}"
            return result
        try:
            result["data"] = json.loads(raw)
            result["ok"] = True
        except json.JSONDecodeError as exc:
            # agent 正在写入时最容易撞到这里：文件写了一半。
            result["error"] = f"JSON 解析失败（可能正在写入）：{exc}"
            logger.warning("agent 总结文件解析失败：path={}，error={}", path, exc)
        return result

    def _list_periods(self, subdir: str, pattern: re.Pattern[str]) -> List[str]:
        """列出某个子目录下合法的周期标识，按倒序返回（最新在前）。"""
        directory = self.root / subdir
        if not directory.is_dir():
            return []
        names: List[str] = []
        for item in directory.glob("*.json"):
            stem = item.stem
            if pattern.match(stem):
                names.append(stem)
        return sorted(names, reverse=True)

    def _file_meta(self, path: Path) -> Dict[str, Any]:
        """返回文件的写入时间与陈旧天数，供前端区分"最新"与"回退展示中的旧数据"。"""
        meta: Dict[str, Any] = {"written_at": None, "age_days": None}
        try:
            stat = path.stat()
        except OSError:
            return meta
        written = datetime.fromtimestamp(stat.st_mtime).astimezone()
        meta["written_at"] = written.isoformat(timespec="seconds")
        meta["age_days"] = (datetime.now().astimezone() - written).days
        return meta

    def status(self) -> Dict[str, Any]:
        """报告投递箱的整体状态，供前端判断"agent 是否在正常工作"。"""
        trend_path = self.root / _TREND_FILENAME
        trend_info = self._read_json(trend_path)
        daily = self._list_periods("daily", _DAILY_RE)
        weekly = self._list_periods("weekly", _WEEKLY_RE)
        monthly = self._list_periods("monthly", _MONTHLY_RE)

        latest_mtime: Optional[str] = None
        if trend_path.exists():
            try:
                latest_mtime = (
                    datetime.fromtimestamp(trend_path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
                )
            except OSError:
                latest_mtime = None

        return {
            "root": str(self.root),
            "root_exists": self.root.is_dir(),
            "trend_state_available": trend_info["ok"],
            "trend_state_error": trend_info["error"],
            "trend_state_updated_at": latest_mtime,
            "counts": {"daily": len(daily), "weekly": len(weekly), "monthly": len(monthly)},
            "latest": {
                "daily": daily[0] if daily else None,
                "weekly": weekly[0] if weekly else None,
                "monthly": monthly[0] if monthly else None,
            },
        }

    # ------------------------------------------------------------------
    # 主看板：趋势状态
    # ------------------------------------------------------------------

    def get_trend_state(self) -> Dict[str, Any]:
        """读取主看板数据：当前热点主题与热度变化。

        返回原始文件内容 + 服务端补充的派生信息（如按 trend 分组的统计），
        并保证 topics 恒为数组，便于前端直接渲染。
        """
        info = self._read_json(self.root / _TREND_FILENAME)
        trend_meta = self._file_meta(self.root / _TREND_FILENAME)
        payload: Dict[str, Any] = {
            "available": info["ok"],
            "error": info["error"] if not info["ok"] else "",
            "source_path": info["path"],
            "schema": None,
            "as_of": None,
            "updated_at": None,
            "window_days": None,
            "topics": [],
            "stats": {},
            "written_at": trend_meta["written_at"],
            "age_days": trend_meta["age_days"],
            "stale": bool(trend_meta["age_days"] is not None and trend_meta["age_days"] > 2),
        }
        if not info["ok"] or not isinstance(info["data"], dict):
            return payload

        data = info["data"]
        topics = data.get("topics")
        if not isinstance(topics, list):
            topics = []

        normalized: List[Dict[str, Any]] = []
        for item in topics:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            history = item.get("history")
            if not isinstance(history, list):
                history = []
            history = [h for h in history if isinstance(h, (int, float))]
            heat = item.get("heat")
            if not isinstance(heat, (int, float)):
                heat = history[-1] if history else 0
            trend = item.get("trend")
            if trend not in ("rising", "stable", "falling"):
                trend = "stable"
            evidence = item.get("evidence")
            if not isinstance(evidence, list):
                evidence = []
            normalized.append({
                "name": name.strip(),
                "heat": heat,
                "trend": trend,
                "days_seen": item.get("days_seen") if isinstance(item.get("days_seen"), int) else len(history),
                "history": history,
                "evidence": [str(e) for e in evidence if isinstance(e, (str, int, float))],
                "note": item.get("note") if isinstance(item.get("note"), str) else "",
                # 派生字段：前端据此判断趋势线是否具备足够数据点
                "history_points": len(history),
                "change": (history[-1] - history[0]) if len(history) >= 2 else 0,
            })

        normalized.sort(key=lambda t: t["heat"], reverse=True)

        payload.update({
            "schema": data.get("schema"),
            "as_of": data.get("as_of"),
            "updated_at": data.get("updated_at"),
            "window_days": data.get("window_days"),
            "topics": normalized,
            "stats": data.get("stats") if isinstance(data.get("stats"), dict) else {},
        })
        return payload

    # ------------------------------------------------------------------
    # 日/周/月总结
    # ------------------------------------------------------------------

    def get_daily(self, target: Optional[str] = None) -> Dict[str, Any]:
        """读取每日总结；target 缺省时取最新一天。"""
        return self._get_period("daily", _DAILY_RE, target, "date")

    def get_weekly(self, target: Optional[str] = None) -> Dict[str, Any]:
        """读取周报；target 缺省时取最新一周。"""
        return self._get_period("weekly", _WEEKLY_RE, target, "period")

    def get_monthly(self, target: Optional[str] = None) -> Dict[str, Any]:
        """读取月报；target 缺省时取最新一月。"""
        return self._get_period("monthly", _MONTHLY_RE, target, "period")

    def _get_period(
        self,
        subdir: str,
        pattern: re.Pattern[str],
        target: Optional[str],
        key: str,
    ) -> Dict[str, Any]:
        available = self._list_periods(subdir, pattern)
        resolved = target
        if resolved is None:
            resolved = available[0] if available else None
        elif not pattern.match(resolved):
            return {
                "available": False,
                "error": f"{subdir} 标识格式不合法，期望如 {self._example(subdir)}",
                "period": target,
                "data": None,
                "available_periods": available,
            }

        if resolved is None:
            return {
                "available": False,
                "error": f"暂无 {subdir} 总结（agent 尚未生成）",
                "period": None,
                "data": None,
                "available_periods": [],
            }

        path = self.root / subdir / f"{resolved}.json"
        info = self._read_json(path)
        meta = self._file_meta(path)
        # 陈旧判定：日报超过 2 天、周报超过 10 天、月报超过 40 天未更新，
        # 视为"agent 可能已停止投递"。前端据此提示用户，而不是默默展示旧数据。
        stale_after = {"daily": 2, "weekly": 10, "monthly": 40}.get(subdir, 7)
        age = meta["age_days"]
        return {
            "available": info["ok"],
            "error": info["error"] if not info["ok"] else "",
            "period": resolved,
            key: resolved,
            "data": info["data"] if info["ok"] else None,
            "available_periods": available,
            "written_at": meta["written_at"],
            "age_days": age,
            # 是否为"非当前周期"的展示（前端需标注真实周期，不可假装最新）
            "is_latest": resolved == (available[0] if available else None),
            "stale": bool(age is not None and age > stale_after),
        }

    @staticmethod
    def _example(subdir: str) -> str:
        return {
            "daily": "2026-09-18",
            "weekly": "2026-W38",
            "monthly": "2026-09",
        }.get(subdir, "YYYY-MM-DD")


_agent_summary_service: Optional[AgentSummaryService] = None


def get_agent_summary_service() -> AgentSummaryService:
    """获取 agent 总结读取服务实例（单例）。"""
    global _agent_summary_service
    if _agent_summary_service is None:
        _agent_summary_service = AgentSummaryService()
    return _agent_summary_service
