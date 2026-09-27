#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
主题调研报告的生成端（Phase 4 的"上游"）。

让 ZIAN 的 `theme_analysis` 表从"只有后端产出的 14 篇"变成"每个主题都有"，
这样趋势窗口（工具菜单 → 主题趋势分析）对每个主题都有内容可看。

和 zian-summarize.py 的分工
---------------------------
  zian-summarize.py   —— 逐篇论文：八点结构总结 + 结构化抽取
  zian-theme-stats.py —— 跨论文聚合计数（模型/方法/指标/数据集）
  **本脚本**           —— 跨论文综述：把该主题下若干篇论文的八点总结 + 聚合统计
                          喂给 LLM，产出一篇"这个主题在研究什么、怎么演化"的调研报告

## 为什么要先跑前两个再跑这个
本脚本的全部输入来自 `papers.summary`（八点结构）与 `papers.extraction_data`。
如果某主题一篇都没做过总结，本脚本会明确跳过它并提示先跑 zian-summarize.py，
而不是让 LLM 凭空编一份"调研报告"（那是造假）。

用法
----
  python zian-theme-analysis.py --list                  # 看每个主题可用素材量
  python zian-theme-analysis.py --theme "在线策略蒸馏"    # 生成单个主题
  python zian-theme-analysis.py --all --min-papers 5     # 所有素材足够的主题
  python zian-theme-analysis.py --theme X --dry-run      # 只显示会喂给模型的素材概要

安全
----
· 只 INSERT/UPDATE `theme_analysis`，**绝不 DELETE**；写前备份
· 素材不足的主题跳过，不编造
· 逐主题写回 + 状态文件，中断不丢
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime

BACKEND = r"E:\ZIAN-Papers-system\backend"
ZIAN_DB = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "zian-theme-analysis-state.json")

sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
os.chdir(BACKEND)

# 喂给 LLM 的素材上限：论文太多时不能把 100 篇全塞进去（token 与注意力都不划算），
# 按 `citation_count` 排序取前 N 篇 + 说明一共多少篇。
MAX_PAPERS_IN_CONTEXT = 18
MAX_CHARS_PER_PAPER = 2600
MAX_TOTAL_CHARS = 60000

PROMPT = """你是学术领域的调研分析助手。下面给你某个研究主题下的一组论文的结构化精读笔记，
以及该主题的结构化统计（常用模型 / 对比方法 / 评估指标 / 数据集的出现次数）。

请写一份**中文主题调研报告**，严格依据给定材料，不得引入材料中没有的信息。
不要编造论文标题、作者、数字或结论；材料里没有的就不要写。

用 Markdown 输出，包含以下小节（没有材料支撑的小节写"现有材料不足，无法判断"）：

## 一、主题概览
这个主题在研究什么问题，为什么值得研究。3~5 句。

## 二、技术路线分类
把材料里的论文按方法思路归成 2~4 类，每类说明：核心思想、代表论文（用 arXiv id 标注）、
类内共性与差异。

## 三、演化脉络
按年份梳理方法/关注点的变化。如果材料里年份跨度很小或年份缺失，就直说材料不足以判断趋势。

## 四、方法与评测的收敛情况
依据统计数字说明：哪些主干模型/数据集/指标被反复使用（领域事实标准），
哪些对比方法最常出现（说明大家主要在跟谁比）。要引用具体的计数。

## 五、公开问题与可做方向
从材料的"已有工作缺陷"与"关键发现"里归纳还没解决的问题，给出 3~5 条。
每条要写清依据来自哪类材料。

要求：具体、可核对，避免"具有重要意义""取得了良好效果"这类空话。
"""


def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def connect_ro():
    from zian_read import open_zian
    return open_zian()


def connect_rw():
    con = sqlite3.connect(ZIAN_DB, timeout=60)
    con.row_factory = sqlite3.Row
    return con


def backup_db():
    """写库前备份。**用 zian_read.backup_db**：它带去重（10 分钟内复用）与保留份数上限。

    为什么不用自己那份"每次都复制一份"的版本：实测后果是备份累积到
    75 份 / 22.69 GB，把 E: 盘压到只剩 11.4 GB。zian-apply.py 本来有 600 秒去重，
    我自己重写一份等于绕过了那层保护。
    """
    from zian_read import backup_db as _bk
    dest, made = _bk(ZIAN_DB, verbose=False)
    if made:
        log("已备份 -> %s" % (os.path.basename(dest) if dest else "(失败)"))


