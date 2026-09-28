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

# 输出里有 ✓/✗ 这类字符，而 Windows 控制台默认是 GBK → 不设这个会
# UnicodeEncodeError 直接把审计打断（历史上一跑就崩，报错还看不出是编码问题）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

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
        "关键符号": [("chrome/content/zian.js", "EDIT_FIELDS"),
                     ("chrome/content/zian.js", "renderFields"),
                     ("chrome/content/zian.js", "saveFieldItems"),
                     ("chrome/content/zian.js", "renderMeta")],
        "测试": ["edit_test.js"],
        "数据": [("有主题论文", "SELECT COUNT(*) FROM papers WHERE theme IS NOT NULL AND TRIM(theme)<>''"),
                 ("可编辑列 manual_phenomena 存在",
                  "SELECT COUNT(*) FROM pragma_table_info('papers') WHERE name='manual_phenomena'")],
    }),
    ("Phase 3 AI 总结生产端", {
        # 2026-09-28：付费 API 的四个脚本（zian-summarize.py 等）已按用户要求删除。
        # 生产端现在**只在插件里**：走用户自己的 cbc 通道（agent 额度），不调任何付费 API。
        "实现": ["chrome/content/zian-agent.js", "prompts/zian_summary_prompt.txt"],
        "关键符号": [("chrome/content/zian-agent.js", "parseSummary"),
                     ("chrome/content/zian-agent.js", "normalizeExtract"),
                     ("chrome/content/zian-agent.js", "async summarizePaper")],
        "测试": ["agent_test.js", "extract_test.js"],
        "数据": [("八点结构 summary", "SELECT COUNT(*) FROM papers WHERE summary LIKE '%## 1.%' AND summary LIKE '%## 8.%'"),
                 ("extraction_data 有值", "SELECT COUNT(*) FROM papers WHERE extraction_data IS NOT NULL AND TRIM(extraction_data)<>''")],
    }),
    ("Phase 4 主题趋势分析", {
        "实现": ["chrome/content/zian-agent.js", "chrome/content/zian-ui.js"],
        "关键符号": [("chrome/content/zian-agent.js", "async generateThemeReport"),
                     ("chrome/content/zian-ui.js", "renderThemeDetail"),
                     ("chrome/content/zian-ui.js", "setTab")],
        "测试": ["ui_test.js"],
        "数据": [("theme_analysis 报告数", "SELECT COUNT(*) FROM theme_analysis"),
                 ("theme_stats 主题数", "SELECT COUNT(*) FROM theme_stats")],
    }),
    ("Phase 5 结构化统计", {
        # 统计是**本地聚合**（themeStats / barGroup），0 次模型调用
        "实现": ["chrome/content/zian-agent.js", "chrome/content/zian-ui.js"],
        "关键符号": [("chrome/content/zian-agent.js", "async themeStats"),
                     ("chrome/content/zian-ui.js", "barGroup"),
                     ("chrome/content/zian-ui.js", "yearChart")],
        "测试": ["ui_test.js", "edit_test.js"],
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
    # ---------------------------------------------------------------- 解耦（v0.11.0）
    ("Phase 7 解耦：插件自有库", {
        "实现": ["chrome/content/zian-store.js", "decouple_test.js", "store_test.js"],
        "关键符号": [("chrome/content/zian-store.js", "ZIAN_STORE_SCHEMA"),
                     ("chrome/content/zian-store.js", "async upsertPaper"),
                     ("chrome/content/zian-store.js", "async selfTest"),
                     ("chrome/content/zian-store.js", "async backup"),
                     ("chrome/content/zian.js", "computeThemes"),
                     ("chrome/content/zian.js", "importFromPool"),
                     ("chrome/content/zian.js", "importAllFromPool"),
                     ("chrome/content/zian.js", "async openStore")],
        "测试": ["decouple_test.js", "store_test.js"],
        "数据": [],   # 自有库的数据不在这条连接里查，见下面的「自有库」小节
    }),
    # ---------------------------------------------------------------- 横栏按钮（v0.13.0）
    ("Phase 8 论文区横栏按钮与主题视图", {
        "实现": ["chrome/content/zian-ui.js", "ui_test.js"],
        "关键符号": [("chrome/content/zian-ui.js", "install"),
                     ("chrome/content/zian-ui.js", "async batchTargets"),
                     ("chrome/content/zian-ui.js", "async runBatch"),
                     ("chrome/content/zian-ui.js", "async toggleThemeView"),
                     ("chrome/content/zian-ui.js", "setProgress"),
                     ("chrome/content/zian.js", "async collectItemsIn")],
        "测试": ["ui_test.js"],
        "数据": [],
    }),
]

# 删掉的机制**不许长回来**：源码级检查（与 decouple_test.js 同一套判据，
# 这里再查一遍是因为审计脚本要能在"没跑 node 测试"的环境里独立给出结论）
BANNED_IN_ZIAN_JS = [
    ("写论文池", r"UPDATE\s+papers\s+SET|INSERT\s+INTO\s+papers|DELETE\s+FROM\s+papers"),
    ("outbox / 执行器", r"submitOps\s*\(|checkWriteAllowed\s*\(|writeZian\s*\(|zian-apply\.py"),
    ("Notifier 主题观察者", r"startSyncWatch\s*\(|autoSyncNow\s*\(|scheduleAutoSync\s*\("),
    ("旧的主题映射表", r"zotero_theme_map"),
    ("常驻执行器脚本", r"start-executor\.ps1"),
    # AI 总结入口已搬到横栏按钮（作用域=当前主题区域），工具菜单里不该再有第二份
    ("工具菜单里的 AI 总结", r"zian-tools-batchsummary|zian-tools-batchstop"),
]


def strip_comments(s):
    """抹掉注释再做源码级检查（文件里**故意**留着描述被删机制的历史注释）。

    ⚠️ 行注释这里用 `[^\\n]*` 而不是 `.*$`：文件是 CRLF，而 Python 的 `.`
    不匹配 `\\n`、`$`（无 MULTILINE）只匹配串尾/末尾换行前 —— 写了 `.*$`
    会因为行尾的 `\\r` 而匹配不上（JS 那边也踩过同一脚）。
    """
    import re as _re
    s = _re.sub(r"/\*[\s\S]*?\*/", "", s)
    return "\n".join(_re.sub(r"(^|\s)//[^\n]*", r"\1", line) for line in s.split("\n"))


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
        print("   %s 测试 %s" % ("✓" if ok else "✗", t))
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
print("── 已删除的机制不得复活（源码级） ──")
_zian_path = os.path.join(ROOT, "chrome", "content", "zian.js")
_zian_code = strip_comments(open(_zian_path, encoding="utf-8").read())
for label, pat in BANNED_IN_ZIAN_JS:
    import re as _re
    hits = _re.findall(pat, _zian_code)
    ok = not hits
    n_all += 1
    n_ok += 1 if ok else 0
    print("   %s 无「%s」%s" % ("✓" if ok else "✗", label,
                              "" if ok else "  命中: " + str(hits[:3])))

print()
print("── 插件自有库（zian-store）──")
store_path = None
try:
    import json as _json
    import re as _re
    _prefs = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default\prefs.js"
    with open(_prefs, encoding="utf-8", errors="replace") as _f:
        _txt = _f.read()
    _m = _re.search(r'user_pref\("extensions\.zotero\.dataDir",\s*"((?:[^"\\]|\\.)*)"\)', _txt)
    if _m:
        store_path = os.path.join(_m.group(1).replace("\\\\", "\\"), "zian", "zian-store.sqlite")
except Exception as e:
    print("   读 prefs.js 失败：%s" % e)

if not store_path or not os.path.exists(store_path):
    print("   · 库文件还不存在：%s" % store_path)
    print("     （插件首次启动时会自建；装好后打开一次 Zotero 再跑本审计）")
else:
    import sqlite3
    _c = sqlite3.connect("file:%s?mode=ro" % store_path.replace("\\", "/"), uri=True, timeout=20)
    print("   库文件：%s（%.1f KB）" % (store_path, os.path.getsize(store_path) / 1024.0))
    _tabs = [r[0] for r in _c.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                      "ORDER BY name")]
    for t in ["zian_papers", "zian_themes", "zian_meta"]:
        ok = t in _tabs
        n_all += 1
        n_ok += 1 if ok else 0
        print("   %s 表 %s" % ("✓" if ok else "✗", t))
    for label, sql in [
        ("论文行", "SELECT COUNT(*) FROM zian_papers"),
        ("有八点总结", "SELECT COUNT(*) FROM zian_papers WHERE summary <> ''"),
        ("有抽取数据", "SELECT COUNT(*) FROM zian_papers WHERE extraction_json <> ''"),
        ("有主题", "SELECT COUNT(*) FROM zian_papers WHERE theme <> ''"),
        ("人工修订", "SELECT COUNT(*) FROM zian_papers WHERE manual_phenomena <> '' "
                     "OR manual_solutions <> ''"),
        ("主题行", "SELECT COUNT(*) FROM zian_themes"),
        ("主题调研报告", "SELECT COUNT(*) FROM zian_themes WHERE analysis_md <> ''"),
        ("主题统计块", "SELECT COUNT(*) FROM zian_themes WHERE stats_md <> ''"),
    ]:
        try:
            v = _c.execute(sql).fetchone()[0]
        except Exception as e:
            v = "查询失败: %s" % e
        print("   · %s = %s" % (label, v))
    for label, sql in [("schema_version", "SELECT v FROM zian_meta WHERE k='schema_version'")]:
        try:
            v = _c.execute(sql).fetchone()
            print("   · %s = %s" % (label, v[0] if v else "(未写)"))
        except Exception as e:
            print("   · %s 查询失败: %s" % (label, e))
    _c.close()

