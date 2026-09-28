#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ZIAN 插件"实机是否真的生效"的独立核对（不依赖 Zotero 是否开着，也不信插件自己说的话）。

为什么需要它（2026-09-28 的事故）：
    磁盘上装的是 0.14.0，正在跑的却是旧代码 —— 诊断文件里冒出一句**磁盘上任何文件都不含**
    的日志（`registerInfoRows：注册 3 行`，新版里这句只剩注释），而新版该有的界面日志一行都没有。
    当时只对比"版本号"完全看不出来：`startup version=` 来自 extensions.json，
    安装器改过它就会变，跟"实际执行的是哪份字节"无关。
    真正的元凶是 Gecko 的**编译脚本缓存**（本地 profile 的 startupCache）。

这个脚本做四件事，逐条给出凭据：
    1. 装的是什么：extensions.json 的版本 + XPI 里的 manifest 版本 / 条目数；
    2. 跑的是什么：插件通过自己的 rootURI 读回来的 zian.js / zian-ui.js 的
       UTF-8 字节数与滚动哈希，与 XPI 里的真实内容逐一对比 —— 不一致就说明
       它在执行缓存里的旧脚本；
    3. 界面装上了没有：ZIANUI.install 进入 / 横栏找到 / 按钮创建 / 尺寸自检（0×0 会告警）；
    4. 残留偏好键是否真的被清掉了（prefs.js 里不该再有 allThemes / importTagThemes / …）。

用法：
    python zian-verify-live.py            # 需要 Zotero 至少启动过一次（诊断文件存在）
