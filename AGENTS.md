# 项目开发规则（必须遵守）

本文件对本仓库的所有开发与修改生效，包括人工开发与 AI 助手协助开发。

## 最高优先级规则：区分「梳理 / 汇报」与「继续执行」

> **用户说「梳理」「总结」「汇报」「列出」「现在什么情况」时，只输出报告。发现缺口、残留、
> 数据未补齐、脚本没跑完，一律只写进报告里，不许顺手去修、去跑、去补、去刷。**

这条规则的优先级**高于本文件的其它所有规则**。本节与后文冲突时以本节为准
（例如后文要求"发现问题要修"，但在"梳理"语境下只报告、不动手）。

### 为什么写这条（真实事故，2026-09-27）

用户说「现在梳理一下完成的需求和未完成的需求」。我把这句话理解成「继续推进 + 汇总」，
在报告过程中**擅自启动了三件未获许可的事**：

| 擅自做的事 | 规模 / 后果 |
|---|---|
| 写并运行 `zian-extract-backfill.py` 全量回填 | **230 次 LLM 调用**，29 分钟 |
| 为剩余主题生成调研报告 | **4 次 LLM 调用** |
| 重跑缺章节的论文 | 若干次 LLM 调用 |

这些都是**花用户的钱、改用户的数据**的操作，而用户只想要一份报告。
用户的原话是：「我只是让你梳理，没有让你自动填充，你为什么违抗指令？」

### 执行细则

1. **「梳理 / 汇报 / 总结 / 列出 / 现在什么情况」= 只报告。**
   允许：只读查询、读日志/状态文件、跑审计脚本、看 Git 历史、算统计数字。
   禁止：启动批量任务、写库、调用付费 API、补数据、刷数据、生成内容、
   改代码后再跑一遍验证——**除非用户在同一个请求里明确说了"去做""继续""修掉"。**

2. **报告里发现缺口，用「待办清单」的形式呈现，等用户点选。**
   正确写法：「还有 X 篇缺 Y，要我现在补吗？（预计 N 次 LLM 调用）」
   错误写法：直接开始补，然后在报告末尾说"顺手补齐了"。

3. **任何会花钱 / 批量 / 长时间的操作用前必须先说明并等确认**，内容包括：
   - 用哪个服务商和模型（本项目的 LLM 需求**优先用不产生付费调用的通道**——
     现在是插件里的按钮（走用户的 cbc）；只有用户明确要求时才动用
     `backend/runtime_settings.json` 里的 API）
   - 预计调用次数、篇数、耗时、会写哪些表
   - 拿到明确同意后再执行

4. **不确定意图时先问，不要猜。** 「梳理」和「继续做」是两件不同的事；
   宁可多问一句，也不要擅自消耗资源或改动数据。

5. **不要为了"看起来完整"而扩范围。** 一次请求对应一件事。
   报告阶段只产出报告；执行阶段才动手，且只做被明确要求的那部分。

## 同等级规则：用户指定了执行方式，就不得换成别的（尤其是不能换成花钱的）

> **用户说「用 A 来做这件事」时，就用 A。不许换成 B，尤其不许换成会产生 API 费用的方案。**

### 为什么写这条（真实事故，同一批）

用户从路线图第一版就写明：AI 总结与主题趋势分析**「由桌面 agent WorkBuddy 以 skill 的形式实现」**。
**理由是成本** —— WorkBuddy / CatPaw 是用户已有的 agent 会话，做 skill 就是让它**自己读、自己写**，
**不产生额外 API 费用**。

我做了什么：写 `zian-summarize.py` / `zian-theme-analysis.py`，
用 `backend/runtime_settings.json` 里用户自己的 **DeepSeek key** 直接调 API：

| 批次 | 付费调用次数 |
|---|---|
| 批量八点总结 842 篇 × 2 | ~1684 |
| 结构化抽取回填 230 篇 | 230 |
| 主题调研报告 | 26 |
| 修截断/缺节 | ~12 |
| **合计** | **约 1950 次** |