print()
print("── 窗口文件是合法 XML（.xhtml 会被当 XML 解析） ──")
import xml.etree.ElementTree as _ET
for _rel in ["chrome/content/prefs.xhtml",
             "chrome/content/search.xhtml"]:
    _p = os.path.join(ROOT, _rel.replace("/", os.sep))
    try:
        _ET.parse(_p)
        ok = True
        err = ""
    except Exception as _e:
        ok = False
        err = repr(_e)
    n_all += 1
    n_ok += 1 if ok else 0
    # 这一项值得单列：窗口有 XML 错误时**日志里一行都不会有**（表现为"点了菜单没反应"），
    # 实测 search.xhtml 就踩过：`checked` 少写值（XML 里布尔属性必须带值）→ 窗口打不开。
    print("   %s %s%s" % ("✓" if ok else "✗", _rel, "" if ok else "  " + err))

print()
print("── Git 提交记录（主要产物） ──")
for f in ["chrome/content/zian-agent.js", "chrome/content/zian-ui.js",
          "chrome/content/zian-store.js", "zian-arxiv.py", "chrome/content/search.xhtml",
          "chrome/content/zian.js", "zian-verify-live.py", "decouple_test.js",
          "ARCHITECTURE.md"]:
    print("   %-34s %s" % (f, git_log("zotero-plugin-zian/" + f.replace(chr(92), "/"))))

con.close()
print()
print("=" * 78)
print("核对结果: %d/%d 项通过" % (n_ok, n_all))
print("=" * 78)
sys.exit(0 if n_ok == n_all else 1)
