# ZIAN Papers v2.0.0 - 学术论文动态分析平台

![ZIAN Papers 仪表盘中的论文主题分布与月度趋势（示例数据）](docs/images/interface.png)

图中使用演示数据，展示论文主题分布和月度发表趋势。

一个工程化、专业化的学术论文动态分析平台，支持实时数据采集、主题管理、论文检索和数据可视化。

## 🚀 重构亮点

### 架构升级
- **FastAPI**: 现代化异步 Web 框架，自动生成 OpenAPI 文档
- **SQLAlchemy 2.0**: 类型安全的 ORM，支持异步操作
- **Pydantic v2**: 强大的数据验证和序列化
- **分层架构**: 清晰的分层（API → Service → Repository → Model）

### 工程化改进
- **类型安全**: 全代码类型注解，静态类型检查
- **统一错误处理**: 自定义异常体系，标准化错误响应
- **结构化日志**: Loguru 日志系统，支持日志轮转和分级
- **配置管理**: Pydantic Settings，环境变量支持
- **代码质量**: Black 格式化，isort 导入排序，Flake8 检查

### 健壮性提升
- **连接池管理**: 数据库连接池，自动回收
- **重试机制**: 外部 API 调用自动重试
- **健康检查**: 应用健康状态端点
- **任务调度**: APScheduler 定时任务

## 📁 项目结构

```
zian_papers/
├── backend/                    # 后端代码
│   ├── app/
│   │   ├── api/               # API 路由层
│   │   │   └── v1/
│   │   │       ├── papers.py          # 论文接口
│   │   │       ├── themes.py          # 主题接口
│   │   │       ├── arxiv.py           # ArXiv 搜索/爬取
│   │   │       ├── extraction.py      # 提取接口（现象/方案 CRUD）
│   │   │       ├── custom_libraries.py # 自定义论文库管理
│   │   │       ├── library_db.py       # 论文库数据库文件导入（上传/校验/覆盖）
│   │   │       ├── settings.py        # 系统配置（API档案/向量检索）
│   │   │       └── daily_briefing.py  # AI 每日情报
│   │   ├── core/              # 核心组件
│   │   │   ├── database.py        # 数据库管理
│   │   │   ├── security.py        # 安全相关
│   │   │   └── utils.py           # 工具函数
│   │   ├── models/            # Pydantic 模型
│   │   │   ├── paper.py
│   │   │   ├── theme.py
│   │   │   ├── extraction.py
│   │   │   ├── library.py          # 自定义库模型
│   │   │   └── settings.py         # 配置模型
│   │   ├── services/          # 业务逻辑层
│   │   │   ├── paper_service.py
│   │   │   ├── arxiv_service.py
│   │   │   ├── arxiv_crawler_service.py  # 批量爬虫
│   │   │   ├── theme_service.py
│   │   │   ├── extraction_service.py     # 提取服务
│   │   │   ├── library_service.py        # 自定义库服务
│   │   │   ├── library_db_service.py     # 论文库 .db 导入（严格格式检查 + 备份替换）
│   │   │   ├── settings_service.py       # 配置服务
│   │   │   ├── vector_search_service.py  # 向量检索服务
│   │   │   ├── llm_usage_service.py      # LLM 用量统计
│   │   │   └── background_task_service.py # 后台任务管理
│   │   ├── config.py          # 配置管理
│   │   ├── exceptions.py      # 异常定义
│   │   ├── logging_config.py  # 日志配置
│   │   └── main.py            # 应用入口
│   ├── static/               # 前端页面（HTML/JS/CSS）
│   │   ├── api-client.js     # 统一 API 请求封装
│   │   ├── conferences.html   # 会议页面
│   │   ├── themes.html        # 主题管理
│   │   ├── theme_detail.html  # 主题详情
│   │   ├── phenomena.html     # 现象管理
│   │   ├── solutions.html     # 方案管理
│   │   ├── index.html         # 仪表盘
│   │   ├── config.html        # 系统配置
│   │   └── search.html        # 论文检索
│   ├── db/                   # SQLite 数据库文件
│   │   ├── <会议名>.db        # 预设会议库：arxiv/iclr/neurips/icml/aaai/cvpr/iccv/eccv/colm/acl
│   │   ├── custom_libraries/  # 自定义库独立 DB
│   │   └── backups/           # 页面导入数据库时的原文件备份（按库保留最近 10 份）
│   ├── tests/                 # 测试代码
│   ├── requirements.txt
│   ├── pyproject.toml         # 项目配置
│   └── Dockerfile
├── scripts/                   # 执行脚本
│   ├── test_batch_summarize.py      # 批量总结并发逻辑试跑（Python）
│   ├── run_batch_summarize_test.sh  # 试跑后台执行入口（nohup + 日志）
│   ├── test_system_config.sh        # 系统配置按钮逐项测试（Item 26）
│   ├── test_db_schema.sh            # 数据库结构确认测试（Item 25）
│   └── test_custom_lib_edit.sh      # 自定义库编辑功能测试（Item 24）
├── logs/                      # 运行日志
├── docker-compose.yml
└── README.md
```