def parse_meta(raw):
    if not raw:
        return []
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    ex = d.get("extract") if isinstance(d, dict) else None
    md = ex.get("metadata") if isinstance(ex, dict) else None
    return md if isinstance(md, list) else []


def gather_themes():
    """返回 {theme: [paper_rows]}，只统计有八点结构总结的论文。"""
    con = connect_ro()
    cols = {r[1] for r in con.execute("PRAGMA table_info(papers)")}
    has_ed = "extraction_data" in cols
    sel = "id, title, theme, year, summary, citation_count"
    if has_ed:
        sel += ", extraction_data"
    rows = con.execute(
        "SELECT %s FROM papers WHERE theme IS NOT NULL AND TRIM(theme)<>''" % sel).fetchall()
    con.close()

    by_theme = {}
    for r in rows:
        # 只认可"八点结构"的总结：`## 1.` 与 `## 8.` 都在
        s = r["summary"] or ""
        if s.count("\n#") < 3 or "## 1." not in s or "## 8." not in s:
            continue
        for t in (r["theme"] or "").split("|"):
            t = t.strip()
            if t:
                by_theme.setdefault(t, []).append(r)
    return by_theme


def build_context(theme, papers, top=12):
    """把该主题的素材拼成给 LLM 的上下文。"""
    def key(r):
        try:
            return -(int(r["citation_count"] or 0))
        except Exception:
            return 0

    ordered = sorted(papers, key=key)
    picked = ordered[:MAX_PAPERS_IN_CONTEXT]

    parts = ["# 主题：%s" % theme, "",
             "该主题下**已做结构化总结的论文共 %d 篇**，下面列出其中 %d 篇（按引用数排序）。"
             % (len(papers), len(picked)), ""]

    # 结构化统计（来自 extraction_data）
    kinds = [("experimental_model", "实验模型"), ("baseline_method", "对比方法"),
             ("evaluation_metric", "评估指标"), ("dataset", "数据集")]
    counters = {k: Counter() for k, _ in kinds}
    for r in papers:
        if "extraction_data" not in r.keys():
            continue
        for it in parse_meta(r["extraction_data"]):
            if not isinstance(it, dict):
                continue
            tp = str(it.get("type") or "").strip()
            nm = " ".join(str(it.get("name") or "").split())
            if tp in counters and nm:
                counters[tp][nm] += 1
    parts.append("## 结构化统计（全主题 %d 篇的实体出现次数）" % len(papers))
    for k, label in kinds:
        c = counters[k]
        if c:
            top_items = "，".join("%s×%d" % (n, v) for n, v in c.most_common(top))
            parts.append("- **%s**（%d 个不同项）：%s" % (label, len(c), top_items))
        else:
            parts.append("- **%s**：材料中无记录" % label)
    parts.append("")

    parts.append("## 逐篇精读笔记")
    total = 0
    for r in picked:
        chunk = "\n### arXiv:%s  %s（%s年，引用%s）\n%s" % (
            r["id"], (r["title"] or "")[:120], r["year"] or "?", r["citation_count"] or "?",
            (r["summary"] or "")[:MAX_CHARS_PER_PAPER])
        if total + len(chunk) > MAX_TOTAL_CHARS:
            parts.append("\n（材料已达长度上限，其余论文未纳入）")
            break
        parts.append(chunk)
        total += len(chunk)
    return "\n".join(parts)


