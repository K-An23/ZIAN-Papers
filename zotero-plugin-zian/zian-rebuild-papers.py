#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
去掉 papers 表上的 FTS5 同步触发器 —— 让 Gecko（Zotero 插件）能直接写 papers。

背景（实测结论）
----------------
Zotero 插件里对 `papers` 表的 INSERT/UPDATE/DELETE 一律在 prepare 阶段失败：
    NS_ERROR_FAILURE 0x80004005 [mozIStorageConnection.createStatement]
而同一连接上 SELECT 正常、建/删表正常、临时表上的 INSERT+UPDATE 正常
（说明连接确实有写权限）。连 `UPDATE papers SET theme = theme` 都失败。

根因指向 `papers` 上的 3 个 FTS5 同步触发器：
    papers_fts_ai  AFTER INSERT ON papers  → INSERT INTO papers_fts(...)
    papers_fts_au  AFTER UPDATE ON papers  → DELETE FROM papers_fts ...; INSERT ...
    papers_fts_ad  AFTER DELETE ON papers  → DELETE FROM papers_fts ...
SQLite 在 **prepare 阶段就会编译触发器程序**，所以"写 papers 的准备失败"
说明触发器体里的 FTS5 引用在 Gecko 的连接里解析不了。

做法
----
1. 备份整个库（主库 + -wal + -shm）
2. 把 3 个触发器的 DDL 存档到 JSON（可回退）
3. 重建 FTS 内容（把当前 papers 数据灌进 papers_fts，保证搜索可用）
4. 摘掉 3 个触发器
5. 打印/存档全部相关对象，供核对

副作用与代价（必须知道）
------------------------
摘掉触发器后，**以后由本脚本之外的程序写 papers 时，FTS 索引不会自动更新**。
所以：
  · FTS 索引由"触发器自动维护"变成"由本次重建 + 需要时手动重建"
  · 提供 `--rebuild-fts` 单独重建 FTS 内容（几秒～几十秒）
  · 插件侧会同时给 Gecko 的连接挂 **TEMP 触发器**（只在本连接内有效、不写回
    sqlite_master），这样插件自己写的改动仍能同步进 FTS

用法
----
  python zian-rebuild-papers.py                 # 备份 + 摘触发器 + 重建 FTS
  python zian-rebuild-papers.py --dry-run       # 只看会做什么
  python zian-rebuild-papers.py --rebuild-fts   # 只重建 FTS 内容
  python zian-rebuild-papers.py --restore       # 恢复触发器（从存档 JSON 读 DDL）
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime

DB = __import__("os").path.abspath(__import__("os").path.join(__import__("os").path.dirname(__file__), "..", "backend", "db", "arxiv.db"))
HERE = os.path.dirname(os.path.abspath(__file__))
ARCHIVE = os.path.join(HERE, ".probe-omni", "papers_triggers_archive.json")

TRIGGERS = ["papers_fts_ai", "papers_fts_au", "papers_fts_ad"]


def backup(db):
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    dest = "%s.pre-trigger-drop-%s" % (db, stamp)
    made = []
    for suffix in ("", "-wal", "-shm"):
        src = db + suffix
        if os.path.exists(src):
            shutil.copy2(src, dest + suffix)
            made.append((suffix or "(main)", os.path.getsize(dest + suffix)))
    return dest, made


def fetch_trigger_ddls(cur):
    out = {}
    for name in TRIGGERS:
        row = cur.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",
                          (name,)).fetchone()
        if row and row[0]:
            out[name] = row[0]
    return out


def count_papers(cur):
    return cur.execute("SELECT COUNT(*) FROM papers").fetchone()[0]


def count_fts(cur):
    try:
        return cur.execute("SELECT COUNT(*) FROM papers_fts").fetchone()[0]
    except Exception as e:
        return "ERR: %s" % str(e)[:80]