## 🛠️ 快速开始

### 环境要求
- Python 3.10+
- SQLite 3

### 安装依赖

```bash
cd backend
pip install -r requirements.txt
```

### 配置环境变量

从根目录的模板创建 `.env` 文件，并根据部署位置填写配置：

```bash
cp .env.example .env
```

最小配置示例：

```env
APP_DEBUG=false
APP_LOG_LEVEL=INFO
APP_PORT=8000

# 迁移或生产部署建议使用代码目录之外的持久化数据目录
# ZIAN_DB_DIR=/srv/zian-papers-data/db
# ZIAN_RUNTIME_SETTINGS_PATH=/srv/zian-papers-data/runtime/runtime_settings.json

# AI 总结功能至少需要在此配置默认 LLM/Dify，或在系统配置页创建 API 档案
LLM_PROVIDER=custom
LLM_API_KEY=
LLM_BASE_URL=
LLM_MODEL_NAME=
```

完整变量说明、Windows 路径示例和敏感信息处理规则见 `.env.example` 与 [系统技术架构与迁移部署手册](docs/系统技术架构与迁移部署手册.md)。

### 启动服务

```bash
# 开发模式
python -m app.main

# 或使用 uvicorn
uvicorn app.main:app --reload --port 8000
```

访问 http://localhost:8000/api/docs 查看 API 文档。

### 新建论文库（自动加载到前端）

论文库统一存放在 `backend/db/`。后端启动时会自动扫描其中的 `.db` 文件；只要数据库包含 `papers` 表，便会自动注册。会议页面会通过 API 自动显示论文库按钮与可用年份，因此无需再修改后端配置或前端代码。

创建一个空论文库：

```bash
cd backend
./scripts/ops/create_paper_library.sh emnlp_2026
```

该命令会后台创建 `backend/db/emnlp_2026.db`，日志保存在 `backend/logs/`。创建后重启后端，随后访问 `http://localhost:8000/conferences.html` 即可加载该库。

导入已有 SQLite 数据库时，将文件放入 `backend/db/`，再校验：

```bash
cd backend
python3 scripts/ops/create_paper_library.py --validate db/emnlp_2026.db
```

每个论文库至少需要 `papers` 表与以下字段：`id`（库内唯一）和 `title`（非空）。建议同时包含 `authors`、`abstract`、`pdf_url`、`year`、`summary`、`theme`、`published_date`、`conference`、`keywords`。其中 `year` 为非空整数时，前端会自动生成年份筛选。

可用以下接口确认后端是否已发现该数据库：

```text
GET http://localhost:8000/api/v1/papers/libraries
GET http://localhost:8000/api/v1/papers/search?conference=emnlp_2026&page=1&size=9
```

项目已提供项目级 Skill：`.catpaw/skills/zian-paper-library/SKILL.md`。当需要创建、导入、校验或排查论文库时，使用该 Skill 可完成从数据库创建到前端加载验证的全流程。

### 在页面上直接导入数据库文件（推荐）

会议论文集页选中任一会议（或自定义论文库）后，点击「📥 导入数据库」，选择本地 `.db` 文件即可导入。
弹窗会先显示该库的**数据库文件绝对路径**、当前论文数与备份目录，导入分两步：

1. **格式检查（严格）**：文件必须是合法 SQLite（文件头 `SQLite format 3`）、必须包含 `papers` 表，
   且表结构必须与系统要求的 35 个列完全一致（列名、类型亲和性、`id` 主键、`title NOT NULL`），
   `id` / `title` 不允许存在空值，并通过 `PRAGMA quick_check` 完整性检查。
   额外列、缺少 `papers_fts` 索引、空库等只会作为警告列出；缺列或类型不符一律判为不合格。
2. **导入**：只有检查全部通过才会执行覆盖替换——先备份原文件到 `backend/db/backups/`
   （按库保留最近 10 份），清理旧 `-wal` / `-shm` 边车文件，原子替换目标 `.db`，
   随后重建数据库引擎并补齐索引与全文索引，最后刷新页面数据。

检查不通过时**不会改动任何文件**，弹窗内会逐条列出错误码与原因（例如 `NOT_SQLITE_FILE`、
`MISSING_PAPERS_TABLE`、`MISSING_COLUMNS`、`COLUMN_TYPE_MISMATCH`、`EMPTY_TITLE_ROWS`），
点「🔍 仅校验格式」可只做检查、不导入。

> `arxiv` 库同时承载系统全局知识库（实验现象 / 问题解决方案 / 主题分析）。
> 导入 arxiv 时若文件缺少 `general_phenomena`、`problem_solutions`、`theme_analysis` 三张表，
> 会被直接拒绝（`ARXIV_GLOBAL_TABLES_MISSING`），以免全局知识页被清空。

各库数据库文件的保存位置：

