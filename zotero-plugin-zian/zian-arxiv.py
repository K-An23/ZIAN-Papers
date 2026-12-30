#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
外部论文库检索入库（Phase 6）。

职责：**只跟论文池打交道**（`arxiv.db`）。
  · 检索：本地池优先（16 万篇），命中太少才去打 arXiv（有硬限流，实测 406/429）
  · 导入：把新论文 INSERT/UPDATE 进论文池
它**不管** Zotero 那边有没有条目、也不管插件自有库里的 ZIAN 字段 ——
条目与自有库由插件自己负责（插件建好条目后从池里把字段导进自有库）。

为什么不用后端 HTTP 接口
------------------------
ZIAN 后端有 `POST /api/v1/arxiv/search` 和 `/import`，但那条路要求后端常驻；
这里直接调 arXiv API 并自己写池，不依赖任何常驻进程。

两条入口
--------
  1. 命令行：直接检索并导入
       python zian-arxiv.py search "GRPO" --max 20
       python zian-arxiv.py import --query "GRPO" --theme "GRPO·理论基础" --limit 5
  2. 请求文件（供插件调用）：
       <profile>/zian-arxiv-request.json  ->  <profile>/zian-arxiv-result.json
     ⚠️ 解耦后**不再依赖常驻执行器**：插件自己 spawn
     `python zian-arxiv.py handle --path <请求文件>`，跑完读结果文件。
     （旧做法是 `start-executor.ps1` 起一个常驻进程轮询那个文件 —— 忘了开就"点了没反应"，
      那两个脚本已删除。）

安全
----
· 只做 INSERT（新论文）+ UPDATE（主题等字段），**绝不 DELETE**
· 参数化 SQL（不拼字符串）
· 幂等：已存在的 id 只更新缺失字段，不重复插入
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".probe-omni"))

def _resolve_zian_db():
    env_db = (os.environ.get("ZIAN_ARXIV_DB") or "").strip()
    if env_db:
        return os.path.abspath(env_db)
    candidates = [
        os.path.join(HERE, "..", "backend", "db", "arxiv.db"),
        os.path.join(HERE, "..", "..", "ZIAN-Papers-system", "backend", "db", "arxiv.db"),
    ]
    for cand in candidates:
        full = os.path.abspath(cand)
        if os.path.exists(full):
            return full
    return os.path.abspath(candidates[-1])


ZIAN_DB = _resolve_zian_db()

# 请求/结果文件放在 **Zotero 数据目录下的 zian 子目录**（本机 = D:\zotero_data\zian）：
# 插件（跑在 Zotero 里）与这个脚本都能确定地算出同一个路径，
# 避免"插件写到 A、脚本读 B"这种最难查的问题。
#
# 2026-09-28 变更：原来是放 **Zotero profile**（C 盘）。用户要求"下载副本或者任何的中间产物
# 不要存到C盘，存在D盘的一个区域即可"，所以插件的 dataPath() 与这里的默认值一起挪到数据目录。
# 旧路径仍然兼容：`--profile` 覆盖时按老规则 join（见 main 里的处理）。
DEFAULT_DATA_DIR = r"D:\zotero_data\zian"
REQ_NAME = "arxiv-request.json"
RES_NAME = "arxiv-result.json"
REQ_PATH = os.path.join(DEFAULT_DATA_DIR, REQ_NAME)
RES_PATH = os.path.join(DEFAULT_DATA_DIR, RES_NAME)

ARXIV_API = "http://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"
UA = "ZIAN-Papers/1.0 (local research tool; +https://arxiv.org)"

# 候选地址按顺序轮试。**必须 https 优先**：后端的实测结论是部分网络对
# export.arxiv.org 的明文 HTTP 连接直接 RST（或像这里一样返回 406），
# https 与 arxiv.org 备用节点往往可用。
API_CANDIDATES = [
    "https://export.arxiv.org/api/query",
    "https://arxiv.org/api/query",
    "http://export.arxiv.org/api/query",
]


