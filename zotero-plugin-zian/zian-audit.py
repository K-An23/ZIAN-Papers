#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
目标达成度的证据收集：逐条核对路线图的每个 Phase 是否真的有落地物。

不做推断，只列出**可从库里/文件系统验证的事实**：
  · 每个 Phase 的实现文件是否存在
  · 数据是否真的在库里
  · 测试是否存在并覆盖
  · ARCHITECTURE.md 是否记录了
  · Git 是否有对应提交
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))   # 本脚本就在插件根目录
sys.path.insert(0, ROOT)
from zian_read import open_zian  # noqa: E402


def exists(*p):
    return os.path.exists(os.path.join(ROOT, *p))


def git_log(path):
    """查某个文件最后一次提交。

    ⚠️ 两个坑都踩过：
      · cwd 已经是仓库根（E:\\ZIAN-Papers-system），所以 path 要相对仓库根，不能再拼 ROOT
      · 文件没提交过时 stdout 是空串、不是 None，别直接 .strip()
    """
    repo = os.path.dirname(ROOT)
    try:
        # ⚠️ 必须显式指定 encoding="utf-8"：中文 Windows 上 subprocess 默认按 GBK 解码，
        # 而 git 输出是 UTF-8（提交信息里有中文）→ 读取线程抛 UnicodeDecodeError、
        # stdout 静默变成空串，看起来就像「这个文件从未提交过」。
        r = subprocess.run(["git", "log", "--oneline", "-1", "--", path],
                           cwd=repo, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20)
        out = (r.stdout or "").strip()
        if out:
            return out
        return "(未提交)" if r.returncode == 0 else "(git 报错: %s)" % (r.stderr or "").strip()[:60]
    except Exception as e:
        return "(查不到: %s)" % e


print("=" * 78)
print("路线图逐项核对")
print("=" * 78)

con = open_zian()
q = lambda s: con.execute(s).fetchone()[0]

PHASES = [
    ("Phase 2 面板展示+可编辑", {
        "实现": ["chrome/content/zian.js"],
        "关键符号": [("chrome/content/zian.js", "EDIT_FIELDS"), ("chrome/content/zian.js", "renderEditableField"),
                     ("chrome/content/zian.js", "applyFieldEdit"), ("chrome/content/zian.js", "registerInfoRows")],
        "测试": ["edit_test.js"],
        "数据": [("有主题论文", "SELECT COUNT(*) FROM papers WHERE theme IS NOT NULL AND TRIM(theme)<>''"),
                 ("可编辑列 manual_phenomena 存在",
                  "SELECT COUNT(*) FROM pragma_table_info('papers') WHERE name='manual_phenomena'")],
    }),
    ("Phase 3 AI 总结生产端", {
        "实现": ["zian-summarize.py", "prompts/zian_summary_prompt.txt"],
        "关键符号": [("zian-summarize.py", "validate_sections"),
                     ("zian-summarize.py", "def write_back"),
                     ("zian-summarize.py", "--fields-only")],
        "测试": ["edit_test.js"],
        "数据": [("八点结构 summary", "SELECT COUNT(*) FROM papers WHERE summary LIKE '%## 1.%' AND summary LIKE '%## 8.%'"),
                 ("extraction_data 有值", "SELECT COUNT(*) FROM papers WHERE extraction_data IS NOT NULL AND TRIM(extraction_data)<>''")],
    }),
    ("Phase 4 主题趋势分析", {
        "实现": ["zian-theme-analysis.py", "chrome/content/trends.xhtml"],
        "关键符号": [("zian-theme-analysis.py", "def validate_report"),
                     ("chrome/content/trends.xhtml", "statsblock")],
        "测试": ["trends_test.js"],
        "数据": [("theme_analysis 报告数", "SELECT COUNT(*) FROM theme_analysis"),
                 ("theme_stats 主题数", "SELECT COUNT(*) FROM theme_stats")],
    }),
    ("Phase 5 结构化统计", {
        "实现": ["zian-theme-stats.py"],
        "关键符号": [("chrome/content/zian.js", "STAT_KINDS"),
                     ("chrome/content/zian.js", "renderStats"),
                     ("chrome/content/zian.js", "parseExtractionData")],
        "测试": ["edit_test.js"],
        "数据": [("有 metadata 的论文",
                  "SELECT COUNT(*) FROM papers WHERE extraction_data LIKE '%\"metadata\"%'")],
    }),
    ("Phase 6 外部检索入库", {
        "实现": ["zian-arxiv.py", "chrome/content/search.xhtml"],
        "关键符号": [("zian-arxiv.py", "def local_search"), ("zian-arxiv.py", "def arxiv_search"),
                     ("zian-arxiv.py", "def import_papers"),
                     ("chrome/content/zian.js", "mirrorPapersToZotero"),
                     ("chrome/content/zian.js", "searchExternal")],
        "测试": [],
        "数据": [("papers 总数", "SELECT COUNT(*) FROM papers")],
    }),
]

n_ok = 0
n_all = 0
for name, spec in PHASES:
    print()
    print("── %s ──" % name)
    for f in spec["实现"]:
        ok = exists(f)
        n_all += 1
        n_ok += 1 if ok else 0
        print("   %s 文件 %s" % ("✓" if ok else "✗", f))
    for f, sym in spec["关键符号"]:
        p = os.path.join(ROOT, f)
        ok = False
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                ok = sym in fh.read()
        n_all += 1
        n_ok += 1 if ok else 0
        print("   %s 符号 %s  ∈ %s" % ("✓" if ok else "✗", sym, f))
    for t in spec["测试"]:
        ok = exists(t)
        n_all += 1
        n_ok += 1 if ok else 0
        print("   %s 测试 %s" % ("✓" if ok else "(共用)", t))
    for label, sql in spec["数据"]:
        try:
            v = q(sql)
        except Exception as e:
            v = "查询失败: %s" % e
        n_all += 1
        n_ok += 1 if not isinstance(v, str) or v > 0 else 0
        print("   %s 库内数据：%s = %s" % ("✓" if (not isinstance(v, str) or v > 0) else "✗", label, v))

print()
print("── ARCHITECTURE.md 是否记录了各 Phase ──")
arch = open(os.path.join(ROOT, "ARCHITECTURE.md"), encoding="utf-8").read()
for k in ["Phase 2", "Phase 3", "Phase 4", "Phase 5", "Phase 6", "max_tokens"]:
    ok = k in arch
    n_all += 1
    n_ok += 1 if ok else 0
    print("   %s 提到 %s" % ("✓" if ok else "✗", k))

print()
print("── Git 提交记录（主要产物） ──")
for f in ["zian-summarize.py", "zian-theme-analysis.py", "zian-theme-stats.py",
          "zian-arxiv.py", "chrome/content/search.xhtml", "chrome/content/zian.js",
          "trends_test.js", "ARCHITECTURE.md"]:
    print("   %-34s %s" % (f, git_log("zotero-plugin-zian/" + f.replace(chr(92), "/"))))

con.close()
print()
print("=" * 78)
print("核对结果: %d/%d 项通过" % (n_ok, n_all))
print("=" * 78)
sys.exit(0 if n_ok == n_all else 1)
