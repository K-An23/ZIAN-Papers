#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ZIAN 论文总结 / 结构化抽取的生产端（Phase 3 + Phase 5 的数据基础）。

它在整个架构里的位置
--------------------
ZIAN-Papers 的展示层（Zotero 插件面板、笔记）**只读** ZIAN 库；真正"生产内容"的
是这里的脚本。它复用 ZIAN 后端已经配好的 LLM（DeepSeek），所以不需要再配一份 key。

复用后端而不是重写一套 LLM 调用，原因：
  · 后端已有八点总结 prompt（runtime_settings.json 的 paper_summary_prompt），
    实测它产出的结构正好覆盖路线图要的"实验模型/对比方法/评估指标/数据集"
    （对应第 5/6/7/8 点）
  · 后端已有 PDF 全文下载 + 文本抽取 + 按 URL 哈希缓存（cache/pdf_text/）
  · 后端已有结构化抽取（paper_extractor）

八点 sections 与 ZIAN 字段的对应
--------------------------------
  problem_definition      → 问题与场景定义
  prior_work_limitations  → 已有工作的缺陷
  innovations             → 论文的创新点（也写进 summary 的开头）
  method                  → 核心方法与关键技术
  datasets_preprocessing  → **数据集与预处理**（Phase 5 的「数据集」列）
  target_model            → **目标实验模型**（Phase 5 的「实验模型」列）
  baselines_adaptation    → **对比方法及适配**（Phase 5 的「对比方法」列）
  metrics_findings        → **评估指标与关键发现**（Phase 5 的「评估指标」列）

写到哪
------
1. `papers.summary` —— 八点 markdown 原文（面板与笔记展示的就是它）
2. `papers.extraction_data` —— 本次新增列，存 JSON：
   {"sections": {...八点...}, "extract": {metadata/core_question/general_phenomena/method_solutions},
    "meta": {"source": "full_text|abstract_only", "model": ..., "at": ...}}
   为什么不塞进原字段：`general_phenomena` / `method_solutions_json` 是 ZIAN 原有字段，
   语义是"现象/方案"，硬把数据集塞进去会污染既有语义。新增一列最省风险。

用法
----
  python zian-summarize.py --single 2503.06639          # 单篇
  python zian-summarize.py --theme "GRPO·理论基础"       # 按主题批量
  python zian-summarize.py --theme X --limit 3 --dry-run # 先看要处理哪些，不花钱
  python zian-summarize.py --theme X --workers 4        # 并行
  python zian-summarize.py --fields-only --theme X      # 只跑结构化抽取（便宜）
  python zian-summarize.py --all --only-missing          # 全量补缺（跳过已总结的）

安全
----
· 只写 `papers` 表，只允许 UPDATE / ALTER ADD COLUMN，**绝不 DELETE**
· 写前自动备份主库（含 -wal/-shm）
· 断点续跑：每个任务的结果立刻追加到 state 文件，中断后不重复花钱
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

BACKEND = r"E:\ZIAN-Papers-system\backend"
ZIAN_DB = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "zian-summarize-state.json")
PROMPT_PATH = os.path.join(HERE, "prompts", "zian_summary_prompt.txt")

sys.path.insert(0, BACKEND)
sys.path.insert(0, HERE)
os.chdir(BACKEND)

# 八个 section 的键与中文标题（顺序即展示顺序）
SECTION_ORDER = [
    ("problem_definition", "问题与场景定义"),
    ("prior_work_limitations", "已有工作的缺陷与不足"),
    ("innovations", "论文的创新点"),
    ("method", "核心方法与关键技术"),
    ("datasets_preprocessing", "实验数据集与预处理"),
    ("target_model", "目标实验模型"),
    ("baselines_adaptation", "对比方法及其适配调整"),
    ("metrics_findings", "评估指标与关键发现"),
]
SECTION_KEYS = [k for k, _ in SECTION_ORDER]

