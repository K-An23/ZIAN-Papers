#!/usr/bin/env python3
"""ZIAN-Papers 文件夹树（主题分组）命令行工具。

设计目标：让**外部 agent** 在推送论文时，能用一条命令建好目录，不必自己
拼接 HTTP 请求、也不必记住 `group_xxx` 这种分组 ID。

- 全部走已有后端接口（默认 `http://127.0.0.1:8765/api/v1`），与前端主题界面
  的文件夹操作共用同一套服务层逻辑，改完立即对前端可见（刷新页面即可）。
- 只用 Python 标准库（urllib / json / argparse），任何 Python 3.8+ 都能跑，
  不依赖 conda 环境里的三方包。
- 默认幂等：同名文件夹已存在时返回成功而不是报错，方便 agent 重复推送。
- `--json` 输出机器可读结果，便于 agent 直接解析。

示例：
    scripts\\zian.cmd folders create --path "大模型/推理优化"
    scripts\\zian.cmd folders create --path "大模型" --name "多模态"
    scripts\\zian.cmd folders list
    scripts\\zian.cmd themes assign "LLM Reasoning" --path "大模型/推理优化"
    scripts\\zian.cmd folders delete --path "ZZTEST/垃圾目录" --yes

退出码：
    0 成功
    1 业务/接口错误（文件夹不存在、重名、后端返回 success=false 等）
    2 参数用法错误
    3 无法连接后端
    4 已存在且指定了 --no-ensure
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PROG = "zian"
DEFAULT_BASE_URL = "http://127.0.0.1:8765"
DEFAULT_TIMEOUT = 20.0
NAME_MAX_LEN = 200

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_CONNECTION = 3
EXIT_ALREADY_EXISTS = 4

# 子解析器默认值哨兵：区分“用户没传”与“显式传了”的情况。
UNSET = object()


# ──────────────────────────────────────────────
# 输出与错误
# ──────────────────────────────────────────────


def configure_stdio() -> None:
    """尽量切到 UTF-8 输出，避免 Windows GBK 控制台打印中文/树形符号报错。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # pragma: no cover - 极端环境下忽略
                pass


class CliError(Exception):
    """带退出码的业务错误。"""

    def __init__(self, message: str, code: int = EXIT_ERROR) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def warn(message: str) -> None:
    print(f"[提示] {message}", file=sys.stderr)


def emit(args: argparse.Namespace, payload: Dict[str, Any], human: Sequence[str]) -> None:
    """统一输出：`--json` 时输出 JSON，否则输出人读文本。"""
    if getattr(args, "json", False):
        body = {"ok": True, "command": getattr(args, "command", "")}
        body.update(payload)
        print(json.dumps(body, ensure_ascii=False, indent=2))
        return
    for line in human:
        print(line)


def fail(args: argparse.Namespace, message: str, code: int = EXIT_ERROR) -> int:
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "ok": False,
                    "command": getattr(args, "command", ""),
                    "code": code,
                    "error": message,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"错误：{message}", file=sys.stderr)
    return code


# ──────────────────────────────────────────────
# 后端地址解析
# ──────────────────────────────────────────────


def script_root() -> Path:
    """scripts/ 的上一级，即仓库根目录。"""
    return Path(__file__).resolve().parent.parent


def read_env_port(env_file: Path) -> Optional[int]:
    """从 .env 里读取 APP_PORT（真实运行端口；启动命令默认 8765，二者可能不一致）。"""
    if not env_file.is_file():
        return None
    try:
        for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() == "APP_PORT":
                digits = value.strip().strip('"').strip("'")
                return int(digits) if digits.isdigit() else None
    except (OSError, ValueError):
        return None
    return None


def can_connect(host: str, port: int, timeout: float = 0.4) -> bool:
    """端口连通性探测，用于在多个候选地址中挑出真正在跑的后端。"""
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def candidate_base_urls() -> List[str]:
    """候选后端地址：默认 8765（项目启动命令）优先，其次 .env 的 APP_PORT。"""
    urls = [DEFAULT_BASE_URL]
    port = read_env_port(script_root() / ".env")
    if port:
        candidate = f"http://127.0.0.1:{port}"
        if candidate not in urls:
            urls.append(candidate)
    return urls


def resolve_base_url(explicit: Optional[str]) -> str:
    """优先级：--base-url > ZIAN_API_BASE > 候选地址中实际可连通者 > 默认 8765。"""
    if explicit:
        return explicit
    from_env = os.environ.get("ZIAN_API_BASE") or os.environ.get("ZIAN_BASE_URL")
    if from_env:
        return from_env
    # A different local service can occupy the default port. Identify the
    # read-only application endpoint before choosing any implicit destination.
    candidates = candidate_base_urls()
    for url in candidates:
        parsed = urllib.parse.urlparse(url)
        if not parsed.hostname or not parsed.port or not can_connect(parsed.hostname, parsed.port):
            continue
        try:
            tree = Client(url, timeout=3).get_groups()
            if isinstance(tree, dict) and isinstance(tree.get("groups"), list):
                return url
        except (CliError, ValueError, OSError):
            continue
    raise CliError("没有找到运行中的 ZIAN-Papers 后端，请启动服务或使用 --base-url 指定地址。")