def validate_report(text):
    """校验报告是否可用。**不能信 LLM 说成功**。

    这里只守真正重要的三件事，不做过度约束 —— 实测的教训：

    1. **长度下限**：太短必然没内容。
    2. **不能是思考过程泄漏**：踩过最惨的一次是把 22735 字符的"我们需要回答用户…"
       当 summary 写进了库。特征词只查开头，因为正文里提到"我们需要"是正常的。
    3. **不能是被截断的半截报告**：这是本脚本实测踩到的真坑 ——
       `deepseek-v4-flash` 是推理模型，`max_tokens=8192` 时预算被思考过程吃掉，
       正文写到第 3/4 节就断掉（末尾是"…材料覆盖的场景包括隐私与"这种半句）。
       所以判断"是否写完"比"五个小节标题是否齐全"更靠谱。

    为什么**不**强制五个小节标题齐全：模型偶尔会把 `## 一、主题概览` 写成
    `## 一. 主题概览` 或不加冒号，过严的标题匹配会把合格报告判死（实测误杀过 3 次）。
    内容是否覆盖那些方面，用户一眼就能看出来，不需要代码替他们判断。
    """
    t = (text or "").strip()
    if len(t) < 600:
        return False, "太短（%d 字符）" % len(t)

    leak = ("我们需要", "用户要求", "让我来", "we need to", "首先我需要", "我需要写",
            "用户给了一篇", "我们需要回答")
    head = t[:400]
    if any(x in head for x in leak):
        return False, "开头像是模型的思考过程"

    # 完整性：结尾应该是个句末，而不是停在半句上
    tail = t[-80:].rstrip()
    if not tail.endswith(("。", "！", "？", "）", ")", "”", "】", ".", "`", "|", "-")):
        return False, "结尾不像完整句子（疑似被 max_tokens 截断）：%r" % tail[-40:]

    # 至少要有 2 个 markdown 小节，否则不成报告
    n_head = len([1 for ln in t.split("\n") if ln.lstrip().startswith("##")])
    if n_head < 2:
        return False, "只有 %d 个 markdown 小节，不成报告" % n_head

    return True, ""


async def generate(theme, papers, cfg, temperature=0.3, max_tokens=8192):
    from app.services.llm_providers.factory import create_llm_client
    ctx = build_context(theme, papers)
    client = create_llm_client(cfg.provider, config=cfg)
    messages = [{"role": "system", "content": PROMPT},
                {"role": "user", "content": ctx}]
    loop = asyncio.get_running_loop()

    # 重试：实测同一个主题有时会返回只有 271 字符的短回答（疑似模型偶发的空转/拒答），
    # 而换个时间重试就正常。所以这里自己重试，并把**失败时的原文片段**带出去，
    # 否则只报"太短（271 字符）"完全没法判断是拒答、截断还是格式跑偏。
    last = None
    for attempt in range(1, 4):
        raw = await loop.run_in_executor(
            None, lambda: client.chat(messages=messages, temperature=temperature,
                                      max_tokens=max_tokens, usage_scenario="主题调研报告"))
        ok, why = validate_report(raw)
        if ok:
            return raw, True, "", ctx
        last = (raw, why)
        log("  第 %d 次生成不合格（%s），原文前 200 字符：%r"
            % (attempt, why, (raw or "")[:200]))
        await asyncio.sleep(3 * attempt)
    raw, why = last
    return raw, False, why, ctx


def ensure_paper_count_column():
    """给 theme_analysis 补一列 paper_count。

    为什么需要：趋势窗口想显示"这份报告基于 N 篇论文"，用户才能判断可信度。
    实测这张表只有 id/theme/analysis_content/created_at/updated_at —— 没有计数列，
    所以 报告里虽然写了"素材 8 篇"，窗口上却看不到。只做 ADD COLUMN（幂等），不删列。
    """
    con = connect_rw()
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(theme_analysis)")}
        if "paper_count" not in cols:
            con.execute("ALTER TABLE theme_analysis ADD COLUMN paper_count INTEGER DEFAULT 0")
            con.commit()
            return True
    finally:
        con.close()
    return False