# 兜底 prompt：**必须显式要求 `## N. 标题` 格式**。
#
# 为什么不能用后端那份 paper_summary_prompt：它是**一整段连续文字**列出八点，
# 从来没要求模型输出 markdown 标题。而 paper_summarizer._parse_sections 是按
# `^#{1,3}\s*\d+` 找标题的 —— 于是解析必然失败，然后走它的兜底分支
# **把整坨回答塞进 method 字段**。实测后果：一篇 22735 字符的"思考过程"
# （模型把内部推理也吐出来了）被当成 summary 写进了库。
# 所以这里自带一份格式明确的 prompt，并且**在写库前自己校验**（见 validate_sections）。
DEFAULT_PROMPT = """你是一篇学术论文的精读助手。基于给定的论文内容，严格依据原文信息生成审阅笔记。

【硬性要求】
1. 只输出下面 8 个小节，不要输出任何开场白、思考过程、解释或总结。
2. 每个小节必须以 `## N. 标题` 起头（N 是 1~8 的编号，标题用下面给定的中文标题），不要用别的标题层级。
3. 每节内容用紧凑的中文条目式陈述，直接给结论与事实，不要写"我们需要…""用户要求…"这类过程性文字。
4. 不得引入原文未提及的观点或推断；原文没写的就写"原文未明确说明"。
5. 涉及关键公式时用 LaTeX 行内写成 $...$，块级写成 $$...$$，符号与原文一致。

【八个节】
## 1. 问题与场景定义
论文设定的应用场景，以及该场景下要解决的核心问题。一两句话讲清。
## 2. 已有工作的缺陷与不足
引用原文指出的前人方法的关键局限，要具体，不泛泛而谈。
## 3. 论文的创新点
新思想 / 新机制 / 新框架，以及它与已有方法的本质区别。
## 4. 核心方法与关键技术
方法的设计动机与流程；关键公式用 LaTeX 准确给出并简要说明符号。
## 5. 实验数据集与预处理
列出所有数据集名称，逐个说明在本论文中的用途与预处理步骤。
## 6. 目标实验模型
验证方法有效性的主干模型架构（含关键组件）。
## 7. 对比方法及其适配调整
列出全部基线方法，以及为公平比较所做的适配性修改。
## 8. 评估指标与关键发现
采用的评估指标，以及有实验数据支撑的启发性发现。
"""


def load_prompt(args):
    if getattr(args, "prompt_file", None):
        with open(args.prompt_file, "r", encoding="utf-8") as f:
            return f.read()
    if os.path.exists(PROMPT_PATH):
        with open(PROMPT_PATH, "r", encoding="utf-8") as f:
            return f.read()
    return DEFAULT_PROMPT

# ---------------------------------------------------------------- 全文获取

PDF_CACHE_DIR = os.path.join(BACKEND, "cache", "pdf_text")


def read_pdf_cache(pdf_url):
    """先看本地缓存（按 PDF URL 的 sha1 命名，与后端 pdf_fulltext 一致）。

    缓存命中就完全不碰网络 —— 这既快，也能避开 arXiv 的限流
    （实测：批量跑时并发下载 PDF 会触发 arXiv 429/406，连 API 检索都一起被限）。
    """
    u = (pdf_url or "").strip()
    if not u:
        return None
    import hashlib
    key = hashlib.sha1(u.encode("utf-8")).hexdigest()
    p = os.path.join(PDF_CACHE_DIR, key + ".txt")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8", errors="ignore") as f:
                t = f.read()
            return t if t.strip() else None
        except OSError:
            return None
    return None