# ──────────────────────────────────────────────
# HTTP 客户端
# ──────────────────────────────────────────────


class Client:
    """极简后端客户端：只依赖标准库，直接消费 APIResponse 包络。"""

    def __init__(self, base_url: str, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> Any:
        url = f"{self.base}/api/v1{path}"
        data = None
        headers = {"Accept": "application/json", "User-Agent": f"{PROG}-cli/1.0"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:  # 4xx/5xx：FastAPI 会带 detail
            raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            detail = raw
            try:
                body = json.loads(raw)
                detail = body.get("detail") or body.get("message") or raw
            except (ValueError, AttributeError):
                pass
            raise CliError(f"HTTP {exc.code} {method} {path}：{detail}") from exc
        except urllib.error.URLError as exc:
            raise CliError(
                f"无法连接后端 {self.base}（{exc.reason}）。"
                "请确认后端已启动，或用 --base-url / 环境变量 ZIAN_API_BASE 指定地址。",
                EXIT_CONNECTION,
            ) from exc
        except TimeoutError as exc:
            raise CliError(
                f"请求超时 {method} {path}（{self.timeout:g}s）。",
                EXIT_CONNECTION,
            ) from exc

        try:
            body = json.loads(raw)
        except ValueError as exc:
            raise CliError(f"后端返回了非 JSON 内容：{raw[:200]}") from exc
        if isinstance(body, dict) and body.get("success") is False:
            raise CliError(str(body.get("message") or body.get("code") or "接口返回失败"))
        if isinstance(body, dict) and "data" in body:
            return body.get("data")
        return body

    def get_groups(self) -> Dict[str, Any]:
        data = self._request("GET", "/themes/groups")
        return data or {"groups": [], "ungrouped": []}

    def create_group(self, name: str, parent_id: Optional[str]) -> Dict[str, Any]:
        return self._request(
            "POST", "/themes/groups", {"name": name, "parent_id": parent_id}
        )

    def rename_group(self, group_id: str, name: str) -> Dict[str, Any]:
        return self._request(
            "PUT", f"/themes/groups/{urllib.parse.quote(group_id, safe='')}", {"name": name}
        )

    def delete_group(self, group_id: str) -> Dict[str, Any]:
        return self._request(
            "DELETE", f"/themes/groups/{urllib.parse.quote(group_id, safe='')}"
        )

    def list_themes(self) -> List[Dict[str, Any]]:
        return self._request("GET", "/themes") or []

    def create_theme(self, name: str) -> Dict[str, Any]:
        """新建（预建）空主题：不要求已经有论文。

        主题由论文的 theme 字段推导，本接口把它登记进后端注册表，
        登记后它立刻出现在主题列表/文件夹树里（paper_count=0），之后即可往里放论文。
        """
        return self._request("POST", "/themes", {"name": name})

    def assign_theme(self, theme_name: str, group_id: Optional[str]) -> Dict[str, Any]:
        return self._request(
            "PUT",
            f"/themes/{urllib.parse.quote(theme_name, safe='')}/group",
            {"group_id": group_id},
        )


# ──────────────────────────────────────────────
# 分组树工具
# ──────────────────────────────────────────────


def norm_name(value: Optional[str]) -> str:
    """文件夹名比较用的归一化形式：NFC + 去掉首尾空白。"""
    return unicodedata.normalize("NFC", (value or "").strip())


def split_path(raw: Optional[str]) -> List[str]:
    """把 "父/子/孙" 拆成路径片段；兼容反斜杠，忽略空片段。"""
    if not raw:
        return []
    parts: List[str] = []
    for chunk in re.split(r"[\\/]", raw):
        for piece in chunk.split("/"):
            name = piece.strip()
            if name:
                parts.append(name)
    return parts


def validate_name(name: str) -> str:
    """校验单个文件夹名，返回归一化结果。"""
    name = name.strip()
    if not name:
        raise CliError("文件夹名不能为空。", EXIT_USAGE)
    if len(name) > NAME_MAX_LEN:
        raise CliError(f"文件夹名过长（>{NAME_MAX_LEN} 字符）。", EXIT_USAGE)
    if any(ord(ch) < 32 for ch in name):
        raise CliError("文件夹名不能包含控制字符。", EXIT_USAGE)
    if name in {".", ".."}:
        raise CliError("文件夹名不能是 '.' 或 '..'。", EXIT_USAGE)
    if "/" in name or "\\" in name:
        raise CliError(
            f"文件夹名 '{name}' 不能包含斜杠（斜杠是路径分隔符，用于表达层级）。",
            EXIT_USAGE,
        )
    return name


def children_map(groups: Sequence[Dict[str, Any]]) -> Dict[Optional[str], List[Dict[str, Any]]]:
    """按 parent_id 分组，返回 {parent_id: [子分组]}，保持后端返回顺序。"""
    kids: Dict[Optional[str], List[Dict[str, Any]]] = {}
    known = {g.get("id") for g in groups}
    for group in groups:
        parent = group.get("parent_id")
        if parent not in known:
            parent = None  # 父分组已不存在时按顶层处理，避免节点丢失
        kids.setdefault(parent, []).append(group)
    return kids


def descendant_ids(groups: Sequence[Dict[str, Any]], root_id: str) -> List[str]:
    """收集 root_id 及其所有后代 ID（含自身）。"""
    collected = [root_id]
    changed = True
    while changed:
        changed = False
        for group in groups:
            if group.get("parent_id") in collected and group.get("id") not in collected:
                collected.append(group["id"])
                changed = True
    return collected


def find_child(
    groups: Sequence[Dict[str, Any]], parent_id: Optional[str], name: str
) -> Tuple[Optional[Dict[str, Any]], bool]:
    """在指定父节点下查找同名文件夹。

    返回 (匹配到的分组, 是否存在同名重复)。优先精确匹配，其次唯一的大小写不敏感匹配。
    重复判定覆盖「名字完全相同」与「仅大小写不同」两种情况，因为二者在界面上看起来是同一个文件夹。
    """
    candidates = [g for g in groups if g.get("parent_id") == parent_id]
    folded = name.casefold()
    same_folded = [g for g in candidates if norm_name(g.get("name")).casefold() == folded]
    exact = [g for g in candidates if norm_name(g.get("name")) == name]
    if exact:
        return exact[0], len(same_folded) > 1
    if len(same_folded) == 1:
        return same_folded[0], False
    return None, False


def resolve_path(
    groups: Sequence[Dict[str, Any]], raw_path: Optional[str], must_exist: bool = True
) -> Optional[str]:
    """把 "父/子/孙" 解析为分组 ID；空路径表示顶层（返回 None）。

    must_exist=True 时任一中间层缺失即报错，并提示可用路径。
    """
    parts = [validate_name(p) for p in split_path(raw_path)]
    if not parts:
        return None
    parent_id: Optional[str] = None
    for index, name in enumerate(parts):
        child, duplicate = find_child(groups, parent_id, name)
        if child is None:
            missing = "/".join(parts[: index + 1])
            if must_exist:
                raise CliError(
                    f"文件夹不存在：{missing}。可用 `{PROG} folders create --path \"{missing}\"` 创建，"
                    f"或先执行 `{PROG} folders list` 查看现有目录。"
                )
            return None
        if duplicate:
            warn(f"文件夹 '{name}' 存在重名，已使用第一个（id={child.get('id')}）。")
        parent_id = child.get("id")
    return parent_id


def path_index(groups: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """生成 {路径: 分组ID} 索引，用于展示与校验。"""
    index: Dict[str, str] = {}
    kids = children_map(groups)

    def walk(parent_id: Optional[str], prefix: str) -> None:
        for group in kids.get(parent_id, []):
            name = norm_name(group.get("name"))
            full = f"{prefix}/{name}" if prefix else name
            index.setdefault(full, group.get("id"))
            walk(group.get("id"), full)

    walk(None, "")
    return index


def id_path_index(groups: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """生成 {分组ID: 路径} 索引。"""
    return {gid: path for path, gid in path_index(groups).items()}


def resolve_group_id(
    groups: Sequence[Dict[str, Any]], args: argparse.Namespace, flag: str = "path"
) -> Tuple[Optional[str], str]:
    """从 --path/--id 解析目标文件夹，返回 (分组ID 或 None, 展示路径)。"""
    raw_id = getattr(args, "id", None)
    if raw_id:
        matched = next((g for g in groups if g.get("id") == raw_id), None)
        if matched is None:
            raise CliError(f"分组 ID 不存在：{raw_id}")
        return raw_id, id_path_index(groups).get(raw_id, raw_id)
    raw_path = getattr(args, flag, None)
    group_id = resolve_path(groups, raw_path, must_exist=True)
    if group_id is None:
        raise CliError("需要指定 --path（根目录不能作为操作目标）。", EXIT_USAGE)
    return group_id, id_path_index(groups).get(group_id, raw_path or "")


# ──────────────────────────────────────────────
# 命令：folders
# ──────────────────────────────────────────────


def render_tree(groups: Sequence[Dict[str, Any]], ungrouped: Sequence[str], include_themes: bool) -> List[str]:
    """渲染文件夹树文本。"""
    kids = children_map(groups)
    lines: List[str] = []

    def walk(parent_id: Optional[str], depth: int) -> None:
        branch = kids.get(parent_id, [])
        for position, group in enumerate(branch):
            last = position == len(branch) - 1
            prefix = "    " * depth + ("└── " if last else "├── ")
            themes = group.get("theme_names") or []
            suffix = f"  [{len(themes)} 个主题]"
            lines.append(f"{prefix}{group.get('name')}  (id={group.get('id')}){suffix}")
            if include_themes and themes:
                for theme_position, theme in enumerate(themes):
                    theme_last = theme_position == len(themes) - 1
                    indent = "    " * (depth + 1) + ("    " if last else "│   ")
                    lines.append(f"{indent}{'└── ' if theme_last else '├── '}{theme}")
            walk(group.get("id"), depth + 1)

    walk(None, 0)
    if not lines:
        lines.append("（暂无文件夹，可用 folders create 创建）")
    if ungrouped:
        if include_themes:
            lines.append("")
            lines.append(f"未分组主题（{len(ungrouped)}）：")
            lines.extend(f"  - {name}" for name in ungrouped)
        else:
            lines.append("")
            lines.append(f"未分组主题：{len(ungrouped)} 个（用 themes list --ungrouped 查看）")
    return lines


def cmd_folders_list(client: Client, args: argparse.Namespace) -> int:
    tree = client.get_groups()
    groups = tree.get("groups") or []
    ungrouped = tree.get("ungrouped") or []

    if getattr(args, "json", False):
        emit(
            args,
            {
                "base_url": client.base,
                "folders": groups,
                "paths": path_index(groups),
                "ungrouped": ungrouped,
            },
            [],
        )
        return EXIT_OK

    if args.flat:
        index = path_index(groups)
        rows = [(path, gid) for path, gid in sorted(index.items())]
        if not rows:
            print("（暂无文件夹，可用 folders create 创建）")
        else:
            width = max(len(path) for path, _ in rows)
            print(f"{'路径'.ljust(width)}  {'分组ID'.ljust(18)} 主题数")
            for path, gid in rows:
                group = next((g for g in groups if g.get("id") == gid), {})
                print(f"{path.ljust(width)}  {str(gid).ljust(18)} {len(group.get('theme_names') or [])}")
        if ungrouped:
            print(f"\n未分组主题：{len(ungrouped)} 个")
        return EXIT_OK

    print(f"后端：{client.base}")
    print(f"文件夹总数：{len(groups)}；未分组主题：{len(ungrouped)}")
    print("")
    for line in render_tree(groups, ungrouped, include_themes=args.with_themes):
        print(line)
    return EXIT_OK


def cmd_folders_create(client: Client, args: argparse.Namespace) -> int:
    if args.name:
        parts = split_path(args.parent_path)
        parts.append(validate_name(args.name))
    elif args.path is not None:
        parts = [validate_name(p) for p in split_path(args.path)]
        if not parts:
            raise CliError("--path 不能为空。", EXIT_USAGE)
    else:
        raise CliError("请提供 --path \"父/子\" 或 --name（可配 --parent-path）。", EXIT_USAGE)

    tree = client.get_groups()
    groups = list(tree.get("groups") or [])

    created: List[str] = []
    reused: List[str] = []
    parent_id: Optional[str] = None
    target_id: Optional[str] = None
    for name in parts:
        child, duplicate = find_child(groups, parent_id, name)
        if child is not None:
            if duplicate:
                warn(f"文件夹 '{name}' 存在重名，已复用第一个（id={child.get('id')}）。")
            reused.append(name)
            parent_id = child.get("id")
            target_id = child.get("id")
            continue
        if args.dry_run:
            created.append(name)
            parent_id = None  # 预演模式下后续层级无法真实定位，仅继续展示
            target_id = None
            continue
        result = client.create_group(name, parent_id)
        created.append(name)
        parent_id = (result or {}).get("id")
        target_id = parent_id
        groups.append(result)

    target_path = "/".join(parts)
    already_exists = bool(reused) and not created and len(reused) == len(parts)

    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "path": target_path,
                "created": not already_exists,
                "already_exists": already_exists,
                "dry_run": bool(args.dry_run),
                "created_segments": created,
                "reused_segments": reused,
                "group_id": target_id,
                "ensure": bool(args.ensure),
            },
            [],
        )
    else:
        if args.dry_run:
            print(f"[预演] 将确保文件夹存在：{target_path}")
            if created:
                print(f"  需要新建：{' / '.join(created)}")
            if reused:
                print(f"  已存在：{' / '.join(reused)}")
        elif already_exists:
            print(f"文件夹已存在：{target_path}（id={target_id}）")
        else:
            detail = f"新建：{' / '.join(created)}" if created else ""
            print(f"文件夹已就绪：{target_path}（id={parent_id}）")
            if detail:
                print(f"  {detail}")

    if already_exists and not args.ensure and not args.dry_run:
        raise CliError(f"文件夹已存在：{target_path}", EXIT_ALREADY_EXISTS)
    return EXIT_OK


def cmd_folders_delete(client: Client, args: argparse.Namespace) -> int:
    tree = client.get_groups()
    groups = tree.get("groups") or []
    group_id, path = resolve_group_id(groups, args)
    if group_id is None:
        raise CliError("需要指定 --path 或 --id。", EXIT_USAGE)

    doomed = descendant_ids(groups, group_id)
    doomed_paths = [p for p, gid in sorted(path_index(groups).items()) if gid in set(doomed)]
    theme_count = sum(
        len(g.get("theme_names") or []) for g in groups if g.get("id") in set(doomed)
    )

    if args.dry_run:
        if args.json:
            emit(
                args,
                {
                    "base_url": client.base,
                    "path": path,
                    "group_id": group_id,
                    "dry_run": True,
                    "would_delete": doomed_paths,
                    "theme_count": theme_count,
                },
                [],
            )
        else:
            print(f"[预演] 将删除文件夹：{path}")
            for item in doomed_paths:
                print(f"  - {item}")
            print(f"  其中 {theme_count} 个主题会移入「未分组」（主题本身与论文不会被删除）")
        return EXIT_OK

    if not args.yes:
        raise CliError(
            f"删除是不可逆操作，请显式加 --yes 确认（目标：{path}）。",
            EXIT_USAGE,
        )

    client.delete_group(group_id)
    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "path": path,
                "group_id": group_id,
                "deleted": doomed_paths,
                "theme_count": theme_count,
            },
            [],
        )
    else:
        print(f"已删除文件夹：{path}")
        if len(doomed_paths) > 1:
            print(f"  含子文件夹：{'、'.join(doomed_paths[1:])}")
        if theme_count:
            print(f"  {theme_count} 个主题已移入「未分组」，主题与论文本身未被删除")
    return EXIT_OK


