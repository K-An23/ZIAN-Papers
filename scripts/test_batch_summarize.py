#!/usr/bin/env python3
"""
批量总结并发逻辑试跑脚本（示例集试跑）

模拟前端 doBatchSummarize 的 Worker 池并发调度：
1. 从 /api/v1/papers/search 获取少量论文（默认 2 篇）
2. 以可配置并发数同时调用 /api/v1/papers/{id}/summarize
3. 实时记录每篇论文的处理结果到日志文件

用法:
    python scripts/test_batch_summarize.py --concurrency 2 --size 2
    python scripts/test_batch_summarize.py --concurrency 5 --size 5 --conference arxiv
"""

import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from tqdm import tqdm

# --------------------------------------------------------------------------- #
# 路径与日志
# --------------------------------------------------------------------------- #
PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
LOG_FILE = LOG_DIR / f"batch_summarize_test_{TIMESTAMP}.log"


def log(msg: str) -> None:
    """同时输出到控制台和日志文件。"""
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


# --------------------------------------------------------------------------- #
# API 客户端
# --------------------------------------------------------------------------- #
API_BASE = os.environ.get("ZIAN_API_BASE", "http://localhost:8000/api/v1")


async def fetch_papers(client: httpx.AsyncClient, conference: str, size: int) -> list[dict[str, Any]]:
    """获取少量论文用于试跑。"""
    params: dict[str, Any] = {"page": 1, "size": size}
    if conference and conference != "all":
        params["conference"] = conference
    resp = await client.get(f"{API_BASE}/papers/search", params=params)
    resp.raise_for_status()
    payload = resp.json()
    return payload.get("data", {}).get("items", []) or []


async def summarize_one(
    client: httpx.AsyncClient,
    paper: dict[str, Any],
    index: int,
    total: int,
    options: dict[str, Any],
    pbar: tqdm,
) -> dict[str, Any]:
    """总结单篇论文，返回结果字典。"""
    paper_id = paper.get("id") or paper.get("paper_id", "")
    source_lib = paper.get("source_lib") or paper.get("conference", "")
    title = (paper.get("title") or "")[:40]

    if not paper_id or not source_lib:
        log(f"  [{index + 1}/{total}] 跳过：无法确定 paper_id 或 source_lib ({paper_id}/{source_lib})")
        pbar.update(1)
        return {"paper_id": paper_id, "success": False, "reason": "missing_id_or_lib"}

    url = f"{API_BASE}/papers/{paper_id}/summarize"
    params = {"conference": source_lib}
    t0 = time.time()
    try:
        resp = await client.post(url, params=params, json=options, timeout=120)
        elapsed = time.time() - t0
        body = resp.json()
        success = body.get("success", False)
        summary = (body.get("data") or {}).get("raw_response") or (body.get("data") or {}).get("summary", "")
        status = "✅ 成功" if success and summary else "❌ 业务失败"
        log(f"  [{index + 1}/{total}] {status} ({elapsed:.1f}s) {title}  -> {summary[:60]}...")
        pbar.update(1)
        return {
            "paper_id": paper_id,
            "success": success,
            "elapsed": round(elapsed, 2),
            "summary_preview": summary[:120],
            "message": body.get("message", ""),
        }
    except Exception as exc:  # noqa: BLE001
        elapsed = time.time() - t0
        log(f"  [{index + 1}/{total}] ❌ 请求异常 ({elapsed:.1f}s) {title}  -> {exc}")
        pbar.update(1)
        return {"paper_id": paper_id, "success": False, "elapsed": round(elapsed, 2), "error": str(exc)}


# --------------------------------------------------------------------------- #
# Worker 池（与前端 doBatchSummarize 完全一致的调度模型）
# --------------------------------------------------------------------------- #
async def worker(
    papers: list[dict[str, Any]],
    next_index: list[int],
    client: httpx.AsyncClient,
    options: dict[str, Any],
    pbar: tqdm,
    total: int,
) -> None:
    while next_index[0] < len(papers):
        idx = next_index[0]
        next_index[0] += 1
        await summarize_one(client, papers[idx], idx, total, options, pbar)


async def run(concurrency: int, size: int, conference: str, force: bool) -> int:
    """主入口，返回退出码。"""
    log("=" * 70)
    log(f"批量总结并发试跑  concurrency={concurrency}  size={size}  conference={conference}  force={force}")
    log(f"API_BASE = {API_BASE}")
    log(f"日志文件 = {LOG_FILE}")
    log("=" * 70)

    options: dict[str, Any] = {
        "temperature": 0.3,
        "max_tokens": 8192,
        "force": force,
    }

    async with httpx.AsyncClient() as client:
        # 1. 获取论文
        log("正在获取论文列表...")
        try:
            papers = await fetch_papers(client, conference, size)
        except Exception as exc:  # noqa: BLE001
            log(f"❌ 获取论文列表失败: {exc}")
            return 1
        if not papers:
            log("⚠️  未获取到任何论文，试跑终止。")
            return 1
        total = len(papers)
        log(f"获取到 {total} 篇论文，开始并发总结（并发数 {concurrency}）...\n")

        # 2. 并发总结
        t_start = time.time()
        next_index = [0]
        with tqdm(total=total, desc="总结进度", file=sys.stdout) as pbar:
            tasks = [
                worker(papers, next_index, client, options, pbar, total)
                for _ in range(min(concurrency, total))
            ]
            await asyncio.gather(*tasks)
        elapsed_total = time.time() - t_start

        log(f"\n全部完成，总耗时 {elapsed_total:.1f}s（平均 {elapsed_total / total:.1f}s/篇）")
        log(f"详细日志见: {LOG_FILE}")
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="批量总结并发逻辑试跑（示例集）")
    p.add_argument("--concurrency", type=int, default=2, help="并发数（默认 2）")
    p.add_argument("--size", type=int, default=2, help="试跑论文数量（默认 2）")
    p.add_argument("--conference", type=str, default="all", help="会议/数据源（默认 all）")
    p.add_argument("--force", action="store_true", help="强制重新总结（绕过缓存）")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    code = asyncio.run(
        run(
            concurrency=args.concurrency,
            size=args.size,
            conference=args.conference,
            force=args.force,
        )
    )
    sys.exit(code)