def fetch_pdf_text_now(pdf_url):
    """下载 PDF 并抽文本。**带超时**。

    为什么不用后端 pdf_fulltext.fetch_pdf_text：它内部没有请求超时。
    实测批量跑时遇到 arXiv 限流，这个调用会长时间挂住，整个批次像死了一样
    （进程活着、没有任何输出、state 也不再更新）。这里自己下、自己带超时。
    """
    import io
    import re

    import httpx
    from pypdf import PdfReader

    with httpx.stream("GET", pdf_url, timeout=httpx.Timeout(45.0, connect=10.0),
                      headers={"User-Agent": "ZIAN-Papers/1.0"}, follow_redirects=True) as r:
        if r.status_code != 200:
            raise RuntimeError("HTTP %d" % r.status_code)
        buf = io.BytesIO()
        for chunk in r.iter_bytes():
            buf.write(chunk)
    data = buf.getvalue()
    if not data[:5].startswith(b"%PDF"):
        raise RuntimeError("返回的不是 PDF")
    reader = PdfReader(io.BytesIO(data))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            continue
    text = "\n".join(parts)
    # 去掉参考文献段（与后端同样的思路：参考文献对八点总结没用且很占 token）
    text = re.sub(r"(?im)^\s*(references|bibliography)\s*$.*", "", text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text.strip()) < 500:
        raise RuntimeError("抽出的文本过少（%d 字符）" % len(text.strip()))
    # 顺手写回缓存，下次就不用再下载
    try:
        import hashlib
        os.makedirs(PDF_CACHE_DIR, exist_ok=True)
        key = hashlib.sha1(pdf_url.encode("utf-8")).hexdigest()
        with open(os.path.join(PDF_CACHE_DIR, key + ".txt"), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass
    return text


# ---------------------------------------------------------------- 校验（写库前的守门人）

def validate_sections(sections, raw=None):
    """校验八点结构是否真的被解析出来。

    为什么必须有这一步：**不能信"LLM 说成功"**。实测踩过——后端返回
    {"success": True, "data": {...}}，但八个 section 里 7 个是空的，第 8 个塞了
    22735 字符的"思考过程"。原因是 paper_summarizer._parse_sections 在找不到
    markdown 标题时会兜底"整体作为 method 字段"，而它只在日志里 WARNING，
    返回值看起来完全正常。若直接写库，库里就多了一篇垃圾 summary。

    **第二个坑（更隐蔽，事后才发现在库里留下 5 篇半截 summary）**：
    `max_tokens=8192` 对推理模型不够（预算先被思考过程占用），正文写到一半就断：
      · 有的后三节全空：各节长度 = [296,840,800,2174,549,0,0,0]
      · 有的断在公式中间：`{\\mathrm{GRPO}}(\\theta)=\\frac{1}{\\sum_{i=1}^N|\\tau_i|}\\sum_{`
    这些都能通过"八点至少 4 节非空"的旧校验（前几节是完整的），所以旧校验没拦住。
    现在额外检查：**后面两节不能为空** + **末尾必须像完整句子**。

    返回 (ok, reason)。ok=False 的论文**不写库**，留待重试。
    """
    filled = {k: str(sections.get(k) or "").strip() for k in SECTION_KEYS}
    nonempty = [k for k, v in filled.items() if v]
    if not nonempty:
        return False, "八点全为空"
    if len(nonempty) < 4:
        return False, "只有 %d 节有内容（%s），疑似未按模板输出" % (len(nonempty), ",".join(nonempty))

    # 末两节不能为空：这是"预算耗尽"最直接的症状
    tail_keys = SECTION_KEYS[-2:]
    missing_tail = [k for k in tail_keys if not filled[k]]
    if missing_tail:
        return False, "末两节为空（%s），疑似被 max_tokens 截断" % ",".join(missing_tail)

    # 单节异常膨胀 = 整坨回答被塞进一节（思考过程泄漏的典型特征）
    total = sum(len(v) for v in filled.values())
    biggest = max(len(v) for v in filled.values())
    if total > 0 and biggest / total > 0.9 and total > 3000:
        return False, "单节占全文 %.0f%%（%d 字符），疑似整坨回答塞进一节" % (100.0 * biggest / total, biggest)

    # 泄漏思考过程的特征词
    leak = ("我们需要回答", "用户要求", "我们需要从", "让我", "首先我需要", "we need to answer")
    for k, v in filled.items():
        if any(t in v[:400] for t in leak):
            return False, "第 %s 节开头像是模型思考过程" % k

    # 最后一节必须收尾完整（断在公式/半句上的要拦住）
    last_text = filled[SECTION_KEYS[-1]]
    tail = last_text.rstrip()[-60:]
    if not tail.endswith(("。", "！", "？", "）", ")", "”", "】", ".", "`", "|", "$")):
        return False, "第八节结尾不像完整句子（疑似截断）：%r" % tail[-40:]

    return True, ""


def describe_sections(sections):
    return " ".join("%s=%d" % (k, len(str(sections.get(k) or "").strip())) for k in SECTION_KEYS)


# ---------------------------------------------------------------- 参数

def parse_args():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--single", metavar="ID", help="只处理这一篇（ZIAN 的 id，即 arXiv id）")
    g.add_argument("--theme", metavar="THEME", help="处理该主题下的论文")
    g.add_argument("--all", action="store_true", help="处理全部有主题的论文")
    ap.add_argument("--limit", type=int, default=0, help="最多处理 N 篇（0=不限）")
    ap.add_argument("--workers", type=int, default=3, help="并发数（默认 3；受 LLM 限速约束）")
    ap.add_argument("--rpm", type=int, default=10, help="LLM 每分钟请求上限（读后端配置，默认 10）")
    ap.add_argument("--dry-run", action="store_true", help="只列出要处理的论文，不调 LLM 也不写库")
    ap.add_argument("--fields-only", action="store_true", help="只跑结构化抽取（更便宜，不改 summary）")
    ap.add_argument("--only-missing", action="store_true", help="跳过已有八点结构总结的论文")
    ap.add_argument("--force-fulltext", action="store_true", help="即使没缓存也去下载 PDF")
    ap.add_argument("--no-pdf", action="store_true",
                    help="只用本地全文缓存，不下载 PDF（大批量跑时推荐：arXiv 有硬限流，"
                         "而库里 1054 篇中只有约 137 篇有缓存，其余走标题+摘要级总结）")
    ap.add_argument("--pdf-timeout", type=float, default=90.0, help="单篇 PDF 下载超时（秒）")
    ap.add_argument("--retries", type=int, default=3, help="单篇失败重试次数")
    # ⚠️ 默认 16384 而不是 8192：推理模型的 max_tokens 预算先被思考过程占用，
    # 8192 时正文会写到一半断掉（实测在库里留下过 5 篇半截 summary）。
    ap.add_argument("--max-tokens", type=int, default=16384, help="八点总结的最大生成 token")
    ap.add_argument("--prompt-file", help="自定义八点 prompt（默认用 prompts/zian_summary_prompt.txt）")
    return ap.parse_args()


# ---------------------------------------------------------------- 工具

def log(msg):
    print("[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"done": {}, "failed": {}, "runs": []}


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


class RateLimiter:
    """把 LLM 调用限制在 rpm 次/分钟以内（后端配的 deepseek-v4-flash 是 10）。"""

    def __init__(self, rpm):
        self.interval = 60.0 / max(1, rpm)
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self):
        async with self._lock:
            now = time.monotonic()
            delta = now - self._last
            if delta < self.interval:
                await asyncio.sleep(self.interval - delta)
            self._last = time.monotonic()


# ---------------------------------------------------------------- ZIAN 库

def connect():
    from zian_read import open_zian
    return open_zian()


def ensure_column(con, table, column, ddl):
    """给 papers 加一列（幂等）。只做 ADD COLUMN，绝不 DROP / DELETE。"""
    cols = {r[1] for r in con.execute("PRAGMA table_info(%s)" % table)}
    if column in cols:
        return False
    con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl))
    con.commit()
    return True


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