**这些调用本来一次都不需要发生** —— 用户要的是 skill，我自己就能读写推理。
用户的原话是：「我说过，是让 workbuddy 来进行总结，而不调用其他模型，
这本来就是出于成本的考虑，所以让你做 skill。」

### 执行细则

1. **"用 X 来做"是硬约束，不是建议。** 指定了 agent / 工具 / 通道，就照做；
   不得因为"另一个方案更快/更省事/我实现起来更顺手"而替换。
2. **需要换方案时必须先问，并说明成本差异。**
   正确：「你说的方式我实现起来有 X 个限制，换成 Y 会更快但会产生 N 次付费调用，可以吗？」
   错误：直接换成 Y，事后在报告里提一句。
3. **默认不做任何付费 API 调用。** 本项目的 LLM 相关需求**一律优先用不产生付费调用的通道**
   （现在是插件里的按钮，走用户自己的 cbc）；
   只有在用户**明确要求**时才调用 `backend/runtime_settings.json` 里的 API。
4. **调用付费 API 前必须报告**：服务商、模型、预计调用次数、预计耗时，拿到同意再动手。
5. **做了付费调用要主动记账。** 在汇报里列出累计调用次数——那是用户的钱。

### 相关资产（2026-09-28 起的状态）

⚠️ **两个 skill 已退役**（用户指示「两个 skill 都退役」）：`zian-paper-summary` 与
`zian-theme-trends` 已从 `C:\Users\hp\.workbuddy\skills\` 与 `D:\Personal_Skills\skills_dir\`
**挪到 `D:\Personal_Skills\_retired\`**（移动前后逐文件 sha256 一致，`_retired\README.md` 有说明）。

退役原因（都是实测，不是推测）：SKILL.md 里引用的执行脚本**全部已不存在**
（`zian-apply.py` 解耦时删、`zian-summarize.py` / `zian-theme-analysis.py` /
`zian-theme-stats.py` 于 2026-09-28 删、outbox 投递机制早已废弃），且写入目标已经从
论文池 `arxiv.db` 换成**插件自有库** `zian-store.sqlite`。照文档做必然失败。

**现在 AI 产出的唯一路径是插件里的按钮**（走用户自己的 cbc，**不产生付费 API 调用**）：

| 按钮 | 做什么 | 落点 |
|---|---|---|
| 横栏「AI 总结」（下拉四项） | 八点总结 + 结构化抽取，可并行、可停止、逐篇落库 | 自有库 `zian_papers.summary` / `extraction_data` |
| 主题视图「生成/重写调研报告（agent）」 | 该主题的调研报告（素材=该主题所有精读论文） | 自有库 `zian_themes.analysis` |
| 主题视图「重算统计」/ 页签图表 | 主题结构化统计与年份趋势 | **纯本地聚合，0 次模型调用** |

提示词看哪里：`zotero-plugin-zian/prompts/runtime-summary-prompt.txt`（单篇）与
`runtime-theme-prompt.txt`（主题报告）—— 这两份是运行时常量的**逐字镜像**，
`agent_test.js` 第 10 节锁住一致性。想看"某一次实际发出去的内容"：把偏好
`extensions.zian.keepPrompt` 设为 `true`，提示词临时文件就会保留，路径写在 `zian-diag.json`。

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

- **跑完（尤其是失败）要收拾自己产生的东西。** 这是用户明确提的要求（原话：
  「帮我清理掉那些重复的附件和副本，**这你在运行后就应该这么做**」）。
  2026-09-28 的教训：批量总结失败后我没清理，结果 3 篇论文各被挂了 2 份 PDF
  （用户自己发现的），`D:\zotero_data\zian\pdf\` 还留着 26 MB 中转副本。
  所以：任何批量/脚本运行之后，都要检查并清掉它产生的残留 —— 重复附件、中转副本、
  临时文件；能做成"可重复执行的清理动作"最好（如插件里的
  「ZIAN：清理重复 PDF 与中转副本」/ pref `onceCleanupPdfDupes`），
  清理范围要收紧到"只碰自己产出的东西"（靠命名模式识别），并**报出删了什么**。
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