def cmd_folders_rename(client: Client, args: argparse.Namespace) -> int:
    tree = client.get_groups()
    groups = tree.get("groups") or []
    group_id, path = resolve_group_id(groups, args)
    if group_id is None:
        raise CliError("需要指定 --path 或 --id。", EXIT_USAGE)
    new_name = validate_name(args.name)

    parent_id = next((g.get("parent_id") for g in groups if g.get("id") == group_id), None)
    sibling, duplicate = find_child(groups, parent_id, new_name)
    if sibling is not None and sibling.get("id") != group_id:
        if not args.ensure:
            raise CliError(f"同级下已存在同名文件夹：{new_name}", EXIT_ALREADY_EXISTS)
        warn(f"同级下已存在同名文件夹：{new_name}（id={sibling.get('id')}），重命名后会出现重名。")
    if duplicate:
        warn(f"目录下已有多个同名文件夹 '{new_name}'，重命名后将与其他同名项共存。")

    new_path = "/".join([*path.split("/")[:-1], new_name])
    if args.dry_run:
        if args.json:
            emit(
                args,
                {"base_url": client.base, "path": path, "new_path": new_path, "dry_run": True},
                [],
            )
        else:
            print(f"[预演] 将重命名：{path} → {new_path}")
        return EXIT_OK

    client.rename_group(group_id, new_name)
    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "path": path,
                "new_path": new_path,
                "group_id": group_id,
            },
            [],
        )
    else:
        print(f"已重命名：{path} → {new_path}")
    return EXIT_OK


