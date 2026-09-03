# 项目开发规则（必须遵守）

本文件对本仓库的所有开发与修改生效，包括人工开发与 AI 助手协助开发。

## 核心规则：功能改动必须提交 Git

> **每完成一个功能或修复，必须立即提交到 Git，不允许让改动长期悬而未提交，也不允许把多个不同功能混在一次提交里。**

1. 完成一个功能/修复后，执行：
   ```bash
   git status                # 先看有哪些改动
   git add <本次相关的文件>   # 只暂存本次功能涉及的文件，不要 git add -A 顺手带入无关改动
   git commit -m "<提交信息>"
   ```
2. 提交信息格式：
   ```
   <type>(<范围>): <中文摘要>

   <可选：正文要点，每行一条>
   ```
   - `type`：`feat`(功能) / `fix`(修复) / `refactor`(重构) / `docs`(文档) / `style`(格式) / `test`(测试) / `chore`(杂项)
   - `范围` 示例：`前端`, `后端`, `summarize`, `themes`, `config`, `arxiv`, `deploy`
   - 例如：`feat(后端): /summarize 全文模式失败时不再降级，直接返回失败原因`
3. 一个 PR/一次工作尽量只有一个清晰主题；改动很大时可以拆成多个逻辑独立的提交。

## 提交前必须自查（禁止提交的内容）

以下内容在任何情况下都不得提交（`.gitignore` 已排除，提交前仍需确认）：

- 密钥/配置：`.env`、`*.env.local`、`backend/runtime_settings.json`（含 API Key）及其 `.tmp`
- 数据库与用户数据：`*.db*`、`backend/db/`、根目录 `db/`、`backend/cache/`（含 `pdf_text/` 全文缓存）
- 日志：`logs/`、`*.log`（含 `backend/logs/`）
- 临时文件、构建产物、`__pycache__/`、`node_modules/`

自查命令：`git status` 确认暂存列表里没有上述路径；`git diff --cached --stat` 快速浏览本次提交内容。

## 其他约定

- 新增 Python 依赖时，同步更新 `backend/requirements.txt`（例如 `pypdf>=4.0.0`）并在同一次提交里带上。
- 行为/接口/交互发生变化时，同步更新 `README.md` 与 `CHANGELOG.md`（在“变更记录”顶部追加当天条目）。
- 提交后确认工作区干净：`git status` 应只剩被忽略的文件或为空。

## 本环境注意点

- 若 git 报 `error: missing config key GIT_CONFIG_KEY_0`，说明运行环境只注入了 `GIT_CONFIG_VALUE_*` 而缺少对应的 `GIT_CONFIG_KEY_*`（CatDesk 认证头）。解决：为本次命令补上
  ```bash
  export GIT_CONFIG_KEY_0=http.extraheader
  export GIT_CONFIG_KEY_1=http.extraheader
  ```
  或清除 `GIT_CONFIG_COUNT` / `GIT_CONFIG_VALUE_0..1` 后再执行 git。
- 仓库初始提交时使用了本地占位身份（`ZIAN Developer <zian@localhost>`）；如需改成真实作者：
  ```bash
  git config user.name "你的名字"
  git config user.email "you@example.com"
  ```

## 运行环境与后端启停（必须遵守）

### 本机真实运行环境
- 后端运行在 **Anaconda 环境 `zian-papers`**（Python 3.12.13），python 路径：
  ```
  E:\syn_anaconda\envs\zian-papers\python.exe
  ```
  依赖齐全（fastapi / sqlalchemy 2.0.52 / pydantic 2.x / uvicorn 等），DB 目录为 `backend/db/`。
- 系统 PATH 上的 `python` 是沙箱自带裸 Python（`C:\Users\hp\.meituan-catpaw\runtimes\python\versions\3.12.13\python.exe`），**没有项目依赖**——禁止用它运行或测试本项目后端；一律显式使用 conda env 的 python，或 `conda run -n zian-papers python ...`。

### 后端启动命令（在 `backend/` 目录下执行）
```powershell
& 'E:\syn_anaconda\envs\zian-papers\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```
- **启动时未开启 `--reload`**：每次修改后端 Python 代码后，必须**重启进程**才生效。
- 前端静态文件（`backend/static/*.html` 等）改动只需浏览器强刷（Ctrl+F5），无需重启后端。
- 判断后端是否在跑 / 找 PID：
  ```powershell
  netstat -ano | Select-String ':8765'          # 查看监听 PID
  Get-CimInstance Win32_Process -Filter "Name='python.exe'"   # 看进程与命令行
  ```
- 判断线上进程是否已加载最新后端代码（新接口探针）：
  `POST http://127.0.0.1:8765/api/v1/extraction/paper/{任意id}/unpublish` 应返回 `200`；若为 `404/405` 说明跑的是旧代码，需要重启。

### 测试约定
- 运行后端测试（在 `backend/` 目录）：
  ```powershell
  & 'E:\syn_anaconda\envs\zian-papers\python.exe' -m pytest tests -q
  ```
- 服务层/数据库冒烟：写临时 python 脚本，`sys.path.insert(0, <backend>)` 后导入 `app.*` 直接调用（如 `get_extraction_service()`）；`db_manager.initialize()` 会执行启动迁移，属正常行为。
- 测试只允许写可清理的数据：假数据一律使用 `ZZTEST` 前缀，测完必须删除；禁止改动真实业务数据后不还原；`backend/db/*.db`、日志等一律不得提交。