def write_back(theme, content, n_papers):
    """写 theme_analysis。表结构未知时按最小列集写（theme + analysis_content）。"""
    ensure_paper_count_column()
    con = connect_rw()
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(theme_analysis)")}
        if not cols:
            con.execute("CREATE TABLE IF NOT EXISTS theme_analysis ("
                        "theme TEXT PRIMARY KEY, analysis_content TEXT, updated_at TEXT, "
                        "paper_count INTEGER DEFAULT 0)")
            cols = {"theme", "analysis_content", "updated_at", "paper_count"}
        now = datetime.now().isoformat(timespec="seconds")
        row = con.execute("SELECT 1 FROM theme_analysis WHERE theme=?", (theme,)).fetchone()
        if row:
            sets = ["analysis_content=?"]
            params = [content]
            if "updated_at" in cols:
                sets.append("updated_at=?")
                params.append(now)
            if "paper_count" in cols:
                sets.append("paper_count=?")
                params.append(n_papers)
            params.append(theme)
            con.execute("UPDATE theme_analysis SET %s WHERE theme=?" % ",".join(sets), params)
        else:
            keys = ["theme", "analysis_content"]
            vals = [theme, content]
            if "updated_at" in cols:
                keys.append("updated_at")
                vals.append(now)
            if "paper_count" in cols:
                keys.append("paper_count")
                vals.append(n_papers)
            con.execute("INSERT INTO theme_analysis (%s) VALUES (%s)"
                        % (",".join(keys), ",".join("?" * len(keys))), vals)
        con.commit()
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true", help="列出每个主题可用的素材量")
    ap.add_argument("--min-papers", type=int, default=4,
                    help="素材不足这么多篇就跳过（避免让小样本生成「看起来很确定」的报告）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="已有报告也重新生成")
    # ⚠️ 默认 16384 而不是 8192：deepseek-v4-flash 是推理模型，max_tokens 预算先被
    # 思考过程占用。实测 8192 时正文写到第 3/4 节就断（输出 15227 字符却是思考过程），
    # 16384 起才稳定产出完整报告。
    ap.add_argument("--max-tokens", type=int, default=16384)
    args = ap.parse_args()

    by_theme = gather_themes()

    if args.list:
        con = connect_ro()
        have = set()
        try:
            have = {r[0] for r in con.execute("SELECT theme FROM theme_analysis")}
        except Exception:
            pass
        con.close()
        print("%-36s %8s  %s" % ("主题", "素材篇数", "现有报告"))
        print("-" * 64)
        for t in sorted(by_theme, key=lambda x: -len(by_theme[x])):
            print("%-36s %8d  %s" % (t[:36], len(by_theme[t]), "有" if t in have else "无"))
        print()
        print("总计: %d 个主题有素材，共 %d 篇做过八点总结的论文"
              % (len(by_theme), sum(len(v) for v in by_theme.values())))
        return 0

    targets = []
    if args.theme:
        targets = [args.theme]
    elif args.all:
        targets = sorted(by_theme, key=lambda x: -len(by_theme[x]))
    else:
        ap.error("需要 --theme 或 --all（或用 --list 先看素材）")

    # LLM 配置
    from app.services.settings_service import SettingsService
    svc = SettingsService()
    dbm = svc.get_daily_briefing_model()
    cfg = svc.build_llm_config(getattr(dbm, "api_profile_id", None),
                               getattr(dbm, "model_name", None))
    log("LLM: model=%s" % getattr(cfg, "model_name", "?"))

    st = {"done": {}, "failed": {}}
    if os.path.exists(STATE_PATH):
        try:
            st = json.load(open(STATE_PATH, encoding="utf-8"))
        except Exception:
            pass

    if not args.dry_run:
        backup_db()

    done = skipped = failed = 0
    for theme in targets:
        papers = by_theme.get(theme) or []
        if len(papers) < args.min_papers:
            log("跳过 %s：素材只有 %d 篇（阈值 %d）" % (theme, len(papers), args.min_papers))
            skipped += 1
            continue
        if theme in st.get("done", {}) and not args.force:
            log("跳过 %s：state 里已生成过（要重做加 --force）" % theme)
            skipped += 1
            continue
        if args.dry_run:
            ctx = build_context(theme, papers)
            log("dry-run %s：素材 %d 篇，喂给模型的上下文 %d 字符（约 %d tokens）、%d 篇逐篇笔记"
                % (theme, len(papers), len(ctx), len(ctx) // 2,
                   min(len(papers), MAX_PAPERS_IN_CONTEXT)))
            continue
        t0 = time.time()
        try:
            raw, ok, why, ctx = asyncio.run(generate(theme, papers, cfg, max_tokens=args.max_tokens))
            if not ok:
                raise RuntimeError("报告重试 3 次仍不合格：%s。原文前 300 字符：%r"
                                   % (why, (raw or "")[:300]))
            write_back(theme, raw, len(papers))
            st.setdefault("done", {})[theme] = {
                "at": datetime.now().isoformat(timespec="seconds"),
                "papers": len(papers), "chars": len(raw),
            }
            json.dump(st, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            done += 1
            log("✓ %s：素材 %d 篇 → 报告 %d 字符（%.0fs）"
                % (theme, len(papers), len(raw), time.time() - t0))
        except Exception as e:
            st.setdefault("failed", {})[theme] = {
                "error": "%s: %s" % (type(e).__name__, str(e)[:200]),
                "at": datetime.now().isoformat(timespec="seconds"),
            }
            json.dump(st, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            failed += 1
            log("✗ %s：%s" % (theme, e))
        time.sleep(4)   # 尊重 LLM 限速

    log("完成：生成 %d，跳过 %d，失败 %d" % (done, skipped, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
