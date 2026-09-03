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
