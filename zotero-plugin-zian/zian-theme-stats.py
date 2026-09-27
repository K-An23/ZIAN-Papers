#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
按主题聚合结构化统计（Phase 4 趋势 × Phase 5 统计的交叉点）。

回答的是"这个主题在研究什么"这种问题：
  · 实验最常用哪些主干模型？（模型收敛说明领域有事实标准）
  · 论文都跟谁比？（对比方法是**热点追踪**的重要信号）
  · 用哪些评估指标？（指标变化往往意味着任务定义在变）
  · 用哪些数据集？
  · 逐年怎么演化？（把上面的计数按年份摊开就是趋势）

数据来源：`papers.extraction_data`（由 zian-summarize.py 写入）。
没跑过总结的论文没有这一列/这一列是空的，所以本脚本的覆盖面会随时间增长。

用法
----
  python zian-theme-stats.py                      # 全部主题
  python zian-theme-stats.py --theme "在线策略蒸馏"
  python zian-theme-stats.py --write              # 同时写回 theme_stats 表供插件读取
  python zian-theme-stats.py --top 15             # 每类只列前 15
"""

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".probe-omni"))
from zian_read import open_zian  # noqa: E402

ZIAN_DB = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"

# 与后端 paper_extractor.METADATA_TYPES 及插件 STAT_KINDS 保持一致
KINDS = [
    ("experimental_model", "实验模型"),
    ("baseline_method", "对比方法"),
    ("evaluation_metric", "评估指标"),
    ("dataset", "数据集"),
]


def parse_meta(raw):
    """从 extraction_data 里取出 metadata（模型/基线/指标/数据集）。失败返回空。"""
    if not raw:
        return []
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(d, dict):
        return []
    ex = d.get("extract")
    if not isinstance(ex, dict):
        return []
    md = ex.get("metadata")
    return md if isinstance(md, list) else []


def norm(s):
    return " ".join(str(s or "").split()).strip()


def gather(theme_filter=None):
    con = open_zian()
    cols = {r[1] for r in con.execute("PRAGMA table_info(papers)")}
    if "extraction_data" not in cols:
        print("papers 表还没有 extraction_data 列 —— 说明还没跑过 zian-summarize.py。")
        print("先跑：python zian-summarize.py --theme \"<主题>\"")
        con.close()
        return None
    sql = ("SELECT id, title, theme, year, extraction_data FROM papers "
           "WHERE theme IS NOT NULL AND TRIM(theme)<>'' "
           "AND extraction_data IS NOT NULL AND TRIM(extraction_data)<>''")
    rows = con.execute(sql).fetchall()
    con.close()

    # theme -> kind -> Counter(name)
    stats = defaultdict(lambda: defaultdict(Counter))
    # theme -> year -> count（有多少篇做了结构化抽取）
    byyear = defaultdict(Counter)
    papers = defaultdict(set)

    for r in rows:
        themes = [t.strip() for t in (r["theme"] or "").split("|") if t.strip()]
        if theme_filter and theme_filter not in themes:
            continue
        md = parse_meta(r["extraction_data"])
        if not md:
            continue
        y = str(r["year"] or "").strip() or "未知"
        for t in themes:
            papers[t].add(r["id"])
            byyear[t][y] += 1
            for it in md:
                if not isinstance(it, dict):
                    continue
                tp = norm(it.get("type"))
                nm = norm(it.get("name"))
                if tp and nm and any(tp == k for k, _ in KINDS):
                    stats[t][tp][nm] += 1
    return stats, byyear, papers, len(rows)


def render(theme, kinds, years, n_papers, top, total_rows):
    lines = []
    lines.append("## %s" % theme)
    lines.append("")
    lines.append("已做结构化抽取的论文：**%d 篇**。" % n_papers)
    lines.append("")
    if years:
        ys = sorted([y for y in years if y != "未知"], key=lambda x: str(x), reverse=True)
        seg = "，".join("%s 年 %d 篇" % (y, years[y]) for y in ys[:8])
        if "未知" in years:
            seg += "，年份未知 %d 篇" % years["未知"]
        lines.append("**年份分布**：%s" % seg)
        lines.append("")
    for key, label in KINDS:
        c = kinds.get(key) or Counter()
        if not c:
            continue
        lines.append("### %s（%d 个不同项）" % (label, len(c)))
        lines.append("")
        for name, n in c.most_common(top):
            lines.append("- %s — %d 篇" % (name, n))
        if len(c) > top:
            lines.append("- …另有 %d 项" % (len(c) - top))
        lines.append("")
    if total_rows:
        lines.append("> 全库已有结构化抽取的论文共 %d 篇；本主题占 %d 篇。" % (total_rows, n_papers))
        lines.append("")
    return "\n".join(lines)


def write_back(report, n_themes):
    """把报告写回 ZIAN 的 theme_stats 表（供插件读取）。只 INSERT/UPDATE，绝不 DELETE。"""
    con = sqlite3.connect(ZIAN_DB, timeout=60)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS theme_stats ("
                    "theme TEXT PRIMARY KEY, content TEXT, generated_at TEXT, source_papers INTEGER)")
        for theme, content, n in report:
            con.execute(
                "INSERT INTO theme_stats (theme, content, generated_at, source_papers) "
                "VALUES (?,?,?,?) "
                "ON CONFLICT(theme) DO UPDATE SET content=excluded.content, "
                "generated_at=excluded.generated_at, source_papers=excluded.source_papers",
                (theme, content, datetime.now().isoformat(timespec="seconds"), n))
        con.commit()
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--write", action="store_true", help="写回 theme_stats 表供插件读取")
    ap.add_argument("--out", help="把 markdown 报告写到文件")
    args = ap.parse_args()

    got = gather(args.theme)
    if got is None:
        return 2
    stats, byyear, papers, total_rows = got

    themes = sorted(papers.keys(), key=lambda t: -len(papers[t]))
    if not themes:
        print("没有可聚合的数据（还没有任何论文做过结构化抽取）。")
        return 0

    print("=== 按主题聚合结构化统计 ===")
    print("已有结构化抽取的论文（全库）: %d 篇" % total_rows)
    print("涉及主题: %d 个" % len(themes))
    print()

    report = []
    for t in themes:
        n = len(papers[t])
        md = render(t, stats[t], byyear[t], n, args.top, total_rows)
        print(md)
        print()
        report.append((t, md, n))

    if args.out:
        header = ["# 主题结构化统计（自动生成）", "",
                  "生成时间：%s" % datetime.now().isoformat(timespec="seconds"),
                  "数据来源：`papers.extraction_data`（由 `zian-summarize.py` 写入）", "",
                  "> 本文由 `zian-theme-stats.py` 自动生成，请勿手工编辑。", ""]
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(header) + "\n".join(md for _, md, _ in report))
        print("已写出: %s" % args.out)

    if args.write:
        write_back(report, len(report))
        print("已写回 theme_stats 表（%d 个主题）" % len(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