| 库类型 | 数据库文件位置 |
| --- | --- |
| 预设会议库（ICLR / NeurIPS / ICML / AAAI / CVPR / ICCV / ECCV / COLM / ACL / arXiv） | `backend/db/<会议小写名>.db` |
| 自定义论文库（页面上带 📚 的标签） | `backend/db/custom_libraries/<lib_id>.db` |
| 导入时的原文件备份 | `backend/db/backups/<lib_id>.<时间戳>.db` |

以上路径可通过环境变量迁移：`ZIAN_DB_DIR` 整体重定向数据库目录；
`DB_ARXIV_PATH`、`DB_ICLR_PATH` 等按库覆盖（两者不可同时使用）。
页面弹窗中显示的即为该库当前生效的绝对路径，可直接用于核对。

## 🐳 Docker 部署

```bash
# 首次部署：创建环境文件和持久化目录
cp .env.example .env
mkdir -p db logs cache runtime

# 构建并启动
docker compose up -d --build

# 查看日志
docker compose logs -f backend

# 健康检查
curl http://localhost:8000/api/health

# 停止服务（不会删除 db/runtime/cache/logs）
docker compose down
```

Compose 会持久化论文库（`db/`）、页面保存的 API 档案和提示词（`runtime/`）、缓存及日志。跨 macOS、Linux、Windows 的部署、数据库迁移、备份恢复和验收步骤见 [系统技术架构与迁移部署手册](docs/系统技术架构与迁移部署手册.md)。

## 🤖 论文总结、结构化提取与 AI 对话

论文详情弹窗将“AI 总结、提取结果、AI 对话”作为一体化工作流：

1. 在总结设置中选择 API 档案及模型后生成或重新生成总结；已选择档案但未指定模型时，可使用该档案对应 Provider 的默认模型。**总结默认基于 PDF 全文**：后端会先下载论文 PDF（arXiv 摘要页链接自动转为 PDF 直链）并抽取全文文本后再调用 LLM，抽取文本按 URL 缓存于 `backend/cache/pdf_text/`；可在总结设置的「总结依据」中切换为“仅标题 + 摘要”（对应请求字段 `use_full_text`）。**不做静默降级**：选择全文模式时若论文无 PDF 链接、下载失败或解析失败（扫描版等），接口直接返回总结失败（`success=false`，`code=PDF_NOT_AVAILABLE` / `PDF_FETCH_FAILED`），原因会写入该论文“总结失败”的详情中，本次不会调用 LLM、后端也不会改动已有总结；想要摘要总结请显式切换为“仅标题 + 摘要”。会议论文集页与主题详情页在总结失败后会把“❌ 总结失败 + 原因”以 `[SUMMARY_FAILED]` 标记持久化到该论文的总结字段（强制重新总结失败时标记会覆盖旧总结、旧的自动提取结果一并清除），保证刷新页面或重新打开详情后失败状态与原因仍然可见、可重试。
2. **生成长度**：总结设置的「最大 Token」默认 16384、可调范围 128–131072。若发现总结在结尾处被截断（如某章节点到一半就没有了），说明生成已触达输出上限，请调大该值后重新总结；若所选模型/API 的输出上限低于请求值会被接口拒绝，请按模型文档下调该值。自定义/Anthropic Provider 的 HTTP 超时已放宽到 300 秒，长文生成不易再“读取超时”。
3. **实际重新生成**总结成功后，系统会立即使用同一份模型配置执行结构化提取，保存元数据、核心问题、实验现象和“问题—解决手段”；随后尝试同步发布到全局知识库。提取字段写回与全局发布不是原子事务：本地提取已完成时，全局同步仍可能因目标库或连接异常而失败。
4. 未传 `force=true` 且已有有效总结时，接口直接返回缓存总结，不调用模型、不自动提取、也不写入用量记录；要补齐历史提取，应使用“重新生成”或“重新提取”。提取的持久化状态为 `pending / completed / failed`；页面请求期间显示的“提取中”是临时 UI 状态。**失败不留旧内容**：重新总结/提取失败（含自动提取失败、手动“重新提取并同步”失败）都会把旧的自动提取结果立即清空并记录失败原因（手动编辑内容保留），卡片与详情只显示失败状态，不会残留旧内容误导阅读；同时会**同步撤销该论文此前发布到全局“实验现象 / 问题—解决方案”页的自动条目**（手动条目保留），确保被覆写/清掉的旧内容不会停留在其它页面上；重试成功后再重新生成与发布。
5. 手动重新提取、论文 AI 对话与对话融合总结的模型选择优先级为：本次请求显式传入的 API 档案/模型 → 论文最近一次成功总结保存的档案/模型；两者均不存在时返回配置错误，绝不静默回退至环境变量默认模型。
6. 在“AI 对话”标签页可围绕标题、摘要、总结及本轮会话追问；对话可将最近一轮回答融合到总结并直接保存。对话历史仅保存在浏览器当前会话，切换论文后会重置。

