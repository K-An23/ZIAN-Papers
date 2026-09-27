#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
一次性补齐：把「ZIAN 有主题、Zotero 没镜像」的论文补进 Zotero。

背景
----
用户要求"导入功能不进插件、一次性做完"。之前导入 1033 篇，但对比发现缺 21 篇：
  · 8 篇属于主题 `LLM前的遗忘学习` —— 该主题只在 ZIAN 的 papers 表里、不在主题注册表里，
    当初用注册表当清单 → 这批从未被查询/处理
  · 13 篇当初被"查重跳过"（Zotero 里用户已有同名论文），它们有论文但**没有 ZIAN: 标记**，
    因此不参与主题同步
本脚本把这 21 篇补齐：有则补标记+文件夹，无则建条目。

安全
----
· **绝不删除任何东西**：只用 INSERT（items / itemData / collectionItems / tags）
· 会先备份 Zotero 库（主库 + -wal + -shm）
· 逐篇打印动作，结束时统计
· 要求 Zotero 已关闭（外部改库必须独占）

用法
----
  E:\\syn_anaconda\\envs\\zian-papers\\python.exe zian-fill-missing.py
  ... --dry-run      # 只看会做什么
"""

import argparse
import json
import os
import random
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime, timezone

ZT = r"D:\zotero_data\zotero.sqlite"
ZIAN = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"
ROOT = "ZIAN-Papers"

ARXIV_RE = re.compile(r"^(\d{4})\.(\d{4,5})(v\d+)?$")


def zotero_running():
    """Zotero 在跑时绝不改它的库（独占写入 + 它在内存里持有状态）。"""
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq zotero.exe", "/NH"],
                             capture_output=True, text=True, timeout=15).stdout or ""
        return "zotero.exe" in out.lower()
    except Exception:
        return False


def zot_connect(zt):
    con = sqlite3.connect(zt, timeout=30)
    con.execute("PRAGMA foreign_keys = ON")
    return con


# Zotero 合法 object key 字符集：排除 0 1 O I 等易混字符（共 32 个）
# 注意：绝对不能用 uuid4().hex —— 十六进制含 0 和 1，Zotero 会拒收，
# 表现为读得到条目、但写笔记时报 "key is not valid"。
KEY_CHARS = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"


def make_key():
    """8 字符 Zotero object key（必须只用 KEY_CHARS 里的字符）。"""
    return "".join(random.choice(KEY_CHARS) for _ in range(8))


def norm_title(t):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (t or "").lower())[:80]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--force-while-running", action="store_true",
                    help="不推荐：Zotero 运行时强行改库（默认拒绝）")
    args = ap.parse_args()

    if zotero_running() and not args.force_while_running:
        print("[abort] Zotero 正在运行。外部改库必须独占：")
        print("        1) 完全退出 Zotero（Ctrl+Q，确认任务管理器里 zotero.exe 全消失）")
        print("        2) 再运行本脚本")
        print("        3) 重新启动 Zotero")
        return 2

    # ---------- 读 ZIAN ----------
    zn = sqlite3.connect("file:%s?mode=ro" % ZIAN.replace("\\", "/"), uri=True).cursor()
    zian = {}
    for pid, theme, title, authors, abstract, year, venue, pdf in zn.execute("""
            SELECT id, theme, title, authors, abstract, year, venue, pdf_url
            FROM papers WHERE theme IS NOT NULL AND theme <> ''"""):
        zian[pid] = {"theme": theme, "title": title, "authors": authors,
                     "abstract": abstract, "year": year, "venue": venue, "pdf": pdf}
    print("[info] ZIAN 有主题的论文: %d 篇" % len(zian))

    # ---------- 读 Zotero：dry-run 用快照（Zotero 可能在跑），真正写入时必须独占 ----------
    if args.dry_run:
        tmp = os.path.join(os.environ.get("TEMP", "."), "zt_fill_dry")
        os.makedirs(tmp, exist_ok=True)
        for s in ("", "-wal", "-shm"):
            src = ZT + s
            if os.path.exists(src):
                try:
                    shutil.copy2(src, os.path.join(tmp, "zotero.sqlite" + s))
                except Exception as e:
                    print("[warn] 快照 %s 失败: %s" % (s or "(main)", e))
        con = sqlite3.connect(os.path.join(tmp, "zotero.sqlite"), timeout=30)
        print("[info] dry-run：读取 Zotero 快照 %s" % tmp)
    else:
        con = zot_connect(ZT)
    cur = con.cursor()

    def existing_by_marker(pid):
        r = cur.execute("""
            SELECT idata.itemID FROM itemData idata
            JOIN itemDataValues idv ON idv.valueID = idata.valueID
            JOIN fields f ON f.fieldID = idata.fieldID
            WHERE f.fieldName = 'extra' AND idv.value LIKE ?
            LIMIT 1""", ("%ZIAN:" + pid + "%",)).fetchone()
        return r[0] if r else None

    def existing_by_arxiv(pid):
        r = cur.execute("""
            SELECT idata.itemID FROM itemData idata
            JOIN itemDataValues idv ON idv.valueID = idata.valueID
            JOIN fields f ON f.fieldID = idata.fieldID
            WHERE f.fieldName = 'archiveID' AND idv.value = ?
            LIMIT 1""", ("arXiv:" + pid,)).fetchone()
        return r[0] if r else None

    mirrored = {pid for pid in zian if existing_by_marker(pid)}
    missing = [pid for pid in sorted(zian) if pid not in mirrored]
    print("[info] Zotero 已镜像: %d 篇；待补: %d 篇" % (len(mirrored), len(missing)))
    if not missing:
        print("[done] 没有缺失，什么都不用做")
        return 0

    if args.dry_run:
        print("[dry-run] 会处理这 %d 篇：" % len(missing))
        for pid in missing:
            hit = existing_by_arxiv(pid)
            print("   %-14s %-30s %s" % (pid, zian[pid]["theme"][:30],
                                         ("已存在条目 itemID=%s（补标记+文件夹）" % hit) if hit
                                         else "新建条目"))
        con.close()
        return 0

    # ---------- 备份 ----------
    if not args.no_backup:
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        dest = "%s.prefill-%s" % (ZT, stamp)
        for s in ("", "-wal", "-shm"):
            if os.path.exists(ZT + s):
                shutil.copy2(ZT + s, dest + s)
        print("[backup] -> %s" % dest)

    # ---------- 准备：字段/类型/集合 映射 ----------
    # 注意键值方向：下面要按名字查 id，所以是 {typeName: itemTypeID}
    field_id = {r[1]: r[0] for r in cur.execute("SELECT fieldID, fieldName FROM fields")}
    type_id = {r[1]: r[0] for r in cur.execute("SELECT itemTypeID, typeName FROM itemTypes")}
    if "preprint" not in type_id:
        print("[abort] 这个 Zotero 库里没有 preprint 类型，可用类型: %s"
              % sorted(type_id.keys())[:12])
        return 1
    PREPRINT = type_id["preprint"]
    ctype_author = cur.execute(
        "SELECT creatorTypeID FROM creatorTypes WHERE creatorType='author'").fetchone()[0]
    lib = cur.execute("SELECT libraryID FROM libraries WHERE type='user'").fetchone()[0]
    root = cur.execute(
        "SELECT collectionID FROM collections WHERE collectionName=? AND parentCollectionID IS NULL",
        (ROOT,)).fetchone()
    if not root:
        print("[abort] 找不到根文件夹 %s" % ROOT)
        return 1
    root_id = root[0]
    children = {}
    for cid, name, parent in cur.execute(
            "SELECT collectionID, collectionName, parentCollectionID FROM collections"):
        children.setdefault(parent, {})[name] = cid

    def getval(v):
        if v is None:
            return None
        v = str(v).strip()
        if not v:
            return None
        cur.execute("INSERT OR IGNORE INTO itemDataValues (value) VALUES (?)", (v,))
        return cur.execute("SELECT valueID FROM itemDataValues WHERE value=?", (v,)).fetchone()[0]

    def set_field(item_id, fname, value):
        """写入字段值。

        ⚠️ 必须用 upsert：早先用 `INSERT OR IGNORE` 在"该条目已有这个字段"时**静默跳过**，
        于是给已有条目补 `extra` 标记的那 10 篇全部没写进去、且不报错
        （它们本来就有 extra —— 是 arXiv 导入器写的 "arXiv:... [cs]\\nTLDR: ..."）。
        """
        vid = getval(value)
        if vid is None:
            return
        fid = field_id.get(fname)
        if fid is None:
            return
        cur.execute("""INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?,?,?)
                       ON CONFLICT(itemID, fieldID) DO UPDATE SET valueID = excluded.valueID""",
                    (item_id, fid, vid))

    def parse_authors(a):
        if not a:
            return []
        s = str(a).strip()
        lst = None
        if s.startswith("["):
            try:
                v = json.loads(s)
                if isinstance(v, list):
                    lst = v
            except Exception:
                lst = None
        if lst is None:
            lst = re.split(r",\s*", s)
        out = []
        for n in lst:
            n = str(n).strip().strip('"').strip("'").strip()
            if not n:
                continue
            i = n.rfind(" ")
            if i <= 0:
                out.append(("", n))
            else:
                out.append((n[:i].strip(), n[i + 1:].strip()))
        return out

    def ensure_collection_path(segs):
        """按路径段建/找集合，返回最后一个 collectionID"""
        pid = root_id
        for seg in segs:
            kid = children.get(pid, {}).get(seg)
            if kid:
                pid = kid
                continue
            key = make_key()
            # 版本号取 libraries.version（Zotero 没有全局 version 表；实测 librow 来自 libraries）
            cur.execute("""INSERT INTO collections
                (collectionName, parentCollectionID, clientDateModified, libraryID, key, version, synced, clientVersion)
                VALUES (?,?,?,?,?,?,0,0)""",
                (seg, pid, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                 lib, key, lib_version))
            kid = cur.lastrowid
            children.setdefault(pid, {})[seg] = kid
            children.setdefault(kid, {})
            print("      + 新建文件夹 %s (id=%s)" % (seg, kid))
            pid = kid
        return pid

    def add_collection(item_id, cid):
        cur.execute("INSERT OR IGNORE INTO collectionItems (collectionID, itemID, orderIndex) "
                    "VALUES (?,?,0)", (cid, item_id))

    # ---------- 主循环 ----------
    # 版本号来自 libraries（不是 version 表——那是 {schema, version} 的键值表）
    lib_row = cur.execute("SELECT version, clientVersion FROM libraries WHERE libraryID=?",
                          (lib,)).fetchone()
    lib_version, lib_client_version = lib_row[0], lib_row[1]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    created = 0
    marked = 0
    for pid in missing:
        info = zian[pid]
        item_id = existing_by_arxiv(pid)
        is_new = False
        if not item_id:
            cur.execute("""INSERT INTO items
                (itemTypeID, dateAdded, dateModified, clientDateModified, libraryID, key,
                 version, synced)
                VALUES (?,?,?,?,?,?,?,0)""",
                (PREPRINT, now, now, now, lib, make_key(), lib_version))
            item_id = cur.lastrowid
            is_new = True
            created += 1
            set_field(item_id, "title", info["title"] or pid)
            if info["abstract"]:
                set_field(item_id, "abstractNote", info["abstract"])
            if info["year"]:
                set_field(item_id, "date", str(info["year"]))
            if ARXIV_RE.match(pid):
                set_field(item_id, "repository", "arXiv")
                set_field(item_id, "archiveID", "arXiv:" + pid)
                set_field(item_id, "DOI", "10.48550/arXiv." + pid)
                set_field(item_id, "url", "https://arxiv.org/abs/" + pid)
                set_field(item_id, "libraryCatalog", "arXiv.org")
            extra = ["ZIAN:" + pid]
            if info["venue"]:
                extra.append("ZIAN venue: " + str(info["venue"]))
            set_field(item_id, "extra", "\n".join(extra))
            for idx, (fn, ln) in enumerate(parse_authors(info["authors"])):
                cur.execute("INSERT OR IGNORE INTO creators (firstName, lastName, fieldMode) "
                            "VALUES (?,?,0)", (fn, ln))
                cid = cur.execute("SELECT creatorID FROM creators WHERE firstName=? AND lastName=?",
                                  (fn, ln)).fetchone()[0]
                cur.execute("INSERT OR IGNORE INTO itemCreators (itemID, creatorID, creatorTypeID, "
                            "orderIndex) VALUES (?,?,?,?)", (item_id, cid, ctype_author, idx))
        else:
            # 已有条目：只补 ZIAN 标记（不覆盖已有元数据）
            has = cur.execute("""SELECT COUNT(*) FROM itemData idata
                JOIN itemDataValues idv ON idv.valueID=idata.valueID
                JOIN fields f ON f.fieldID=idata.fieldID
                WHERE idata.itemID=? AND f.fieldName='extra' AND idv.value LIKE ?""",
                (item_id, "%ZIAN:" + pid + "%")).fetchone()[0]
            if not has:
                old = cur.execute("""SELECT idv.value FROM itemData idata
                    JOIN itemDataValues idv ON idv.valueID=idata.valueID
                    JOIN fields f ON f.fieldID=idata.fieldID
                    WHERE idata.itemID=? AND f.fieldName='extra'""", (item_id,)).fetchone()
                newextra = ((old[0] + "\n") if old and old[0] else "") + "ZIAN:" + pid
                set_field(item_id, "extra", newextra)
                marked += 1

        # 挂文件夹（整条祖先链，与之前导入一致）
        for theme in str(info["theme"]).split("|"):
            theme = theme.strip()
            if not theme:
                continue
            segs = [s for s in theme.split("·") if s]
            if not segs:
                continue
            leaf = ensure_collection_path(segs)
            # 整条链都挂
            pid_chain = root_id
            add_collection(item_id, root_id)
            for seg in segs:
                pid_chain = children[pid_chain][seg]
                add_collection(item_id, pid_chain)

        print("   %-14s itemID=%-7s %s  theme=%s" % (
            pid, item_id, "新建" if is_new else "已有(补标记)", info["theme"]))

    if not args.dry_run:
        # 提升库版本，让 Zotero 知道库变了（本地读取无妨；这样同步缓存/界面刷新也更稳）
        cur.execute("UPDATE libraries SET version = version + 1, clientVersion = clientVersion + 1 "
                    "WHERE libraryID = ?", (lib,))
        con.commit()
        print()
        print("[done] 新建条目 %d 个，补 ZIAN 标记 %d 个" % (created, marked))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
