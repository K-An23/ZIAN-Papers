"""LLM 调用、Provider 缓存 Token 与业务快照缓存的可靠用量账本。"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

from app.config import settings


class LLMUsageService:
    """使用独立 SQLite 账本记录用量，支持多进程写入和旧 JSON 一次性迁移。"""

    def __init__(
        self,
        database_path: Path | None = None,
        legacy_json_path: Path | None = None,
    ) -> None:
        cache_dir = settings.base_dir / "cache"
        self._database_path = database_path or cache_dir / "llm_usage.db"
        # 显式指定测试/部署账本路径时，同目录下的旧文件才是其迁移源，避免误导入
        # 默认运行账本所在环境的历史数据。
        self._legacy_json_path = legacy_json_path or self._database_path.with_name("llm_usage.json")
        self._initialized = False

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    @staticmethod
    def _estimate_tokens(values: Iterable[str]) -> int:
        """返回统一标记为估算值的 Token 数。"""
        text = "".join(values)
        return max(1, round(len(text) / 3.0)) if text else 0

    def _connect(self) -> sqlite3.Connection:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._database_path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def _initialize(self) -> None:
        if self._initialized:
            return
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS llm_usage_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        event_type TEXT NOT NULL CHECK(event_type IN ('call', 'business_cache')),
                        provider TEXT NOT NULL DEFAULT '',
                        model TEXT NOT NULL DEFAULT '',
                        scenario TEXT NOT NULL DEFAULT '',
                        success INTEGER,
                        latency_ms INTEGER,
                        input_tokens INTEGER NOT NULL DEFAULT 0,
                        output_tokens INTEGER NOT NULL DEFAULT 0,
                        cache_read_tokens INTEGER NOT NULL DEFAULT 0,
                        cache_write_tokens INTEGER NOT NULL DEFAULT 0,
                        token_source TEXT NOT NULL DEFAULT '',
                        cache_result TEXT NOT NULL DEFAULT '',
                        error TEXT NOT NULL DEFAULT ''
                    )
                    """
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_llm_usage_events_timestamp "
                    "ON llm_usage_events(timestamp)"
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_llm_usage_events_type "
                    "ON llm_usage_events(event_type)"
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS llm_usage_metadata (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                migrated = connection.execute(
                    "SELECT value FROM llm_usage_metadata WHERE key = 'legacy_json_imported'"
                ).fetchone()
                if migrated is None:
                    self._import_legacy_json(connection)
                    connection.execute(
                        "INSERT INTO llm_usage_metadata(key, value) VALUES (?, ?)",
                        ("legacy_json_imported", self._now()),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        self._initialized = True

    def _import_legacy_json(self, connection: sqlite3.Connection) -> None:
        """在同一初始化事务中一次性导入旧 JSON，失败时中止而非丢失记录。"""
        if not self._legacy_json_path.exists():
            return
        try:
            payload = json.loads(self._legacy_json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"无法迁移旧 LLM 用量文件 {self._legacy_json_path}: {exc}"
            ) from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("events", []), list):
            raise RuntimeError(f"旧 LLM 用量文件格式无效: {self._legacy_json_path}")
        rows = [self._legacy_event_to_row(event) for event in payload["events"]]
        connection.executemany(
            """
            INSERT INTO llm_usage_events(
                timestamp, event_type, provider, model, scenario, success, latency_ms,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                token_source, cache_result, error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    @staticmethod
    def _legacy_event_to_row(event: Any) -> tuple[Any, ...]:
        if not isinstance(event, dict):
            raise RuntimeError("旧 LLM 用量文件含有非对象事件")
        event_type = event.get("type")
        if event_type not in {"call", "business_cache"}:
            raise RuntimeError(f"旧 LLM 用量文件含有未知事件类型: {event_type!r}")
        return (
            str(event.get("timestamp") or ""),
            event_type,
            str(event.get("provider") or ""),
            str(event.get("model") or ""),
            str(event.get("scenario") or ""),
            int(bool(event.get("success"))) if event_type == "call" else None,
            int(event.get("latency_ms") or 0),
            int(event.get("input_tokens") or 0),
            int(event.get("output_tokens") or 0),
            int(event.get("cache_read_tokens") or 0),
            int(event.get("cache_write_tokens") or 0),
            str(event.get("token_source") or ""),
            "hit" if event_type == "business_cache" else "",
            str(event.get("error") or "")[:500],
        )

    def _insert(self, values: Sequence[Any]) -> None:
        self._initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    INSERT INTO llm_usage_events(
                        timestamp, event_type, provider, model, scenario, success, latency_ms,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                        token_source, cache_result, error
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def record_call(
        self, *, provider: str, model: str, messages: List[Dict[str, str]],
        content: str = "", success: bool, latency_ms: int, error: str = "",
        input_tokens: int | None = None, output_tokens: int | None = None,
        cache_read_tokens: int | None = None, cache_write_tokens: int | None = None,
        scenario: str = "未标记调用",
    ) -> None:
        """记录一次 Provider 调用；Provider 返回的缓存 Token 只归属此类事件。"""
        resolved_input = input_tokens if input_tokens is not None else self._estimate_tokens(
            str(message.get("content", "")) for message in messages
        )
        resolved_output = output_tokens if output_tokens is not None else self._estimate_tokens([content])
        self._insert((
            self._now(), "call", provider, model, scenario, int(success), int(latency_ms),
            resolved_input, resolved_output, cache_read_tokens or 0, cache_write_tokens or 0,
            "provider" if input_tokens is not None or output_tokens is not None else "estimated",
            "", error[:500],
        ))

    def record_business_cache(
        self, *, scenario: str, model: str = "", provider: str = ""
    ) -> None:
        """兼容旧调用方：记录一次业务快照缓存命中。"""
        self._record_business_cache_result(
            scenario=scenario, cache_result="hit", model=model, provider=provider
        )

    def record_business_cache_miss(
        self, *, scenario: str, model: str = "", provider: str = ""
    ) -> None:
        """记录一次业务快照缓存未命中，使命中率分母等于真实查找次数。"""
        self._record_business_cache_result(
            scenario=scenario, cache_result="miss", model=model, provider=provider
        )

    def _record_business_cache_result(
        self, *, scenario: str, cache_result: str, model: str, provider: str
    ) -> None:
        self._insert((
            self._now(), "business_cache", provider, model, scenario, None, 0,
            0, 0, 0, 0, "", cache_result, "",
        ))

    def _events(self) -> List[Dict[str, Any]]:
        self._initialize()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM llm_usage_events ORDER BY id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def overview(self) -> Dict[str, Any]:
        events = self._events()
        calls = [event for event in events if event["event_type"] == "call"]
        business_cache_events = [
            event for event in events if event["event_type"] == "business_cache"
        ]
        successful = [event for event in calls if event["success"]]
        business_hits = [event for event in business_cache_events if event["cache_result"] == "hit"]
        business_misses = [event for event in business_cache_events if event["cache_result"] == "miss"]
        provider_cache = {
            "read_tokens": sum(int(event["cache_read_tokens"] or 0) for event in successful),
            "write_tokens": sum(int(event["cache_write_tokens"] or 0) for event in successful),
        }
        business_cache = {
            "hits": len(business_hits),
            "misses": len(business_misses),
            "lookups": len(business_cache_events),
        }
        business_cache["hit_rate"] = round(
            business_cache["hits"] / business_cache["lookups"] * 100, 1
        ) if business_cache["lookups"] else 0.0
        totals = {
            "requests": len(calls),
            "successful_requests": len(successful),
            "failed_requests": len(calls) - len(successful),
            "input_tokens": sum(int(event["input_tokens"] or 0) for event in successful),
            "output_tokens": sum(int(event["output_tokens"] or 0) for event in successful),
            "provider_cache_tokens": provider_cache,
            "business_cache": business_cache,
            # 兼容第一阶段字段；新消费者应使用两个命名空间字段。
            "cache_read_tokens": provider_cache["read_tokens"],
            "cache_write_tokens": provider_cache["write_tokens"],
            "business_cache_hits": business_cache["hits"],
            "cache_hit_rate": business_cache["hit_rate"],
        }
        totals["total_tokens"] = totals["input_tokens"] + totals["output_tokens"]

        by_model: Dict[tuple[str, str], Dict[str, Any]] = defaultdict(lambda: {
            "requests": 0, "success": 0, "failed": 0, "input_tokens": 0,
            "output_tokens": 0, "provider_cache_read_tokens": 0,
            "provider_cache_write_tokens": 0, "last_called_at": "", "estimated_requests": 0,
        })
        for event in calls:
            key = (event["provider"] or "未知", event["model"] or "未指定")
            item = by_model[key]
            item["requests"] += 1
            item["success"] += int(bool(event["success"]))
            item["failed"] += int(not bool(event["success"]))
            item["input_tokens"] += int(event["input_tokens"] or 0)
            item["output_tokens"] += int(event["output_tokens"] or 0)
            item["provider_cache_read_tokens"] += int(event["cache_read_tokens"] or 0)
            item["provider_cache_write_tokens"] += int(event["cache_write_tokens"] or 0)
            item["estimated_requests"] += int(event["token_source"] == "estimated")
            item["last_called_at"] = max(item["last_called_at"], event["timestamp"] or "")
        models = [
            {"provider": provider, "model": model, **data,
             "total_tokens": data["input_tokens"] + data["output_tokens"]}
            for (provider, model), data in sorted(by_model.items())
        ]

        today = datetime.now().astimezone().date().isoformat()
        today_calls = [event for event in calls if (event["timestamp"] or "")[:10] == today]
        by_scenario: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "requests": 0, "success": 0, "failed": 0, "total_tokens": 0, "models": set(),
        })
        for event in today_calls:
            item = by_scenario[event["scenario"] or "未标记调用"]
            item["requests"] += 1
            item["success"] += int(bool(event["success"]))
            item["failed"] += int(not bool(event["success"]))
            item["total_tokens"] += int(event["input_tokens"] or 0) + int(event["output_tokens"] or 0)
            item["models"].add(f"{event['provider'] or '未知'} · {event['model'] or '未指定'}")
        today_totals = {
            "requests": len(today_calls),
            "successful_requests": sum(int(bool(event["success"])) for event in today_calls),
            "failed_requests": sum(int(not bool(event["success"])) for event in today_calls),
            "total_tokens": sum(
                int(event["input_tokens"] or 0) + int(event["output_tokens"] or 0)
                for event in today_calls
            ),
        }
        return {
            "totals": totals,
            "models": models,
            "today": {
                "date": today,
                "totals": today_totals,
                "scenarios": [
                    {"scenario": scenario, **data, "models": sorted(data["models"])}
                    for scenario, data in sorted(
                        by_scenario.items(), key=lambda item: (-item[1]["requests"], item[0])
                    )
                ],
                "recent_calls": [
                    {
                        "timestamp": event["timestamp"],
                        "scenario": event["scenario"] or "未标记调用",
                        "provider": event["provider"] or "未知",
                        "model": event["model"] or "未指定",
                        "success": bool(event["success"]),
                        "latency_ms": event["latency_ms"] or 0,
                        "total_tokens": int(event["input_tokens"] or 0) + int(event["output_tokens"] or 0),
                        "error": event["error"] or "",
                    }
                    for event in reversed(today_calls[-50:])
                ],
            },
            "token_note": "Provider 未返回 usage 时按文本长度估算 Token。Provider cache Token 与业务快照缓存独立统计；业务命中率 = 命中 ÷（命中 + 未命中）。",
        }


_usage_service = LLMUsageService()


def get_llm_usage_service() -> LLMUsageService:
    return _usage_service
