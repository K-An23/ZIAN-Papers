#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
导出某个主题的素材，供 agent **自己读、自己写报告**（skill: zian-theme-trends）。

为什么需要这个脚本：手工从库里捞素材容易漏字段、也容易把格式搞乱。
这个脚本只做**只读导出**，不做任何推理、不调用 LLM —— 推理由 agent 自己做。

用法：
  python zian-theme-material.py "在线策略蒸馏"              # 看统计 + 论文清单
  python zian-theme-material.py "在线策略蒸馏" --sections   # 再导出各篇的八节摘录
  python zian-theme-material.py "在线策略蒸馏" --sections --out material.md
"""

import argparse
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from zian_read import open_zian  # noqa: E402

TH = "theme IS NOT NULL AND TRIM(theme)<>''"
KINDS = [("experimental_model", "实验模型"), ("baseline_method", "对比方法"),
         ("evaluation_metric", "评估指标"), ("dataset", "数据集")]


def fetch(theme):
    c = open_zian()
    cols = {r[1] for r in c.execute("PRAGMA table_info(papers)")}
    sel = "id, title, theme, year, summary, abstract, citation_count"
    if "extraction_data" in cols:
        sel += ", extraction_data"
    rows = []
    for r in c.execute("SELECT %s FROM papers WHERE %s" % (sel, TH)).fetchall():
        themes = [t.strip() for t in (r["theme"] or "").split("|") if t.strip()]
        if theme in themes:
            rows.append(r)
    stats = None
    try:
        s = c.execute("SELECT content, source_papers FROM theme_stats WHERE theme=?",
                      (theme,)).fetchone()
        stats = dict(s) if s else None
    except Exception:
        pass
    c.close()
    return rows, stats


def kind_counts(rows):
    """直接从 extraction_data 数四类实体（不依赖 theme_stats，口径更可靠）。"""
    cnt = {k: Counter() for k, _ in KINDS}
    for r in rows:
        ed = r["extraction_data"] if "extraction_data" in r.keys() else None
        if not ed:
            continue
        try:
            md = (json.loads(ed).get("extract") or {}).get("metadata") or []
        except Exception:
            continue
        for it in md:
            if isinstance(it, dict):
                t, n = it.get("type"), " ".join(str(it.get("name") or "").split())
                if t in cnt and n:
                    cnt[t][n] += 1
    return cnt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("theme")
    ap.add_argument("--sections", action="store_true", help="导出各篇八节摘录")
    ap.add_argument("--max-papers", type=int, default=40, help="摘录最多多少篇（按引用数排）")
    ap.add_argument("--chars-per-paper", type=int, default=1500)
    ap.add_argument("--out", help="写到文件而不是 stdout")
    args = ap.parse_args()

    rows, stats = fetch(args.theme)
    if not rows:
        print("该主题没有论文：%s" % args.theme)
        return 1

    eight = [r for r in rows if "## 8." in (r["summary"] or "")]
    cnt = kind_counts(rows)
    out = []
    out.append("# 主题素材：%s" % args.theme)
    out.append("")
    out.append("论文数 **%d**，其中做过八点精读的 **%d** 篇。" % (len(rows), len(eight)))
    yrs = Counter(str(r["year"] or "未知") for r in rows)
    out.append("")
    out.append("**年份分布**：" + "，".join("%s 年 %d 篇" % (y, n)
                                        for y, n in sorted(yrs.items(), reverse=True)))
    out.append("")
    out.append("## 结构化统计（四类实体的出现次数）")
    out.append("")
    for k, label in KINDS:
        c = cnt[k]
        if c:
            items = "，".join("%s×%d" % (n, v) for n, v in c.most_common(15))
            out.append("- **%s**（%d 个不同项）：%s" % (label, len(c), items))
        else:
            out.append("- **%s**：材料中无记录" % label)
    out.append("")
    out.append("## 论文清单（按引用数降序）")
    out.append("")

    def ck(r):
        try:
            return -(int(r["citation_count"] or 0))
        except Exception:
            return 0

    ordered = sorted(rows, key=ck)
    for i, r in enumerate(ordered, 1):
        out.append("%3d. `arXiv:%s` %s（%s年，引用%s）" % (
            i, r["id"], (r["title"] or "")[:100], r["year"] or "?", r["citation_count"] or "?"))

    if args.sections:
        out.append("")
        out.append("## 八点精读摘录（前 %d 篇，按引用数降序）" % min(args.max_papers, len(ordered)))
        out.append("")
        n = 0
        for r in ordered:
            s = r["summary"] or ""
            if "## 8." not in s:
                continue
            n += 1
            if n > args.max_papers:
                break
            out.append("### `arXiv:%s` %s" % (r["id"], (r["title"] or "")[:90]))
            excerpt = s[:args.chars_per_paper]
            if len(s) > args.chars_per_paper:
                excerpt += "\n…（截断）"
            out.append(excerpt)
            out.append("")

    text = "\n".join(out)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print("已导出 -> %s（%d 字符）" % (args.out, len(text)))
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
