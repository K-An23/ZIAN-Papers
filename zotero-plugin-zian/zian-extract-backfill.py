#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
结构化抽取的回填脚本（补齐"抽取退化"的论文）。

背景（实测发现）：924 篇有 extraction_data 的论文里，**109 篇的 `extract.metadata` 是空的**。
这看起来像"这些论文没有可抽的实体"，但抽样重跑（max_tokens 4096 → 8192）显示
**6 篇里 5 篇立刻产出了实体**：

    2501.16937  0 → 46 条（模型 12 / 基线 13 / 指标 8 / 数据集 13）
    2502.15010  0 → 43 条
    2503.07067  0 → 55 条
    2502.19301  0 → 0   条（这篇是真的没有这类实体）

根因同 max_tokens 截断：推理模型的思考过程吃掉预算，模型没来得及输出 JSON；
而 `paper_extractor` 只在日志里 ERROR、返回值仍是 `success: True`，
所以**这种退化是完全静默的**——不主动查库根本发现不了。

这个脚本只做一件事：找出"八点结构齐全但结构化抽取为空"的论文，只重跑抽取那一步。
**不重跑八点总结**（那一步是好的，重跑纯属浪费钱）。

用法：
  python zian-extract-backfill.py --dry-run     # 先看有多少篇要回填
  python zian-extract-backfill.py --limit 10    # 小批验证
  python zian-extract-backfill.py               # 全量
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import sys
import time
from datetime import datetime

BACKEND = r"E:\ZIAN-Papers-system\backend"
ZIAN_DB = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "zian-extract-backfill-state.json")

sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
os.chdir(BACKEND)