def _http_get(url, timeout=30):
    """取一个 URL，返回 bytes。

    优先用 httpx（后端依赖，实测稳定）；没有就退回 urllib。
    arXiv 对 UA 敏感，两处都带 UA。
    """
    try:
        import httpx
    except ImportError:
        httpx = None
    if httpx is not None:
        r = httpx.get(url, timeout=timeout, headers={"User-Agent": UA},
                      follow_redirects=True)
        if r.status_code != 200:
            raise RuntimeError("HTTP %d" % r.status_code)
        return r.content
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# arXiv 的限流现象（实测，2026-09）：
#   · 连发几次请求后开始返回 406（不是标准的限流码，但确实是限流表现）
#   · 再密集一点变 429
#   · 换个 User-Agent 完全没用（试了 5 种），所以不是 UA/WAF 问题，就是限流
#   · 触发后连"换 max_results=1"都还是 406，过一段时间会自己恢复
# 因此这里必须"慢 + 退避"，而不是靠换地址或加大重试次数硬打。
ARXIV_MIN_INTERVAL = 3.5      # 每次请求之间至少间隔（arXiv 官方建议 3 秒）
_last_call = [0.0]


def _throttle():
    now = time.monotonic()
    delta = now - _last_call[0]
    if delta < ARXIV_MIN_INTERVAL:
        time.sleep(ARXIV_MIN_INTERVAL - delta)
    _last_call[0] = time.monotonic()


def arxiv_get(url, attempts=4):
    """带节流与指数退避的 GET。对 406/429/5xx 退避重试。"""
    import random
    errs = []
    for i in range(attempts):
        _throttle()
        try:
            return _http_get(url)
        except Exception as e:
            msg = str(e)
            errs.append("第 %d 次: %s" % (i + 1, msg[:90]))
            # 406/429/5xx 才值得退避重试；404 之类直接失败
            if not re.search(r"HTTP (406|429|5\d\d)", msg):
                raise
            if i < attempts - 1:
                wait = (2 ** (i + 1)) + random.uniform(0, 1.5)
                time.sleep(wait)
    raise RuntimeError("arXiv 持续拒绝（疑似限流）：" + "；".join(errs))


# ---------------------------------------------------------------- arXiv API

def _text(node, path):
    el = node.find(path)
    return (el.text or "").strip() if el is not None and el.text else ""


def arxiv_search(query, max_results=20, start=0, sort="relevance"):
    """查 arXiv，返回论文列表（只做网络读取，不写库）。"""
    sort_map = {
        "relevance": "relevance",
        "submitted": "submittedDate",
        "updated": "lastUpdatedDate",
    }
    params = {
        "search_query": "all:" + query if ":" not in query else query,
        "start": str(start),
        "max_results": str(max(1, min(200, max_results))),
        "sortBy": sort_map.get(sort, "relevance"),
        "sortOrder": "descending",
    }
    url_qs = urllib.parse.urlencode(params)
    raw = None
    errs = []
    for base in API_CANDIDATES:
        url = base + "?" + url_qs
        try:
            raw = arxiv_get(url)
            break
        except Exception as e:
            # 每个候选都要记下来：之前只留最后一个，结果 https 失败的真正原因被
            # 后面的 http 406 覆盖，排查时完全看不到线索（踩过）
            errs.append("%s -> %s: %s" % (base, type(e).__name__, str(e)[:160]))
            continue
    if raw is None:
        raise RuntimeError("arXiv API 全部候选地址都失败：\n  " + "\n  ".join(errs))
    root = ET.fromstring(raw)
    out = []
    for e in root.findall(ATOM + "entry"):
        id_url = _text(e, ATOM + "id")
        m = re.search(r"abs/([^v]+)(v\d+)?$", id_url)
        aid = m.group(1) if m else id_url
        authors = []
        for a in e.findall(ATOM + "author"):
            nm = _text(a, ATOM + "name")
            if nm:
                authors.append({"name": nm})
        cats = [c.get("term") for c in e.findall(ATOM + "category") if c.get("term")]
        prim = e.find(ARXIV_NS + "primary_category")
        primary = prim.get("term") if prim is not None else (cats[0] if cats else "")
        pdf = ""
        for ln in e.findall(ATOM + "link"):
            if ln.get("title") == "pdf" or ln.get("type") == "application/pdf":
                pdf = ln.get("href") or ""
        if not pdf and aid:
            pdf = "https://arxiv.org/pdf/" + aid
        pub = _text(e, ATOM + "published")
        out.append({
            "id": aid,
            "title": re.sub(r"\s+", " ", _text(e, ATOM + "title")),
            "abstract": re.sub(r"\s+", " ", _text(e, ATOM + "summary")),
            "authors": authors,
            "published": pub,
            "year": int(pub[:4]) if pub[:4].isdigit() else None,
            "updated": _text(e, ATOM + "updated"),
            "primary_category": primary,
            "categories": cats,
            "pdf_url": pdf,
            "abs_url": "https://arxiv.org/abs/" + aid if aid else "",
            "journal_ref": _text(e, ARXIV_NS + "journal_ref"),
            "doi": _text(e, ARXIV_NS + "doi"),
            "comment": _text(e, ARXIV_NS + "comment"),
        })
    return out


