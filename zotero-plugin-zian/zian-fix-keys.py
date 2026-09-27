#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
修复非法条目 key（"key is not valid" 的根因）。

背景
----
我在 `zian-fill-missing.py` 里用 `uuid.uuid4().hex[:8].upper()` 生成 Zotero 条目 key，
而**十六进制包含 0 和 1**。Zotero 的合法 key 字符集是
    23456789ABCDEFGHIJKLMNPQRSTUVWXYZ
（有意排除 0/1/O/I 等易混字符）。于是 11 个新插入的条目里有 9 个 key 非法，
表现为：**给这些论文写笔记时失败，报 "key is not valid"**。

本脚本把这批非法 key 替换成合法 key（同一个字符集），并校验库内再无非法 key。

安全
----
· 只改 `items.key` / `collections.key`，不动任何内容
· **只改"非法"的 key**，合法的一律不碰
· 改前备份（主库 + -wal + -shm）
· 检测到 Zotero 在运行就拒绝执行

用法
----
  python zian-fix-keys.py            # 修复
  python zian-fix-keys.py --dry-run  # 只看会改哪些
"""

import argparse
import os
import random
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime

ZT = r"D:\zotero_data\zotero.sqlite"

# Zotero 合法 key 字符集（排除 0 1 O I 等易混字符）
LEGAL = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"


def zotero_running():
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq zotero.exe", "/NH"],
                             capture_output=True, text=True, timeout=15).stdout or ""
        return "zotero.exe" in out.lower()
    except Exception:
        return False


def new_key(existing):
    while True:
        k = "".join(random.choice(LEGAL) for _ in range(8))
        if k not in existing:
            return k


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--db", default=ZT)
    args = ap.parse_args()

    if zotero_running() and not args.dry_run:
        print("[abort] Zotero 正在运行，请先完全退出（外部改库需要独占）")
        return 2

    if args.dry_run and zotero_running():
        # dry-run 用快照读
        import tempfile
        tmp = os.path.join(tempfile.gettempdir(), "zt_keyfix")
        os.makedirs(tmp, exist_ok=True)
        for s in ("", "-wal", "-shm"):
            if os.path.exists(args.db + s):
                try:
                    shutil.copy2(args.db + s, os.path.join(tmp, "zotero.sqlite" + s))
                except Exception:
                    pass
        db = os.path.join(tmp, "zotero.sqlite")
        print("[info] dry-run：读快照 %s" % tmp)
    else:
        db = args.db

    con = sqlite3.connect(db, timeout=30)
    cur = con.cursor()

    def bad(k):
        return (not k) or len(k) != 8 or any(ch not in LEGAL for ch in k)

    print("=== 检查 items.key ===")
    rows = cur.execute("SELECT itemID, key FROM items").fetchall()
    bad_items = [(i, k) for i, k in rows if bad(k)]
    print("  items 总数 %d，其中 key 非法 %d 个" % (len(rows), len(bad_items)))
    for i, k in bad_items:
        t = cur.execute("""SELECT it.typeName FROM items i
                           JOIN itemTypes it ON it.itemTypeID=i.itemTypeID
                           WHERE i.itemID=?""", (i,)).fetchone()
        ex = cur.execute("""SELECT idv.value FROM itemData idata
                            JOIN itemDataValues idv ON idv.valueID=idata.valueID
                            JOIN fields f ON f.fieldID=idata.fieldID
                            WHERE idata.itemID=? AND f.fieldName='extra'""", (i,)).fetchone()
        tag = ""
        if ex and ex[0]:
            for line in str(ex[0]).split("\n"):
                if line.strip().startswith("ZIAN:") and not line.strip().startswith("ZIAN-IMPORT:"):
                    tag = line.strip()
                    break
        print("    itemID=%-6s key=%-10s type=%-10s %s" % (i, k, t[0] if t else "?", tag))

    print()
    print("=== 检查 collections.key ===")
    rows2 = cur.execute("SELECT collectionID, key FROM collections").fetchall()
    bad_cols = [(i, k) for i, k in rows2 if bad(k)]
    print("  collections 总数 %d，其中 key 非法 %d 个" % (len(rows2), len(bad_cols)))
    for i, k in bad_cols:
        n = cur.execute("SELECT collectionName FROM collections WHERE collectionID=?", (i,)).fetchone()
        print("    id=%-5s key=%-10s %s" % (i, k, n[0] if n else "?"))

    if not bad_items and not bad_cols:
        print()
        print("[done] 没有非法 key，无需修复")
        con.close()
        return 0

    if args.dry_run:
        print()
        print("[dry-run] 会重写上面这些 key（只改 key，不动内容）")
        con.close()
        return 0

    # 备份
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    dest = "%s.keyfix-%s" % (args.db, stamp)
    for s in ("", "-wal", "-shm"):
        if os.path.exists(args.db + s):
            shutil.copy2(args.db + s, dest + s)
    print()
    print("[backup] -> %s" % dest)

    used = set(k for _, k in rows) | set(k for _, k in rows2)
    fixed = 0
    for i, k in bad_items:
        nk = new_key(used)
        used.add(nk)
        cur.execute("UPDATE items SET key=? WHERE itemID=?", (nk, i))
        print("  items  itemID=%-6s %s -> %s" % (i, k, nk))
        fixed += 1
    for i, k in bad_cols:
        nk = new_key(used)
        used.add(nk)
        cur.execute("UPDATE collections SET key=? WHERE collectionID=?", (nk, i))
        print("  colls  id=%-5s %s -> %s" % (i, k, nk))
        fixed += 1
    con.commit()

    # 复核
    left_items = [k for _, k in cur.execute("SELECT itemID, key FROM items").fetchall() if bad(k)]
    left_cols = [k for _, k in cur.execute("SELECT collectionID, key FROM collections").fetchall() if bad(k)]
    print()
    print("[verify] 修复 %d 个；剩余非法 items=%d collections=%d" % (fixed, len(left_items), len(left_cols)))
    con.close()
    if left_items or left_cols:
        print("[warn] 仍有非法 key")
        return 1
    print("[done] 全部 key 合法。现在可以启动 Zotero 并写笔记了。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
