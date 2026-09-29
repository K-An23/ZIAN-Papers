"""
打包 ZIAN-Papers 插件为 XPI。

必须用本脚本而不是 PowerShell 的 Compress-Archive：
PS 5.1 的 Compress-Archive 会把包内路径写成反斜杠（chrome\\content\\zian.js），
而 Gecko 的 nsZipArchive 不做分隔符归一化，会直接报
"Error opening input stream (invalid filename?)" 导致插件启动失败。
"""

import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "zian-papers.xpi")
ITEMS = ["manifest.json", "bootstrap.js", "prefs.js", "chrome", "locale"]

# 绝不打包的文件（踩过的坑：修复编码/清理代码时留下的中间产物被 os.walk 一起打进 XPI，
# 差点把损坏代码发出去。所以按扩展名硬性过滤——名单要覆盖所有"我做备份/留证时用过的后缀"。）
SKIP_SUFFIXES = (
    ".pyc", ".pyo",
    ".damaged", ".broken", ".preclean", ".before-purge",
    ".bak", ".orig", ".rej", ".old", ".save",
    ".tmp", ".swp", ".log",
    ".md", ".txt",              # 文档不随包发布
)

# 期望的包内条目数（超出即告警，防止再次误打包）
# 当前 14 条：manifest.json / bootstrap.js / prefs.js
#   chrome/content/{zian.js, zian-store.js, zian-agent.js, zian-ui.js, zian-intake.js,
#                  prefs.xhtml, search.xhtml}
#   chrome/content/icons/{zian-16.svg, zian-20.svg}
#   locale/{en-US, zh-CN}/zian.ftl
EXPECTED_ENTRIES = 14


def collect():
    files = []
    for item in ITEMS:
        p = os.path.join(ROOT, item)
        if not os.path.exists(p):
            print("警告：缺少 %s" % item, file=sys.stderr)
            continue
        if os.path.isfile(p):
            files.append(p)
        else:
            for dp, _dn, fn in os.walk(p):
                for f in fn:
                    if f.endswith(SKIP_SUFFIXES):
                        print("跳过（黑名单扩展名）：%s"
                              % os.path.relpath(os.path.join(dp, f), ROOT))
                        continue
                    files.append(os.path.join(dp, f))
    return sorted(files)


def check_manifest():
    """manifest.json 必须是**无 BOM** 的合法 JSON。

    踩过的坑：用 PowerShell `Set-Content -Encoding UTF8` 改版本号会写入 UTF-8 BOM，
    Python `json.load` 直接报 "Unexpected UTF-8 BOM"，而 Gecko 对 manifest 的解析
    同样可能因 BOM 失败（表现为安装时 "could not be installed / incompatible"）。
    与其等装的时候才发现，不如打包前就在这里拦住。
    """
    p = os.path.join(ROOT, "manifest.json")
    raw = open(p, "rb").read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("manifest.json 带 UTF-8 BOM，Gecko 可能拒绝解析。"
                         "请用无 BOM 的 UTF-8 重写（UTF8Encoding(False) / encoding='utf-8'）。")
    import json
    try:
        d = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise SystemExit("manifest.json 不是合法 JSON: %s" % e)
    z = (d.get("applications") or {}).get("zotero") or {}
    for key in ("id", "update_url", "strict_max_version"):
        if not z.get(key):
            raise SystemExit("manifest.json 缺少 applications.zotero.%s（Extension.sys.mjs "
                             "L1874-1883 强制要求，缺了会报 incompatible）" % key)
    if "*" in str(z.get("strict_min_version", "")):
        raise SystemExit("strict_min_version 不能含 '*'")
    print("manifest 检查通过：version=%s id=%s max=%s" % (d.get("version"), z.get("id"), z.get("strict_max_version")))


def check_encoding_hygiene():
    """防复发：本机多次因为编码问题翻车，这里统一在构建前拦住。

    踩过的坑（每一个都真实发生过）：
      1. PowerShell `Set-Content -Encoding UTF8` 给 manifest.json 加了 BOM → Gecko 可能拒绝
      2. `Get-Content -Raw`（PS 5.1 按 ANSI/GBK 解码）后再按 UTF-8 写回 → zian.js 745 行中文变乱码
      3. 带非 ASCII 的 .ps1 在 PS 5.1 下被当 ANSI 解析 → 语法错误（start-executor.ps1 中招）
      4. `.damaged` 临时文件被 os.walk 打进 XPI

    这里做两件事：manifest 无 BOM（在 check_manifest 里查），
    以及**所有 .ps1 必须是纯 ASCII**（它们都要在 Windows PowerShell 5.1 下运行）。
    """
    bad = []
    for name in sorted(os.listdir(ROOT)):
        if not name.endswith(".ps1"):
            continue
        p = os.path.join(ROOT, name)
        raw = open(p, "rb").read()
        n = sum(1 for b in raw if b > 127)
        if n:
            bad.append("%s（%d 个非 ASCII 字节）" % (name, n))
    if bad:
        raise SystemExit(
            "以下 .ps1 含非 ASCII 字节，在 Windows PowerShell 5.1 下会被当 ANSI 解析而报语法错误：\n  "
            + "\n  ".join(bad)
            + "\n请改成纯 ASCII（注释和输出文案都用英文）；中文放到 .md 文档里。")
    print("编码卫生检查通过：所有 .ps1 均为纯 ASCII")


def main():
    check_manifest()
    check_encoding_hygiene()
    files = collect()
    # 条目数与预期不符时告警：包内多出/少了文件都值得看一眼
    if len(files) != EXPECTED_ENTRIES:
        print("⚠ 包内条目数 %d，与预期 %d 不符 —— 请核对下面的清单"
              % (len(files), EXPECTED_ENTRIES), file=sys.stderr)
    if os.path.exists(OUT):
        os.remove(OUT)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            rel = os.path.relpath(f, ROOT).replace(os.sep, "/")
            z.write(f, rel)
    print("built: %s (%.1f KB, %d entries)" % (OUT, os.path.getsize(OUT) / 1024.0, len(files)))
    for f in files:
        print("   " + os.path.relpath(f, ROOT).replace(os.sep, "/"))
    # 原始字节校验：中央目录里绝不能出现反斜杠
    raw = open(OUT, "rb").read()
    names = []
    i = 0
    while True:
        i = raw.find(b"PK\x01\x02", i)
        if i < 0:
            break
        n = int.from_bytes(raw[i + 28:i + 30], "little")
        names.append(raw[i + 46:i + 46 + n].decode("utf-8", "replace"))
        i += 4
    bad = [n for n in names if "\\" in n]
    if bad:
        raise SystemExit("包内路径含反斜杠，Gecko 无法读取：%s" % bad)
    # 注意：不要在这里打印非 ASCII 字符（如 ✓）。本机控制台是 GBK，
    # print 一个 GBK 无法编码的字符会直接抛 UnicodeEncodeError 让构建失败（踩过）。
    print("原始字节校验：%d 条中央目录，反斜杠 0 条 -> OK" % len(names))


if __name__ == "__main__":
    main()
