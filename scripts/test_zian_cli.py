#!/usr/bin/env python3
"""scripts/zian.py 的纯函数与参数解析单测（不需要后端在跑）。

运行：
    & 'E:\\syn_anaconda\\envs\\zian-papers\\python.exe' -m pytest scripts/test_zian_cli.py -q
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parent / "zian.py"


def load_cli():
    """按文件路径加载 CLI 模块（它不是包的一部分）。"""
    spec = importlib.util.spec_from_file_location("zian_cli", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


zian = load_cli()


# ──────────────────────────────────────────────
# 路径与名称
# ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("大模型/推理优化", ["大模型", "推理优化"]),
        ("大模型\\推理优化", ["大模型", "推理优化"]),
        ("  大模型 / 推理优化  ", ["大模型", "推理优化"]),
        ("/大模型//推理优化/", ["大模型", "推理优化"]),
        ("", []),
        (None, []),
    ],
)
def test_split_path(raw, expected):
    assert zian.split_path(raw) == expected


@pytest.mark.parametrize("bad", ["", "   ", "a/b", "a\\b", ".", "..", "x" * 201, "带\x07控制符"])
def test_validate_name_rejects(bad):
    with pytest.raises(zian.CliError):
        zian.validate_name(bad)


def test_validate_name_accepts_chinese_and_spaces():
    assert zian.validate_name("  大模型 对齐  ") == "大模型 对齐"


# ──────────────────────────────────────────────
# 目录树工具
# ──────────────────────────────────────────────


TREE = [
    {"id": "g1", "name": "根A", "parent_id": None, "theme_names": ["t1"]},
    {"id": "g2", "name": "子B", "parent_id": "g1", "theme_names": []},
    {"id": "g3", "name": "孙C", "parent_id": "g2", "theme_names": ["t2"]},
    {"id": "g4", "name": "根D", "parent_id": None, "theme_names": []},
    {"id": "g5", "name": "孤儿", "parent_id": "已删除的父", "theme_names": []},
]


def test_path_index():
    index = zian.path_index(TREE)
    assert index["根A"] == "g1"
    assert index["根A/子B/孙C"] == "g3"
    # 父分组已不存在的节点按顶层处理，不会丢
    assert index["孤儿"] == "g5"


def test_resolve_path_ok_and_missing():
    assert zian.resolve_path(TREE, "根A/子B/孙C") == "g3"
    assert zian.resolve_path(TREE, "") is None
    assert zian.resolve_path(TREE, "/") is None
    with pytest.raises(zian.CliError) as excinfo:
        zian.resolve_path(TREE, "根A/不存在的子层")
    assert "文件夹不存在" in str(excinfo.value)
    # must_exist=False 时返回 None 而不报错
    assert zian.resolve_path(TREE, "根A/不存在的子层", must_exist=False) is None


def test_descendant_ids_collects_subtree():
    assert set(zian.descendant_ids(TREE, "g1")) == {"g1", "g2", "g3"}
    assert zian.descendant_ids(TREE, "g4") == ["g4"]


def test_find_child_prefers_exact_then_unique_casefold():
    groups = [
        {"id": "g1", "name": "Agent", "parent_id": None, "theme_names": []},
        {"id": "g2", "name": "agent", "parent_id": None, "theme_names": []},
    ]
    matched, duplicate = zian.find_child(groups, None, "agent")
    assert matched["id"] == "g2" and duplicate is True

    single = [{"id": "g1", "name": "Agent", "parent_id": None, "theme_names": []}]
    matched, duplicate = zian.find_child(single, None, "agent")
    assert matched["id"] == "g1" and duplicate is False


def test_children_map_treats_missing_parent_as_root():
    kids = zian.children_map(TREE)
    names = [g["name"] for g in kids[None]]
    assert "根A" in names and "孤儿" in names


# ──────────────────────────────────────────────
# 全局参数抽取（--json 放前放后必须一致）
# ──────────────────────────────────────────────


def test_extract_globals_json_before_and_after():
    before, rest_before = zian.extract_globals(["--json", "folders", "list"])
    after, rest_after = zian.extract_globals(["folders", "list", "--json"])
    assert before["json"] is True and after["json"] is True
    assert rest_before == rest_after == ["folders", "list"]


def test_extract_globals_base_url_and_timeout():
    parsed, rest = zian.extract_globals(
        ["folders", "list", "--base-url", "http://10.0.0.5:8765", "--timeout", "5"]
    )
    assert parsed["base_url"] == "http://10.0.0.5:8765"
    assert parsed["timeout"] == 5.0
    assert rest == ["folders", "list"]

    parsed, rest = zian.extract_globals(["status", "--base-url=http://x:1", "--timeout=2.5"])
    assert parsed["base_url"] == "http://x:1" and parsed["timeout"] == 2.5
    assert rest == ["status"]


def test_extract_globals_keeps_positional_and_flags():
    parsed, rest = zian.extract_globals(
        ["folders", "create", "ZZTEST/子目录", "--dry-run", "--json"]
    )
    assert parsed["json"] is True
    assert rest == ["folders", "create", "ZZTEST/子目录", "--dry-run"]


@pytest.mark.parametrize(
    "argv",
    [
        ["status", "--timeout", "abc"],
        ["status", "--timeout"],
        ["status", "--base-url"],
    ],
)
def test_extract_globals_usage_errors(argv):
    with pytest.raises(zian.CliError) as excinfo:
        zian.extract_globals(argv)
    assert excinfo.value.code == zian.EXIT_USAGE


# ──────────────────────────────────────────────
# 参数解析与 path 写法收敛
# ──────────────────────────────────────────────


def test_parser_positional_and_flag_path_are_equivalent():
    parser = zian.build_parser()
    positional = zian.normalize_args(parser.parse_args(["folders", "create", "A/B"]))
    flagged = zian.normalize_args(parser.parse_args(["folders", "create", "--path", "A/B"]))
    assert positional.path == flagged.path == "A/B"
    assert positional.ensure is True


def test_parser_rejects_path_given_twice():
    parser = zian.build_parser()
    args = parser.parse_args(["folders", "create", "A/B", "--path", "C/D"])
    with pytest.raises(zian.CliError):
        zian.normalize_args(args)


def test_parser_requires_yes_for_delete():
    parser = zian.build_parser()
    args = zian.normalize_args(parser.parse_args(["folders", "delete", "A"]))
    assert args.yes is False


def test_parser_handlers_registered():
    parser = zian.build_parser()
    for argv in (
        ["folders", "list"],
        ["folders", "create", "A"],
        ["folders", "delete", "A"],
        ["folders", "rename", "A", "--name", "B"],
        ["themes", "list"],
        ["themes", "assign", "t", "--path", "A"],
        ["themes", "unassign", "t"],
        ["status"],
    ):
        assert getattr(parser.parse_args(argv), "handler", None) is not None, argv


def test_no_subcommand_returns_usage_code(capsys):
    assert zian.main([]) == zian.EXIT_USAGE


def test_env_port_parsing(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nAPP_PORT=9123\nOTHER=1\n", encoding="utf-8")
    assert zian.read_env_port(env_file) == 9123

    env_file.write_text("APP_PORT=abc\n", encoding="utf-8")
    assert zian.read_env_port(env_file) is None

    assert zian.read_env_port(tmp_path / "missing.env") is None


def test_automatic_port_detection_checks_application(monkeypatch):
    cli = load_cli()
    for name in ("ZIAN_API_BASE", "ZIAN_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    urls = ["http://127.0.0.1:8765", "http://127.0.0.1:8000"]
    monkeypatch.setattr(cli, "candidate_base_urls", lambda: urls)
    monkeypatch.setattr(cli, "can_connect", lambda *args: True)

    def groups(self):
        if self.base == urls[0]:
            raise cli.CliError("HTTP 404")
        return {"groups": []}

    monkeypatch.setattr(cli.Client, "get_groups", groups)
    assert cli.resolve_base_url(None) == urls[1]
    monkeypatch.setattr(cli.Client, "get_groups", lambda self: {"other": True})
    with pytest.raises(cli.CliError):
        cli.resolve_base_url(None)
    assert cli.resolve_base_url(urls[0]) == urls[0]