def pick_papers(args, con):
    TH = "theme IS NOT NULL AND TRIM(theme)<>''"
    if args.single:
        return con.execute(
            "SELECT id, title, theme, summary, abstract, pdf_url FROM papers WHERE id=?",
            (args.single,)).fetchall()
    if args.theme:
        rows = con.execute(
            "SELECT id, title, theme, summary, abstract, pdf_url FROM papers "
            "WHERE theme IS NOT NULL AND (theme = ? OR theme LIKE ? OR theme LIKE ? OR theme LIKE ?)",
            (args.theme, args.theme + "|%", "%|" + args.theme, "%|" + args.theme + "|%")).fetchall()
    else:
        rows = con.execute(
            "SELECT id, title, theme, summary, abstract, pdf_url FROM papers WHERE " + TH).fetchall()
    if args.only_missing:
        rows = [r for r in rows
                if not (r["summary"] or "").strip() or (r["summary"] or "").count("\n#") < 3]
    if args.limit:
        rows = rows[:args.limit]
    return rows


# ---------------------------------------------------------------- 单篇处理

async def process_one(paper, cfg, args, limiter, prompt):
    """处理一篇：取内容 → 八点总结 → 结构化抽取。返回结果字典。"""
    from app.services.paper_summarizer import summarize_paper
    from app.services.paper_extractor import extract_paper_content

    title = paper["title"] or ""
    abstract = paper["abstract"] or ""
    pid = paper["id"]

    # 1) 取全文（优先本地缓存；缓存没有才下载，下载必须带超时）
    content = None
    source = "abstract_only"
    content = read_pdf_cache(paper["pdf_url"])
    if content:
        source = "full_text(cache)"
    elif args.no_pdf:
        # 明确要求不下载：直接用标题+摘要级总结。
        source = "abstract_only(no-pdf)"
    else:
        pdf_url = (paper["pdf_url"] or "").strip()
        if pdf_url:
            try:
                loop = asyncio.get_running_loop()
                content = await asyncio.wait_for(
                    loop.run_in_executor(None, lambda: fetch_pdf_text_now(pdf_url)),
                    timeout=args.pdf_timeout)
                if content and content.strip():
                    source = "full_text"
                else:
                    content = None
            except Exception as e:
                if args.force_fulltext:
                    raise
                source = "abstract_only(%s)" % (type(e).__name__ + ":" + str(e)[:50])
                content = None

    out = {"id": pid, "source": source}

    # 2) 八点总结（用自带 prompt：必须带 `## N. 标题`，否则解析不出来）
    # ⚠️ max_tokens 必须给足：deepseek-v4-flash 是推理模型，预算先被思考过程占用。
    # 实测 8192 会让正文写到一半断掉（库里曾留下 5 篇半截 summary），16384 起才稳定。
    sections = {}
    if not args.fields_only:
        await limiter.wait()
        res = await summarize_paper(
            title=title, abstract=abstract, content=content,
            temperature=0.2, max_tokens=args.max_tokens, llm_config=cfg,
            system_prompt=prompt, usage_scenario="ZIAN 八点总结",
        )
        if not res.get("success"):
            raise RuntimeError("总结失败: %s %s" % (res.get("error"), res.get("message", "")))
        sections = dict(res.get("data") or {})
        raw_check = sections.pop("raw_response", None)
        ok, why = validate_sections(sections, raw_check)
        if not ok:
            # 抛错 → worker 会按指数退避重试；重试仍失败就不写库
            raise RuntimeError("八点校验不通过：%s（%s）" % (why, describe_sections(sections)))
        out["sections"] = sections

    # 3) 结构化抽取（喂给它八点总结而不是原始全文，省 token 也更聚焦）
    # ⚠️ max_tokens 同样不能小：推理模型的思考过程会吃掉预算，4096 实测让相当一部分
    # 论文的 metadata 变成空数组（抽取其实退化了，但 paper_extractor 只在日志里 ERROR、
    # 返回值看起来仍然正常）。结构化 JSON 本身很短，给 8192 是买"思考过程放得下"。
    await limiter.wait()
    ext = await extract_paper_content(
        title=title,
        summary=(sections_to_markdown(sections) if sections else (paper["summary"] or ""))[:20000],
        abstract=abstract, temperature=0.2, max_tokens=8192, llm_config=cfg,
        usage_scenario="ZIAN 结构化抽取",
    )
    if ext.get("success"):
        out["extract"] = ext.get("data") or {}
        # 空 metadata 是**静默退化**：paper_extractor 返回 success=True，只在日志里 ERROR。
        # 实测 109/924 篇中招（max_tokens 太小），抽样重跑 6 篇有 5 篇立刻产出实体。
        # 这里记下来，便于事后用 zian-extract-backfill.py 补齐；不当失败（有些论文确实没有）。
        if not (out["extract"].get("metadata") or []):
            out["extract_empty"] = True
    else:
        out["extract"] = {}
        out["extract_error"] = (str(ext.get("error")) + " " + str(ext.get("message", ""))[:120])

    out["meta"] = {
        "model": getattr(cfg, "model_name", ""),
        "at": datetime.now().isoformat(timespec="seconds"),
        "source": source,
    }
    return out