# ──────────────────────────────────────────────
# 命令：themes
# ──────────────────────────────────────────────


def theme_rows(client: Client) -> Tuple[List[Dict[str, Any]], Dict[str, str], List[str]]:
    """返回 (主题列表, {主题名: 文件夹路径}, 未分组主题名列表)。"""
    tree = client.get_groups()
    groups = tree.get("groups") or []
    folder_of: Dict[str, str] = {}
    for group in groups:
        path = id_path_index(groups).get(group.get("id"), group.get("name"))
        for theme in group.get("theme_names") or []:
            folder_of.setdefault(theme, path)
    return client.list_themes(), folder_of, list(tree.get("ungrouped") or [])


def cmd_themes_list(client: Client, args: argparse.Namespace) -> int:
    themes, folder_of, ungrouped = theme_rows(client)
    if args.ungrouped:
        themes = [t for t in themes if t.get("name") in set(ungrouped)]
    elif args.grouped:
        themes = [t for t in themes if t.get("name") in folder_of]

    rows = []
    for theme in themes:
        name = theme.get("name")
        rows.append(
            {
                "name": name,
                "folder": folder_of.get(name),
                "paper_count": theme.get("paper_count", 0),
            }
        )

    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "themes": rows,
                "ungrouped": ungrouped,
            },
            [],
        )
        return EXIT_OK

    print(f"主题总数：{len(rows)}；未分组：{len(ungrouped)}")
    if not rows:
        print("（没有符合条件的主题）")
        return EXIT_OK
    width = max(len(str(row["name"])) for row in rows)
    for row in rows:
        folder = row["folder"] or "（未分组）"
        print(f"{str(row['name']).ljust(width)}  {str(row['paper_count']).rjust(4)} 篇  {folder}")
    return EXIT_OK