批量总结支持以下入口（会议论文集页与主题详情页交互一致）：
- **🤖 一键总结**：仅处理未总结或总结失败的论文（不覆盖已成功的总结），使用 Worker 池并发（默认 10，可在总结设置调整）。
- **📋 批量重新总结**：位于“一键总结”旁。点击后进入选择模式（论文卡片出现勾选框，按钮变为「✖ 取消」），可逐张勾选或点「☑️ 全选」（会议论文集页支持跨页全选全部论文），再点「🔄 重新总结选中」强制覆盖已有总结；执行完或点「✖ 取消」都会立即恢复点击前的状态（纯前端重绘，无页面刷新闪烁）。

> 会议论文集页与主题详情页的批量总结共用同一执行引擎 `backend/static/batch-summarize.js`（并发 Worker 池、进度条、取消、force 语义、失败标记），两页的“批量并发数”设置也共用同一记忆键，功能保持一致且只需维护一份核心逻辑。

系统配置页的 LLM 用量面板会按调用场景展示聚合数据与当日/近期记录，覆盖“论文总结”“总结后自动提取”“手动重新提取”“论文 AI 对话”和“AI 对话融合总结”等场景。面板显示当日调用/失败/Token、累计请求/Token、业务快照缓存指标、场景汇总、近期调用及模型汇总；Provider 未返回 Token 时可能采用估算值。业务快照缓存与 Provider 的 Token 缓存是不同概念，因此该面板用于运行观测与排障，不作为财务或审计级成本账本。

## 📊 API 概览

### 论文接口
- `GET /api/v1/papers/search` - 搜索论文
- `GET /api/v1/papers/{id}` - 获取论文详情
- `PUT /api/v1/papers/{id}` - 更新论文
- `GET /api/v1/papers/stats/overview` - 获取统计信息

### 主题接口
- `GET /api/v1/themes` - 获取所有主题
- `POST /api/v1/themes` - 新建（预建）空主题：请求体 `{"name": "...", "keywords": [...]}`
- `GET /api/v1/themes/{name}/papers` - 获取主题论文
- `GET /api/v1/themes/{name}/stats` - 获取主题统计
- 主题分组（文件夹）接口：`GET/POST /api/v1/themes/groups`、`PUT/DELETE /api/v1/themes/groups/{id}`、`PUT /api/v1/themes/{theme}/group`。创建分组请求体支持可选 `parent_id` 用于在文件夹下创建子文件夹（无限层级），`GET /groups` 返回含 `parent_id` 的扁平分组列表，由前端递归渲染。
  - 同一棵分组树也被**主题详情页的「🔄 更改主题」弹窗**复用：该弹窗按文件夹分层展示全部主题（可展开/收起、带主题数与论文数徽标、支持按主题名或文件夹名搜索），默认展开并高亮该论文当前主题所在的文件夹、并给当前主题打「当前」标记；**选择范围仍是全部主题**，可跨文件夹勾选，不限制在某个文件夹内。分组接口不可用时自动退化为扁平列表，保证换主题功能不受影响。
- `PUT /api/v1/papers/{id}/theme` - 更新论文主题（覆盖式：请求体 `theme` 即该论文的全部主题，多个用 `|` 拼接，空串表示无主题）
  - **主题默认由论文承载**：主题列表由论文的 `theme` 字段推导（`theme_service.get_all_themes()`），因此"没有任何论文的主题"默认不存在。若需要**先建好空主题、之后再往里放论文**，用 `POST /api/v1/themes` 预建：它会登记进 `backend/db/custom_libraries/theme_registry.json`，登记后立刻出现在主题列表、文件夹树与「更改主题」弹窗里（`paper_count=0`），也可以用 `PUT /api/v1/themes/{name}/group` 先放进文件夹；删除该主题时会同时清理登记项与文件夹归属。
  - 「主题管理」页左侧目录的 **＋ 主题 / ＋ 文件夹** 两个入口、以及文件夹右键菜单的「🏷️ 在此新建主题（空主题）」对应上述预建能力；空主题卡片会显示"空主题 · 还没有论文"提示。
  - 主题详情页的每张论文卡片上都有内联主题控件：`☑ 本主题` 勾选框（取消勾选 = 把当前主题从该论文的 `theme` 中移除、其他主题保留，论文随即从本页消失并弹出可「撤销」的提示）与 `🔄 主题` 按钮（直接打开上面的文件夹树弹窗做完整多主题编辑，无需先进总结/详情弹窗）。接口失败时勾选自动恢复、卡片保留。
  - 「更改主题」弹窗里的**新增自定义主题**输入框是新建主题的唯一入口：输入名字后按回车（或直接点「确认更改」，未回车的输入同样生效）即写入该论文，保存后新主题立刻出现在主题列表与主题管理页的「未分组」中，可再拖进文件夹；主题名不允许包含分隔符 `|`。
