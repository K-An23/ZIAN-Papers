#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
一次性迁移：把旧库里的 ZIAN 字段搬进**插件自有库**（`zian-store.sqlite`）。

为什么需要它
------------
解耦（v0.11.0）之后，ZIAN 的字段住在插件自有库里（`zian_papers` / `zian_themes`），
而历史数据（1054 篇的八点总结、抽取结果、人工修订、26 份主题调研报告）还在
`arxiv.db` 里。插件本身有"懒导入"（打开哪篇导哪篇）与一个批量导入入口，
但用户明确说了：**这是一次性的事，直接帮他搬掉，不要留设置/按钮**。
所以做成这个脚本 —— 一次跑完，之后就靠插件的懒导入。

它读什么、写什么
----------------
读（都是只读快照，绝不写）：
  · `zotero.sqlite` —— 条目的 key、`extra` 里的 `ZIAN:<id>` 标记、集合归属
    （Zotero 正开着时必须快照读：活库是 WAL 模式且被独占）
  · `arxiv.db`      —— 1054 篇的题录/总结/抽取/人工列，以及 theme_analysis / theme_stats
  · `custom_libraries/theme_keywords.json` / `theme_groups.json` —— 主题关键词与分组
写：
  · `<Zotero 数据目录>\\zian\\zian-store.sqlite`（写前先备份一份）

主题怎么算（必须与插件的 computeThemes 逐字一致）
------------------------------------------------
主题 = **作用域内叶子文件夹的相对路径**（`ZIAN-Papers/DPO/免参考与margin` → `DPO·免参考与margin`）；
非叶子（有子文件夹的，如 `DPO`）只是分类目录，不算主题；一篇挂多个叶子 → 排序后用 `|` 连接。

用法
----
  python zian-store-migrate.py            # 预览：只算不写，打印统计与样例
  python zian-store-migrate.py --apply    # 真写
  python zian-store-migrate.py --verify   # 写完之后核对（可与 --apply 一起用）
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from zian_read import open_zian  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PROFILE = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
POOL = os.path.abspath(os.path.join(HERE, "..", "backend", "db", "arxiv.db"))
CUSTOM_LIB = os.path.abspath(os.path.join(HERE, "..", "backend", "db", "custom_libraries"))
ROOT_NAME = "ZIAN-Papers"

# **论文池列 → 插件库列**。注意方向：左边是池里的列名，右边是 zian-store.js 的列名
# （zian-store.js 的 COLMAP 写的是「库列 → paper 驼峰键」，两者方向不同，别抄错 ——
#  第一版就抄反了，表现是 `r["id"]` 报 "No item with that key"）。
POOL_TO_STORE = [
    ("id", "arxiv_id"),
    ("title", "title"),
    ("authors", "authors"),
    ("year", "year"),
    ("venue", "venue"),
    ("doi", "doi"),
    ("published_date", "published_date"),
    ("pdf_url", "pdf_url"),
    ("keywords", "keywords"),
    ("abstract", "abstract"),
    ("citation_count", "citation_count"),
    ("influential_citation_count", "influential_citation_count"),
    ("core_question", "core_question"),
    ("manual_phenomena", "manual_phenomena"),
    ("manual_solutions", "manual_solutions"),
    ("general_phenomena", "ai_phenomena"),
    ("method_solutions_json", "ai_method_solutions"),
    ("summary", "summary"),
    ("extraction_data", "extraction_json"),
    ("summary_provider", "summary_provider"),
    ("summary_model_name", "summary_model"),
]


