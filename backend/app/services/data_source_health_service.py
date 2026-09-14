"""数据源健康检查服务：对项目实际接入的外部数据源做真实的连通性探测。

严禁使用任何随机数/硬编码延迟来伪造连接状态——所有状态、延迟、错误信息均来自
真实网络请求的结果，探测失败时如实展示失败原因。

探测结果会缓存到本地文件（每 4 小时由定时任务刷新一次，见 app.services.crawl_scheduler），
接口默认只读缓存，不会因为用户打开页面而触发一次新的真实探测；
调用方可通过 force=True 主动触发一次立即探测并刷新缓存（用于"重新检测"按钮）。

并发优化：check_all_data_sources() 使用 ThreadPoolExecutor 并发探测所有数据源，
总耗时取决于最慢的单源，而非串行累加（原来约 40 秒，现在约 8-10 秒）。
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)

_TIMEOUT = 8.0
_USER_AGENT = "Mozilla/5.0 (compatible; ZIAN-Papers-Daily-Briefing/2.0)"
_QBITAI_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}
_CACHE_PATH = settings.base_dir / "cache" / "data_source_status.json"
_cache_lock = threading.Lock()


def _probe(name: str, method: str, url: str, **kwargs: Any) -> Dict[str, Any]:
    """对单个数据源发起一次真实探测请求，返回状态、延迟（毫秒）与错误信息。"""
    start = time.perf_counter()
    client_options: Dict[str, Any] = {
        "timeout": _TIMEOUT,
        "follow_redirects": True,
        "headers": kwargs.pop("headers", {"User-Agent": _USER_AGENT}),
    }
    if settings.rss_proxy and name == "量子位 RSS":
        client_options["proxy"] = settings.rss_proxy
    try:
        with httpx.Client(**client_options) as client:
            response = client.request(method, url, **kwargs)
        latency_ms = round((time.perf_counter() - start) * 1000)
        if response.status_code < 400:
            return {"status": "online", "latency_ms": latency_ms, "http_status": response.status_code, "error": ""}
        return {
            "status": "degraded",
            "latency_ms": latency_ms,
            "http_status": response.status_code,
            "error": f"HTTP {response.status_code}",
        }
    except httpx.TimeoutException as exc:
        latency_ms = round((time.perf_counter() - start) * 1000)
        logger.warning("数据源探测超时：name={}，url={}，error_type={}，proxy_enabled={}", name, url, type(exc).__name__, bool(settings.rss_proxy and name == "量子位 RSS"))
        return {"status": "offline", "latency_ms": latency_ms, "http_status": None, "error": f"请求超时（>{_TIMEOUT:.0f}s）"}
    except httpx.HTTPError as exc:
        latency_ms = round((time.perf_counter() - start) * 1000)
        detail = str(exc).strip() or type(exc).__name__
        logger.warning("数据源探测失败：name={}，url={}，error_type={}，reason={}，proxy_enabled={}", name, url, type(exc).__name__, detail, bool(settings.rss_proxy and name == "量子位 RSS"))
        return {"status": "offline", "latency_ms": latency_ms, "http_status": None, "error": detail}


def _probe_huggingface() -> Dict[str, Any]:
    """探测 Hugging Face Daily Papers：固定以 hf-mirror.com 镜像为准。

    实测本环境访问官方 huggingface.co 为确定性不可达（连接超时，连续多次均在
    12 秒左右失败，无随机性），镜像约 400ms 返回且可用，与日报抓取
    （daily_briefing_service._fetch_huggingface_papers）保持同一数据源。
    因此这里不再先探测官方、失败后再切镜像——那会让健康检查每次都白等一个
    超时窗口（原实现约 12 秒）。仅当镜像不可达时才回退探测官方，用于如实区分
    「镜像单点故障」与「HF 整体不可达」。
    """
    mirror = _probe("HF Mirror", "GET", "https://hf-mirror.com/api/daily_papers?limit=1")
    mirror["endpoint_used"] = "hf-mirror.com（镜像）"
    if mirror["status"] == "online":
        return mirror
    official = _probe("Hugging Face", "GET", "https://huggingface.co/api/daily_papers?limit=1")
    if official["status"] == "online":
        official["endpoint_used"] = "huggingface.co（官方）"
        official["error"] = ""
        return official
    mirror["status"] = "offline"
    mirror["error"] = f"镜像与官方源均不可达：镜像「{mirror['error']}」，官方「{official['error']}」"
    return mirror


def check_all_data_sources() -> List[Dict[str, Any]]:
    """并发探测项目中实际接入的所有外部数据源，返回真实状态列表。

    使用 ThreadPoolExecutor 并发发起探测请求，总耗时取决于最慢的单个数据源，
    而非串行累加（优化前约 40 秒，优化后约 8-10 秒，与 _TIMEOUT 基本对齐）。
    结果按预定义顺序返回，与串行版本保持一致。
    """
    # 定义各数据源的探测任务（source_id, meta, probe_fn）
    tasks = [
        (
            "arxiv",
            {
                "name": "arXiv API",
                "usage": "论文库主体抓取、主题库检索、AI 日报「论文精选」的主题补充报告",
                "endpoint": "export.arxiv.org/api/query",
            },
            lambda: _probe(
                "arXiv API", "GET",
                "https://export.arxiv.org/api/query?search_query=all:llm&start=0&max_results=1",
            ),
        ),
        (
            "hacker_news",
            {
                "name": "Hacker News API",
                "usage": "AI 日报「AI 热点」栏目，筛选 Top Stories 中的 AI 相关讨论",
                "endpoint": "hacker-news.firebaseio.com",
            },
            lambda: _probe(
                "Hacker News API", "GET",
                "https://hacker-news.firebaseio.com/v0/topstories.json",
            ),
        ),
        (
            "github_trending",
            {
                "name": "GitHub Trending",
                "usage": "AI 日报「开源动态」栏目，抓取当日热门开源仓库",
                "endpoint": "github.com/trending",
            },
            lambda: _probe(
                "GitHub Trending", "GET",
                "https://github.com/trending?since=daily",
            ),
        ),
        (
            "qbitai_rss",
            {
                "name": "量子位 RSS",
                "usage": "AI 日报「AI 热点」栏目，按北京时间全量抓取当天命中 AI 条件的文章",
                "endpoint": "www.qbitai.com/rss",
            },
            lambda: _probe("量子位 RSS", "GET", "https://www.qbitai.com/rss", headers=_QBITAI_HEADERS),
        ),
        (
            "huggingface_daily_papers",
            {
                "name": "Hugging Face Daily Papers",
                "usage": "AI 日报「论文精选」栏目，获取社区每日热度论文（固定走 hf-mirror 镜像，镜像不可达时回退官方）",
            },
            _probe_huggingface,
        ),
    ]

    # 并发执行所有探测任务，保留原始顺序
    order = {source_id: idx for idx, (source_id, _, _) in enumerate(tasks)}
    probe_results: Dict[str, Dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
        future_to_id = {
            executor.submit(probe_fn): source_id
            for source_id, _, probe_fn in tasks
        }
        for future in as_completed(future_to_id):
            source_id = future_to_id[future]
            try:
                probe_results[source_id] = future.result()
            except Exception as exc:
                probe_results[source_id] = {
                    "status": "offline",
                    "latency_ms": 0,
                    "http_status": None,
                    "error": str(exc),
                }

    results: List[Dict[str, Any]] = []
    for source_id, meta, _ in tasks:
        probe = probe_results.get(source_id, {"status": "offline", "error": "探测超时或未执行"})
        # HuggingFace 探测结果需要弹出 endpoint_used 字段作为 endpoint
        if source_id == "huggingface_daily_papers":
            meta["endpoint"] = probe.pop("endpoint_used", "hf-mirror.com（镜像）")
        results.append({"id": source_id, **meta, **probe})

    return results


def _read_cache() -> Optional[Dict[str, Any]]:
    """读取本地缓存的探测结果；文件不存在或损坏时返回 None。"""
    if not _CACHE_PATH.exists():
        return None
    try:
        return json.loads(_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"数据源状态缓存无法读取: {exc}")
        return None


def _write_cache(sources: List[Dict[str, Any]]) -> Dict[str, Any]:
    """将探测结果连同检测时间写入本地缓存文件，供后续请求直接复用。"""
    payload = {
        "checked_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "sources": sources,
    }
    with _cache_lock:
        _CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _CACHE_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def refresh_data_source_cache() -> Dict[str, Any]:
    """立即执行一次真实探测并刷新缓存；供定时任务与"重新检测"按钮调用。"""
    sources = check_all_data_sources()
    payload = _write_cache(sources)
    logger.info("数据源状态缓存已刷新")
    return payload


def get_data_source_status(force: bool = False) -> Dict[str, Any]:
    """获取数据源状态：默认只读取缓存，force=True 时立即重新探测并刷新缓存。

    首次调用若缓存不存在（例如刚部署、还未跑过定时任务），会自动做一次探测
    以避免页面无数据可展示。
    """
    if not force:
        cached = _read_cache()
        if cached is not None:
            return cached
    return refresh_data_source_cache()
