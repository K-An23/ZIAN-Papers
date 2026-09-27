#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ZIAN 写库执行器。

为什么需要它
------------
Zotero 插件（Gecko 的 mozIStorage）**无法对 ZIAN 的 papers 表执行写语句**——实测结论：
  · SELECT 各种形态都 OK
  · CREATE TABLE / DROP TABLE / 临时表上的 INSERT+UPDATE 都 OK（连接确实有写权限）
  · 但 papers 上的 INSERT / UPDATE / DELETE 一律在 prepare 阶段失败：
      NS_ERROR_FAILURE 0x80004005 [mozIStorageConnection.createStatement]
  连 `UPDATE papers SET theme = theme`（恒真、无参数）都失败 → 是语句准备被拒，
  与参数、值形态、锁、权限无关。判断为 Gecko 内置 SQLite 与建库所用的 SQLite 3.53.1 不兼容。

所以插件只负责**生成操作**（写入 outbox JSON），本脚本负责**执行**。
同一张表、同一个库，Python 侧已实测可写。

协议
----
输入：<profile>/zian-outbox.json
  {
    "createdAt": "...", "ts": 123, "dbPath": "E:\\...\\arxiv.db",
    "meta": {...},
    "ops": [ {"id": "...", "sql": "UPDATE papers SET theme = :t WHERE id = :id",
              "params": {"t": "...", "id": "..."}, "note": "..."} ]
  }
输出：<profile>/zian-outbox-result.json
  { "appliedAt": "...", "total": N, "ok": N, "failed": N, "results": [ {...} ] }

安全
----
· 白名单与插件侧完全一致：只允许 INSERT / UPDATE，拒绝 DELETE/DROP/ALTER/TRUNCATE/REPLACE
· 执行前自动备份数据库（主库 + -wal + -shm），除非已存在同批次备份
· 整个批次在一个事务里执行；任何一条出错就**整批回滚**（避免半成品）
· 备份失败则拒绝执行

用法
----
  E:\\syn_anaconda\\envs\\zian-papers\\python.exe zian-apply.py            # 执行并写回执
  E:\\syn_anaconda\\envs\\zian-papers\\python.exe zian-apply.py --dry-run  # 只校验不执行
  E:\\syn_anaconda\\envs\\zian-papers\\python.exe zian-apply.py --watch    # 每 5 秒扫一次
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from datetime import datetime

DEFAULT_PROFILE = r"C:\Users\hp\AppData\Roaming\Zotero\Zotero\Profiles\uez5xscs.default"
OUTBOX_NAME = "zian-outbox.json"
RESULT_NAME = "zian-outbox-result.json"

ALLOWED_PREFIX = re.compile(r"^\s*(INSERT\s+INTO|UPDATE\s+[A-Za-z_])", re.I)
FORBIDDEN = re.compile(r"\b(DELETE\s+FROM|DROP\s+TABLE|DROP\s+INDEX|ALTER\s+TABLE|TRUNCATE|REPLACE\s+INTO)\b", re.I)


def check_sql(sql):
    """白名单：只允许 INSERT / UPDATE。与插件侧 assertWritableSQL 保持一致。"""
    s = str(sql or "")
    if FORBIDDEN.search(s):
        raise ValueError("含删除类语句，ZIAN 库禁止删除: %s" % s[:100])
    if not ALLOWED_PREFIX.match(s):
        raise ValueError("只允许 INSERT / UPDATE，收到: %s" % s[:100])
    return True