def _apply_assignment(
    client: Client,
    args: argparse.Namespace,
    theme_names: Sequence[str],
    group_id: Optional[str],
    path: str,
) -> int:
    results = []
    for theme_name in theme_names:
        if not args.dry_run:
            client.assign_theme(theme_name, group_id)
        results.append({"theme": theme_name, "folder": path if group_id else None, "group_id": group_id})

    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "dry_run": bool(args.dry_run),
                "assigned": results,
            },
            [],
        )
        return EXIT_OK

    action = "移入未分组" if group_id is None else f"移入 {path}"
    prefix = "[预演] 将" if args.dry_run else "已"
    for theme_name in theme_names:
        print(f"{prefix}{action}：{theme_name}")
    return EXIT_OK


def cmd_themes_assign(client: Client, args: argparse.Namespace) -> int:
    tree = client.get_groups()
    groups = tree.get("groups") or []
    theme_names = [name.strip() for name in args.names if name.strip()]
    if not theme_names:
        raise CliError("请至少提供一个主题名。", EXIT_USAGE)

    group_id, path = resolve_folder_for_assignment(client, args, groups)

    known = {t.get("name") for t in client.list_themes()}
    unknown = [name for name in theme_names if name not in known]
    if unknown:
        # 后端会拒绝不存在的主题名（避免把拼错的名字写进分组文件变成幽灵名），
        # 这里提前给出可操作的指引，而不是等接口返回一句"主题不存在"。
        raise CliError(
            "以下主题不存在，无法归位：" + "、".join(unknown)
            + "。可先用 `themes create` 建好空主题，或先推送论文让主题随论文入库自动创建。"
        )
    return _apply_assignment(client, args, theme_names, group_id, path)


