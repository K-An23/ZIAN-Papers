"""AI 日报候选内容的去重、规则评分与可解释入选依据。"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List
from urllib.parse import urlsplit, urlunsplit


class BriefingRankingService:
    """在不依赖 LLM 的前提下提供稳定、可解释的日报内容筛选。"""

    _SOURCE_WEIGHTS = {
        "OpenAI News": 1.00,
        "Anthropic News": 1.00,
        "Google DeepMind": 0.95,
        "Hugging Face Daily Papers": 0.90,
        "arXiv API": 0.85,
        "GitHub Trending": 0.80,
        "TechCrunch AI": 0.70,
        "Hacker News": 0.65,
    }
    _METRIC_SCALES = {
        "Hacker News": 300.0,
        "Hugging Face Daily Papers": 100.0,
        "GitHub Trending": 1_000.0,
    }

    def rank(
        self,
        items: Iterable[Dict[str, Any]],
        limit: int | None,
        topic_terms: Iterable[str] | None = None,
    ) -> List[Dict[str, Any]]:
        """URL/标题去重后按可解释规则稳定排序，并限制最终展示量。"""
        unique_items = self.deduplicate(items)
        terms = [term.lower().strip() for term in (topic_terms or []) if term.strip()]
        for item in unique_items:
            item["selection"] = self._selection(item, terms)
            item["selection_score"] = round(item["selection"]["score"], 1)
        unique_items.sort(
            key=lambda item: (
                item["selection_score"],
                item.get("published_at") or item.get("collected_at") or "",
                item.get("title", ""),
            ),
            reverse=True,
        )
        return unique_items if limit is None else unique_items[:limit]

    def deduplicate(self, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """按规范化 URL 和标题 token 去重，并合并重复条目的来源信息。"""
        kept: List[Dict[str, Any]] = []
        urls: set[str] = set()
        title_keys: set[str] = set()
        for raw_item in items:
            item = dict(raw_item)
            normalized_url = self._normalize_url(str(item.get("url") or ""))
            title_key = self._title_key(str(item.get("title") or ""))
            if not title_key:
                continue
            if normalized_url and normalized_url in urls:
                continue
            if title_key in title_keys:
                continue
            item["source_attributions"] = list(dict.fromkeys(
                item.get("source_attributions") or [item.get("source", "未知来源")]
            ))
            item["url"] = normalized_url or item.get("url", "#")
            urls.add(normalized_url)
            title_keys.add(title_key)
            kept.append(item)
        return kept

    def _selection(self, item: Dict[str, Any], topic_terms: List[str]) -> Dict[str, Any]:
        source = str(item.get("source") or "")
        source_key = self._source_key(source)
        source_score = self._SOURCE_WEIGHTS.get(source_key, 0.55)
        metric_score = self._metric_score(item)
        freshness_score = self._freshness_score(item)
        topic_score = self._topic_score(item, topic_terms)
        score = 100 * (
            0.35 * source_score
            + 0.30 * metric_score
            + 0.25 * freshness_score
            + 0.10 * topic_score
        )

        reasons: List[str] = []
        if source_score >= 0.95:
            reasons.append("官方发布")
        elif metric_score >= 0.7:
            reasons.append("来源内高热度")
        if freshness_score >= 0.75:
            reasons.append("近 12 小时采集")
        if topic_score >= 0.9 and topic_terms:
            reasons.append("匹配关注主题")
        if not reasons:
            reasons.append("公开来源收录")
        return {"score": score, "reasons": reasons}

    def _metric_score(self, item: Dict[str, Any]) -> float:
        source = self._source_key(str(item.get("source") or ""))
        scale = self._METRIC_SCALES.get(source)
        if not scale:
            return 0.5
        metric = str(item.get("metric") or "")
        match = re.search(r"([\d,.]+)", metric)
        if not match:
            return 0.35
        value = float(match.group(1).replace(",", ""))
        return min(math.log1p(value) / math.log1p(scale), 1.0)

    @staticmethod
    def _freshness_score(item: Dict[str, Any]) -> float:
        raw_time = item.get("published_at") or item.get("collected_at")
        if not raw_time:
            return 0.45
        try:
            parsed = datetime.fromisoformat(str(raw_time).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            hours_ago = max(0.0, (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds() / 3600)
            return math.exp(-hours_ago / 36)
        except ValueError:
            return 0.45

    @staticmethod
    def _topic_score(item: Dict[str, Any], topic_terms: List[str]) -> float:
        if not topic_terms:
            return 0.5
        content = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        return 1.0 if any(term in content for term in topic_terms) else 0.35

    @staticmethod
    def _source_key(source: str) -> str:
        """归并同一来源的日榜/周榜等展示后缀，确保使用同一评分标尺。"""
        return source.split(" (", maxsplit=1)[0]

    @staticmethod
    def _normalize_url(value: str) -> str:
        """仅保留可安全跳转的 HTTP(S) 绝对 URL。"""
        if not value:
            return ""
        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
            return ""
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))

    @staticmethod
    def _title_key(value: str) -> str:
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.lower())