# ---------------------------------------------------------------- ZIAN 本地检索
#
# 为什么必须有本地检索：arXiv 的 API 有硬限流（实测连发几次就 406/429，
# 换 UA 无用），而 ZIAN 库里已经有 168473 篇论文 —— 想找的很多东西其实已经在本地了。
# 本地检索零网络、无限流、而且标题/摘要都是库里已经清洗过的。
# 所以检索的默认路径是"先本地、没有再打 arXiv"。

def zian_get(paper_id):
    """按 id 从 ZIAN 取一篇论文的元数据（用于"按 id 导入"时不依赖 arXiv）。"""
    pid = (paper_id or "").strip()
    if not pid:
        return None
    con = sqlite3.connect("file:%s?mode=ro" % ZIAN_DB.replace("\\", "/"), uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        r = con.execute("SELECT id, title, abstract, theme, year, pdf_url, doi, venue "
                        "FROM papers WHERE id=?", (pid,)).fetchone()
    finally:
        con.close()
    if r is None:
        return None
    return {
        "id": r["id"],
        "title": r["title"] or "",
        "abstract": (r["abstract"] or "")[:1200],
        "year": r["year"],
        "theme": r["theme"] or "",
        "pdf_url": r["pdf_url"] or "",
        "doi": r["doi"] or "",
        "venue": r["venue"] or "",
        "in_zian": True,
        "source": "zian",
    }


def local_search(query, max_results=30):
    """在 ZIAN 的 papers 表里做关键词检索（SQL LIKE，无网络）。"""
    q = (query or "").strip()
    if not q:
        return []
    con = sqlite3.connect("file:%s?mode=ro" % ZIAN_DB.replace("\\", "/"), uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        # 每个词都要命中（AND），这样多词查询能自然收窄
        words = [w for w in re.split(r"\s+", q) if w]
        where = []
        params = []
        for w in words:
            where.append("(title LIKE ? OR abstract LIKE ? OR keywords LIKE ?)")
            like = "%" + w.replace("%", "").replace("_", "") + "%"
            params.extend([like, like, like])
        sql = ("SELECT id, title, abstract, theme, year, pdf_url, doi, authors, venue "
               "FROM papers WHERE " + " AND ".join(where) +
               " ORDER BY (CASE WHEN title LIKE ? THEN 0 ELSE 1 END), "
               "COALESCE(citation_count,0) DESC LIMIT ?")
        params.append("%" + words[0] + "%")
        params.append(int(max_results))
        rows = con.execute(sql, params).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        out.append({
            "id": r["id"],
            "title": r["title"] or "",
            "abstract": (r["abstract"] or "")[:1200],
            "year": r["year"],
            "theme": r["theme"] or "",
            "pdf_url": r["pdf_url"] or "",
            "doi": r["doi"] or "",
            "venue": r["venue"] or "",
            "in_zian": True,
            "source": "zian",
        })
    return out

def _cols(con, table):
    return {r[1] for r in con.execute("PRAGMA table_info(%s)" % table)}


def import_papers(papers, theme="", dry_run=False, backup=True):
    """安全保护：外部论文池 (arxiv.db) 为只读。

    仅在 dry_run=True 时通过 SQLite 只读连接预演差异；
    禁止直接对外部论文池执行 INSERT/UPDATE/commit。
    """
    if not dry_run:
        raise RuntimeError(
            "安全保护：外部论文池 (arxiv.db) 为只读，已禁止旧脚本直接 INSERT/UPDATE 写入。"
            "如需查看差异请加 --dry-run；实际入库请通过 Zotero 插件宿主或安全队列导入。"
        )
    if not os.path.exists(ZIAN_DB):
        raise RuntimeError(f"找不到外部论文池数据库：{ZIAN_DB}（可用环境变量 ZIAN_ARXIV_DB 指定）")
    db_uri = "file:" + urllib.parse.quote(ZIAN_DB.replace("\\", "/")) + "?mode=ro"
    con = sqlite3.connect(db_uri, uri=True, timeout=60)
    con.row_factory = sqlite3.Row
    try:
        have = _cols(con, "papers")
        added = updated = skipped = 0
        ids = []
        for p in papers:
            pid = (p.get("id") or "").strip()
            if not pid:
                skipped += 1
                continue
            ids.append(pid)
            row = con.execute("SELECT * FROM papers WHERE id=?", (pid,)).fetchone()
            if row is None:
                if dry_run:
                    added += 1
                    continue
                fields = {
                    "id": pid,
                    "title": p.get("title") or "",
                    "abstract": p.get("abstract") or "",
                    "authors": json.dumps(p.get("authors") or [], ensure_ascii=False)
                    if "authors" in have else None,
                    "published_date": (p.get("published") or "")[:10],
                    "year": p.get("year"),
                    "pdf_url": p.get("pdf_url") or "",
                    "doi": p.get("doi") or "",
                    "theme": theme or "",
                }
                use = {k: v for k, v in fields.items() if k in have and v is not None}
                cols = ", ".join(use.keys())
                ph = ", ".join(":" + k for k in use.keys())
                con.execute("INSERT INTO papers (%s) VALUES (%s)" % (cols, ph), use)
                added += 1
            else:
                # 已存在：只补空字段（不覆盖用户/AI 已有内容）+ 补主题
                sets, params = [], {}
                for k, v in (("theme", theme or ""), ("abstract", p.get("abstract") or ""),
                             ("pdf_url", p.get("pdf_url") or ""), ("title", p.get("title") or "")):
                    if k not in have or not v:
                        continue
                    cur = row[k] if k in row.keys() else ""
                    if not str(cur or "").strip():
                        sets.append("%s = :%s" % (k, k))
                        params[k] = v
                if theme:
                    cur_theme = str(row["theme"] or "") if "theme" in row.keys() else ""
                    if theme not in [x.strip() for x in cur_theme.split("|") if x.strip()]:
                        newt = "|".join(sorted(set([x for x in cur_theme.split("|") if x.strip()] + [theme])))
                        sets.append("theme = :newtheme")
                        params["newtheme"] = newt
                if sets:
                    if not dry_run:
                        con.execute("UPDATE papers SET %s WHERE id = :pid" % ", ".join(sets),
                                    dict(params, pid=pid))
                    updated += 1
                else:
                    skipped += 1
        if not dry_run:
            con.commit()
        return {"added": added, "updated": updated, "skipped": skipped, "ids": ids}
    finally:
        con.close()


# ---------------------------------------------------------------- 执行器入口

def _write_result(res, res_path=None):
    """结果是**原子写**：先写 .tmp 再 replace，避免插件读到写了一半的 JSON。"""
    res_path = res_path or RES_PATH
    os.makedirs(os.path.dirname(res_path), exist_ok=True)
    tmp = res_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    os.replace(tmp, res_path)
    return res


def handle_request(path=REQ_PATH, res_path=None):
    """处理插件写的请求文件，结果写到 res_path。"""
    res_path = res_path or path.replace(REQ_NAME, RES_NAME)
    with open(path, "r", encoding="utf-8-sig") as f:
        req = json.load(f)
    action = (req.get("action") or "").strip()
    res = {"ts": time.time(), "action": action, "requestTs": req.get("ts")}

    if action == "search":
        src = (req.get("source") or "auto").strip()
        query = req.get("query") or ""
        mx = int(req.get("max") or 20)
        papers = []
        err = None
        if src in ("auto", "zian"):
            papers = local_search(query, mx)
        # auto：本地命中太少（<3）才去打 arXiv；local 模式永不外网
        if (not papers or len(papers) < 3) and src in ("auto", "arxiv"):
            try:
                remote = arxiv_search(query, mx, int(req.get("start") or 0),
                                      req.get("sort") or "relevance")
                # 本地已有的不重复列（标 in_zian=True 让前端去重）
                seen = {p["id"] for p in papers}
                for p in remote:
                    p["source"] = "arxiv"
                    if p["id"] not in seen:
                        papers.append(p)
                        seen.add(p["id"])
            except Exception as e:
                err = "%s: %s" % (type(e).__name__, str(e)[:300])
                if not papers:
                    # 本地也没有、arXiv 又被限流：如实报告，不要假装成功
                    res.update({"ok": False, "error": err, "papers": []})
                    return _write_result(res, res_path)
        res.update({"ok": True, "count": len(papers), "papers": papers,
                    "partial": bool(err), "remoteError": err})

    elif action == "import":
        papers = req.get("papers") or []
        theme = req.get("theme") or ""
        r = import_papers(papers, theme=theme)
        res.update({"ok": True, **r, "theme": theme})

    else:
        res.update({"ok": False, "error": "未知 action: %r" % action})

    return _write_result(res, res_path)


# ---------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="只检索，不写库")
    s.add_argument("query")
    s.add_argument("--max", type=int, default=20)
    s.add_argument("--source", choices=["auto", "zian", "arxiv"], default="auto",
                   help="auto=先本地再 arXiv；zian=只本地；arxiv=只外网")
    s.add_argument("--json", action="store_true")

    im = sub.add_parser("import", help="检索并导入 ZIAN")
    im.add_argument("--query")
    im.add_argument("--ids", help="直接给 arXiv id（逗号分隔），跳过检索")
    im.add_argument("--theme", default="", help="导入后落到哪个主题（留空则不设主题）")
    im.add_argument("--limit", type=int, default=5)
    im.add_argument("--dry-run", action="store_true")

    hr = sub.add_parser("handle", help="处理插件写的请求文件（执行器用）")
    hr.add_argument("--path", default=REQ_PATH)
    hr.add_argument("--profile", help="Zotero profile 目录（默认内置真实路径）")

    args = ap.parse_args()

    if args.cmd == "search":
        if args.source == "zian":
            papers = local_search(args.query, args.max)
        elif args.source == "arxiv":
            papers = arxiv_search(args.query, args.max)
        else:
            papers = local_search(args.query, args.max)
            if len(papers) < 3:
                try:
                    seen = {p["id"] for p in papers}
                    for p in arxiv_search(args.query, args.max):
                        p["source"] = "arxiv"
                        if p["id"] not in seen:
                            papers.append(p)
                            seen.add(p["id"])
                except Exception as e:
                    print("（arXiv 检索失败，只给出本地结果：%s）" % str(e)[:140])
        if args.json:
            print(json.dumps(papers, ensure_ascii=False, indent=1))
        else:
            for p in papers:
                src = p.get("source") or "?"
                print("%-14s [%s] %s  (%s)" % (p["id"], src, p["title"][:70], p.get("year") or "?"))
            print("\n共 %d 条" % len(papers))
        return 0

    if args.cmd == "import":
        if args.ids:
            papers = []
            for pid in [x.strip() for x in args.ids.split(",") if x.strip()]:
                # 先看 ZIAN 里有没有 —— 有就直接用库里的元数据。
                # 这样即使 arXiv 被限流（实测很容易触发），按 id 导入依然能用。
                local = zian_get(pid)
                if local:
                    papers.append(local)
                    continue
                try:
                    got = arxiv_search("id:" + pid, 1)
                except Exception as e:
                    print("取不到 %s：%s" % (pid, str(e)[:160]))
                    continue
                if got:
                    papers.append(got[0])
                else:
                    print("取不到 %s" % pid)
            papers = papers[:args.limit] if args.limit else papers
        else:
            papers = arxiv_search(args.query, args.limit)
        if not papers:
            print("没有检索到论文")
            return 1
        r = import_papers(papers, theme=args.theme, dry_run=args.dry_run)
        print("新增 %d，更新 %d，跳过 %d" % (r["added"], r["updated"], r["skipped"]))
        if args.theme:
            print("主题：%s" % args.theme)
        for p in papers[:10]:
            print("  %-14s %s" % (p["id"], p["title"][:70]))
        if args.dry_run:
            print("（dry-run，未真正写库）")
        return 0

    if args.cmd == "handle":
        p = args.path
        if args.profile:
            # 兼容旧调用：--profile 既可能是"数据目录"也可能是老的 profile 目录，
            # 两种都按"目录 + 文件名"join，并且优先找新名字、找不到再试老名字。
            p = os.path.join(args.profile, REQ_NAME)
        r = handle_request(p)
        print(json.dumps({k: v for k, v in r.items() if k != "papers"}, ensure_ascii=False))
        return 0 if r.get("ok") else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
