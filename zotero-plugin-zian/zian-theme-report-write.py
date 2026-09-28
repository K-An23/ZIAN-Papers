#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把一个主题的调研报告 / 结构化统计写进**插件自有库**（zian-store 的 zian_themes 表）。

用途：配合 skill `zian-theme-trends` —— agent **自己**读完素材、**自己**写出 markdown 报告，
然后用这个脚本把报告落库。这个脚本**不做任何推理、不调用任何 LLM**。

为什么不再走 outbox / 执行器：解耦后插件只写自己的库
（`<Zotero 数据目录>\\zian\\zian-store.sqlite`），不再往 arxiv.db 写主题。
于是"投递"这件事退化成一次普通的 sqlite 写入，不需要常驻执行器。
（历史做法是写 `<profile>\\zian-outbox.json` 交给 `zian-apply.py` —— 那两个东西已删除。）

用法：
  python zian-theme-report-write.py --theme "在线策略蒸馏" --content-file report.md \
      --paper-count 98 [--stats-file stats.md] [--dry-run]
"""

import argparse
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def default_profile():
    """Zotero profile 目录：优先环境里的真实路径，其次按 %APPDATA% 猜。"""
    env = os.environ.get("ZOTERO_PROFILE")
    if env and os.path.isdir(env):
        return env
    cand = os.path.join(os.environ.get("APPDATA", ""), "Zotero", "Zotero", "Profiles")
    real = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
    if os.path.isdir(real):
        return real
    if os.path.isdir(cand):
        subs = [os.path.join(cand, d) for d in os.listdir(cand)]
        subs = [d for d in subs if os.path.isdir(d) and os.path.exists(os.path.join(d, "prefs.js"))]
        if subs:
            return subs[0]
    return real


def data_dir(profile):
    """从 prefs.js 里读 Zotero 的数据目录（extensions.zotero.dataDir）。"""
    prefs = os.path.join(profile, "prefs.js")
    try:
        with open(prefs, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
    except OSError:
        return None
    m = re.search(r'user_pref\("extensions\.zotero\.dataDir",\s*"((?:[^"\\]|\\.)*)"\)', txt)
    if not m:
        return None
    # prefs.js 里的 Windows 路径是 JSON 转义过的
    return m.group(1).replace("\\\\", "\\")


def store_path(profile, override=None):
    """插件自有库的位置。优先 --store，其次 Zotero 数据目录，最后按默认数据目录猜。"""
    if override:
        return override
    dd = data_dir(profile)
    cands = []
    if dd:
        cands.append(os.path.join(dd, "zian", "zian-store.sqlite"))
    cands.append(os.path.join(os.path.expanduser("~"), "Zotero", "zian", "zian-store.sqlite"))
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


def connect(path, tries=6):
    """
    打开插件库。Zotero 可能正持有写事务 → 老老实实重试，别报一个看不懂的错。
    （库是普通 rollback journal 模式，多进程访问是安全的，只是要避让锁。）
    """
    last = None
    for i in range(tries):
        try:
            con = sqlite3.connect(path, timeout=15)
            con.execute("PRAGMA busy_timeout = 15000")
            return con
        except sqlite3.Error as e:
            last = e
            time.sleep(1.0 + i)
    raise SystemExit("打不开插件库 %s：%s" % (path, last))


def known_themes(con):
    """库里出现过的主题名（主题表 ∪ 论文的 theme 字段）。"""
    s = set()
    try:
        for (t,) in con.execute("SELECT theme FROM zian_themes"):
            if t and t.strip():
                s.add(t.strip())
    except sqlite3.Error:
        pass
    try:
        for (t,) in con.execute("SELECT DISTINCT theme FROM zian_papers"):
            for part in (t or "").split("|"):
                if part.strip():
                    s.add(part.strip())
    except sqlite3.Error:
        pass
    return s


def read_text(path, what):
    if not os.path.exists(path):
        raise SystemExit("找不到%s文件：%s" % (what, path))
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", required=True)
    ap.add_argument("--content-file", help="markdown 调研报告（UTF-8）")
    ap.add_argument("--stats-file", help="markdown 结构化统计块（UTF-8，可选）")
    ap.add_argument("--paper-count", type=int, default=0, help="报告基于多少篇精读论文")
    ap.add_argument("--model", default="skill:zian-theme-trends", help="谁写的（留痕用）")
    ap.add_argument("--store", help="插件库路径（默认从 Zotero prefs 里取数据目录）")
    ap.add_argument("--profile", help="Zotero profile 目录")
    ap.add_argument("--force", action="store_true", help="主题名不在库里时也照写")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.content_file and not args.stats_file:
        raise SystemExit("至少给一个 --content-file 或 --stats-file")

    content = read_text(args.content_file, "报告") if args.content_file else ""
    stats = read_text(args.stats_file, "统计") if args.stats_file else ""

    if content:
        if len(content.strip()) < 600:
            print("报告太短（%d 字符），拒绝写入" % len(content.strip()))
            return 3
        # 思考过程泄漏的粗查（历史事故：22735 字符思考过程被当正文写进库）
        head = content[:400]
        for bad in ("我们需要", "用户要求", "让我来", "we need to"):
            if bad in head:
                print("报告开头疑似思考过程（含 %r），拒绝写入" % bad)
                return 4

    profile = args.profile or default_profile()
    path = store_path(profile, args.store)
    print("插件库   : %s" % path)
    if not os.path.exists(path):
        print("\n库文件不存在。先启动一次 Zotero（插件会自动建库），再重跑本脚本。")
        return 5

    con = connect(path)
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info(zian_themes)")]
        if not cols:
            print("\n%s 里没有 zian_themes 表 —— 这不像插件自有库。" % path)
            print("（插件启动时会自建；也可以先跑一次「ZIAN：从论文池导入全部条目」）")
            return 6
        missing = [c for c in ("analysis_md", "stats_md") if c not in cols]
        if missing:
            print("\n库的表结构比脚本旧（缺 %s）。升级插件并启动一次 Zotero 让它补上。" % missing)
            return 7

        real = known_themes(con)
        if args.theme not in real:
            print("\n注意：库里还没有主题 %r" % args.theme)
            cand = [t for t in real if args.theme.lower()[:6] in t.lower()]
            if cand:
                print("  你是不是想写：%s" % "、".join(cand[:5]))
            if not args.force:
                print("  （确认要写就加 --force；或先跑「ZIAN：从论文池导入全部条目」）")
                return 8

        exists = con.execute("SELECT 1 FROM zian_themes WHERE theme=?", (args.theme,)).fetchone()
        now = datetime.now().isoformat(timespec="seconds")
        print("主题     : %s" % args.theme)
        if content:
            print("报告长度 : %d 字符" % len(content))
        if stats:
            print("统计长度 : %d 字符" % len(stats))
        print("基于论文 : %d 篇" % args.paper_count)
        print("动作     : %s" % ("覆盖已有" if exists else "新建"))

        if args.dry_run:
            print("\n--dry-run：未写库")
            return 0

        params = {
            "theme": args.theme,
            "now": now,
            "model": args.model,
        }
        sets = ["analysis_md = COALESCE(:content, analysis_md)",
                "stats_md = COALESCE(:stats, stats_md)",
                "analysis_model = :model",
                "analysis_at = COALESCE(:content_at, analysis_at)",
                "stats_at = COALESCE(:stats_at, stats_at)",
                "updated_at = :now"]
        params["content"] = content or None
        params["stats"] = stats or None
        params["content_at"] = now if content else None
        params["stats_at"] = now if stats else None
        if args.paper_count:
            sets.append("paper_count = :pc")
            params["pc"] = args.paper_count
        sets.append("source = :src")
        params["src"] = args.model

        sql = ("INSERT INTO zian_themes (theme, analysis_md, stats_md, analysis_model,"
               " analysis_at, stats_at, source, updated_at, paper_count)"
               " VALUES (:theme, :content, :stats, :model, :content_at, :stats_at, :src, :now, :pc)"
               " ON CONFLICT(theme) DO UPDATE SET " + ", ".join(sets))
        params.setdefault("pc", args.paper_count)
        con.execute(sql, params)
        con.commit()
        row = con.execute(
            "SELECT LENGTH(COALESCE(analysis_md,'')), LENGTH(COALESCE(stats_md,'')), updated_at"
            " FROM zian_themes WHERE theme=?", (args.theme,)).fetchone()
        print("\n已写入插件库：报告 %s 字符，统计 %s 字符，updated_at=%s"
              % (row[0], row[1], row[2]))
        print("在 Zotero 里打开「ZIAN：主题趋势分析…」即可看到（窗口里的「刷新」按钮重新读一次）。")
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