TH = "theme IS NOT NULL AND TRIM(theme)<>''"


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def load_summarizer():
    """加载 zian-summarize.py 里的工具函数（它模块级不跑 argparse，可安全 import）。"""
    spec = importlib.util.spec_from_file_location("zs", os.path.join(HERE, "zian-summarize.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def connect_rw():
    import sqlite3
    con = sqlite3.connect(ZIAN_DB, timeout=60)
    con.row_factory = sqlite3.Row
    return con


def find_targets(only_empty_meta=True):
    """找出需要回填的论文。"""
    from zian_read import open_zian
    zs = load_summarizer()
    con = open_zian()
    out = []
    for r in con.execute("SELECT id, title, summary, abstract, extraction_data FROM papers "
                         "WHERE " + TH).fetchall():
        s = r["summary"] or ""
        has8 = ("## 1." in s and "## 8." in s)
        if not has8:
            continue
        ed = r["extraction_data"]
        if not (ed or "").strip():
            out.append((r["id"], r["title"] or "", s, r["abstract"] or "", None))
            continue
        try:
            d = json.loads(ed)
        except Exception:
            out.append((r["id"], r["title"] or "", s, r["abstract"] or "", None))
            continue
        md = (d.get("extract") or {}).get("metadata")
        if only_empty_meta and not md:
            out.append((r["id"], r["title"] or "", s, r["abstract"] or "", d))
    con.close()
    return out


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--rpm", type=int, default=10)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--all-missing", action="store_true",
                    help="连完全没有 extraction_data 的也一起回填（默认只补 metadata 为空的）")
    args = ap.parse_args()

    targets = find_targets(only_empty_meta=not args.all_missing)
    log("需要回填的论文: %d 篇" % len(targets))
    if args.limit:
        targets = targets[:args.limit]
        log("本次限 %d 篇" % len(targets))
    if not targets:
        log("没有需要回填的")
        return 0

    if args.dry_run:
        for pid, title, _, _, _ in targets[:20]:
            log("  %-14s %s" % (pid, title[:64]))
        if len(targets) > 20:
            log("  …另有 %d 篇" % (len(targets) - 20))
        log("dry-run 结束（预计 %d 次 LLM 调用）" % len(targets))
        return 0

    from app.services.settings_service import SettingsService
    from app.services.paper_extractor import extract_paper_content
    zs = load_summarizer()

    svc = SettingsService()
    dbm = svc.get_daily_briefing_model()
    cfg = svc.build_llm_config(getattr(dbm, "api_profile_id", None), getattr(dbm, "model_name", None))
    log("LLM: model=%s" % getattr(cfg, "model_name", "?"))

    zs.backup_db()
    limiter = zs.RateLimiter(args.rpm)
    sem = asyncio.Semaphore(max(1, args.workers))
    wcon = connect_rw()
    wlock = asyncio.Lock()

    st = {"done": {}, "failed": {}}
    if os.path.exists(STATE_PATH):
        try:
            st = json.load(open(STATE_PATH, encoding="utf-8"))
        except Exception:
            pass

    ok = fail = skip = 0

    async def one(pid, title, summary, abstract, prev):
        nonlocal ok, fail, skip
        if pid in st.get("done", {}):
            skip += 1
            return
        async with sem:
            last = None
            for attempt in range(1, args.retries + 1):
                try:
                    await limiter.wait()
                    ext = await extract_paper_content(
                        title=title, summary=summary[:20000], abstract=abstract,
                        temperature=0.2, max_tokens=8192, llm_config=cfg,
                        usage_scenario="ZIAN 结构化抽取回填")
                    if not ext.get("success"):
                        raise RuntimeError(str(ext.get("error")) + " " + str(ext.get("message", ""))[:80])
                    data = ext.get("data") or {}
                    md = data.get("metadata") or []
                    if not md:
                        # 重跑仍然空：可能这篇真的没有这类实体。
                        # 不当失败处理（否则会无限重试），但要记下来供人工判断。
                        st.setdefault("empty_after_retry", {})[pid] = \
                            datetime.now().isoformat(timespec="seconds")
                        async with wlock:
                            pass
                        log("  ○ %s 重跑后仍为空（可能是真的没有这类实体）" % pid)
                        st.setdefault("done", {})[pid] = {"at": datetime.now().isoformat(timespec="seconds"),
                                                          "meta": 0}
                        json.dump(st, open(STATE_PATH, "w", encoding="utf-8"),
                                  ensure_ascii=False, indent=1)
                        ok += 1
                        return
                    # 写回：只替换 extract 部分，保留原 sections 与其他字段
                    newd = dict(prev) if isinstance(prev, dict) else {}
                    newd["extract"] = data
                    meta = dict(newd.get("meta") or {})
                    meta["extract_at"] = datetime.now().isoformat(timespec="seconds")
                    meta["extract_model"] = getattr(cfg, "model_name", "")
                    newd["meta"] = meta
                    payload = json.dumps(newd, ensure_ascii=False)
                    async with wlock:
                        wcon.execute("UPDATE papers SET extraction_data=? WHERE id=?", (payload, pid))
                        # core_question 原来为空就补上
                        cq = str(data.get("core_question") or "").strip()
                        if cq:
                            cur = wcon.execute("SELECT core_question FROM papers WHERE id=?",
                                               (pid,)).fetchone()
                            if cur is not None and not (cur[0] or "").strip():
                                wcon.execute("UPDATE papers SET core_question=? WHERE id=?", (cq, pid))
                        wcon.commit()
                    st.setdefault("done", {})[pid] = {"at": datetime.now().isoformat(timespec="seconds"),
                                                      "meta": len(md)}
                    json.dump(st, open(STATE_PATH, "w", encoding="utf-8"),
                              ensure_ascii=False, indent=1)
                    ok += 1
                    log("✓ %s  metadata %d 条" % (pid, len(md)))
                    return
                except Exception as e:
                    last = "%s: %s" % (type(e).__name__, str(e)[:120])
                    log("✗ %s 第 %d 次: %s" % (pid, attempt, last))
                    if attempt < args.retries:
                        await asyncio.sleep(2 ** attempt)
            st.setdefault("failed", {})[pid] = {"error": last,
                                                "at": datetime.now().isoformat(timespec="seconds")}
            json.dump(st, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            fail += 1

    t0 = time.time()
    try:
        await asyncio.gather(*[one(*t) for t in targets])
    finally:
        wcon.close()
    log("回填完成：成功 %d，失败 %d，跳过 %d，耗时 %.1f 分钟"
        % (ok, fail, skip, (time.time() - t0) / 60))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