退出码：0 = 全部通过，1 = 有失败项。
"""

import json
import os
import sys
import zipfile

PROFILE = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
DATA_DIR = r"D:\zotero_data"
ZIAN_DIR = os.path.join(DATA_DIR, "zian")
XPI = os.path.join(PROFILE, "extensions", "zian-papers@local.xpi")
# 诊断文件 2026-09-28 起改放**数据目录**（D 盘）——用户要求"任何中间产物不要存 C 盘"。
# 仍兼容老的 profile 位置（启动极早期数据目录拿不到时会退回那里）。
DIAG = os.path.join(ZIAN_DIR, "zian-diag.json")
DIAG_OLD = os.path.join(PROFILE, "zian-diag.json")
EXTJSON = os.path.join(PROFILE, "extensions.json")
PREFS = os.path.join(PROFILE, "prefs.js")

# prefs.js 里不该再出现的键（插件启动时自己清的"残留键"）
DEAD_PREFS = [
    "autoSyncTheme", "writeEnabled", "onceReport", "diagWrite",
    "importTagThemes", "pilotTheme", "allThemes",
    "maxSummaryChars", "showAbstractFallback", "onceImportFromPool",
    "selftest", "selftestProbe",
]

results = []


def check(name, cond, detail=""):
    results.append((bool(cond), name, detail))
    mark = "OK  " if cond else "FAIL"
    print(f"  [{mark}] {name}" + (f"  → {detail}" if detail else ""))


def fingerprint(txt):
    """与 zian.js 的 fileFingerprint 同一算法：h = h*31 + UTF-16 码元，保持 uint32。

    注意字符数**不作为判据**：源码里有 emoji 这类非 BMP 字符，
    JS 的 .length 数 UTF-16 单元（emoji 记 2），Python 的 len() 数码点（记 1）。
    能证明"是同一份字节"的是 UTF-8 字节数与这个哈希。
    """
    b = txt.encode("utf-16-le")
    h = 0
    for i in range(0, len(b), 2):
        cu = b[i] | (b[i + 1] << 8)
        h = (h * 31 + cu) & 0xFFFFFFFF
    return len(txt.encode("utf-8")), h


print("=" * 78)
print("ZIAN 插件实机核对")
print("=" * 78)

# ---------------------------------------------------------------- 1. 装的是什么
print("\n1) 装的是什么")
if not os.path.exists(XPI):
    print(f"  [FAIL] 找不到已安装的 XPI: {XPI}")
    sys.exit(1)

with zipfile.ZipFile(XPI) as z:
    names = z.namelist()
    manifest = json.loads(z.read("manifest.json").decode("utf-8"))
    has_ui = "chrome/content/zian-ui.js" in names
    js_src = z.read("chrome/content/zian.js").decode("utf-8")
    ui_src = z.read("chrome/content/zian-ui.js").decode("utf-8")

check("XPI 里有 zian-ui.js（横栏按钮模块）", has_ui)
check("XPI 条目数 = 13", len(names) == 13, str(len(names)))
check("XPI 里没有已删除的 trends.xhtml", "chrome/content/trends.xhtml" not in names)

ext_ver = None
if os.path.exists(EXTJSON):
    with open(EXTJSON, encoding="utf-8-sig") as f:
        for a in json.load(f).get("addons", []):
            if a.get("id") == "zian-papers@local":
                ext_ver = a.get("version")
check("extensions.json 的版本与 XPI 里的 manifest 一致",
      ext_ver == manifest["version"], f"extensions.json={ext_ver} xpi={manifest['version']}")

# ---------------------------------------------------------------- 2. 跑的是什么
print("\n2) 跑的是什么（诊断文件自报的字节 vs XPI 里的字节）")
if not os.path.exists(DIAG) and os.path.exists(DIAG_OLD):
    print(f"  注意：诊断文件还在老位置（C 盘 profile）：{DIAG_OLD}")
    DIAG = DIAG_OLD
if not os.path.exists(DIAG):
    check("诊断文件存在", False, DIAG + "（Zotero 还没启动过？）")
    lines = []
else:
    with open(DIAG, encoding="utf-8") as f:
        lines = json.load(f).get("lines", [])
    check("诊断文件存在", True, f"{len(lines)} 行 @ {DIAG}")

joined = "\n".join(lines)
check("有构建指纹行（代码指纹 tag=…）", "代码指纹 tag=" in joined)
check("指纹里 ui=object（zian-ui.js 已加载）", "ui=object(" in joined)
check("指纹里 STALE_PREFS=12（残留键清单已生效）", "STALE_PREFS=12" in joined)

for rel, src in (("chrome/content/zian.js", js_src),
                 ("chrome/content/zian-ui.js", ui_src)):
    want_u, want_h = fingerprint(src)
    # 注意：同步会先落一行 "(异步读取中)" 的占位，真正带数值的是之后那行，
    # 所以要按 utf8= 过滤（第一版就是匹配到占位行、误报了两条失败）。
    got = next((l for l in lines
                if "代码指纹文件 " + rel in l and "utf8=" in l), "")
    ok = (f"utf8={want_u}" in got) and (f"hash={want_h}" in got)
    check(f"{rel} 执行的就是 XPI 里的字节", ok,
          got.split("→", 1)[1].strip() if "→" in got
          else f"XPI 期望 utf8={want_u} hash={want_h}；诊断里没有这一行")

# 旧脚本缓存的典型症状：出现只存在于旧版本的日志
check("没有旧版本的残留日志（registerInfoRows：注册）",
      "registerInfoRows：注册" not in joined)
check("没有 STARTUP FAILED", "STARTUP FAILED" not in joined)
check("bootstrap 的启动记录并进了诊断（不会被 flushDiag 覆盖）",
      "[bootstrap] zian.js loaded" in joined)

# ---------------------------------------------------------------- 3. 界面
print("\n3) 界面装上了没有")
check("ZIANUI.install 被调用（有『进入』记录）", "ZIANUI.install 进入" in joined)
check("找到了论文区横栏 #zotero-items-toolbar", "横栏 #zotero-items-toolbar 找到" in joined)
check("创建了「AI 总结」按钮", "已创建 AI 总结按钮" in joined)
check("创建了「主题趋势」按钮", "已创建主题趋势按钮" in joined)
check("创建了批量进度条", "已创建进度条" in joined)
geom = next((l for l in lines if "ZIANUI 界面自检" in l), "")
check("有界面尺寸自检记录", bool(geom), geom.split("自检：", 1)[-1][:120] if geom else "")
check("必须看到的元素尺寸不为 0（按钮真的可见）",
      "尺寸为 0 或缺失" not in joined,
      "有元素 0×0 —— 用户会看不到按钮" if "尺寸为 0 或缺失" in joined else "")

# ---------------------------------------------------------------- 4. 偏好键
print("\n4) 残留偏好键是否真的清掉了")
if os.path.exists(PREFS):
    with open(PREFS, encoding="utf-8") as f:
        prefs = f.read()
    left = [k for k in DEAD_PREFS if f"extensions.zian.{k}\"" in prefs]
    check("prefs.js 里没有残留键", not left, "，".join(left))
else:
    check("prefs.js 存在", False, PREFS)

# ---------------------------------------------------------------- 5. 依赖的 API
print("\n5) 依赖的 Zotero API 是否真的存在（2026-09-28 的翻车点）")
check("有 API 自检行", "Zotero API 自检" in joined)
check("PDFWorker.getFullText 存在（抽全文靠它）",
      "PDFWorker.getFullText=有" in joined,
      next((l for l in lines if "API 自检" in l), "")[:200])
check("确认 Fulltext.getItemContent 不存在（就是它把上一版坑了）",
      "Fulltext.getItemContent=**没有**" in joined)

# ---------------------------------------------------------------- 6. 中间产物位置
print("\n6) 中间产物是否都在 D 盘（C 盘 profile 不留东西）")
rest = [n for n in os.listdir(PROFILE) if n.startswith("zian")]
check("C 盘 profile 里没有插件的中间产物", not rest, "，".join(rest))
check("诊断文件在数据目录（D 盘）", os.path.exists(DIAG) and DIAG.startswith(DATA_DIR), DIAG)
check("PDF 中间目录在数据目录下", os.path.isdir(os.path.join(ZIAN_DIR, "pdf")),
      os.path.join(ZIAN_DIR, "pdf"))

# ---------------------------------------------------------------- 汇总
print("\n" + "=" * 78)
bad = [r for r in results if not r[0]]
print(f"核对结果: {len(results) - len(bad)}/{len(results)} 项通过")
for _, name, detail in bad:
    print("  FAIL " + name + (f"  → {detail}" if detail else ""))
print("=" * 78)
sys.exit(1 if bad else 0)