def backup(db_path, min_interval_sec=600):
    """备份主库 + -wal + -shm。

    去重：距最近一次备份不足 min_interval_sec 秒就复用，不再复制。
    原因：一次拖动只改一行 theme，却要复制 790 MB —— 太浪费。
    真正的安全网是两层：（1）插件侧"本会话首次写入前"的备份；
    （2）这里保留的定期备份（默认 10 分钟内不重复）。
    """
    dbdir = os.path.dirname(db_path) or "."
    try:
        base = os.path.basename(db_path) + ".zianbackup-"
        cands = []
        for name in os.listdir(dbdir):
            if name.startswith(base):
                ts = name[len(base):]
                if len(ts) == 14 and ts.isdigit():
                    cands.append((ts, os.path.join(dbdir, name)))
        if cands:
            ts, p = max(cands)
            if os.path.exists(p):
                age = time.time() - os.path.getmtime(p)
                if age < min_interval_sec:
                    print("[backup] 复用 %d 秒前的备份（%d 秒内不重复备份）: %s"
                          % (int(age), min_interval_sec, os.path.basename(p)))
                    return p, []
    except Exception:
        pass
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    dest = "%s.zianbackup-%s" % (db_path, stamp)
    made = []
    for suffix in ("", "-wal", "-shm"):
        src = db_path + suffix
        if os.path.exists(src):
            # ⚠️ 用 copy 而不是 **copy2**：copy2 保留源文件 mtime，于是备份的 mtime 变成
            # "主库最后一次被写的时刻"而不是"备份创建时刻"。上面那段去重正是用 mtime
            # 算 age 的 —— 结果每次都被判为"备份已过期"，每次都重建一份 979MB 备份。
            # 实测后果：一次批量总结 + 若干次拖动，备份累积到 75 份 / 22.69 GB。
            shutil.copy(src, dest + suffix)
            made.append((suffix or "(main)", os.path.getsize(dest + suffix)))
    return dest, made


def _handle_arxiv(req_path):
    """处理外部检索/导入请求（Phase 6）。

    用子进程调用 zian-arxiv.py，而不是 import 进来：
      · 两边职责清晰（apply=写库、arxiv=检索），互不牵连对方的依赖
      · arXiv 检索会长时间等待网络（有限流退避），子进程挂掉不影响执行器主循环
    """
    import subprocess

    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zian-arxiv.py")
    if not os.path.exists(script):
        print("[apply] 找不到 zian-arxiv.py，跳过外部检索请求")
        return
    py = sys.executable
    try:
        r = subprocess.run([py, script, "handle", "--path", req_path],
                           capture_output=True, text=True, timeout=300)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        print("[apply] 外部检索请求已处理: %s" % (out[:300] or "(无输出)"))
        if r.returncode != 0 and err:
            print("[apply] 外部检索 stderr: %s" % err[-400:])
    except subprocess.TimeoutExpired:
        print("[apply] 外部检索超时（300 秒）")
    except Exception as e:
        print("[apply] 外部检索出错: %s" % e)