def data_dir(profile=PROFILE):
    try:
        with open(os.path.join(profile, "prefs.js"), encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except OSError:
        return None
    m = re.search(r'user_pref\("extensions\.zotero\.dataDir",\s*"((?:[^"\\]|\\.)*)"\)', txt)
    return m.group(1).replace("\\\\", "\\") if m else None


def store_schema_from_js():
    """从 zian-store.js 里抽建表语句 —— **schema 的唯一真相在那个文件里**，不在这份脚本里。

    这样做的好处：以后插件改了表结构，迁移脚本自动跟上；不会有"脚本建的表和插件要的表不一致"
    这种最难查的问题（列名差一个字母，写入就会静默失败）。
    """
    src = open(os.path.join(HERE, "chrome", "content", "zian-store.js"), encoding="utf-8").read()
    stmts = re.findall(r"`(CREATE (?:TABLE|INDEX)[^`]+)`", src)
    if len(stmts) < 3:
        raise SystemExit("没能从 zian-store.js 里抽到建表语句（文件结构变了吗？）")
    return stmts


def ensure_schema(con):
    for s in store_schema_from_js():
        con.execute(s)
    con.execute("INSERT INTO zian_meta (k, v) VALUES ('schema_version', '1') "
                "ON CONFLICT(k) DO NOTHING")


# ---------------------------------------------------------------- Zotero 侧

def zotero_items(zotero_db):
    """(item_key, arxiv_id, [collectionID...]) —— 只取带 `ZIAN:<id>` 标记的常规条目。"""
    con = open_zian(zotero_db)          # 快照读（活库是 WAL + 独占）
    try:
        keys = {}
        for r in con.execute(
                "SELECT i.itemID, i.key, idv.value AS extra FROM items i "
                "JOIN itemData id ON id.itemID = i.itemID "
                "JOIN itemDataValues idv ON idv.valueID = id.valueID "
                "JOIN fields f ON f.fieldID = id.fieldID "
                "WHERE f.fieldName = 'extra'"):
            m = re.search(r"^\s*ZIAN:(\S+)\s*$", r["extra"] or "", re.M)
            if m:
                keys[r["itemID"]] = {"key": r["key"], "zianId": m.group(1)}

        cols = {}
        for r in con.execute("SELECT collectionID, itemID FROM collectionItems"):
            cols.setdefault(r["itemID"], []).append(r["collectionID"])
        allcols = {r["collectionID"]: {"name": r["collectionName"],
                                       "parent": r["parentCollectionID"]}
                   for r in con.execute("SELECT collectionID, collectionName, "
                                        "parentCollectionID FROM collections")}
        return keys, cols, allcols
    finally:
        con.close()


def compute_themes(cids, allcols, scope, root_id):
    """与插件 computeThemes 同一套规则：只认叶子、路径用 · 连接、多主题排序后 | 连接。"""
    kids = {}
    for cid, c in allcols.items():
        kids.setdefault(c["parent"], []).append(cid)

    def chain(cid):
        names = []
        cur = cid
        guard = 0
        while cur is not None and cur != root_id and guard < 64:
            c = allcols.get(cur)
            if not c:
                return None
            names.insert(0, c["name"])
            cur = c["parent"]
            guard += 1
        return names or None

    out = []
    for cid in cids:
        if cid not in scope:
            continue
        if kids.get(cid):          # 有子文件夹 → 只是分类目录，不算主题
            continue
        names = chain(cid)
        if names:
            out.append("·".join(names))
    return sorted(set(out))


# ---------------------------------------------------------------- 迁移

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真写库（默认只预览）")
    ap.add_argument("--verify", action="store_true", help="写完后核对")
    ap.add_argument("--store", help="插件库路径（默认从 Zotero prefs 的数据目录推）")
    ap.add_argument("--profile", default=PROFILE)
    ap.add_argument("--zotero-db", default=None)
    ap.add_argument("--overwrite", action="store_true",
                    help="连库里已有的非空字段一起覆盖（默认跳过已有内容的行）")
    args = ap.parse_args()

    dd = data_dir(args.profile)
    store = args.store or os.path.join(dd or "", "zian", "zian-store.sqlite")
    zotero_db = args.zotero_db or os.path.join(dd or "", "zotero.sqlite")
    print("插件库  : %s" % store)
    print("Zotero  : %s" % zotero_db)
    print("论文池  : %s" % POOL)
    if not os.path.exists(store):
        raise SystemExit("插件库不存在 —— 先启动一次 Zotero 让插件把库建出来。")
    if not os.path.exists(zotero_db):
        raise SystemExit("找不到 zotero.sqlite：%s" % zotero_db)

    # ---- 1. Zotero 侧：item_key ↔ arXiv id ↔ 主题（文件夹路径）
    t0 = time.time()
    keys, cols, allcols = zotero_items(zotero_db)
    print("\n[1] Zotero 快照：带 ZIAN 标记的条目 %d 条（%.1fs）" % (len(keys), time.time() - t0))
    roots = [cid for cid, c in allcols.items() if c["name"] == ROOT_NAME]
    if not roots:
        raise SystemExit("在集合表里找不到名为 %r 的根文件夹" % ROOT_NAME)
    root_id = roots[0]
    scope = set()
    stack = [root_id]
    while stack:
        cur = stack.pop()
        if cur in scope:
            continue
        scope.add(cur)
        for cid, c in allcols.items():
            if c["parent"] == cur:
                stack.append(cid)
    print("    作用域根 id=%d，作用域内集合 %d 个" % (root_id, len(scope)))

    item_theme = {}
    leaf_hit = 0
    for iid, info in keys.items():
        t = compute_themes(cols.get(iid, []), allcols, scope, root_id)
        item_theme[info["key"]] = "|".join(t)
        if t:
            leaf_hit += 1
    print("    算出主题的条目 %d / %d（其余没有挂在叶子文件夹上）" % (leaf_hit, len(keys)))

    # ---- 2. 论文池：字段 + 主题表
    pool = open_zian(POOL)
    try:
        have = {r[1] for r in pool.execute("PRAGMA table_info(papers)")}
        sel = [p for p, s in POOL_TO_STORE if p in have]
        # 池里的 theme 只用来"对比新旧主题算法是否等价"，**不搬**（库里的 theme 由文件夹路径决定）
        if "theme" in have and "theme" not in sel:
            sel.append("theme")
        zids = [info["zianId"] for info in keys.values()]
        params = {("z%d" % i): z for i, z in enumerate(zids)}
        inlist = ", ".join(":z%d" % i for i in range(len(zids)))
        rows = pool.execute("SELECT %s FROM papers WHERE id IN (%s)" % (", ".join(sel), inlist),
                            params).fetchall()
        print("\n[2] 论文池：命中 %d / %d 篇" % (len(rows), len(zids)))
        by_id = {r["id"]: r for r in rows}

        analyses = {}
        try:
            for r in pool.execute("SELECT theme, analysis_content, paper_count, updated_at "
                                  "FROM theme_analysis"):
                analyses[r["theme"]] = r
        except sqlite3.Error as e:
            print("    读 theme_analysis 失败（跳过）：%s" % e)
        stats = {}
        try:
            for r in pool.execute("SELECT theme, content, generated_at FROM theme_stats"):
                stats[r["theme"]] = r
        except sqlite3.Error as e:
            print("    读 theme_stats 失败（跳过）：%s" % e)
        print("    主题调研报告 %d 份，统计块 %d 个" % (len(analyses), len(stats)))
    finally:
        pool.close()

    # ---- 3. 主题关键词 / 分组
    keywords = {}
    groups = []
    try:
        with open(os.path.join(CUSTOM_LIB, "theme_keywords.json"), encoding="utf-8") as f:
            keywords = json.load(f) or {}
    except Exception as e:
        print("    读 theme_keywords.json 失败（跳过）：%s" % e)
    try:
        with open(os.path.join(CUSTOM_LIB, "theme_groups.json"), encoding="utf-8") as f:
            groups = (json.load(f) or {}).get("groups") or []
    except Exception as e:
        print("    读 theme_groups.json 失败（跳过）：%s" % e)

    def group_path(theme):
        own = [g for g in groups if theme in (g.get("theme_names") or [])]
        if not own:
            return ""
        chain, cur, guard = [], own[0], 0
        while cur and guard < 8:
            chain.insert(0, cur.get("name") or "")
            cur = next((g for g in groups if g.get("id") == cur.get("parent_id")), None)
            guard += 1
        return " › ".join([c for c in chain if c])

    # ---- 4. 组装要写的行
    now = datetime.now().isoformat(timespec="seconds")
    paper_rows = []
    missing_pool = 0
    theme_from_pool = 0
    for iid, info in keys.items():
        key = info["key"]
        r = by_id.get(info["zianId"])
        if not r:
            missing_pool += 1
            continue
        theme = item_theme.get(key) or (r["theme"] or "")
        if not item_theme.get(key) and r["theme"]:
            theme_from_pool += 1
        row = {"item_key": key, "library_id": 1, "theme": theme,
               "created_at": now, "updated_at": now}
        for pcol, scol in POOL_TO_STORE:
            if pcol in r.keys():
                row[scol] = r[pcol]
        paper_rows.append(row)
    print("\n[3] 组装：%d 行可写；池中未找到 %d 篇；"
          "主题回退用池里旧值 %d 篇" % (len(paper_rows), missing_pool, theme_from_pool))

    # 主题名与池里的旧主题对比（这是一次很强的核对：能看出主题规则是否等价）
    new_themes = set()
    for row in paper_rows:
        for t in str(row.get("theme") or "").split("|"):
            if t.strip():
                new_themes.add(t.strip())
    old_themes = set()
    for r in by_id.values():
        for t in str(r["theme"] or "").split("|"):
            if t.strip():
                old_themes.add(t.strip())
    only_new = sorted(new_themes - old_themes)
    only_old = sorted(old_themes - new_themes)
    print("    主题：新算法 %d 个 / 池里旧值 %d 个" % (len(new_themes), len(old_themes)))
    if only_new:
        print("    只在（新算法）里的：%s" % "、".join(only_new[:8]))
    if only_old:
        print("    只在（池里旧值）里的：%s" % "、".join(only_old[:8]))

    theme_rows = []
    all_theme_names = set(new_themes) | set(old_themes) | set(analyses) | set(stats) | set(keywords)
    counts = {}
    for row in paper_rows:
        for t in str(row.get("theme") or "").split("|"):
            if t.strip():
                counts[t.strip()] = counts.get(t.strip(), 0) + 1
    for t in sorted(all_theme_names):
        if not t.strip():
            continue
        a = analyses.get(t)
        s = stats.get(t)
        kw = keywords.get(t) or []
        theme_rows.append({
            "theme": t,
            "group_path": group_path(t),
            "keywords": json.dumps(kw, ensure_ascii=False) if isinstance(kw, list) else "",
            "paper_count": (a["paper_count"] if a and a["paper_count"] is not None
                            else counts.get(t, 0)),
            "analysis_md": (a["analysis_content"] if a else "") or "",
            "analysis_model": "池内旧报告" if a else "",
            "analysis_at": (a["updated_at"] if a else "") or "",
            "stats_md": (s["content"] if s else "") or "",
            "stats_at": (s["generated_at"] if s else "") or "",
            "source": "arxiv.db/theme_analysis" if a else ("local" if counts.get(t) else ""),
            "updated_at": now,
        })
    print("    主题行：%d 个（其中带调研报告 %d、带统计 %d、带关键词 %d）"
          % (len(theme_rows), sum(1 for x in theme_rows if x["analysis_md"]),
             sum(1 for x in theme_rows if x["stats_md"]),
             sum(1 for x in theme_rows if x["keywords"])))

    if not args.apply and not args.verify:
        print("\n（预览模式，未写库。加 --apply 真写。）")
        print("样例：")
        for row in paper_rows[:3]:
            print("   %s | %s | %s | 总结 %d 字符 | 主题 %s"
                  % (row["item_key"], row.get("arxiv_id"), (row.get("title") or "")[:38],
                     len(row.get("summary") or ""), row.get("theme")))
        return 0

    # ---- 5. 写库（先备份）
    bak = "%s.bak-migrate-%s" % (store, datetime.now().strftime("%Y%m%d%H%M%S"))
    shutil.copy(store, bak)
    print("\n[4] 已备份插件库 -> %s" % os.path.basename(bak))
    con = sqlite3.connect(store, timeout=60)
    con.execute("PRAGMA busy_timeout = 30000")
    try:
        ensure_schema(con)
        existing = {r[0]: r[1] for r in con.execute(
            "SELECT item_key, LENGTH(COALESCE(summary,'')) FROM zian_papers")}
        wrote = skipped = 0
        for row in paper_rows:
            k = row["item_key"]
            if k in existing and existing[k] and not args.overwrite:
                skipped += 1
                continue
            cols = list(row.keys())
            sql = ("INSERT INTO zian_papers (%s) VALUES (%s) "
                   "ON CONFLICT(item_key) DO UPDATE SET %s"
                   % (", ".join(cols), ", ".join("?" for _ in cols),
                      ", ".join("%s = excluded.%s" % (c, c) for c in cols if c != "item_key")))
            con.execute(sql, [row[c] for c in cols])
            wrote += 1
        twrote = 0
        for row in theme_rows:
            cols = list(row.keys())
            sql = ("INSERT INTO zian_themes (%s) VALUES (%s) "
                   "ON CONFLICT(theme) DO UPDATE SET %s"
                   % (", ".join(cols), ", ".join("?" for _ in cols),
                      ", ".join("%s = excluded.%s" % (c, c) for c in cols if c != "theme")))
            con.execute(sql, [row[c] for c in cols])
            twrote += 1
        con.commit()
        print("    写入论文 %d 行（跳过已有内容的 %d 行），主题 %d 行" % (wrote, skipped, twrote))
    finally:
        con.close()

    if args.verify:
        con = sqlite3.connect("file:%s?mode=ro" % store.replace("\\", "/"), uri=True, timeout=30)
        try:
            n = con.execute("SELECT COUNT(*) FROM zian_papers").fetchone()[0]
            ns = con.execute("SELECT COUNT(*) FROM zian_papers WHERE summary <> ''").fetchone()[0]
            ne = con.execute("SELECT COUNT(*) FROM zian_papers "
                             "WHERE extraction_json <> ''").fetchone()[0]
            nt = con.execute("SELECT COUNT(*) FROM zian_themes").fetchone()[0]
            na = con.execute("SELECT COUNT(*) FROM zian_themes "
                             "WHERE analysis_md <> ''").fetchone()[0]
            print("\n[5] 核对：论文 %d 行（有总结 %d，有抽取 %d）；主题 %d 行（有报告 %d）"
                  % (n, ns, ne, nt, na))
            for key in list(keys.values())[:3]:
                r = con.execute("SELECT arxiv_id, title, LENGTH(summary), theme FROM zian_papers "
                                "WHERE item_key=?", (key["key"],)).fetchone()
                print("    %s -> %s" % (key["key"], r))
        finally:
            con.close()
    print("\n完成（%.1fs）。" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