def resolve_folder_for_assignment(
    client: Client,
    args: argparse.Namespace,
    groups: Sequence[Dict[str, Any]],
) -> tuple:
    """把 --path 解析成目标文件夹 id；带 --create 时逐层补建中间文件夹。

    返回 (group_id, path)：group_id 为 None 表示未分组。
    """
    group_id = resolve_path(groups, args.path, must_exist=not getattr(args, "create", False))
    path = (
        id_path_index(groups).get(group_id, "/".join(split_path(args.path)))
        if group_id
        else ""
    )
    if group_id is None and getattr(args, "create", False):
        parts = [validate_name(p) for p in split_path(args.path)]
        if not parts:
            raise CliError("--path 不能为空。", EXIT_USAGE)
        created_id: Optional[str] = None
        created_groups = list(groups)
        for name in parts:
            child, _dup = find_child(created_groups, created_id, name)
            if child is None:
                if args.dry_run:
                    path = "/".join(parts)
                    created_id = None
                    break
                child = client.create_group(name, created_id)
                created_groups.append(child)
            created_id = child.get("id")
        group_id = created_id
        path = "/".join(parts)
    return group_id, path


def cmd_themes_create(client: Client, args: argparse.Namespace) -> int:
    """新建（预建）空主题：先把主题建好，之后再往里放论文。

    主题在本系统中由论文的 theme 字段推导，"还没有论文的主题"默认不存在；
    本命令调用 POST /themes 把它登记为正式主题（paper_count=0），
    可配合 --path / --create 直接放进（必要时新建）文件夹。
    """
    names = [name.strip() for name in args.names if name.strip()]
    if not names:
        raise CliError("请至少提供一个主题名。", EXIT_USAGE)
    bad = [name for name in names if "|" in name]
    if bad:
        raise CliError(
            "主题名不能包含分隔符 '|'（它用于分隔同一篇论文的多个主题）：" + "、".join(bad),
            EXIT_USAGE,
        )

    existing = {t.get("name") for t in client.list_themes()}
    created: List[str] = []
    reused: List[str] = []
    for name in names:
        if name in existing:
            reused.append(name)
            continue
        if not args.dry_run:
            client.create_theme(name)   # 失败（后端拒绝）时 _request 会抛 CliError
        created.append(name)

    group_id: Optional[str] = None
    path = ""
    if getattr(args, "path", None):
        tree = client.get_groups()
        groups = tree.get("groups") or []
        group_id, path = resolve_folder_for_assignment(client, args, groups)
        if group_id and not args.dry_run:
            for name in names:
                client.assign_theme(name, group_id)

    if args.json:
        emit(
            args,
            {
                "base_url": client.base,
                "dry_run": bool(args.dry_run),
                "created": created,
                "already_exists": reused,
                "folder": path or None,
                "group_id": group_id,
            },
            [],
        )
    else:
        prefix = "[预演] 将" if args.dry_run else "已"
        if created:
            print(f"{prefix}新建空主题（0 篇论文）：{'、'.join(created)}")
        if reused:
            print(f"{'这些主题已存在：' if not args.dry_run else '[预演] 已存在：'}{'、'.join(reused)}")
        if path:
            print(f"{prefix}放入文件夹：{path}")

    if reused and not created and not args.ensure and not args.dry_run:
        raise CliError(f"主题已存在：{'、'.join(reused)}", EXIT_ALREADY_EXISTS)
    return EXIT_OK


def cmd_themes_unassign(client: Client, args: argparse.Namespace) -> int:
    theme_names = [name.strip() for name in args.names if name.strip()]
    if not theme_names:
        raise CliError("请至少提供一个主题名。", EXIT_USAGE)
    return _apply_assignment(client, args, theme_names, None, "")


# ──────────────────────────────────────────────
# 命令：status
# ──────────────────────────────────────────────