def sections_to_markdown(sections):
    """把八点 sections 拼成 markdown（写进 papers.summary，面板/笔记直接展示它）。"""
    parts = []
    for i, (key, label) in enumerate(SECTION_ORDER, 1):
        v = str(sections.get(key) or "").strip()
        if v:
            parts.append("## %d. %s\n\n%s" % (i, label, v))
    # sections 里可能还有额外键（模型没按模板答时的兜底），一并保留不丢内容
    known = set(SECTION_KEYS)
    for k, v in sections.items():
        if k not in known and str(v or "").strip():
            parts.append("## %s\n\n%s" % (k, str(v).strip()))
    return "\n\n".join(parts)


def write_back(con, results, fields_only=False):
    """写回 ZIAN：只 UPDATE papers，绝不 DELETE。返回写回条数。"""
    added = ensure_column(con, "papers", "extraction_data", "TEXT")
    if added:
        log("已为 papers 新增列 extraction_data（存八点结构 + 结构化抽取，JSON）")
    n = 0
    for r in results:
        if r.get("error") or r.get("written"):
            continue
        pid = r["id"]
        payload = json.dumps(
            {"sections": r.get("sections") or {}, "extract": r.get("extract") or {},
             "meta": r.get("meta") or {}},
            ensure_ascii=False)
        if fields_only:
            con.execute("UPDATE papers SET extraction_data=? WHERE id=?", (payload, pid))
        else:
            md = sections_to_markdown(r.get("sections") or {})
            con.execute("UPDATE papers SET summary=?, extraction_data=? WHERE id=?",
                        (md, payload, pid))
        cq = str((r.get("extract") or {}).get("core_question") or "").strip()
        if cq:
            cur = con.execute("SELECT core_question FROM papers WHERE id=?", (pid,)).fetchone()
            if cur is not None and not (cur[0] or "").strip():
                con.execute("UPDATE papers SET core_question=? WHERE id=?", (cq, pid))
        r["written"] = True
        n += 1
    con.commit()
    return n