def main():
    ap = argparse.ArgumentParser(description="ZIAN 写库执行器")
    ap.add_argument("--profile", default=DEFAULT_PROFILE, help="Zotero profile 目录")
    ap.add_argument("--dry-run", action="store_true", help="只校验不执行")
    ap.add_argument("--watch", action="store_true", help="每 5 秒扫描一次 outbox")
    ap.add_argument("--interval", type=float, default=1.0,
                    help="watch 模式的轮询间隔（秒）。默认 1 秒：拖完文件夹到落库的延迟主要来自这里")
    ap.add_argument("--no-backup", action="store_true", help="跳过备份（不推荐）")
    args = ap.parse_args()

    outbox = os.path.join(args.profile, OUTBOX_NAME)
    result = os.path.join(args.profile, RESULT_NAME)

    def run_once():
        if not os.path.exists(outbox):
            print("[apply] outbox 不存在: %s" % outbox)
            return False
        try:
            # 用 utf-8-sig 读：容忍 BOM。插件写的是无 BOM UTF-8，但手工/脚本造的文件
            # 常带 BOM（PowerShell Out-File 就会加），用 utf-8-sig 两种都能读。
            with open(outbox, "r", encoding="utf-8-sig") as f:
                payload = json.load(f)
        except Exception as e:
            print("[apply] 读取 outbox 失败: %s" % e)
            return False

        db_path = payload.get("dbPath") or r"E:\ZIAN-Papers-system\backend\db\arxiv.db"
        ops = payload.get("ops") or []
        print("[apply] outbox: %d 条操作  meta=%s  db=%s" % (len(ops), payload.get("meta"), db_path))

        if not ops:
            print("[apply] 没有操作，退出")
            return False
        if not os.path.exists(db_path):
            print("[apply] 数据库不存在: %s" % db_path)
            return False

        # 1) 逐条校验
        checked = []
        for op in ops:
            try:
                check_sql(op.get("sql"))
                checked.append(op)
            except Exception as e:
                print("[apply] 校验不通过，整批中止: %s" % e)
                return False
        print("[apply] %d 条全部通过 SQL 白名单校验" % len(checked))

        if args.dry_run:
            print("[apply] --dry-run：不执行、不写回执")
            for op in checked[:10]:
                print("   %s  %s" % (op.get("note"), op.get("sql")))
            return False

        # 2) 备份
        if not args.no_backup:
            try:
                dest, sizes = backup(db_path)
                if sizes:
                    print("[backup] 已备份 -> %s  (%s)" % (
                        dest, ", ".join("%s %d B" % (s, n) for s, n in sizes)))
                else:
                    print("[backup] 已复用既有备份 -> %s" % dest)
            except Exception as e:
                print("[apply] 备份失败，拒绝执行: %s" % e)
                return False

        # 3) 一个事务里执行；任何一条失败整批回滚
        results = []
        ok = 0
        failed = 0
        con = sqlite3.connect(db_path, timeout=30)
        try:
            cur = con.cursor()
            cur.execute("BEGIN IMMEDIATE")
            for op in checked:
                rec = {"id": op.get("id"), "note": op.get("note"), "ok": False}
                try:
                    cur.execute(op["sql"], op.get("params") or {})
                    rec["ok"] = True
                    rec["affected"] = cur.rowcount
                    ok += 1
                except Exception as e:
                    rec["error"] = "%s: %s" % (type(e).__name__, e)
                    failed += 1
                    results.append(rec)
                    raise
                results.append(rec)
            con.commit()
            print("[apply] 提交成功：%d 条" % ok)
        except Exception as e:
            con.rollback()
            print("[apply] 出错，已整批回滚: %s" % e)
        finally:
            con.close()

        # 4) 写回执
        out = {
            "appliedAt": datetime.now().isoformat(timespec="seconds"),
            "outboxTs": payload.get("ts"),
            "dbPath": db_path,
            "total": len(checked),
            "ok": ok,
            "failed": failed,
            "rolledBack": ok == 0 and failed > 0,
            "results": results[:200],
        }
        try:
            with open(result, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
            print("[apply] 回执 -> %s" % result)
        except Exception as e:
            print("[apply] 写回执失败: %s" % e)
        return True

    if args.watch:
        print("[apply] 监听模式：每 5 秒检查 %s（同时监听外部检索请求）" % outbox)
        last = None
        last_arxiv = None
        arxiv_req = os.path.join(args.profile, "zian-arxiv-request.json")
        while True:
            try:
                m = os.path.getmtime(outbox) if os.path.exists(outbox) else None
                if m and m != last:
                    last = m
                    run_once()
                # 外部检索/导入请求（Phase 6）。放在同一个守护进程里处理，
                # 这样"写 ZIAN 的只有执行器"这一不变式不被打破。
                am = os.path.getmtime(arxiv_req) if os.path.exists(arxiv_req) else None
                if am and am != last_arxiv:
                    last_arxiv = am
                    _handle_arxiv(arxiv_req)
            except Exception as e:
                print("[apply] watch 出错: %s" % e)
            time.sleep(args.interval)
    else:
        did = run_once()
        if not did and not args.dry_run:
            print("[apply] 本次无事可做（outbox 不存在 / 为空 / 校验未通过）")
        elif args.dry_run:
            print("[apply] --dry-run 结束：未执行、未写回执")


if __name__ == "__main__":
    sys.exit(main())