def cmd_status(client: Client, args: argparse.Namespace) -> int:
    tree = client.get_groups()
    groups = tree.get("groups") or []
    themes = client.list_themes()
    payload = {
        "base_url": client.base,
        "reachable": True,
        "folder_count": len(groups),
        "theme_count": len(themes),
        "ungrouped_count": len(tree.get("ungrouped") or []),
        "top_level": [g.get("name") for g in groups if not g.get("parent_id")],
    }
    if args.json:
        emit(args, payload, [])
        return EXIT_OK
    print(f"后端：{client.base}（可访问）")
    print(f"文件夹：{payload['folder_count']} 个；主题：{payload['theme_count']} 个；未分组主题：{payload['ungrouped_count']} 个")
    if payload["top_level"]:
        print("顶层文件夹：" + "、".join(str(name) for name in payload["top_level"]))
    return EXIT_OK


# ──────────────────────────────────────────────
# 参数解析
# ──────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="ZIAN-Papers 文件夹树（主题分组）命令行工具，供外部 agent 建目录 / 归位主题。",
        epilog=(
            "示例：\n"
            f'  {PROG} folders create --path "大模型/推理优化"\n'
            f'  {PROG} folders create --path "大模型" --name "多模态"\n'
            f"  {PROG} folders list --with-themes\n"
            f'  {PROG} themes create "LLM 可解释性" --path "大模型/推理优化" --create\n'
            f'  {PROG} themes assign "LLM Reasoning" --path "大模型/推理优化"\n'
            f'  {PROG} folders delete --path "旧目录" --yes\n'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="后端地址，默认取 $ZIAN_API_BASE / .env 的 APP_PORT / http://127.0.0.1:8765",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读的 JSON")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT, help="请求超时秒数（默认 20）"
    )

    # 全局参数（--base-url/--json/--timeout）不交给 argparse，而是由
    # extract_globals() 在解析前从任意位置摘出来：argparse 的子解析器会把父级
    # 已解析的同名属性覆盖回默认值，导致 `zian --json folders list` 的 --json 丢失。
    sub = parser.add_subparsers(dest="group", metavar="<对象>")

    folders = sub.add_parser("folders", help="文件夹（主题分组）操作")
    folders_sub = folders.add_subparsers(dest="command", metavar="<动作>")

    p_list = folders_sub.add_parser("list", help="列出文件夹树")
    p_list.add_argument("--flat", action="store_true", help="以「路径 / 分组ID / 主题数」平铺输出")
    p_list.add_argument("--with-themes", action="store_true", help="树中同时展开每个文件夹下的主题名")
    p_list.set_defaults(handler=cmd_folders_list, command="folders.list")

    p_create = folders_sub.add_parser(
        "create", help="创建文件夹或子文件夹（同名已存在时默认幂等成功）"
    )
    p_create.add_argument(
        "path", nargs="?", default=None, help='相对根目录的路径，如 "大模型/推理优化"（斜杠自动补齐中间层）'
    )
    p_create.add_argument("--path", dest="path_kw", default=None, help="同上（等价写法）")
    p_create.add_argument("--name", default=None, help="文件夹名（与 --path/--parent-path 组合使用）")
    p_create.add_argument("--parent-path", default=None, help="父文件夹路径，省略表示建在根目录")
    p_create.add_argument("--dry-run", action="store_true", help="只显示将要新建的层级，不实际写入")
    p_create.add_argument(
        "--ensure",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="幂等模式（默认开）；--no-ensure 时文件夹已存在会以退出码 4 报错",
    )
    p_create.set_defaults(handler=cmd_folders_create, command="folders.create")

    p_delete = folders_sub.add_parser(
        "delete", help="删除文件夹（含其子文件夹，主题移入未分组）"
    )
    p_delete.add_argument("path", nargs="?", default=None, help="要删除的文件夹路径")
    p_delete.add_argument("--path", dest="path_kw", default=None, help="同位置参数")
    p_delete.add_argument("--id", default=None, help="直接指定分组 ID（路径有歧义时使用）")
    p_delete.add_argument("--yes", action="store_true", help="确认执行删除（必填）")
    p_delete.add_argument("--dry-run", action="store_true", help="只显示删除影响范围")
    p_delete.set_defaults(handler=cmd_folders_delete, command="folders.delete")

    p_rename = folders_sub.add_parser("rename", help="重命名文件夹")
    p_rename.add_argument("path", nargs="?", default=None, help="要重命名的文件夹路径")
    p_rename.add_argument("--path", dest="path_kw", default=None, help="同位置参数")
    p_rename.add_argument("--id", default=None, help="直接指定分组 ID")
    p_rename.add_argument("--name", required=True, help="新名称")
    p_rename.add_argument("--dry-run", action="store_true", help="只预演")
    p_rename.add_argument(
        "--ensure",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="允许与同级文件夹重名（默认不允许）",
    )
    p_rename.set_defaults(handler=cmd_folders_rename, command="folders.rename")

    themes = sub.add_parser("themes", help="主题查询与归位")
    themes_sub = themes.add_subparsers(dest="command", metavar="<动作>")

    p_themes = themes_sub.add_parser("list", help="列出主题及其所在文件夹")
    group_filter = p_themes.add_mutually_exclusive_group()
    group_filter.add_argument("--ungrouped", action="store_true", help="只看未分组主题")
    group_filter.add_argument("--grouped", action="store_true", help="只看已归入文件夹的主题")
    p_themes.set_defaults(handler=cmd_themes_list, command="themes.list")

    p_themes_create = themes_sub.add_parser(
        "create", help="新建（预建）空主题：先把主题建好，之后再往里放论文"
    )
    p_themes_create.add_argument("names", nargs="+", help="一个或多个新主题名")
    p_themes_create.add_argument(
        "--path", default=None, help='创建后放入该文件夹，如 "大模型/推理优化"'
    )
    p_themes_create.add_argument(
        "--create", action="store_true", help="目标文件夹不存在时自动创建（配合 --path）"
    )
    p_themes_create.add_argument(
        "--ensure", action="store_true", help="主题已存在时视为成功（退出码 0，默认退出码 4）"
    )
    p_themes_create.add_argument("--dry-run", action="store_true", help="只预演")
    p_themes_create.set_defaults(handler=cmd_themes_create, command="themes.create")

    p_assign = themes_sub.add_parser("assign", help="把主题移入指定文件夹")
    p_assign.add_argument("names", nargs="+", help="一个或多个主题名")
    p_assign.add_argument("--path", required=True, help='目标文件夹路径，如 "大模型/推理优化"')
    p_assign.add_argument("--create", action="store_true", help="目标文件夹不存在时自动创建")
    p_assign.add_argument("--dry-run", action="store_true", help="只预演")
    p_assign.set_defaults(handler=cmd_themes_assign, command="themes.assign")

    p_unassign = themes_sub.add_parser("unassign", help="把主题移出文件夹（回到未分组）")
    p_unassign.add_argument("names", nargs="+", help="一个或多个主题名")
    p_unassign.add_argument("--dry-run", action="store_true", help="只预演")
    p_unassign.set_defaults(handler=cmd_themes_unassign, command="themes.unassign")

    p_status = sub.add_parser("status", help="检查后端连通性并汇总目录规模")
    p_status.set_defaults(handler=cmd_status, command="status")

    return parser