def open_writable():
    """写回需要一个**可写**连接。

    踩过的坑：全程用 zian_read.open_zian() 那个只读连接，批次跑完写回时
    "attempt to write a readonly database"。只读是为了读得安全的，
    写回必须单独开一个可写连接。
    """
    con = sqlite3.connect(ZIAN_DB, timeout=60)
    con.row_factory = sqlite3.Row
    return con



# ---------------------------------------------------------------- 主流程

async def main():
    args = parse_args()

    # LLM 配置走 SettingsService（runtime_settings.json 里的 api_profiles），
    # 不是 get_llm_client()——后者只认 .env，会报 "LLM_BASE_URL 未配置"。
    from app.services.settings_service import SettingsService
    svc = SettingsService()
    dbm = svc.get_daily_briefing_model()
    cfg = svc.build_llm_config(getattr(dbm, "api_profile_id", None), getattr(dbm, "model_name", None))
    rpm = args.rpm or getattr(dbm, "rpm_limit", 10) or 10
    log("LLM: provider=%s model=%s rpm=%s" % (cfg.provider, getattr(cfg, "model_name", "?"), rpm))

    prompt = load_prompt(args)
    log("prompt: %d 字符%s" % (len(prompt), "（自带模板）" if prompt is DEFAULT_PROMPT else ""))

    con = connect()
    papers = pick_papers(args, con)
    log("候选论文 %d 篇" % len(papers))

    st = load_state()

    if args.dry_run:
        print()
        print("=== dry-run：以下论文会被处理（不调 LLM、不写库）===")
        for r in papers:
            has = "(已有八点总结)" if (r["summary"] or "").count("\n#") >= 3 else ""
            print("  %-14s %-28s %s" % (r["id"], (r["theme"] or "")[:28], (r["title"] or "")[:56] + has))
        print()
        print("预计 LLM 调用: %d 篇 × 2 = %d 次" % (len(papers), len(papers) * 2))
        print("按 rpm=%d 估算耗时: 约 %.1f 分钟" % (rpm, len(papers) * 2 / max(1, rpm)))
        con.close()
        return 0

    con.close()

    if not papers:
        log("没有需要处理的论文")
        return 0

    backup_db()
    limiter = RateLimiter(rpm)
    sem = asyncio.Semaphore(max(1, args.workers))
    results = []
    done = 0

    # 每篇算完立刻写回。**不能等批次结束再统一写回**：踩过的坑是批跑了一半被中断
    # （或等待 arXiv 时挂住被手动杀掉），state 里记着 3 篇成功、但一篇都没落库，
    # 那些 LLM 调用就白花钱了。逐篇写回 + 逐篇记 state，两者粒度一致。
    wcon = open_writable()
    wlock = asyncio.Lock()

    async def flush(one):
        async with wlock:
            try:
                n = write_back(wcon, [one], fields_only=args.fields_only)
                if n:
                    log("  ↳ 已写回 %s" % one["id"])
            except Exception as e:
                log("  ↳ !! 写回 %s 失败: %s" % (one["id"], e))

    async def worker(p):
        nonlocal done
        pid = p["id"]
        # 断点续跑：state 里已成功的跳过，除非这次是单篇指定（单篇是「重跑这一篇」的语义）
        if pid in st["done"] and not args.fields_only and not args.single:
            log("跳过 %s（state 里已成功）" % pid)
            return
        async with sem:
            last_err = None
            for attempt in range(1, args.retries + 1):
                try:
                    r = await process_one(p, cfg, args, limiter, prompt)
                    await flush(r)
                    results.append(r)
                    st["done"][pid] = {"at": datetime.now().isoformat(timespec="seconds")}
                    st["failed"].pop(pid, None)
                    done += 1
                    secs = r.get("sections") or {}
                    log("✓ %s  source=%s  %d 节有内容  (%d/%d)  %s"
                        % (pid, r["source"], len([k for k in SECTION_KEYS if str(secs.get(k) or "").strip()]),
                           done, len(papers), describe_sections(secs)[:80]))
                    save_state(st)
                    return
                except Exception as e:
                    last_err = "%s: %s" % (type(e).__name__, e)
                    log("✗ %s 第 %d 次失败: %s" % (pid, attempt, last_err[:150]))
                    if attempt < args.retries:
                        await asyncio.sleep(2 ** attempt)
            st["failed"][pid] = {"error": last_err, "at": datetime.now().isoformat(timespec="seconds")}
            save_state(st)
            results.append({"id": pid, "error": last_err})

    t0 = time.time()
    try:
        await asyncio.gather(*[worker(p) for p in papers])
    finally:
        wcon.close()
    dt = time.time() - t0

    ok = [r for r in results if not r.get("error")]
    bad = [r for r in results if r.get("error")]
    log("处理完成：成功 %d，失败 %d，耗时 %.1f 分钟" % (len(ok), len(bad), dt / 60))
    log("已写回 %d 篇（逐篇写入，中断也不会丢）" % len([r for r in ok if r.get("written")]))

    st["runs"].append({
        "at": datetime.now().isoformat(timespec="seconds"),
        "theme": args.theme, "single": args.single, "all": args.all,
        "ok": len(ok), "failed": len(bad), "minutes": round(dt / 60, 1),
    })
    save_state(st)

    if bad:
        print()
        print("=== 失败的（下次重跑会自动重试）===")
        for r in bad[:20]:
            print("  %s: %s" % (r["id"], str(r.get("error"))[:160]))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
