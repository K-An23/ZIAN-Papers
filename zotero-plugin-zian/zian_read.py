#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ZIAN 只读查询的统一入口（避免把 978MB 的库复制到 C: 盘）。

教训：之前的探针脚本为了读到 WAL 里的最新数据，一律"复制 主库 + -wal + -shm 到临时目录"。
这套做法有两个问题：
  1. 每次复制 978MB。探针跑多了把 C: 盘塞满（实测累积 8.82 GB，C: 只剩 0.46 GB），
     更坏的是**复制失败时脚本不报错**——它连接到一个新建的空库，然后报
     "no such table: papers"，看起来像库坏了，其实是磁盘满了。
  2. 大多数时候根本不需要：ZIAN 库的 -wal 通常是 0 字节（执行器写完就 checkpoint），
     主库文件本身就是完整的。

所以这里按代价从低到高选策略：
  A. 直接以只读方式打开主库（WAL 为空时完全等价、零拷贝）
  B. 只复制 -wal 和 -shm 到临时目录、主库用硬链接（同盘时零额外空间）
  C. 老实的完整复制（最后手段，且**必须检查剩余空间**

用法：
    from zian_read import open_zian
    con = open_zian()          # sqlite3.Connection, row_factory = sqlite3.Row
"""

import os
import shutil
import sqlite3
import tempfile
import time

ZIAN = r"E:\ZIAN-Papers-system\backend\db\arxiv.db"


def _free_bytes(path):
    try:
        return shutil.disk_usage(path).free
    except Exception:
        return None


def _cleanup_stale_tmp():
    """清掉上次进程留下的快照目录。

    **这是必需的**：每次 open_zian 都要建一个临时目录放硬链接 + WAL 副本。
    硬链接本身不占数据空间，但目录会越堆越多（实测累积到 935MB 的"表观大小"、
    上千个目录项），而且 Windows 上删掉链接前该目录一直存在。
    所以每次打开前先扫一遍旧的：**只删 1 小时前的**，避免误删并发运行的另一个进程
    正在用的快照。
    """
    import glob
    cutoff = time.time() - 3600
    db_vol = os.path.splitdrive(os.path.abspath(ZIAN))[0] or "C:"
    roots = [os.path.join(db_vol + os.sep, "_zian_ro_tmp"), tempfile.gettempdir()]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for d in glob.glob(os.path.join(root, "zian_ro_*")):
            try:
                if os.path.getmtime(d) < cutoff:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass


class SnapConn(sqlite3.Connection):
    """用 close() 时自带清理的快照连接。

    为什么需要：每次 open_zian 都会建一个临时目录（放硬链接 + WAL 副本）。
    调用方都只写 `con.close()`，所以把"删临时目录"绑在 close 上最省事、也不会漏。
    实测漏掉的后果：连读 5 次就留下 6 个目录，跑一晚上能堆到几百 MB + 上千目录项。
    """

    _zian_tmpdir = None

    def close(self):
        try:
            super().close()
        finally:
            d = self._zian_tmpdir
            self._zian_tmpdir = None
            if d:
                shutil.rmtree(d, ignore_errors=True)


def _try_link(src, dest):
    """把主库"接"进临时目录，尽量零拷贝。

    顺序与理由（在 Windows 上实测的结论）：
      1. 硬链接：同卷时可行且零空间；**跨卷必然失败**（WinError 17/1314）
      2. 符号链接：跨卷可行，但需要开发者模式或管理员权限，普通会话会失败
    所以真正的关键是"临时目录要和库在**同一个卷**上" —— 见 open_zian 里的选目录逻辑。
    """
    try:
        os.link(src, dest)
        return "hardlink"
    except Exception:
        pass
    try:
        os.symlink(src, dest)
        return "symlink"
    except Exception:
        return None


def open_zian(path=ZIAN, verbose=False):
    """只读打开 ZIAN 库，返回 sqlite3.Connection。

    三条策略，按代价从低到高：
      A. WAL 为空 → `immutable=1` 直读主库，零拷贝
      B. WAL 很小（<64MB）→ **临时目录优先选与库同卷的位置**，主库用硬链接（零拷贝），
         只复制 WAL+SHM。这是批处理期间的常态：库 979MB，WAL 只有几 MB。
      C. 都不行 → 完整复制（先检查空间，不足就明确报错，绝不静默读到空库）
    """
    wal = path + "-wal"
    wal_size = os.path.getsize(wal) if os.path.exists(wal) else 0
    db_size = os.path.getsize(path)

    # --- A：WAL 空 → 主库自足，零拷贝
    if wal_size == 0:
        if verbose:
            print("[zian_read] immutable 直读主库（WAL 为空，零拷贝）")
        con = sqlite3.connect("file:%s?immutable=1" % path.replace("\\", "/"), uri=True, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    # 打开前先清理陈旧的快照目录，避免越堆越多
    try:
        _cleanup_stale_tmp()
    except Exception:
        pass

    # --- B：临时目录候选。**同卷优先**是这里的关键：跨卷时硬链接不可用，
    # 就会退化成复制 979MB（曾经把 C: 盘塞满）。库在 E:，所以把候选放 E: 上。
    db_vol = os.path.splitdrive(os.path.abspath(path))[0] or "C:"
    candidates = []
    same_vol = os.path.join(db_vol + os.sep, "_zian_ro_tmp")
    candidates.append((same_vol, "同卷（可硬链接）"))
    candidates.append((tempfile.gettempdir(), "系统临时目录"))

    tmp = None
    base = None
    linked = None
    for cand, why in candidates:
        try:
            os.makedirs(cand, exist_ok=True)
            t = tempfile.mkdtemp(prefix="zian_ro_", dir=cand)
        except OSError:
            continue
        b = os.path.join(t, os.path.basename(path))
        how = _try_link(path, b) if wal_size < 64 * 1024 * 1024 else None
        if how:
            tmp, base, linked = t, b, how
            if verbose:
                print("[zian_read] 只复制 WAL（%.1f MB），主库用 %s（零拷贝）· %s"
                      % (wal_size / 1e6, how, why))
            break
        # 这个候选不行：清掉，试下一个
        shutil.rmtree(t, ignore_errors=True)

    if tmp is None:
        # --- C：完整复制
        for cand, why in candidates:
            try:
                os.makedirs(cand, exist_ok=True)
                t = tempfile.mkdtemp(prefix="zian_ro_", dir=cand)
            except OSError:
                continue
            need = db_size + wal_size + 64 * 1024 * 1024
            free = _free_bytes(t)
            if free is not None and free < need:
                shutil.rmtree(t, ignore_errors=True)
                if verbose:
                    print("[zian_read] %s 空间不足（可用 %.0f MB，需要 %.0f MB）"
                          % (why, free / 1e6, need / 1e6))
                continue
            tmp = t
            base = os.path.join(t, os.path.basename(path))
            shutil.copy2(path, base)
            if verbose:
                print("[zian_read] 完整复制快照 -> %s（%s）" % (tmp, why))
            break

    if tmp is None:
        raise RuntimeError(
            "无法为 ZIAN 库建立只读快照：所有候选临时目录空间都不足。\n"
            "库 %.0f MB + WAL %.1f MB，请清理磁盘上的 zian_ro_* / zt* / zs* 临时目录。"
            % (db_size / 1e6, wal_size / 1e6))

    for s in ("-wal", "-shm"):
        if os.path.exists(path + s):
            shutil.copy2(path + s, base + s)
    con = sqlite3.connect(base, timeout=30, factory=SnapConn)
    con.row_factory = sqlite3.Row
    con._zian_tmpdir = tmp      # close() 时自动清理
    return con


if __name__ == "__main__":
    con = open_zian(verbose=True)
    print("papers:", con.execute("SELECT COUNT(*) FROM papers").fetchone()[0])
    con.close()