def extract_globals(argv: Sequence[str]) -> Tuple[Dict[str, Any], List[str]]:
    """把全局参数从 argv 中摘出来（任意位置都生效）。

    argparse 的子解析器会用默认值覆盖父解析器已解析的同名属性，所以
    `zian --json folders list` 里的 --json 会丢；这里在解析前先摘掉全局参数，
    保证 `--json` 放前放后行为一致。
    """
    globals_: Dict[str, Any] = {
        "json": False,
        "base_url": None,
        "timeout": DEFAULT_TIMEOUT,
    }
    rest: List[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--json":
            globals_["json"] = True
        elif token == "--base-url" or token == "--base":
            if index + 1 >= len(argv):
                raise CliError("--base-url 缺少参数值。", EXIT_USAGE)
            globals_["base_url"] = argv[index + 1]
            index += 1
        elif token.startswith("--base-url=") or token.startswith("--base="):
            globals_["base_url"] = token.split("=", 1)[1]
        elif token == "--timeout":
            if index + 1 >= len(argv):
                raise CliError("--timeout 缺少参数值。", EXIT_USAGE)
            globals_["timeout"] = parse_timeout(argv[index + 1])
            index += 1
        elif token.startswith("--timeout="):
            globals_["timeout"] = parse_timeout(token.split("=", 1)[1])
        else:
            rest.append(token)
        index += 1
    return globals_, rest


def parse_timeout(raw: str) -> float:
    """解析超时秒数。"""
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise CliError(f"--timeout 需要数字（秒），收到：{raw}", EXIT_USAGE) from exc
    if value <= 0:
        raise CliError("--timeout 必须大于 0。", EXIT_USAGE)
    return value


def normalize_args(args: argparse.Namespace) -> argparse.Namespace:
    """收敛全局参数与 path 参数的两种写法。"""
    if getattr(args, "path", None) is None and getattr(args, "path_kw", None) is not None:
        args.path = args.path_kw
    elif getattr(args, "path", None) is not None and getattr(args, "path_kw", None):
        raise CliError("路径请只提供一次（位置参数与 --path 二选一）。", EXIT_USAGE)
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    json_mode = False

    try:
        globals_, rest = extract_globals(raw_argv)
        json_mode = bool(globals_["json"])
        args = parser.parse_args(rest)
        if not getattr(args, "handler", None):
            parser.print_help()
            return EXIT_USAGE
        args.json = globals_["json"]
        args.base_url = globals_["base_url"]
        args.timeout = globals_["timeout"]
        args = normalize_args(args)
        client = Client(resolve_base_url(args.base_url), timeout=args.timeout)
        return int(args.handler(client, args))
    except CliError as exc:
        return fail(argparse.Namespace(json=json_mode), exc.message, exc.code)
    except KeyboardInterrupt:  # pragma: no cover
        return fail(argparse.Namespace(json=json_mode), "已中断。", EXIT_ERROR)


if __name__ == "__main__":
    raise SystemExit(main())