- 同一批能力已封装为命令行工具（外部 agent 推送论文时建目录用）：见 [主题界面文件夹树的命令行工具](#主题界面文件夹树的命令行工具供外部-agent-建目录)。

### ArXiv 接口
- `POST /api/v1/arxiv/search` - 搜索 ArXiv（预览，不保存）
- `POST /api/v1/arxiv/import` - 导入搜索结果
- `GET /api/v1/arxiv/search/simple` - 简化版搜索（GET）
- `POST /api/v1/arxiv/crawl` - 启动批量爬取
- `GET /api/v1/arxiv/tasks/{id}` - 获取任务状态
- `GET /api/v1/arxiv/tasks` - 获取所有任务
- **连接故障排查**：请确保 `ARXIV_BASE_URL` 为 `https://export.arxiv.org/api/query`（不要用明文 http，部分网络会直接重置该连接）。后端已内置按序重试候选地址（配置地址 → 同地址 https 变体 → https://export.arxiv.org → https://arxiv.org）。若 https 直连仍被重置（日志出现 `WinError 10054`），说明网络屏蔽了 arXiv：请在 `.env` 中开启代理配置 `ARXIV_PROXY=http://127.0.0.1:7890`（改为你的代理软件本地端口）后重启后端。

### 自定义论文库接口
- `GET /api/v1/custom-libraries` - 列出所有自定义库
- `POST /api/v1/custom-libraries` - 创建自定义库
- `PUT /api/v1/custom-libraries/{id}` - 更新库名/描述
- `DELETE /api/v1/custom-libraries/{id}` - 删除自定义库
- `GET /api/v1/custom-libraries/{id}/papers` - 获取库内论文
- `POST /api/v1/custom-libraries/{id}/papers` - 向库中添加论文
- `PUT /api/v1/custom-libraries/{id}/papers/{paper_id}` - 编辑库内论文

### 论文库数据库文件导入接口
- `GET /api/v1/library-db/{lib_id}/info` - 目标库信息（数据库文件绝对路径、当前论文数、备份目录、必需列清单）
- `POST /api/v1/library-db/{lib_id}/validate` - 只做严格格式检查（不落任何数据），返回 errors/warnings/stats
- `POST /api/v1/library-db/{lib_id}/import` - 校验全部通过才覆盖导入该库的 `.db`，原文件自动备份

`lib_id` 为会议小写名（如 `iclr`、`arxiv`）或自定义库 id；两者都不匹配时返回 404，含非法字符时返回 400。
`validate` / `import` 均以 `multipart/form-data` 上传字段 `file`；校验不通过时返回 `success=false`，
`data.errors` 中逐条给出 `code` 与中文原因说明，前端据此渲染错误提示。

### 论文总结与对话接口
- `POST /api/v1/papers/{paper_id}/summarize?conference={库}` - 生成或重新生成总结；成功后自动结构化提取并返回提取状态/结果
- `POST /api/v1/papers/{paper_id}/chat?conference={库}` - 围绕论文进行 AI 对话（前端携带本轮会话历史）
- `POST /api/v1/papers/{paper_id}/summary/refine?conference={库}` - 将 AI 对话内容融合并保存到论文总结

### 提取接口（现象/方案 CRUD）
- `POST /api/v1/extraction/extract-paper` - 手动重新提取；请求传入的模型配置优先，其次复用论文已保存的总结模型配置
- `GET /api/v1/extraction/{paper_id}` - 获取提取结果
- `PUT /api/v1/extraction/{paper_id}/phenomena` - 更新现象
- `PUT /api/v1/extraction/{paper_id}/solutions` - 更新方案
- `POST /api/v1/extraction/{paper_id}/phenomena/merge` - 合并现象
- `POST /api/v1/extraction/{paper_id}/solutions/merge` - 合并方案
- `GET /api/v1/extraction/{paper_id}/draft` - 获取手动编辑草稿
- `PUT /api/v1/extraction/{paper_id}/draft` - 保存手动编辑草稿
- `POST /api/v1/extraction/{paper_id}/publish` - 发布手动编辑内容

### 论文智能处理 API 契约

以下三个接口均要求 query 参数 `conference` 指明论文库。业务错误使用 HTTP 200 的 `success=false` 响应，并通过 `code` 说明原因；调用方应同时检查 HTTP 状态和响应体中的 `success`。

| 接口 | 关键请求字段与优先级 | 成功响应要点 | 常见业务码/边界 |
|---|---|---|---|
| `POST /papers/{id}/summarize` | `api_profile_id`、`model_name`、`system_prompt`、`temperature`、`max_tokens`、`force`、`use_full_text`（默认 `true`，先下载 PDF 并基于全文总结；`false` 仅用标题+摘要）；`force=false` 为默认 | 实际生成时返回总结及可选 `extraction`，并附 `content_source`（`full_text`）；缓存命中仅返回 `summary` 和 `cached=true`。全文模式下 PDF 缺失/下载/解析失败**不降级**：返回 `success=false`（`PDF_NOT_AVAILABLE`/`PDF_FETCH_FAILED`）并附原因，不调用 LLM、不覆盖已有总结 | 缓存命中不触发提取；`INVALID_API_PROFILE`、`PDF_NOT_AVAILABLE`、`PDF_FETCH_FAILED`、`SUMMARY_FAILED` |
| `POST /extraction/extract-paper` | `paper_id`、`conference`、`title`、`summary`、`pdf_url`；可选 `api_profile_id`、`model_name` 覆盖论文已保存配置 | 返回提取状态及结构化字段；成功后尝试发布全局知识库 | `PAPER_NOT_FOUND`、`SUMMARY_MODEL_NOT_FOUND`、`INVALID_API_PROFILE`、`EXTRACTION_FAILED` |
| `POST /papers/{id}/chat`、`POST /papers/{id}/summary/refine` | 对话/融合请求可传 `api_profile_id`、`model_name`；缺省时读取论文已保存配置 | 分别返回回复或已保存的总结 | `SUMMARY_MODEL_NOT_FOUND`、`INVALID_API_PROFILE`、`CHAT_FAILED`、`REFINE_FAILED` |

### 系统配置接口
- `GET /api/v1/settings/api-profiles` - 列出 API 配置档案
- `POST /api/v1/settings/api-profiles` - 创建 API 配置档案
- `GET /api/v1/settings/vector-search-profiles` - 列出向量检索配置
- `GET /api/v1/settings/llm-usage` - LLM 用量统计
- `GET /api/v1/settings/background-tasks` - 后台任务列表
- `GET /api/v1/settings/user-preferences` - 用户偏好设置

### AI 每日情报接口
- `GET /api/v1/daily-briefing` - 获取日报数据（含热点、论文精选、开源动态、入选依据和栏目健康状态）
- `GET /api/v1/daily-briefing/dates` - 获取已生成日报快照的日期列表
- `GET /api/v1/daily-briefing?refresh=true` - 强制重新从公开来源生成当天日报
- `GET /api/v1/daily-briefing?date=YYYY-MM-DD` - 查看指定日期的历史日报

## 🤖 批量总结试跑

验证一键总结并发逻辑是否正常（需先启动后端服务）：

```bash
# 前台运行（2 篇论文，并发数 2）
python3 scripts/test_batch_summarize.py --concurrency 2 --size 2

# 后台运行（5 篇论文，并发数 5，强制重新总结）
bash scripts/run_batch_summarize_test.sh 5 5 arxiv --force

# 查看日志
tail -f logs/batch_summarize_nohup_*.log
```

日志文件保存在 `logs/` 目录下，文件名包含时间戳。

## 🧪 系统配置测试

验证系统配置页面所有按钮对应的 API 端点是否正常工作（17 个用例，覆盖 4 个标签页）：

```bash
# 后台运行测试
bash scripts/test_system_config.sh

# 查看日志
tail -f logs/test_system_config_*.log
```

测试覆盖：
- **Tab 1 数据采集**：爬虫定时设置/验证、数据源状态刷新、后台任务列表、日报定时、检测定时
- **Tab 2 API 配置**：创建 API 档案、Provider 列表、LLM 用量统计、提示词保存/恢复
- **Tab 3 系统监控**：系统状态(CPU/内存)、日志列表、日志级别过滤、CSS 语法
- **Tab 4 用户设置**：保存/读取用户偏好并验证持久化

## 🔧 开发指南

### 代码格式化

```bash
# 格式化代码
black app/
isort app/

# 类型检查
mypy app/

# 代码检查
flake8 app/
```

#### 主题界面文件夹树的命令行工具（供外部 agent 建目录）

主题界面里的文件夹（主题分组）除手工点击外，还可用命令行操作，方便**外部 agent 推送论文时顺手把目录建好**：

```bash
# Windows（任意工作目录）
scripts\zian.cmd folders create --path "大模型/推理优化"     # 父/子/孙自动补齐中间层
scripts\zian.cmd folders create --path "大模型" --name "多模态"  # 在已有文件夹下建子文件夹
scripts\zian.cmd folders list --with-themes                  # 看目录树（含每个文件夹下的主题）
scripts\zian.cmd themes create "LLM 可解释性"                 # 新建空主题（0 篇论文），之后再放论文
scripts\zian.cmd themes create "LLM 可解释性" --path "大模型/推理优化" --create  # 建主题同时放进（必要时新建的）文件夹
scripts\zian.cmd themes assign "LLM Reasoning" --path "大模型/推理优化"
scripts\zian.cmd folders delete --path "旧目录" --dry-run     # 预演影响范围
scripts\zian.cmd folders delete --path "旧目录" --yes         # 真正删除

# 非 Windows 或已激活 conda 环境时
python scripts/zian.py folders create --path "大模型/推理优化"
```

要点：

- **纯 HTTP 客户端**：直接调 `GET/POST /api/v1/themes/groups` 等接口，与前端文件夹操作共用同一服务层，
  建完刷新页面即可看到；不再使用时前端无需重启后端。
- **只用标准库**：任何 Python 3.8+ 均可运行，不依赖 conda 环境里的三方包（`scripts/zian.cmd` 会依次尝试
  `ZIAN_PYTHON` → conda 环境 `zian-papers` → `python` → `py -3`）。
- **幂等**：同名文件夹已存在时默认返回成功（`already_exists: true`）而非报错，便于 agent 重复推送；
  需要「已存在即失败」时加 `--no-ensure`（退出码 4）。`themes create` 对已存在的主题默认返回退出码 4，
  加 `--ensure` 视为成功。
- **主题与文件夹都支持"先建好再放论文"**：`themes create` 建的是**空主题**（0 篇论文），
  它同样会被登记为正式主题，可先用 `folders create` + `themes create` 把主题目录搭好，
  推送论文时再用 `themes assign` 归位；`themes assign` 对不存在的主题名会直接报错并提示改用 `themes create`
  （避免拼错的名字被写进分组文件变成永不显示的"幽灵主题名"）。
- **后端地址**：默认自动探测 `http://127.0.0.1:8765`（启动命令端口）与 `.env` 的 `APP_PORT` 中实际可连通者，
  也可用 `--base-url` 或环境变量 `ZIAN_API_BASE` 指定（跨机器调用时指向部署机地址）。
- **机器可读输出**：任意子命令加 `--json`（放前放后都行）返回 `{ok, command, ...}`，便于 agent 解析。
- **退出码**：`0` 成功、`1` 业务/接口错误、`2` 参数用法错误、`3` 连不上后端、`4` 已存在且指定了 `--no-ensure`。
- 写操作也会影响真实目录树，删除文件夹会让组内主题回到「未分组」（主题与论文本身不会被删除）。

### 运行测试

```bash
# 快速运行全部测试
cd backend && pytest tests/ -v --tb=short

# 带覆盖率报告
cd backend && pytest tests/ -v --cov=app --cov-report=term-missing --cov-report=html:htmlcov

# 使用脚本运行（后台执行 + 日志保存）
bash scripts/run_system_tests.sh

# 查看测试日志
tail -f logs/system_test_*.log

# 查看 HTML 覆盖率报告
open backend/htmlcov/index.html
```

#### 测试覆盖范围（234 个测试用例）

| 模块 | 测试文件 | 用例数 | 说明 |
|------|---------|--------|------|
| 配置管理 | `test_config.py` | 20 | AppConfig/DatabaseConfig/ArxivConfig/SchedulerConfig 验证 |
| 数据库 | `test_database.py` | 18 | 多引擎管理、FTS5索引、会话管理、CRUD |
| 异常处理 | `test_exceptions.py` | 20 | 自定义异常类、错误码、HTTP状态码、异常处理器 |
| 主题标签 | `test_theme_tags.py` | 24 | 多主题分隔符编解码、SQL辅助函数 |
| 论文服务 | `test_paper_service.py` | 20 | 搜索(RRF/FTS5)、CRUD、统计、主题检索 |
| 自定义库服务 | `test_library_service.py` | 20 | 库CRUD、引擎管理、论文管理 |
| 库文件导入 | `test_library_db_import.py` | 30 | 库路径解析与遍历防护、严格格式检查各失败场景、备份覆盖导入、HTTP 端点 |
| API 健康检查 | `test_api_health.py` | 11 | 健康检查、CORS、Gzip、异常处理 |
| 论文 API | `test_api_papers.py` | 18 | 搜索/详情/更新/统计 HTTP 集成 |
| 自定义库 API | `test_api_libraries.py` | 13 | 库管理/论文管理 HTTP 集成 |
| 主题 API | `test_api_themes.py` | 7 | 主题列表/论文/统计/关联图 HTTP 集成 |

## 📝 迁移指南

从旧版本迁移:

1. 备份数据库文件
2. 将旧数据库复制到 `db/` 目录
3. 运行新服务，数据库结构会自动适配

## 🔒 安全注意事项

- 生产环境请修改默认配置
- 妥善保管 API 密钥
- 建议启用 HTTPS
- 定期备份数据库

## 📄 许可证

MIT License

## 📝 变更记录

### 2026-08-09: 全面修复前后端 API 调用与补全后端接口

**后端新增**
- 新增 `custom_libraries` 模块（模型/服务/路由），支持创建/删除/重命名自定义论文库、添加/编辑论文
- 补齐 `extraction` 模块的现象/方案 CRUD 与合并接口
- 数据库 `papers` 表新增 `manual_phenomena`、`manual_solutions` 字段，支持手动编辑草稿保存与发布
- `api-client.js` 大幅扩充，覆盖自定义库、提取、爬虫、主题、系统设置、仪表盘、日报等全部模块

**前端修复**
- `conferences.html`、`phenomena.html`、`solutions.html`、`themes.html`、`theme_detail.html`、`index.html`、`config.html`、`search.html`、`ingest-progress.js` 中所有直接 `fetch` 调用统一替换为 `api-client.js` 封装方法
- `apiRequest` 改进错误处理，提取后端返回的 `detail` 字段作为错误信息
- `solutions.html` 修复后端 JSON 字典与前端列表数组的格式转换
- `themes.html` 清理未使用的 `theme-detail-modal` HTML 和 `closeDetailModal` 死代码

**Lint 修复**
- 清理 11 个文件中的未使用导入（`json`、`os`、`re`、`time`、`uuid`、`Path`、`Any`、`Counter` 等）
- 修复 `arxiv_service.py` 中 `DatabaseException` 未导入的未定义名称问题
- 修复 `arxiv_crawler_service.py` 中缺少 `urllib.error` 导入的问题
- 全部通过 `pyflakes` 检查，后端 105 条路由正常注册

### 2026-08-12: 前端原生弹窗统一替换为 PlatformDialog 组件（search.html）

**UI 统一**
- `search.html` 引入公共 `dialog.js?v=20260811-1`，所有原生 `alert/confirm/prompt` 调用统一替换为 `PlatformDialog.toast/confirm/prompt`，与平台深色玻璃质感保持一致
- 导入未收录论文前的二次确认（原 `window.confirm`）改为 `await PlatformDialog.confirm({ message })`，所在 `click` 回调已是 `async`，逻辑与返回值语义完全对齐
- 未发现 `alert/prompt` 原生调用，无需替换

### 2026-08-12: 一键总结并发重构（Worker 池模式）

**性能优化**
- `doBatchSummarize` 从串行 `await` 循环重构为 **Worker 池并发调度**模式，多个 worker 共享游标 `nextIndex`，每个 worker 串行处理自己取到的论文，worker 之间并行执行
- 并发数默认 **10**，可在会议页面「总结设置」面板的「批量并发数」输入框中调整（范围 1–20），设置通过 `localStorage` 持久化
- 并发数自动限制为不超过待处理论文总数，避免空转
- 取消按钮在并发模式下能正确中止所有 worker：每个 worker 循环顶部检查 `isCancelled` 标志，已发出的在途请求完成后即停止取下一篇

**缓存绕过**
- 对「总结失败」的论文重试时自动设置 `force: true`，绕过后端「已有总结直接返回缓存」分支，确保真正重新调用 LLM

**状态同步**
- `processOnePaper` 成功后同步更新 `window.papersData[paper.id].summary`、`window.paperSummaries`、`window.paperFailed`，避免翻页/重渲染时卡片回退为旧的失败状态
- 实时更新卡片总结徽章与主题标签

**试跑脚本**
- 新增 `scripts/test_batch_summarize.py`：模拟前端 Worker 池逻辑，支持 `--concurrency`/`--size`/`--conference`/`--force` 参数，带 `tqdm` 进度条，日志写入 `logs/`
- 新增 `scripts/run_batch_summarize_test.sh`：nohup 后台执行入口，自动创建日志目录并输出 PID
- 试跑验证：2 篇论文并发总结（缓存模式 0s / force 模式 67s+120s），并发逻辑正常

### 2026-08-11: 修复会议论文集一键总结失败状态不刷新 & 增强自定义论文库编辑

**问题修复**
- 修复"一键总结"点击后显示成功，但失败论文卡片仍显示"❌ 总结失败"的问题：
  - 根因：`doBatchSummarize` 对失败论文重试时未传 `force: true`，后端命中"已有总结直接返回缓存"分支，返回旧的失败文案却带着 `success=true`，前端误报成功
  - 修复：新增 `isFailedSummaryText` 辅助函数（检测 `[SUMMARY_FAILED]`/`❌`/`**总结失败**` 前缀），在循环内按论文状态动态设置 `force: true`，确保绕过缓存真正重新调用 LLM
  - 同步修复过滤逻辑中遗漏 `[SUMMARY_FAILED]` 标记的检测
- 同步全局状态（`window.papersData`/`window.paperSummaries`/`window.paperFailed`）到 `regenerateSummary`、`saveSummary`、`updateCardFailedStatus`，避免翻页/重渲染时卡片回退为旧状态
- `updateCardSummaryStatus` 增强失败内容识别，失败总结不再被误判为"已总结"

**功能增强**
- 自定义论文库支持编辑论文详情（标题/作者/年份/PDF链接等），"添加论文"弹窗复用为"添加/编辑"双模式
- 非自定义库的会议名称不可编辑，仅自定义库显示"✏️ 编辑"按钮
- 主题选择弹窗 checkbox 列表高度提升至 `max-h-64` 并增加滚动条
- arXiv 年份选项扩展至 2020-2026

**缓存清理**
- 所有共享 JS（`api-client.js`/`state-persist.js`/`render-utils.js`/`main.js`/`theme-init.js`）版本号统一升级至 `?v=20260811-1`，避免浏览器缓存旧版本导致 `api.papers.summarize is not a function` 等异常


## Agent CLI

使用 `python scripts/zian.py --help` 查看现有主题、文件夹及归类操作，使用 `python scripts/zian.py --json status` 查询后端。自动选择端口时先确认主题接口，防止误连到占用相同端口的其他服务。非默认地址可显式传入 `--base-url`。