def rebuild_fts(cur):
    """把 papers 的当前内容灌进 FTS 索引（用 FTS5 的 delete-all + insert）。"""
    print("[rebuild] 重建 FTS 内容 ...")
    try:
        # FTS5 官方 rebuild 命令（对 contentless/external 表有效）；对普通 FTS5 表用 delete-all
        try:
            cur.execute("INSERT INTO papers_fts(papers_fts) VALUES('delete-all')")
            print("[rebuild]   已清空 FTS（delete-all）")
        except Exception as e:
            print("[rebuild]   delete-all 不可用（%s），改用直接删行" % str(e)[:60])
            cur.execute("DELETE FROM papers_fts")
        n = 0
        for row in cur.execute(
                "SELECT rowid, id, title, abstract, keywords FROM papers").fetchall():
            cur.execute(
                "INSERT INTO papers_fts(rowid, id, title, abstract, keywords) VALUES (?,?,?,?,?)",
                (row[0], row[1], row[2], row[3], row[4]))
            n += 1
            if n % 20000 == 0:
                print("[rebuild]   ... %d 行" % n)
        print("[rebuild]   已灌入 %d 行" % n)
        return n
    except Exception as e:
        print("[rebuild] ✗ FTS 重建失败: %s: %s" % (type(e).__name__, e))
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rebuild-fts", action="store_true", help="只重建 FTS 内容")
    ap.add_argument("--restore", action="store_true", help="从存档恢复触发器")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.db):
        print("数据库不存在: %s" % args.db)
        return 1
    print("[info] db = %s (%.1f MB)" % (args.db, os.path.getsize(args.db) / 1048576.0))

    con = sqlite3.connect(args.db, timeout=30)
    cur = con.cursor()

    if args.restore:
        if not os.path.exists(ARCHIVE):
            print("没有触发器存档，无法恢复: %s" % ARCHIVE)
            return 1
        with open(ARCHIVE, "r", encoding="utf-8") as f:
            arch = json.load(f)
        ddls = arch.get("triggers") or {}
        if not ddls:
            print("存档里没有触发器 DDL")
            return 1
        for name, ddl in ddls.items():
            try:
                cur.execute("DROP TRIGGER IF EXISTS %s" % name)
                cur.execute(ddl)
                print("[restore] 已恢复触发器 %s" % name)
            except Exception as e:
                print("[restore] ✗ 恢复 %s 失败: %s" % (name, e))
        con.commit()
        con.close()
        return 0

    ddls = fetch_trigger_ddls(cur)
    print("[info] 现有触发器: %s" % list(ddls.keys()))
    print("[info] papers 行数 = %s ; papers_fts 行数 = %s" % (count_papers(cur), count_fts(cur)))

    if args.rebuild_fts:
        if args.dry_run:
            print("[dry-run] 会重建 FTS 内容")
            con.close()
            return 0
        n = rebuild_fts(cur)
        con.commit()
        con.close()
        return 0 if n is not None else 1

    if args.dry_run:
        print("[dry-run] 将会：")
        print("  1) 备份数据库")
        print("  2) 把 %s 的 DDL 存档到 %s" % (list(ddls.keys()), ARCHIVE))
        print("  3) 重建 FTS 内容")
        print("  4) DROP 掉这 3 个触发器")
        con.close()
        return 0

    # 1) 备份
    if not args.no_backup:
        dest, made = backup(args.db)
        print("[backup] -> %s" % dest)
        for suffix, size in made:
            print("         %-8s %d 字节" % (suffix, size))
    else:
        print("[backup] 已跳过（--no-backup）")

    # 2) 存档
    os.makedirs(os.path.dirname(ARCHIVE), exist_ok=True)
    with open(ARCHIVE, "w", encoding="utf-8") as f:
        json.dump({
            "savedAt": datetime.now().isoformat(timespec="seconds"),
            "db": args.db,
            "papersRows": count_papers(cur),
            "triggers": ddls,
        }, f, ensure_ascii=False, indent=2)
    print("[archive] 触发器 DDL 已存档 -> %s" % ARCHIVE)

    # 3) 重建 FTS（先灌数据，再摘触发器，避免中途不一致）
    n = rebuild_fts(cur)
    if n is None:
        print("[abort] FTS 重建失败，未摘触发器（保持原状）")
        con.rollback()
        con.close()
        return 1

    # 4) 摘触发器
    for name in TRIGGERS:
        try:
            cur.execute("DROP TRIGGER IF EXISTS %s" % name)
            print("[drop] 已摘掉触发器 %s" % name)
        except Exception as e:
            print("[drop] ✗ 摘 %s 失败: %s" % (name, e))
            con.rollback()
            con.close()
            return 1

    con.commit()

    print()
    print("[verify] papers 行数 = %s" % count_papers(cur))
    print("[verify] papers_fts 行数 = %s" % count_fts(cur))
    left = cur.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='papers'").fetchall()
    print("[verify] papers 上剩余触发器: %s （应为空）" % [r[0] for r in left])
    con.close()
    print()
    print("[done] 触发器已摘除。现在 Zotero 插件应能直接写 papers 表。")
    print("[done] 若要恢复：python zian-rebuild-papers.py --restore")
    return 0


if __name__ == "__main__":
    sys.exit(main())
