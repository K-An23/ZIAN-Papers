#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把一个主题的调研报告写进 ZIAN 的 theme_analysis（走执行器，不直连写库）。

用途：配合 skill `zian-theme-trends` —— agent **自己**读完素材、**自己**写出 markdown 报告，
然后用这个脚本把报告投递给执行器落库。这个脚本**不做任何推理、不调用任何 LLM**。

为什么要单独一个脚本：直接手写 outbox JSON 容易漏字段、也容易把插件正在用的 outbox 搞坏。
这里统一处理编码、转义、字段与备份。

用法：
  python zian-theme-report-write.py --theme "在线策略蒸馏" --content-file report.md \
      --paper-count 98 [--dry-run]
"""

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from zian_read import ZIAN  # noqa: E402

PROFILE = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
OUTBOX = os.path.join(PROFILE, "zian-outbox.json")


def themes_in_db():
    """库里实际出现过的主题名（用于校验拼写，避免写进去一个不存在的主题）。"""
    from zian_read import open_zian
    c = open_zian()
    s = set()
    for r in c.execute("SELECT theme FROM papers "
                       "WHERE theme IS NOT NULL AND TRIM(theme)<>''"):
        for t in (r[0] or "").split("|"):
            if t.strip():
                s.add(t.strip())
    c.close()
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", required=True)
    ap.add_argument("--content-file", required=True, help="markdown 报告文件（UTF-8）")
    ap.add_argument("--paper-count", type=int, default=0, help="报告基于多少篇精读论文")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(args.content_file):
        print("找不到报告文件：%s" % args.content_file)
        return 2
    with open(args.content_file, "r", encoding="utf-8") as f:
        content = f.read()
    if len(content.strip()) < 600:
        print("报告太短（%d 字符），拒绝写入" % len(content.strip()))
        return 3
    # 思考过程泄漏的粗查（历史事故：22735 字符思考过程被当正文写进库）
    head = content[:400]
    for bad in ("我们需要", "用户要求", "让我来", "we need to"):
        if bad in head:
            print("报告开头疑似思考过程（含 %r），拒绝写入" % bad)
            return 4

    # 主题名要真实存在（拼写错误会让报告永远显示不出来）
    real = themes_in_db()
    if args.theme not in real:
        print("库里没有这个主题：%r" % args.theme)
        cand = [t for t in real if args.theme.lower()[:6] in t.lower()]
        if cand:
            print("  你是不是想写：%s" % "、".join(cand[:5]))
        return 5

    # 确认表结构（paper_count 是后加的列，老库可能没有）
    con = sqlite3.connect("file:%s?mode=ro" % ZIAN.replace("\\", "/"), uri=True, timeout=30)
    tcols = [r[1] for r in con.execute("PRAGMA table_info(theme_analysis)")]
    exists = con.execute("SELECT 1 FROM theme_analysis WHERE theme=?", (args.theme,)).fetchone()
    con.close()

    now = datetime.now().isoformat(timespec="seconds")
    if exists:
        cols = ["analysis_content=?", "updated_at=?"]
        vals = [content, now]
        if "paper_count" in tcols:
            cols.append("paper_count=?")
            vals.append(args.paper_count)
        sql = ("UPDATE theme_analysis SET %s WHERE theme=:t" % ",".join(cols))
        params = {"t": args.theme}
        # 位置参数与命名参数混用会报错，统一用命名参数
        named = []
        pmap = {}
        for i, c in enumerate(cols):
            key = "v%d" % i
            named.append(c.replace("?", ":" + key))
            pmap[key] = vals[i]
        sql = "UPDATE theme_analysis SET %s WHERE theme=:t" % ",".join(named)
        pmap["t"] = args.theme
        params = pmap
    else:
        keys = ["theme", "analysis_content"]
        pmap = {"t": args.theme, "c": content}
        if "updated_at" in tcols:
            keys.append("updated_at")
            pmap["u"] = now
        if "paper_count" in tcols:
            keys.append("paper_count")
            pmap["n"] = args.paper_count
        sql = "INSERT INTO theme_analysis (%s) VALUES (%s)" % (
            ",".join(keys), ",".join(":" + k for k in pmap.keys()))
        params = pmap

    op = {"id": "skill-theme-report-%d" % int(time.time()), "sql": sql, "params": params,
          "note": "%s 调研报告（skill 自产，%d 字符，基于 %d 篇精读）"
                  % (args.theme, len(content), args.paper_count)}
    payload = {
        "ts": int(time.time() * 1000),
        "dbPath": ZIAN,
        "meta": {"kind": "themeReport", "by": "skill:zian-theme-trends",
                 "theme": args.theme},
        "ops": [op],
    }

    print("主题     : %s" % args.theme)
    print("报告长度 : %d 字符" % len(content))
    print("基于论文 : %d 篇" % args.paper_count)
    print("表结构   : %s" % (tcols or "(不存在)"))
    print("动作     : %s" % ("UPDATE（覆盖已有）" if exists else "INSERT（新建）"))
    print("SQL      : %s" % sql)
    if args.dry_run:
        print("\n--dry-run：未写 outbox")
        return 0

    # 备份插件在用的 outbox（它里面可能有插件的同步操作）
    if os.path.exists(OUTBOX):
        bak = OUTBOX + ".bak-%s" % datetime.now().strftime("%Y%m%d%H%M%S")
        with open(OUTBOX, "rb") as a, open(bak, "wb") as b:
            b.write(a.read())
        print("已备份旧 outbox -> %s" % os.path.basename(bak))

    tmp = OUTBOX + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, OUTBOX)
    print("\n已写入 outbox：%s" % OUTBOX)
    print("执行器（在跑的话）会立刻处理；也可手动：")
    print("  & 'E:\\syn_anaconda\\envs\\zian-papers\\python.exe' %s"
          % os.path.join(HERE, "zian-apply.py"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
