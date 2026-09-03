# ZIAN-Papers 系统改造总纲

> **本文档由 5 份独立方案合并而成，内容零删减。**
> 合并日期：2026-08-07
>
> 原始文档（合并后可归档，内容已全部并入本文）：
> `THEME_INGEST_IMPLEMENTATION_PLAN.md`、`AI_DAILY_BRIEFING_DIAGNOSIS_AND_PLAN.md`、
> `SEARCH_UPGRADE_PLAN.md`、`CITATION_COUNT_PLAN.md`、`KOL_TWITTER_SOURCING_PLAN.md`
>
> 不含 `MULTI_THEME_SUPPORT_PLAN.md`（多主题共存改造，由你另行创建，独立维护）。

> **2026-08-08 进度核对与修正**：对照代码库实际状态复核后发现，
> C（搜索三阶段）、B 部分「数据源太少」「去重打分」「`[:6]` 截断」均已实现，
> 且 A 部分的主题 DELETE/PUT 改名删除 API 也已补齐，均比本文档记录的状态更新。
> 已完成项的详细方案正文予以保留（作为实施参考/推导记录），
> 但**状态一览表、全局优先级建议已同步更新为最新进度**，正文不再是待办的唯一依据，
> 以下方「状态一览」「全局优先级建议」两节的最新标注为准。
> 本轮同时修复了 `conferences.html`/`config.html` 的 BOM **回归**问题（新引入的双重 BOM），
> 以及 `phenomena.html`/`solutions.html` 的原有 BOM，并把日报定时生成时间从 09:00 改为 23:00。
>
> **2026-08-08 第二轮补充**（继续推进剩余待办）：
> - **D 部分引用次数服务已完整实现**：新建 `citation_service.py`（S2 三级降级+指数退避重试），
>   `papers` 表新增 6 个引用相关字段，集成到 `/api/v1/papers` 的 4 个端点（单篇查询/批量任务启动/暂停/状态），
>   已实测验证成功获取真实引用数并正确写回。
> - **A 部分推送入口已改为表单抽屉**：`themes.html` 新增 `#ingest-form-drawer`，替换了原来连续四次 `prompt()`，
>   已截图验证打开/关闭/提交均正常。
> - **多主题共存改造（方案甲）已落地**：`papers.theme` 改为分隔符（`|`）多值存储，
>   新建共享工具模块 `app/core/theme_tags.py`，改造了 `theme_service.py`、`theme_ingest_service.py`、
>   `paper_service.py`、`crawl_scheduler.py`、`dashboard_service.py` 共计超过 13 处相关 SQL/统计逻辑，
>   并同步适配了上一轮新增的主题改名/删除 API 为分隔符语义（只摸除/替换对应片段，不影响同一论文的其他主题），
>   已端到端验证推送/搜索/改名/删除全流程。详见 `MULTI_THEME_SUPPORT_PLAN.md` 最新进度。

---

## 阅读须知（重要）

### 关于"结论修正"

D、E 两部分开头都有一节 **「第零节·修正」**，它们**推翻了各自正文中的部分旧结论**。
这是调研推进过程中的真实修正，**阅读时以第零节为准**，正文保留是为了留下推导过程：

| 部分 | 正文旧结论 | 第零节修正后 |
|---|---|---|
| D 引用次数 | 必须申请 API Key，否则要跑几十小时 | 指数退避重试即可，小批量无需 Key |
| D 引用次数 | OpenAlex 可作 arXiv 兜底 | arXiv **不要**用 OpenAlex（实测 404） |
| E KOL 推特 | 必须付费 100 美元/月 API | 不需付费，缺的只是**外网代理** |

### 五个部分的状态一览

| 部分 | 主题 | 状态 | 是否已改代码 |
|---|---|---|---|
| **A** | 主题联动与 Agent 推送 | ✅ 已实现并验证；DELETE/PUT 改名删除 API 已补齐；推送入口已改为表单抽屉（2026-08-08 复核+本轮新增） | 是（含 5 个 Bug 修复） |
| **B** | AI 日报诊断与改造 | ✅ 问题一（数据源）、问题二（去重打分）已实现；⏳ 问题三定时时间点刚改为 23:00，仍需验证进程常驻/日志 | 是（2026-08-08 复核确认+改时间点） |
| **C** | 论文搜索能力升级 | ✅ 阶段一（SQL 改造）、阶段二（FTS5）、阶段三（向量语义检索+RRF 融合）**均已实现**，且阶段三比原方案多做了多配置档案隔离与暂停机制 | 是（2026-08-08 复核确认） |
| **D** | 论文引用次数获取 | ✅ **已实现**：新建 `citation_service.py`（S2 三级降级+指数退避重试），`papers` 表新增 6 个字段，4 个 API 端点，已实测验证 | 是（2026-08-08 本轮新增） |
| **E** | AI KOL 推特动态 | 🚫 阻塞（缺代理） | 否 |

---

## 全局优先级建议

> ⚠️ **2026-08-08 已重新排序**：原第一/二梯队中的搜索改造、BOM 清理、日报去重打分、
> 数据源扩展等条目经复核已完成，予以划掉；剩余条目重新排队。历史排序仅供追溯，
> 不再是当前待办依据。

### 已完成（2026-08-08 复核确认+两轮修正，累计）

- ~~搜索 SQL 逻辑改造（C·阶段一）~~ ✅ `paper_service.py` 已是多字段+AND+打分，count SQL 已用参数化写法
- ~~FTS5 全文索引（C·阶段二）~~ ✅ `database.py` 已有 `papers_fts` 虚表+自动同步触发器
- ~~语义检索（C·阶段三）~~ ✅ 已实现向量检索+RRF 融合，且额外做了多配置档案隔离与暂停机制（原方案未设想到）
- ~~日报去重与打分（B·问题二）~~ ✅ 独立 `briefing_ranking_service.py`，四维加权打分+URL/标题去重
- ~~扩展日报数据源（B·问题一）~~ ✅ 已从 3 路扩展到 9 路（4 家官方 RSS+量子位+HF 双源+GitHub 双榜单+主题 arXiv 追踪）
- ~~`[:6]` 展示截断挪到打分之后（B·问题一附带）~~ ✅ `_DISPLAY_LIMITS` 已全部设为 `None`，截断只发生在展示层
- ~~对齐 `theme_detail.html` 的旧 API 路径（A·Phase 0）~~ ✅ 全部约 30 处调用已是 `/api/v1/` 前缀，无残留
- ~~主题 DELETE/PATCH API（`MULTI_THEME_SUPPORT_PLAN.md` §5 曾提及待补齐）~~ ✅ `themes.py` 已有 `PUT`（改名）与 `DELETE`（删除）
- ~~清除 HTML 文件 BOM（A·Phase 0）~~ ✅ `conferences.html`/`config.html` 存在**回归**（被后续编辑重新引入双重 BOM），`phenomena.html`/`solutions.html` 为原有未修复的单重 BOM，已全部清除，8 个 HTML 文件确认无 BOM
- ~~修正日报抓取时间点（B·问题三）~~ ✅ `crawl_scheduler.py` 默认值与运行时状态均已改为 23:00（通过 `POST /api/v1/scheduler/daily-briefing-schedule` 更新，已生效）
- ~~引用次数服务（D·第零节方案）~~ ✅ **本轮新增**：`citation_service.py`（S2 三级降级+指数退避重试），`papers` 表新增 6 字段，4 个 API 端点，已实测验证获取真实引用数
- ~~推送入口改表单抽屉（A·6.2.5 P1）~~ ✅ **本轮新增**：`themes.html` 新增 `#ingest-form-drawer`，替换连续四次 `prompt()`，已截图验证
- ~~多主题共存改造（`MULTI_THEME_SUPPORT_PLAN.md` 方案甲）~~ ✅ **本轮新增**：`papers.theme` 改为分隔符多值存储，新建 `app/core/theme_tags.py` 共享工具，改造 5 个服务文件超 13 处 SQL/统计逻辑，已端到端验证推送/搜索/改名/删除全流程

### 剩余待办

1. **验证日报定时任务是否稳定运行**（B·问题三剩余部分）
   时间点已改为 23:00，但"进程是否常驻""日志确认触发源"两项排查尚未做，
   建议观察下一次 23:00 是否真的自动生成快照（这一项依赖时间流逝观察，无法在开发阶段直接验证）。

### 暂缓

2. **KOL 推特**（E）—— 阻塞中，找到代理前无法推进

---

## 跨部分的共性注意事项

**这几条在多个部分反复出现，单独提出来避免遗漏：**

1. **`arxiv_service._parse_xml` 的 Bug 影响面超出单个功能**
   `_parse_entry` 用 `if not all([id_elem, title_elem, summary_elem])` 判空，
   而 `ET.Element.__len__` 返回子元素个数，纯文本节点 `len()==0` 被判为 falsy，
   导致**每条 entry 都被跳过、解析结果恒为空**。已修复（A·6.2.1 Bug D），
   但这是 arXiv 检索的公共路径，**建议回归验证系统原有的 arXiv 搜索/爬取功能**。

2. **去重必须保留 `source_hit_count`**
   B 部分的「多信源交叉验证加分」依赖此计数，去重时不能简单丢弃重复项，
   要累加计数并记录 `matched_sources` 列表。这个细节不注意后面要返工。

3. **索引/缓存同步容易遗漏的写入路径**
   `theme_ingest_service._upsert_paper()` 直接写库，
   FTS5 索引、引用数缓存等都要覆盖这条路径。

4. **本机 Python 版本陷阱**
   系统默认 `python3` 是 **3.9**，不支持 `dict | None` 语法。
   需要 3.10+ 时用 `/Users/sunyanan/ZIAN-Papers-refactored/backend/.venv/bin/python`（3.12，已装 httpx）。

5. **网络可达性现状（2026-08-07 实测）**
   ✅ 可达：github.com、arxiv.org、api.semanticscholar.org、api.openalex.org
   ❌ 不可达：x.com、api.twitter.com、rsshub.app、nitter、reddit.com
   ⚠️ **huggingface.co 本轮测试返回 000**（此前 200），若非临时波动将影响
   日报「论文精选」一路（依赖 HF Daily Papers），需持续关注。

6. **相关 skill 已移植到** `.catpaw/skills/`
   `ai-talent-graph`（引用数参考实现，✅ 可用）、`x-twitter-scraper`、
   `all-net-search-read`、`morning-briefing`（打分规则参考）。
   详见 `.catpaw/skills/EXTERNAL_SKILLS_README.md`，其中标注了哪些能借鉴、哪些是坑。


---

# 第 A 部分 · 主题联动与 Agent 推送（已实现并验证）

> **状态：✅ 已落地并端到端验证通过。本部分兼具实施记录与后续改进清单。**
> 原始文档：`THEME_INGEST_IMPLEMENTATION_PLAN.md`

> 目标：Agent 调研完成 → 推送论文到系统 → 系统自动「查库 / 补检索 / 入库 / LLM 总结 / 写入主题」
> → 前端有实时进度面板，能看到每一步进展、失败明细、失败数量统计。
>
> 本文档为实施蓝图，按阶段可独立交付验证。

---

## 零、前置结论：已验证的现状

我已实际跑过验证（写入测试主题 → 调 API → 浏览器渲染 → 清理），结论如下。

**后端主题能力全部可用**（已实测通过）：

| 接口 | 实测结果 |
|---|---|
| `GET /api/v1/themes` | ✅ 正确聚合主题与论文数 |
| `GET /api/v1/themes/{name}/papers` | ✅ 返回 5 篇 |
| `GET /api/v1/themes/{name}/stats` | ✅ 按年份/会议正确分组 |
| `GET/POST /api/v1/themes/{name}/analysis` | ✅ 写入与回读正常 |

**核心机制确认**：主题不是独立表，`get_all_themes()` 是扫描各库 `papers.theme` 做 GROUP BY 聚合。
**因此不需要"创建主题"接口，给论文打上 `theme` 即自动出现。**

**数据现状**：`arxiv.db` 有 64,399 篇论文，`theme` 字段非空的为 **0 篇**——主题模块从未被真正使用过。

---

## 一、Phase 0：修复已知前端 Bug（必须最先做）

这两个 bug 已实测确认，不修的话论文推送进去也看不到。

### Bug 1：HTML 文件 BOM 导致页面白屏 ⚠️ 严重

**现象**：`themes.html` 开头有 **两个连续 BOM**（`efbbbf efbbbf`）位于 `<!DOCTYPE html>` 之前，
浏览器判定正文已开始，将 `<meta>` / `<title>` / `<link>` / `<script>` 全部塞进 `<body>`，
页面结构崩坏，实测渲染为**完全空白**。

**已修复**：`themes.html`、`theme_detail.html`（备份在 `/tmp/themes.html.bak`、`/tmp/theme_detail.html.bak`）

> **2026-08-08 更新**：复核时发现 `search.html` 其实早已干净（本节原记录有误）；
> 而 `conferences.html`、`config.html` 出现了 **回归**（后续编辑又重新引入了双重 BOM），
> `phenomena.html`、`solutions.html` 则一直是本节记录的原有单重 BOM 未修。
> 四个文件均已在本轮修复完成，**现在全部 8 个 HTML 文件（含 `index.html`）均确认无 BOM**。

**已修复（2026-08-08）**：`conferences.html`、`config.html`、`phenomena.html`、`solutions.html`
（`index.html`、`search.html` 本身干净）

**修复脚本**：

```python
from pathlib import Path
for p in Path("backend/static").glob("*.html"):
    d = p.read_bytes()
    n = d
    while n.startswith(b"\xef\xbb\xbf"):
        n = n[3:]
    if n != d:
        p.write_bytes(n)
        print(f"{p.name}: 移除 {(len(d)-len(n))//3} 个 BOM")
```

**建议同时加防复发措施**：在仓库根加 `.gitattributes`（`*.html text eol=lf`），
或在 `start_backend.sh` 启动前跑一次上述检查。

### Bug 2：主题详情页调用已废弃 API 路径 ⚠️ 严重

**现象**：`theme_detail.html:495` 与 `:1493` 调用 `GET /api/theme_papers?theme=xxx` → **404**，
页面显示「加载失败」「相关论文 (0)」。后端实际提供的是 `/api/v1/themes/{name}/papers` → **200**。
（`themes.html` 用的是新路径，所以列表页正常，这是重构遗留的不一致。）

**修复**：将 `theme_detail.html` 内的旧路径改为 v1 路径：

```js
// 旧
fetch(`${base}/api/theme_papers?theme=${encodeURIComponent(currentTheme)}`)
// 新
fetch(`${base}/api/v1/themes/${encodeURIComponent(currentTheme)}/papers`)
```

**注意**：该文件还有约 15 处 `/api/xxx` 旧路径（`/api/paper_detail`、`/api/summarize`、
`/api/theme-analysis/...`、`/api/extraction/...` 等），需逐一比对后端实际路由。
建议**先用浏览器开发者工具跑一遍页面，把所有 404 请求列出来**，再批量对齐，
比盲改更快且不会遗漏。

---

## 二、Phase 1：后端 Ingest 任务（核心）

### 2.1 设计要点：为什么必须做成异步任务

一次推送 50 篇论文，最坏情况需要：50 次 arXiv 检索（每次间隔 3 秒，约 150 秒）
\+ 50 次 LLM 总结（每次 5-20 秒，约 250-1000 秒）。**总耗时可能超过 15 分钟**，
HTTP 请求必然超时。因此必须：**提交任务立即返回 task_id，前端轮询进度**。

好消息是，项目里**已有现成的任务模式可复用**：`arxiv_service.py` 的 `TaskManager`
（`create_task` / `update_task` / `get_task`）+ `GET /api/v1/arxiv/tasks/{task_id}`，
`CrawlTaskStatus` 模型的字段设计（status / progress / added / skipped / message / error）
几乎就是我们需要的，直接照搬这个模式即可，不用另起炉灶。

### 2.2 新增数据模型

在 `app/models/theme.py` 增加：

```python
class IngestPaperItem(BaseModel):
    """Agent 推送的单篇论文"""
    title: str                              # 必填，唯一强制字段
    arxiv_id: Optional[str] = None          # 有则优先用于匹配
    authors: Optional[str] = None
    abstract: Optional[str] = None
    pdf_url: Optional[str] = None
    year: Optional[int] = None
    conference: Optional[str] = "arXiv"
    agent_summary: Optional[str] = None     # Agent 调研时的中文解读，可直接用作 summary

class IngestRequest(BaseModel):
    papers: List[IngestPaperItem]
    keywords: Optional[List[str]] = None    # 主题关键词，一并写入
    analysis: Optional[str] = None          # 调研综述，写入 theme_analysis
    auto_summarize: bool = True             # 是否对缺 summary 的论文调 LLM
    overwrite_theme: bool = False           # 已属于其他主题的论文是否改归属

class IngestPaperResult(BaseModel):
    """单篇处理结果——前端明细表格的数据源"""
    title: str
    arxiv_id: Optional[str] = None
    stage: str        # matched | fetched | created | summarized | failed
    matched_by: Optional[str] = None   # id | title_exact | title_fuzzy | arxiv_api
    summarized: bool = False
    error: Optional[str] = None
    error_stage: Optional[str] = None  # search | insert | summarize

class IngestTaskStatus(BaseModel):
    id: str
    theme: str
    status: str        # pending | running | completed | failed | cancelled
    phase: str         # matching | searching | inserting | summarizing | finalizing
    progress: int      # 0-100
    total: int
    processed: int
    # 分类计数——前端顶部统计卡片
    matched: int = 0        # 库中已存在
    fetched: int = 0        # arXiv 检索补齐
    created: int = 0        # 新入库
    summarized: int = 0     # 总结成功
    summarize_failed: int = 0
    not_found: int = 0      # 库里没有且 arXiv 也搜不到
    failed: int = 0
    message: str = ""
    details: List[IngestPaperResult] = []
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
```

### 2.3 新增服务 `app/services/theme_ingest_service.py`

处理流水线（每篇论文依次经过）：

```
Stage 1  匹配本地库（零成本，优先）
  ├─ arxiv_id 精确匹配 papers.id
  ├─ 标题归一化后精确匹配
  │    归一化 = 转小写 + 去标点 + 压缩连续空格 + 去 LaTeX 符号
  │    （arXiv 标题常含换行/多余空格，不归一化命中率极低）
  └─ 标题模糊匹配 rapidfuzz.token_sort_ratio ≥ 92
       阈值取高，宁可漏匹配走检索，也不能误合并成别的论文
  命中 → UPDATE papers SET theme=? WHERE id=?  → stage=matched

Stage 2  未命中 → arXiv API 按标题检索
  复用 arxiv_service.search_papers(keywords=f'ti:"{title}"', max_results=5)
  对返回结果再做一次标题相似度校验（≥92）确认是同一篇
  ├─ 命中 → 复用 save_papers() 入库 + 写 theme → stage=fetched
  └─ 未命中 → 用 Agent 提供的原始数据兜底入库（标记 conference 来源）
              若连 title 之外信息都没有 → stage=failed, not_found+1
  ⚠️ 必须串行 + await asyncio.sleep(config.request_delay)，arXiv 有频率限制

Stage 3  LLM 总结（auto_summarize=True 且该论文 summary 为空时）
  ├─ 若 Agent 传了 agent_summary → 直接写入，跳过 LLM（省钱且质量更好）
  └─ 否则复用 paper_summarizer.summarize_paper(title, abstract)
       失败不中断整批，记录 error_stage="summarize"，summarize_failed+1
  ⚠️ 建议加并发限制 asyncio.Semaphore(3)，避免打爆 LLM 配额

Stage 4  收尾
  ├─ 写主题关键词（复用 theme_service.set_keywords_for_theme）
  └─ 写调研综述（复用 theme_service.update_theme_analysis）
```

**关键工程约束**：

1. **每处理完一篇就更新一次任务状态**，否则前端进度条会长时间不动。
2. **单篇失败绝不中断整批**，用 try/except 包住每篇，错误写进 `details`。
3. **调研论文统一写入 `arxiv.db`**。理由：`theme_analysis` 表只存在于 arxiv.db
   （`get_theme_analysis()` 写死了 `get_engine("arxiv")`），且 `get_all_themes()`
   要遍历 9 个库，分散存储会拖慢统计。
4. **幂等**：重复推送同一批论文应当只更新不重复插入（`INSERT OR REPLACE` + 先查后写）。

### 2.4 新增 API（`app/api/v1/themes.py`）

```
POST   /api/v1/themes/{theme_name}/ingest       提交任务 → {task_id}
GET    /api/v1/themes/ingest/tasks/{task_id}    查询进度（前端轮询）
GET    /api/v1/themes/ingest/tasks              最近任务列表
POST   /api/v1/themes/ingest/tasks/{id}/cancel  取消任务
POST   /api/v1/themes/ingest/tasks/{id}/retry   仅重试失败项
```

用 FastAPI `BackgroundTasks` 或 `asyncio.create_task` 驱动，任务状态存内存
（参考现有 `TaskManager`）。**建议同时落盘一份到 `cache/ingest_tasks/{task_id}.json`**，
这样后端重启后历史记录不丢，前端还能查看上次推送的结果。

### 2.5 顺带修复：`POST /analysis` 的参数位置问题

实测发现该接口把 `content` 当成了 **query 参数**而非请求体，传 JSON body 会 422：

```python
# 现状（app/api/v1/themes.py:68）
async def update_theme_analysis(theme_name: str, content: str = ...):

# 建议改为
class AnalysisUpdateRequest(BaseModel):
    content: str

async def update_theme_analysis(theme_name: str, payload: AnalysisUpdateRequest):
```

综述动辄几千字，放 query 会触碰 URL 长度上限，必须改成 body。
（同理 `POST /keywords` 也建议一并规范化。）

---

## 三、Phase 2：前端进度面板设计

### 3.1 交互位置

在 `themes.html` 顶部「新建主题 / 批量操作」旁增加入口，并在页面顶部常驻一条
**活动任务横幅**：有任务运行时自动展开，无任务时隐藏。点击横幅或入口打开进度抽屉/弹窗。

推荐**右侧抽屉（Drawer）**而非居中弹窗：用户可以边看进度边浏览主题列表，不打断操作。

### 3.2 面板布局（三层信息密度）

```
┌────────────────────────────────────────────────┐
│  推送到主题「VLM对抗鲁棒性」          [最小化] │
│                                                │
│  ①  ●━━━━━━━━━━━━━━━━━━━━○━━━━━━○━━━━━○       │
│      匹配库    检索补齐   入库    AI总结  完成 │
│      ✓ 完成    ● 进行中   待处理  待处理       │
│                                                │
│  ②  ████████████████░░░░░░░░░░  62%           │
│      正在检索：AREX: Towards a Recursively...  │
│      已处理 31/50 · 预计剩余 4 分钟             │
│                                                │
│  ③  ┌────┬────┬────┬────┬────┐                │
│      │ 24 │  7 │ 28 │  3 │  1 │                │
│      │库中│检索│总结│失败│未找│                │
│      │已有│补齐│完成│    │到  │                │
│      └────┴────┴────┴────┴────┘                │
│       灰    蓝   绿   橙   红                   │
│                                                │
│  ④  [全部] [成功] [失败 4]        ← 明细筛选   │
│      ─────────────────────────────────────     │
│      ✓ AREX: Towards a Recursively...          │
│        库中已有 · 已生成总结                    │
│      ⟳ Beyond Relevance-Centric Retrieval      │
│        arXiv 检索补齐中...                      │
│      ✗ Multi-Turn On-Policy Distillation       │
│        总结失败：LLM 请求超时      [重试]      │
│      ⚠ Sample-Efficient Learning from...       │
│        arXiv 未找到该论文，已用原始信息入库     │
│                                                │
│  [取消任务]              [重试失败项 (4)]      │
└────────────────────────────────────────────────┘
```

**四层信息的设计意图**：

① **阶段步骤条**——回答"进行到哪一步了"。这是你明确要求的核心诉求。
   已完成阶段打勾变绿，当前阶段高亮+脉冲动画，未开始阶段灰色。

② **总进度条 + 当前项**——回答"还要多久"。显示正在处理的论文标题，
   让用户确信系统在动而不是卡死。剩余时间用「已耗时/已处理数 × 剩余数」估算。

③ **五色统计卡片**——回答"整体结果如何"。
   `库中已有 / 检索补齐 / 总结完成 / 失败 / 未找到` 五个数字实时跳动。
   数字用等宽字体避免跳动时抖动。

④ **明细列表**——回答"具体哪些出了问题"。这是你要求的"哪些论文没法写入或没搜到"。
   每条带状态图标 + 一句话原因，失败项可单独重试。默认可折叠，
   **默认展开「失败」筛选**，因为用户最关心失败项。

### 3.3 状态语义与配色

| 状态 | 图标 | 色值建议 | 含义 |
|---|---|---|---|
| matched | ✓ | 灰蓝 `#64748b` | 库中已有，仅打标签（最省成本，是好事） |
| fetched | ↓ | 蓝 `#3b82f6` | arXiv 检索到并入库 |
| summarized | ★ | 绿 `#22c55e` | 总结完成 |
| not_found | ⚠ | 琥珀 `#f59e0b` | 搜不到，已用原始信息兜底 |
| failed | ✗ | 红 `#ef4444` | 处理失败 |

**注意**：`matched` 不要用警示色，用户容易误以为是问题。它其实是最理想的结果
（命中存量 6 万篇，省掉一次网络请求）。

### 3.4 轮询实现

```js
// 建议 1.5 秒轮询；任务结束立即停止
let timer = setInterval(async () => {
  const r = await fetch(`/api/v1/themes/ingest/tasks/${taskId}`);
  const t = (await r.json()).data;
  renderProgress(t);
  if (["completed", "failed", "cancelled"].includes(t.status)) {
    clearInterval(timer);
    if (t.status === "completed") {
      showToast(`完成！新增 ${t.created} 篇，总结 ${t.summarized} 篇` +
                (t.failed ? `，失败 ${t.failed} 篇` : ""));
      reloadThemeList();   // 刷新主题列表，新主题立即出现
    }
  }
}, 1500);
```

**细节**：页面刷新/关闭后重进，应能通过 `GET /ingest/tasks` 恢复正在运行的任务面板，
不能因为刷新就丢失进度视图。

### 3.5 实现约束（重要）

项目静态页是**原生 HTML + Tailwind CDN**，没有构建流程。
所以进度面板**必须用原生 JS 实现**，不要引入 React/Vue。
建议新建 `static/ingest-progress.js` 封装成一个可复用组件，
在 `themes.html` 和 `theme_detail.html` 各引一次即可。

---

## 四、Phase 3：Agent 侧接入

### 4.1 推送前必须与用户确认主题命名

写进 `/Users/sunyanan/DRZIAN/AGENTS.md`：

```
调研完成后，若用户要求推送到系统：
1. 先 GET /api/v1/themes 拿到现有主题列表
2. 提议 2-3 个主题命名 + 推荐理由 + 建议关键词，等用户确认
   - 必须先比对现有主题，避免语义重复（如已有"VLM对抗学习"
     就不要再建"视觉语言模型对抗"），否则主题会碎片化
   - 粒度经验值：单主题 20-100 篇论文为宜
   - 中文命名，与系统界面一致
3. 确认后 POST /api/v1/themes/{theme}/ingest，请求体带上：
   papers（含 agent_summary，可省 LLM 成本）、keywords、analysis（调研综述）
4. 轮询 GET /api/v1/themes/ingest/tasks/{task_id} 直到结束
5. 向用户汇报：匹配 n / 新增 n / 总结 n / 失败 n，并给出主题页链接
```

### 4.2 强烈建议：带上 `agent_summary`

Agent 调研时本就理解过这些论文，把中文解读随推送一起传过来，
后端就能跳过 LLM 调用。**既省钱又快，且质量通常优于仅凭标题摘要生成的总结。**
同理 `analysis` 字段传调研综述（就是 `DEEP_SURVEY_*.md` 的内容），
主题页就成了「综述 + 关键词 + 论文卡片」的完整研究档案。

---

## 五、实施顺序与验收

| 阶段 | 内容 | 验收标准 | 预估 |
|---|---|---|---|
| **P0** | 清除 5 个文件 BOM | 各页面浏览器打开非空白 | 20 分钟 |
| **P0** | 对齐 `theme_detail.html` API 路径 | 开发者工具无 404；详情页显示论文卡片 | 1 小时 |
| **P0** | 修 `POST /analysis` 参数位置 | 能 POST 5000 字综述成功 | 20 分钟 |
| **P1** | `theme_ingest_service` + 5 个 API | curl 推 3 篇（1 篇库中有、1 篇需检索、1 篇假标题）结果符合预期 | 4-6 小时 |
| **P2** | 进度面板 `ingest-progress.js` | 推 20 篇能看到阶段流转、计数跳动、失败明细 | 4-6 小时 |
| **P3** | AGENTS.md 约定 | 说"推送到系统"能走完全流程 | 30 分钟 |

**建议先做 P0 + P1 的最小闭环并用 curl 验证**，确认后端管道通了，再投入前端面板。
否则前端做完发现后端语义要调整，返工成本高。

### 验收用的边界测试用例

P1 完成后务必用这几种输入各测一次：

1. 库中已存在的论文（预期 matched，不发起 arXiv 请求）
2. 库中没有但 arXiv 有的真实论文（预期 fetched）
3. 编造的假标题（预期 not_found，兜底入库或标记失败，**不能崩**）
4. 标题带特殊字符 / LaTeX 公式（验证归一化匹配）
5. 同一批推送两次（验证幂等，第二次应全部 matched 且不重复插入）
6. 故意配置错误的 LLM key（验证总结失败不中断整批，`summarize_failed` 正确计数）

---

## 六、实施状态与已知问题（2026-07-31 更新）

> 本节记录本计划的实际落地情况，方便后续继续迭代。状态以代码实现与已完成的静态验证为准；尚未完成真实浏览器端到端试跑。

### 6.1 已完成实现

| 阶段 | 状态 | 已落地内容 |
|---|---|---|
| P0：HTML BOM | 已核查 | `backend/static/*.html` 检索未发现 BOM；本次未额外加入启动时清理脚本或 `.gitattributes`。 |
| P0：详情页论文接口 | 已修复 | `theme_detail.html` 的两处 `/api/theme_papers` 调用已改为 `/api/v1/themes/{theme}/papers`，并按标准响应读取 `data.data`。 |
| P0：分析报告请求体 | 已修复 | `POST /api/v1/themes/{theme}/analysis` 已改为接收 JSON body：`{"analysis_content": "..."}`。 |
| P1：数据模型 | 已完成 | `backend/app/models/theme.py` 已新增 `IngestPaperItem`、`IngestRequest`、`IngestPaperResult`、`IngestTaskStatus`。 |
| P1：异步任务服务 | 已完成 | 新增 `backend/app/services/theme_ingest_service.py`，支持本地匹配、arXiv 标题检索、原始数据兜底入库、主题标记、关键词/综述写入、任务取消及失败项重试。 |
| P1：任务 API | 已完成 | 已提供提交、查询单任务、查询列表、取消、重试五个导入接口，详见 6.2。 |
| P2：进度面板 | 已完成（基础版） | 新增 `backend/static/ingest-progress.js`；`themes.html` 已有活动横幅、右侧进度抽屉、阶段/进度/统计/明细、取消与重试按钮，并用 1.5 秒轮询。 |
| P3：Agent 接入约定 | 未完成 | 尚未修改外部 Agent 的 `AGENTS.md`，因此 Agent 侧“先确认主题命名再推送”的行为约定还未落地。 |

### 6.2 已提供的接口与请求格式

```text
POST /api/v1/themes/{theme_name}/ingest
GET  /api/v1/themes/ingest/tasks/{task_id}
GET  /api/v1/themes/ingest/tasks
POST /api/v1/themes/ingest/tasks/{task_id}/cancel
POST /api/v1/themes/ingest/tasks/{task_id}/retry
```

提交导入的请求体示例：

```json
{
  "papers": [
    {
      "title": "Example Paper Title",
      "arxiv_id": "2401.00001",
      "authors": "Author A, Author B",
      "abstract": "Paper abstract.",
      "year": 2024,
      "agent_summary": "Agent 已完成的中文论文解读。"
    }
  ],
  "keywords": ["VLM", "鲁棒性"],
  "analysis": "该主题的调研综述。",
  "auto_summarize": true,
  "overwrite_theme": false
}
```

### 6.3 当前已知问题与后续改进项

> ⚠️ 本节写于第一轮实现时。第 2 条已在 §6.2.1~6.2.3 完成，第 1 条的详细方案见 §6.2.5 P1。
> 阅读时以 §6.2.x（更新更晚）为准。

1. ~~**"推送论文"入口交互不可用/不直观（高优先级）**~~ — ✅ **已完成（2026-08-08）**，方案见 §6.2.5 P1
   - `themes.html` 新增 `#ingest-form-drawer` 表单抽屉，提供主题名称输入、大文本 JSON 编辑器（含格式示例占位符与错误提示）、
     关键词与调研综述输入框、明确的"提交推送"/"取消"按钮，替换了原来连续四次 `prompt()` 的交互。
   - 已截图验证：点击"⬆️ 推送论文"抽屉正常滑出，X 按钮可正常关闭，样式与产品整体深色玻璃质感一致。

2. ~~**尚未完成真实数据端到端试跑（高优先级）**~~ — ✅ **已完成，见 §6.2.1~6.2.3**
   - 六类场景已全部实测通过（本地命中 / arXiv 命中 / 假标题兜底 / 重复推送幂等 / LLM 成功 / LLM 失败不中断）。
   - 过程中发现并修复了 5 个运行时 Bug，其中 `asyncio.Lock` 与 XML 解析两个属于阻断级。

3. **本地模糊匹配性能需优化（中优先级）**
   - 当前实现会读取 `arxiv.db` 中全部论文，在 Python 内对标题计算相似度。面对约 64,399 篇论文时，单篇未命中请求可能较慢。
   - 后续建议先通过归一化标题索引或候选词 SQL 过滤缩小候选集合，再进行 RapidFuzz 比较。

4. **任务重启恢复仅保留状态，不保留可重试原始请求（中优先级）**
   - 任务进度和明细会写入 `backend/cache/ingest_tasks/{task_id}.json`；后端重启后运行中的任务会标记为失败。
   - 原始 `IngestRequest` 当前只保存在内存，服务重启后无法从历史任务直接执行“重试失败项”。后续应将请求负载一并持久化，或将失败项写入任务缓存。

5. ~~**总结并发与频率控制尚未按计划完善（中优先级）**~~ — ✅ **已完成，见 §6.2.6**
   - 已实现：任务级 `asyncio.gather` 并发处理（最多 6 篇并行）、arXiv 全局 3 秒限速+去重缓存、LLM 总结 `Semaphore(3)` 受控并发。
   - `_last_summary_error` 实例变量已移除，改为 `_ensure_summary` 返回 `(written, error)` 元组，避免并发时数据竞争。

6. **“原始信息兜底”与计划定义存在差异（中优先级）**
   - 当前只有当请求除 `title` 外还携带 `abstract`、`pdf_url`、`authors` 或 `arxiv_id` 时才允许兜底入库；仅有假标题的论文会以 `failed + not_found` 结束。
   - 这符合“避免写入无意义空记录”的安全取向，但需与产品侧确认是否希望仅标题也能入库。

7. **主题详情页仍遗留其他旧接口（待排查）**
   - 本次仅对齐了论文列表接口。文件中仍存在 `/api/paper_detail`、`/api/summarize`、`/api/theme-analysis/...` 等旧路径，尚未按照浏览器 Network 结果逐一比对和迁移。

8. **依赖安装需确认（低优先级）**
   - `backend/requirements.txt` 已声明 `rapidfuzz>=3.0.0`；若运行环境未执行依赖安装，会自动回退到 Python 标准库相似度算法，功能可用但性能和匹配质量较弱。

### 6.4 本次已执行验证

- `python3 -m py_compile`：主题模型、主题路由、主题导入服务通过。
- FastAPI 应用加载与 OpenAPI 校验：五个导入路由及分析报告 POST 路由均已注册。
- 标题归一化试跑：验证 LaTeX 格式命令（如 `\\textbf{Robust}`）保留可读文本。
- `node --check backend/static/ingest-progress.js`：通过。
- 已编辑文件的静态诊断：无 linter 错误。

---

## 六之二、真实端到端验证结果（2026-07-31 补充）

> 上节 6.3 第 2 条列出的「尚未完成真实数据端到端试跑」已完成。
> **结论：静态检查全部通过的代码，实跑时发现 4 个运行时 Bug，其中 1 个导致功能完全不可用。**
> 全部已修复并复验通过，测试数据已清理（论文总数还原为 64,399，theme 字段全空）。

### 6.2.1 发现并修复的 Bug

**Bug A：所有 ingest 接口返回 500，功能完全不可用（阻断级）**

- 现象：`GET /api/v1/themes/ingest/tasks` → HTTP 500。
- 根因：`theme_ingest_service.py` 在 `__init__` 中创建 `asyncio.Lock()`。
  Python 3.9（本项目运行时版本）的 `Lock` 构造时会调用 `get_event_loop()` 绑定事件循环，
  而该服务由 FastAPI 同步依赖在 AnyIO worker 线程中首次实例化，该线程无事件循环，
  抛出 `RuntimeError: There is no current event loop in thread 'AnyIO worker thread'`。
- 修复：改为 `_lock_instance = None` + `@property _lock` 惰性创建，
  所有 `async with self._lock` 调用点无需改动。

**Bug B：arXiv 检索 query 畸形，返回 400 Bad Request**

- 现象：假标题用例报 `HTTP Error 400`，且错误阶段被误标为 `insert`（实际发生在 search）。
- 根因：ingest 传入 `ti:"标题"`，而 `ArxivService._parse_keywords()` 会把引号内容
  提取出来自行拼成 `ti:"..."`，残留的 `ti:` 前缀被当作剩余关键词，
  最终生成 `ti:"..." OR all:ti:` —— 末尾的 `all:ti:` 是非法语法。
- 修复：只传 `'"标题"'`（半角引号包裹、**不带** `ti:` 前缀），并对检索异常做捕获。

**Bug C：排序方式导致目标论文被挤出候选集**

- 现象：检索 *Attention Is All You Need* 返回 0 条匹配，但直接 curl arXiv 能查到。
- 根因：`_fetch_batch` 写死 `sortBy=submittedDate`（按投稿时间倒序），
  返回的是最新的同名论文（2025-2026 年蹭热度的论文），
  2017 年的经典原作排在很后面，不在前 N 条候选内，相似度校验自然全部不通过。
- 修复：`search_papers` / `_fetch_batch` 增加可选 `sort_by` 参数（默认值不变，
  不影响现有增量爬取逻辑），ingest 场景改用 `relevance` 并把候选数从 5 提升到 10。

**Bug D：XML 解析恒返回空列表 —— arXiv 检索功能实际一直是失效的（严重）**

- 现象：HTTP 请求成功拿到含 10 个 `<entry>` 的响应，`_parse_xml()` 却解析出 0 条。
- 根因：`_parse_entry()` 中的 `if not all([id_elem, title_elem, summary_elem])`。
  `ET.Element` 实现了 `__len__` 返回**子元素个数**，`<title>` / `<summary>` 是纯文本节点，
  `len()==0` → `bool()==False`，于是 `all([...])` 恒为 False，**每一条 entry 都被当作解析失败跳过**。
- 修复：改为 `if any(elem is None for elem in (...))` 显式判空。
- ⚠️ **影响面提示**：此 Bug 不限于本次新增功能，`_parse_xml` 是 arXiv 检索的公共路径，
  意味着**系统原有的 arXiv 搜索/爬取功能也一直拿不到数据**，建议回归验证相关模块。

### 6.2.2 实测通过的场景

| 用例 | 输入 | 预期 | 实测结果 |
|---|---|---|---|
| 本地命中 | 库中已存在的论文标题 | matched | ✅ `stage=matched, matched_by=title_exact` |
| arXiv 补齐 | 仅给标题「Deep Residual Learning for Image Recognition」（库中无、不提供任何兜底字段） | fetched | ✅ `stage=fetched, matched_by=arxiv_api`，入库 `id=1512.03385v1`、`year=2015`、作者 `Kaiming He...`、摘要 1287 字符 |
| 假标题兜底 | 编造标题且无其他字段 | not_found 且不崩 | ✅ `not_found=1, failed=1`，报错文案准确（「本地和 arXiv 均未找到，且缺少可入库的原始信息」），任务正常完成 |
| 幂等性 | 同一批重复推送 | 第二次全部 matched | ✅ 第二次 `matched_by=id`，未重复插入 |
| 前端列表页 | 打开 `themes.html` | 主题卡片正常 | ✅ 显示「⬆️ 推送论文」入口与主题卡片、论文计数 |
| 前端详情页 | 打开 `theme_detail.html?theme=...` | 显示论文卡片 | ✅ 显示「共 1 篇相关论文」及带年份/标题/摘要的卡片（原「加载失败 / 相关论文 (0)」已解决） |

### 6.2.3 补充验证（LLM 路径 / 进度动态 / Agent 约定）

上一轮遗留的三项已全部完成，环境已还原（论文 64,399 篇、theme 全空、API Key 已恢复）。

**LLM 总结成功路径 —— 通过**

用 2 篇样本实测（provider=friday，模型 LongCat-2.0）：`summarized=2, summarize_failed=0`。
数据库核查确认两条分支都正确：

- 带 `agent_summary` 的论文：直接采用该解读（30 字符），**未调用 LLM** —— 验证了「Agent 提供解读可省 LLM 成本」的设计成立。
- 未带 `agent_summary` 的论文：由 LLM 生成 366 字符结构化中文总结并正确写库。

**LLM 失败不中断整批 —— 通过，但发现并修复了一个可用性缺陷**

临时将 `LLM_API_KEY` 替换为无效值后实测：`summarize_failed=2`，两篇论文仍成功 `fetched` 入库，
任务终态为 `completed` 而非 `failed` —— 证明总结失败不影响论文数据落库。

但发现**失败原因完全不可见**：`_ensure_summary()` 失败时只递增计数，
`response` 中的错误信息被丢弃，明细里 `error=None, error_stage=None`，
用户在前端只能看到「失败 2」却无从判断是密钥问题还是系统故障，与「失败可见」的设计目标不符。

已修复：新增 `_last_summary_error` 暂存失败原因并写入单篇明细，同时对 `quick_summarize`
自身抛异常的情况做兜底捕获。复验后明细正确显示
`err_stage=summarize` + `Friday API 调用失败，已重试 3 次: Client error '401 Unauthorized'...`。

**进度条动态过程 —— 通过**

用 8 篇混合样本（6 篇库中已有 + 1 篇需 arXiv 检索 + 1 篇假标题）实测，
观察到完整流转：`running/searching 87% 7/8` → `completed/finalizing 100% 8/8`，
计数逐步累加（`m=7 s=7 nf=1`），阶段字段正确切换。终态符合预期。

**Agent 侧约定（P3）—— 已补齐**

此前 `DRZIAN/AGENTS.md` 中**完全没有推送约定**，这是端到端链路唯一缺失的环节
（后端接口可用、前端可展示，但 Agent 不知道该调什么）。
已补充「推送调研结果到 ZIAN 系统」章节，含触发词、五步流程
（查现有主题 → 提议命名并等用户确认 → 推送 → 轮询 → 汇报）、请求体示例与命名原则。

### 6.2.4 系统端进度面板验证与修复（2026-07-31 第三轮）

> 需求澄清：进度必须由**系统前端**展示，而非 Agent 口头汇报。
> 经确认原设计即为系统端展示，本轮对其做了实际渲染验证并修复 2 个 UI 缺陷。

**接入状态确认（已就位）**

- `themes.html:165-166` 已有抽屉 DOM（`ingest-progress-drawer` / `ingest-progress-content`）
- `themes.html:294` 已引入 `ingest-progress.js`
- `window.ThemeIngestProgress` 暴露 `start / open / close / cancel / retry`
- 轮询间隔 1.5s，任务终态自动停止轮询并调用 `themeUtils.initThemesPage()` 刷新主题列表

**验证方法说明（重要，供后续复现）**

浏览器自动化在本环境不可靠：会话会反复回退到空白标签页，且 `list_tabs` / `new_tab` /
`get_console_logs` 在当前 CatDesk 客户端均返回 `Not yet implemented`。
因此改用**离线渲染校验**——用 Node 模拟最小 DOM，把真实任务 JSON 喂给 `render()`，
直接检查产出的 HTML。该方法不依赖浏览器会话，更稳定，建议后续 UI 回归沿用：

```bash
# 1. 取真实任务数据
curl -s "http://127.0.0.1:8000/api/v1/themes/ingest/tasks/{task_id}" \
  | python3 -c "import json,sys;json.dump(json.load(sys.stdin)['data'],open('/tmp/task.json','w'),ensure_ascii=False)"
# 2. 用 Node 模拟 DOM 执行 render()，检查 innerHTML
#    关键技巧：eval 时把 'window.ThemeIngestProgress = {' 替换为
#    'window.__render = render; window.ThemeIngestProgress = {' 以暴露内部 render
```

**修复 1：统计卡片布局错位**

- 现象：容器写死 `grid-cols-3`，但实际渲染 **6 个**卡片
  （库中已有 / 检索补齐 / 新入库 / 总结完成 / 失败 / 未找到），会挤成 2 行 3 列，
  与 §3.2 设计的「一行统计条」不符。
- 修复：改为 `grid grid-cols-3 sm:grid-cols-6 gap-2`，大屏一行 6 个、小屏自动折行。

**修复 2：横幅文案在任务结束后仍显示「导入中」**

- 现象：banner 文案硬编码「导入中：{processed}/{total}」，任务 completed 后不变，
  用户会误以为卡住。
- 修复：文案与配色随 `status` 变化：
  - `completed` → 绿色，「导入完成：共 N 篇（库中已有 x、新增 y、总结 z、未成功 w）」
  - `failed` → 红色，「导入失败：{message}」
  - `cancelled` → 灰色，「导入已取消」
  - 运行中 → 蓝色，保持原「导入中」文案

**用真实数据验证的渲染结果（7 篇混合样本）**

```
Banner：主题「进度展示验证」导入完成：共 7 篇（库中已有 5、新增 1、总结 1、未成功 2）
统计卡片：6 个卡片 / 6 列，一行展示 ✅
阶段步骤条：高亮「完成」✅
明细：
  ✓ Adam: A Method for Stochastic Optimization    检索补齐 · arxiv_api
  ✗ Wwww Fabricated Title For UI Progress Demo    处理失败：本地和 arXiv 均未找到，且缺少可入库的原始信息
```

明细的状态图标、配色、来源标注（`matched_by`）、失败原因均正确渲染，
满足「哪些论文没搜到 / 写不进去」的可见性要求。

### 6.2.5 后续改进建议（按优先级）

**P1 — 推送入口改为表单抽屉（体验短板，建议优先做）** — ✅ **已完成（2026-08-08）**

`themes.html` 新增 `#ingest-form-drawer`，替换了原生 `prompt()` 粘贴 JSON 的交互，
实现了主题名称输入、论文 JSON 大文本域（含占位符格式示例）、JSON 解析失败时的行内错误提示
（替代 `alert()`，改用 `PlatformDialog.toast()`）、关键词与调研综述输入框、提交后自动
调用既有的 `submitIngest()` → `ThemeIngestProgress.start(task_id)` 打开进度抽屉。
已截图验证抽屉的打开、关闭（点击 X）、提交流程均正常运行。

以下为原方案设想的更细致版本，**尚未全部落地**，仍可作为后续增强参考：
- ~~主题名输入框~~ ✅ 已做；「从现有主题选择」下拉自动补全 —— 未做，当前仍是纯文本输入
- ~~论文列表文本域~~ ✅ 已做；**失焦即校验**并提示「已识别 N 篇，缺 title 的 M 篇」—— 当前是提交时校验，非失焦校验
- `auto_summarize` / `overwrite_theme` 两个开关 —— 未做，当前固定 `auto_summarize: true`，未暴露 `overwrite_theme`
- ~~关键词与调研综述~~ ✅ 已做
- ~~提交后自动打开进度抽屉~~ ✅ 已做（复用原有 `submitIngest()` 逻辑）

**P2 — 页面刷新后恢复运行中任务**

现状：刷新页面会丢失进度视图，任务仍在后台跑但界面看不到。
建议 `themes.html` 初始化时调 `GET /api/v1/themes/ingest/tasks`，
若存在 `status=running` 的任务则自动 `start()` 挂载横幅。（§3.4 已提出，尚未实现。）

**P3 — 进度条增加剩余时间估算**

§3.2 设计中的「预计剩余 N 分钟」尚未实现。
可用 `(now - start_time) / processed × (total - processed)` 估算，
在论文较多（>20 篇）时对用户体感提升明显。

**P4 — `not_found` 与 `failed` 在明细中视觉区分**

当前两者都渲染为红色 `✗`。按 §3.3 的配色约定，
`not_found` 应为琥珀色 `⚠`（搜不到，但已兜底入库或可补录），
`failed` 才是红色 `✗`（真正处理出错），便于用户分辨严重程度。

**P5 — 大批量推送的性能与限流（已实现）**

原串行处理已改造为并发流水线（详见 §6.2.6）：
- 任务级最多 6 篇并行推进
- arXiv 请求全局限速 3 秒间隔 + 标题去重缓存
- LLM 总结受 `Semaphore(3)` 约束

后续可进一步优化：本地匹配阶段加 SQLite 候选集过滤（当前全表扫描），以及 arXiv 分页检索的并发调度。

### 6.2.6 主题导入并发改造（2026-08-01）

> 原串行流水线已改造为受控并发，核心目标：在 arXiv 官方 3 秒限速约束下最大化吞吐，
> 同时避免 LLM RPM 爆炸和相同标题重复查询。

**改造前（串行）**

```
for item in papers:
    await _process_item(item)   # 逐篇等待：arXiv 3s + LLM 10s = 13s/篇
```

50 篇耗时 ≈ 50 × 13s ≈ **11 分钟**。

**改造后（受控并发）**

```
asyncio.gather(
    _process_item(item) for item in papers   # 最多 6 篇并行
)
```

- **任务级并发**：`Semaphore(6)`，最多 6 篇同时进入流水线
- **arXiv 全局限速**：`_wait_arxiv_slot()` 确保任意两次 arXiv HTTP 请求间隔 ≥ 3 秒，
  使用 `threading.Lock` + `time.monotonic()` 调度，跨任务共享
- **arXiv 查询去重**：相同标题只发一次真实请求，后续协程等待 `asyncio.Future` 复用结果；
  结果同时写入 `_arxiv_search_cache`，同一进程内不同任务也能命中
- **LLM 受控并发**：`Semaphore(3)`，最多 3 路 LLM 同时调用
- **错误传递修正**：`_last_summary_error` 实例变量在并发下不安全，
  改为 `_ensure_summary` 返回 `Tuple[bool, Optional[str]]`，调用处直接解构

理论耗时（50 篇，假设 40 篇需 arXiv、30 篇需 LLM）：

```
arXiv: 40 × 3s / 1 = 120s（串行限速，无法并发）
LLM:  30 × 10s / 3 = 100s（3 路并发，与 arXiv 交替进行）
总计: max(120, 100) ≈ 2 分钟（vs 串行 11 分钟，提速 ~5×）
```

**改动文件**

| 文件 | 改动 |
|---|---|
| `backend/app/services/theme_ingest_service.py` | 新增 `import threading, time`；新增 `_arxiv_*` / `_item_semaphore` / `_summary_semaphore` 属性与惰性创建；`_run_task` 改为 `asyncio.gather`；`_process_item` 加 `Semaphore(6)` 守卫；`_search_arxiv` 加限速+缓存+去重；`_ensure_summary` 返回元组+加 `Semaphore(3)` 守卫 |

**语法验证**：`python3 -m py_compile` 通过。

---

## 七、这套设计解决了什么

1. **激活沉睡模块**：64,399 篇论文的 theme 字段全空，主题管理页一直是空的，
   本方案让它真正跑起来。
2. **存量优先**：先查本地 6 万篇再决定是否请求 arXiv，省请求、省时间。
3. **成本可控**：Agent 已有的解读直接复用，避免重复调 LLM。
4. **失败可见可恢复**：不是"成功/失败"两个字，而是逐篇明细 + 分类计数 + 单项重试。
5. **零破坏性**：不新建表、不改主题聚合逻辑、不动现有业务，只做加法。


---

# 第 B 部分 · AI 日报诊断与改造（待实施）

> **状态：⏳ 待实施。三个问题均已用真实数据验证。**
> 原始文档：`AI_DAILY_BRIEFING_DIAGNOSIS_AND_PLAN.md`

> 诊断对象：`backend/app/services/daily_briefing_service.py`（日报生成核心逻辑）+
> `backend/app/services/crawl_scheduler.py`（调度器）+
> `backend/cache/daily_briefings/*.json`（历史快照，实测数据）
>
> 结论先行：你的三个猜测里，"数据源太少"和"缺乏去重打分"完全命中要害；
> "缺乏定时跑"其实**代码里已经实现了**，但存在配置/联动问题，不是完全没有，
> 下面会具体说明真正的差距在哪。

---

## 一、问题一：数据源太少 —— 确认属实，且比想象中更严重

### 现状（代码位置：`daily_briefing_service.py`）

当前系统只有 **3 类数据源**，且每一类都只对接了 **单个信源**：

| 栏目 | 当前信源 | 代码位置 | 抓取量 |
|---|---|---|---|
| AI 热点 | 仅 Hacker News Top Stories（用关键词过滤） | `_fetch_hacker_news()` 第162行 | 从 80 条 Top Stories 里过滤后**只取前 6 条** |
| 论文精选 | 仅 Hugging Face Daily Papers（+主题库 arXiv，但主题库当前为空） | `_fetch_huggingface_papers()` 第198行 | **只取前 6 条**，`records[:6]` |
| 开源动态 | 仅 GitHub Trending（daily 榜单） | `_fetch_github_trending()` 第314行 | **只取前 6 条**，`soup.select("article.Box-row")[:6]` |

对比 Dr.Pie 截图里的实际情况：AI 热点一栏 `dataSource` 字段写的是 `"AIHot, FollowBuilders"`，背后聚合了 IT之家、Anthropic Newsroom、Midjourney Updates、Claude Blog 等**十几个官方博客/媒体的 RSS**，外加十几个 AI 圈 KOL 的 Twitter 账号，一天原始抓取量在几十到上百条，然后再精选出当日最优质的 30 条左右展示。而你现在的系统 Hacker News 只筛出 6 条，直接跳过了"广撒网抓取 → 精选"这个中间过程，从源头上信息覆盖面就窄了一个数量级。

另外还发现两个隐藏问题：

1. **主题库报告是空的**：快照里 `"主题库报告", "items": [], "message": "当前主题库没有已配置主题，暂无主题 arXiv 报告。"`，说明论文精选这一路本该有的"按你关注的主题定向追踪 arXiv"完全没生效，目前论文精选完全依赖 Hugging Face 一个信源。
2. **`[:6]` 这种硬编码截断在抓取阶段就发生了**，而不是"抓多一些再挑最好的 6 条"，也就是说 Hacker News 抓到 80 条里过滤出的 AI 相关内容，是按**原始顺序**（Top Stories 排序，不是热度分排序）取前 6 条，GitHub Trending 也是页面前 6 个直接拿，没有任何二次排序。这意味着"多"和"精"两个问题是叠加的。

### 改进方向

**1. 每一栏至少扩展到 3-5 个信源**，建议清单：

- AI 热点栏：
  - 保留 Hacker News，但改成拉取更大范围（比如 Top 200）后再过滤打分，而不是 Top 80 里随缘过滤
  - 新增：OpenAI Blog、Anthropic News、Google DeepMind Blog 等官方 RSS（用 `feedparser` 库，大部分官网都有 `/rss` 或 `/blog/rss.xml`）
  - 新增：TechCrunch AI 分类 RSS、The Verge AI 分类 RSS
  - 新增（可选）：Reddit r/MachineLearning、r/LocalLLaMA 的 Top 帖子（Reddit 有免费 JSON API，加 `.json` 后缀即可访问，如 `https://www.reddit.com/r/MachineLearning/top.json?limit=50`）

- 论文精选栏：
  - 保留 Hugging Face Daily Papers
  - **优先修复主题库为空的问题**：检查 `theme_service.py` 里主题是从哪里配置的，前端有没有对应的配置入口，先把用户关注的主题（比如"多模态对齐""RLHF"）配置进去，让 `_build_paper_groups` 里第二段代码真正跑起来
  - 新增：直接对接 arXiv API 按分类（`cs.CL`/`cs.LG`/`cs.CV`/`cs.AI`）拉取最新论文，作为 Hugging Face 之外的补充，弥补"HF Daily Papers 依赖社区投票、可能有偏差或覆盖不全"的问题

- 开源动态栏：
  - 保留 GitHub Trending daily 榜单
  - 新增：按语言分别抓取（现在的实现是抓所有语言混在一起的 daily 榜单，代码里虽然定义了 `_OPEN_SOURCE_CATEGORIES = ["Python", "Rust", "JavaScript", "Jupyter Notebook", "Shell", "其他"]`，但抓取阶段并没有按语言分别请求 `https://github.com/trending/{language}?since=daily`，只是抓完混合榜单后打标签，导致某些语言可能一条都抓不到）
  - 新增：GitHub Trending 的 weekly 榜单作为补充（daily 榜单容易被突发事件影响，weekly 更稳定）

**2. 把"抓取量"和"展示量"解耦**：所有 `_fetch_xxx` 方法里的 `[:6]` 硬编码截断，应该改成"抓取阶段尽量多抓（比如 50-100 条），过滤/去重/打分后再截断到展示所需的数量"，这是下一节要讲的核心改造点。

---

## 二、问题二：缺乏去重和打分机制 —— 确认属实，这是当前最大的短板

### 现状

翻遍 `daily_briefing_service.py` 全文，**完全没有任何去重逻辑，也没有任何自定义打分排序逻辑**。具体表现：

- Hacker News：按 Top Stories 原始顺序（该顺序由 HN 自己的排名算法决定，不完全等于"最新"或"AI 相关性最高"）取前 6 条，代码里唯一的过滤是关键词匹配（`_HN_KEYWORDS`），没有对匹配到的多条做重要性排序。
- Hugging Face Papers：直接按接口返回顺序取前 6 条（该接口本身已经是按热度排的，这点相对还好，但依然没有你自己的二次判断逻辑）。
- GitHub Trending：按页面展示顺序（GitHub 官方页面顺序）取前 6 条。
- **三个信源之间也没有互相去重的机制**：如果同一个开源项目、同一篇论文被不同信源同时提到，或者以后接入多个 RSS 源后同一条新闻被多个媒体转载，现在的代码会原样把重复内容都展示出来。

对照前面拆解出的 Dr.Pie 数据结构，能看到它每条记录都带 `score` 字段（如 92、75、73）和 `attribution` 字段（记录这条内容的信息来源归属，暗示背后有去重合并逻辑），这正是当前系统完全缺失的部分。

这也是"效果不如 Dr.Pie"的核心原因：不是抓不到数据，而是抓到的数据**没有经过任何质量筛选**，热度不同、时效不同、重要性天差地别的内容被同等对待，全靠信源自己的默认排序决定最终展示什么，用户看到的内容质量完全依赖于"信源自己排序算法今天心情好不好"，而不是你自己系统的判断。

### 改进方向

建议新增一个独立模块，比如 `app/services/briefing_ranking_service.py`，在 `_build_briefing()` 抓取完所有原始数据之后、调用 LLM 加工之前插入这一层，分三步：

**第一步：去重**（不需要调用大模型，纯代码逻辑，零成本）

- URL 精确去重：同一个 URL 直接合并，可以用 Python `set()` 或者查 SQLite 里是否已存在过这个 URL（这样还能顺便实现"跨天不重复推荐同一条内容"）。
- 标题相似度去重：用 `rapidfuzz`（比 Python 内置 `difflib` 快很多，建议装这个库）算标题之间的相似度，超过阈值（建议 85 分制里设 80 分左右）就认为是同一事件，只保留信息更完整的一条（比如摘要更长、来源更权威的那条）。
- 建议实现：
  ```python
  from rapidfuzz import fuzz

  def deduplicate(items: list[dict], threshold: int = 80) -> list[dict]:
      kept = []
      for item in items:
          is_dup = any(
              fuzz.token_sort_ratio(item["title"], k["title"]) >= threshold
              for k in kept
          )
          if not is_dup:
              kept.append(item)
      return kept
  ```

**第二步：打分排序**（纯代码规则，零成本，先做这一层再考虑要不要加 LLM 精排）

建议打分公式综合三个信号：

```python
import math
from datetime import datetime, timezone

def compute_score(item: dict) -> float:
    # 1. 来源权威度权重（自己维护一张信源权重表）
    source_weight = SOURCE_WEIGHTS.get(item["source"], 1.0)

    # 2. 原始热度信号归一化（不同信源量纲不同，需要各自归一化到 0-1 再加权）
    raw_metric = extract_numeric_metric(item["metric"])  # 如 "213 points" -> 213
    normalized_metric = min(raw_metric / SOURCE_METRIC_SCALE.get(item["source"], 100), 1.0)

    # 3. 新鲜度衰减（越新分越高）
    hours_ago = (datetime.now(timezone.utc) - item["published_at"]).total_seconds() / 3600
    freshness = math.exp(-hours_ago / 24)  # 24小时半衰期，可调

    return source_weight * (0.6 * normalized_metric + 0.4 * freshness)
```

其中 `SOURCE_WEIGHTS` 建议这样定（可按实际效果迭代调整）：官方博客（OpenAI/Anthropic/DeepMind）> Hugging Face Daily Papers > GitHub Trending > 主流科技媒体 > Hacker News/Reddit 社区讨论。

**第三步：（可选）LLM 精排**，在规则打分排完序、取 Top N（比如 30-50 条候选）之后，再送一次 LLM 做重要性复核和分类，这一步可以复用现有的 `_enrich_items_with_llm` 方法，稍微改造一下 prompt，加一个 `importance_score`（1-100）字段，让 LLM 结合标题和摘要判断"这条内容对 AI 从业者的重要程度"，最终排序 = 规则分 * 0.5 + LLM 分 * 0.5，再取最终要展示的数量（比如每栏 6-10 条）。

**改造后的整体流程会变成**：

```
抓取（每栏尽量多抓，比如 50-100 条原始记录）
  → 去重（URL 精确 + 标题相似度）
  → 规则打分排序（来源权重 + 热度归一化 + 新鲜度衰减）
  → 取 Top N 候选（比如 30 条）
  → LLM 精排 + 分类 + 摘要 + 推荐语（复用现有 _enrich_items_with_llm，稍作扩展）
  → 按最终分数排序，取展示所需数量（比如每栏 6-10 条）写入快照
```

### 📌 可借鉴：技能广场 `morning-briefing` 的打分规则

技能广场有个现成的同类 skill `morning-briefing`（skill_id 9572，作者 maohuafeng，
378 次下载），做的事情和本项目日报高度重合：并行搜三个板块（AI 资讯 / X 热点 / GitHub 开源）
→ 多引擎结果合并 → 权重打分去重 → 按置信度排序输出。

**已安装到本机**：`/Users/sunyanan/DRZIAN/.claude/skills/morning-briefing/SKILL.md`

⚠️ **它本身在本机跑不了**：依赖 `/app/skills/catclaw-search/scripts/catclaw_search.py`，
这是 CatClaw 云端环境路径，本机不存在（已实测确认）。
**所以只借鉴其打分设计，不要直接调用。**

**它的原始加分表**：

| 条件 | 加权 |
|---|---|
| 多个引擎同时返回（每多一个引擎 +1） | +1 ~ +4 |
| 发布时间在今日 / 近 12h 内 | +3 |
| 发布时间在近 24h 内 | +1 |
| 来源权威（官方博客 / TechCrunch / 36氪 / InfoQ） | +3 |
| 来源媒体（虎嗅 / 少数派 / OSChina / The Verge） | +2 |
| 一般来源 | +0 |
| 标题含具体版本号 / 数字 / 公司名（信息密度高） | +1 |
| 无发布时间 / 明显陈旧 | -2 |

去重规则：同 URL 去重；标题相似度 > 80% 时保留分数高的那条。
最终按总分降序，各板块取 Top 5（AI 资讯取 Top 8）。

**三点值得吸收进本项目的设计**：

1. **多信源交叉验证加分（最有价值，本项目原方案没有）**
   同一事件被多个独立信源同时报道 → 说明它确实重要。
   本项目接入多路 RSS 后完全适用：一条新闻若同时出现在 IT之家、Hacker News、
   官方博客，应显著加权。这比只看单一信源的热度数字更可靠，
   能有效压制「某个源自己刷起来但业内并不关心」的伪热点。

2. **信息密度加分**
   标题含具体版本号、参数量、公司名（如 "Claude Opus 5"、"55B MoE"）
   通常比 "浅谈AI的未来" 这类泛化标题更有信息量，值得 +1。
   实现上用正则匹配即可：`r'\d+[BbMK]|\bv?\d+\.\d+|GPT|Claude|Gemini|Llama|Qwen'`。

3. **缺失时间戳要扣分（负向信号）**
   原方案只做正向加分，没考虑「拿不到发布时间」的情况。
   这类条目往往是聚合页、专题页而非具体新闻，应 -2 主动降权。

4. **把置信度显式展示给用户**
   它输出 `置信度 9/10`（算法 = 总分 / 理论最高分）。
   本项目日报卡片也可加这个标记，让用户一眼分辨哪条更可信，
   属于低成本高感知的体验改进。

**整合后的打分函数（在前述 `compute_score` 基础上补充）**：

```python
import re

# 交叉验证：需在去重阶段记录每条内容被几个信源命中
def cross_source_bonus(item: dict) -> float:
    """同一事件被 N 个独立信源报道 → 加分（上限 +4）"""
    return min(item.get("source_hit_count", 1) - 1, 4) * 1.0

def info_density_bonus(title: str) -> float:
    """标题含版本号/参数量/知名公司名 → 信息密度高"""
    pat = r'\d+[BbMK]\b|\bv?\d+\.\d+|GPT|Claude|Gemini|Llama|Qwen|DeepSeek'
    return 1.0 if re.search(pat, title or "", re.I) else 0.0

def missing_time_penalty(item: dict) -> float:
    """无发布时间通常是聚合页/专题页，主动降权"""
    return -2.0 if not item.get("published_at") else 0.0

def compute_score_v2(item: dict) -> float:
    base = compute_score(item)          # 原有：来源权重 × (热度 + 新鲜度)
    return (base
            + cross_source_bonus(item)
            + info_density_bonus(item.get("title"))
            + missing_time_penalty(item))
```

⚠️ **实现前提**：`cross_source_bonus` 依赖去重阶段保留「这条内容被几个源命中」的计数。
所以去重时**不能简单丢弃重复项**，要在合并时累加 `source_hit_count`
并记录 `matched_sources` 列表（后者还能用于前端展示"3 个信源报道"）。

**顺带说明 `morning-briefing` 不值得学的两点**：

- 它的「X/推特热点」板块并非真抓推特，而是用百度/Google 搜
  "推特 X 今日热帖" 这类关键词，拿到的是**中文媒体的二手转述**，
  时效与质量都差一档。本项目应直连一手数据源（详见 `KOL_TWITTER_SOURCING_PLAN.md`）。
- 搜索词里写死了年份（"AI 人工智能 最新 今日 2026"），跨年即失效，是维护隐患。

---

## 三、问题三：缺乏定时跑 —— 实际上代码里已经实现，问题在别处

这一条你的判断和代码现状有出入，需要澄清一下，避免重复造轮子：

### 现状

`crawl_scheduler.py` 里其实已经有一个基于 `APScheduler` 的完整定时任务系统，而且专门有一个函数 `_generate_daily_briefing_job()`（第254行）就是用来定时生成 AI 日报快照的，默认每天 9:00 执行（`_DEFAULT_DAILY_BRIEFING_HOUR = 9`），还支持通过 `set_daily_briefing_time()` 动态修改执行时间。`main.py` 里也确认调用了 `init_scheduler()`，说明只要后端进程是常驻运行的，这个定时任务理论上会生效。

实测也验证了这一点：`cache/daily_briefings/` 目录下有 `2026-07-26.json` 和 `2026-07-27.json` 两份快照，`2026-07-27.json` 的 `generated_at` 是 `2026-07-27T00:13:46+08:00`——**但注意这个时间是凌晨 0 点13分，不是配置的 9 点**，这说明这份快照大概率不是定时任务自动生成的，而是你手动调接口触发的（`get_briefing(refresh=True)`），或者后端在那个时间点重启过导致触发了别的逻辑。

### 真正的问题所在

所以"缺乏定时跑"更准确的表述应该是：**定时机制代码层面存在，但没有证据表明它在持续稳定运行**。可能的原因有几个，建议按顺序排查：

1. **后端进程是否一直在跑**：`APScheduler` 依赖进程常驻，如果你是开发模式下用 `uvicorn --reload` 跑着调试、经常手动重启，或者电脑休眠/网络断开导致进程被杀掉，定时任务自然不会稳定触发。看你项目里有 `scripts/com.zianpapers.backend.plist` 和 `scripts/manage_autostart.sh`，说明已经考虑过用 macOS `launchd` 做开机自启+进程守护，但需要确认这套自启动脚本**是否真的装上了并且在生效**，可以用 `launchctl list | grep zianpapers` 检查。
2. **快照生成的时间点异常**：`00:13` 这个时间点很反常，既不是配置的 `09:00`，也不像是巧合的整点。建议直接翻 `backend/logs/app.log` 或者对应日期的日志文件，搜索 "AI 日报定时生成" 这几个字（对应 `crawl_scheduler.py` 里的日志输出），确认到底是定时任务触发的还是手动调用触发的。
3. **只有单一时间点执行，一天一次可能不够**：即便定时任务本身工作正常，现在只配置了"每天一次"，而 Dr.Pie 这类产品的信息更新频率明显更高（AI 热点这种时效性强的内容，一天只刷新一次会错过很多东西）。建议把"论文精选"和"开源动态"这种更新频率本来就低的信息保持一天一次，但"AI 热点"这类时效性强的信息，参考之前的方案，可以做成"每小时增量抓取写入数据库，每天固定时间点从数据库里挑当天最优质内容生成日报"的两段式，而不是"定时任务触发时才去实时抓取一次"。

4. **默认的 9:00 抓取时间点，与信源本身的活跃时区是错位的，抓到的其实是"半成品"或"前一天沉淀的结果"**：这一点容易被忽略，但影响很大，值得单独展开。

   - **Hugging Face Daily Papers** 是按 **UTC** 自然日切换的榜单，UTC 0 点对应北京时间早上 8 点。也就是说北京时间 9:00 抓取时，"新的一天"其实才刚开始 1 小时，当天能被提交和投票筛选出来的论文必然很少，抓到的大概率是内容稀疏、还没攒够热度的半成品榜单，效果上跟"抓到前一天数据"很接近（虽然技术原理不是抓错日期，而是抓到了刚起步、还不完整的当天数据）。
   - **GitHub Trending** 的 daily 榜单统计口径是"过去 24 小时内 star 增长最多的仓库"，是滚动窗口，不是按自然日重置。而一天中 star 增长最集中的时间段是欧美开发者活跃的白天，对应北京时间的深夜到次日凌晨。北京时间早上 9 点这个点，正是欧美深夜、亚太刚开始活跃的低谷期，此时抓到的 trending 榜单，很大程度上反映的其实是"前一个欧美工作日"积累下来的热度，而不是当天正在发生的变化。
   - **Hacker News** 同理，高质量讨论和投票主要发生在美国用户活跃时段，北京时间早上对应美国深夜到凌晨，9 点抓取同样偏向于"抓到美国前一天讨论沉淀下来的结果"。
   - **结论**：三路信源的活跃高峰基本都集中在**北京时间的晚上到凌晨**（对应欧美的白天到傍晚），如果只保留一次全量抓取，建议把默认抓取时间从 `09:00` 改成 **晚上 23:00 左右**，这样第二天早上打开日报看到的才是"前一晚已经充分沉淀过的精华内容"，而不是"清晨随手抓一把还没攒热乎的半成品"。

5. **不同信源的更新节奏差异很大，不应该用同一个频率整体刷新**：论文精选（按天更新的社区榜单）和开源动态（滚动窗口但变化不算剧烈）一天 1-2 次抓取足够，抓多了没有意义、纯属浪费请求和 LLM 调用成本；但 AI 热点这一路（Hacker News 排名实时变动、官方博客随时可能发文）一天只抓一次很容易错过白天发生的重要事件。

### 改进方向

> **2026-08-08 更新**：第 3 条已完成。第 1、2、4、5 条仍未处理，尤其是「进程是否常驻」
> 「日志确认触发源」这两项排查建议尽快跑一遍，因为本文档撰写时发现的 `00:13` 异常时间点
> 快照，本质原因至今未查明，只是换了个更合理的目标时间点，不代表定时任务本身已被验证稳定运行。

1. 先排查上面三点（进程是否常驻、日志确认触发源、频率是否足够），确认定时任务到底有没有稳定触发，看日志是最快的验证方式。
2. 如果确认是进程没有常驻导致的，优先把 `manage_autostart.sh` 和 `launchd` 的自启动配置跑通，或者部署到服务器上用 `systemd`/`supervisor` 之类的进程守护工具，而不是本地开发环境里跑着调试。
3. ~~**把主力抓取时间点从 `09:00` 调整到 `23:00` 左右**~~ ✅ **已完成（2026-08-08）**：
   `crawl_scheduler.py` 的 `_DEFAULT_DAILY_BRIEFING_HOUR` 默认值已改为 23，
   并通过 `POST /api/v1/scheduler/daily-briefing-schedule` 更新了运行时状态文件
   （`db/crawl_status.json` 中 `daily_briefing_time` 已确认为 `23:00`，调度器日志确认重新调度成功）。
4. **采用分层更新频率，而不是把整个流程简单粗暴地提到更高频率**：
   - 论文精选、开源动态：维持一天 1 次，时间点设在晚上 23:00 左右。
   - AI 热点：拆成"高频轻量抓取 + 低频统一加工"两段。具体做法是新增一个每 1-2 小时跑一次的轻量任务，只做"拉取新内容 → 去重 → 写入本地数据库"，不调用 LLM，成本接近零；日报最终展示快照可以一天生成 2-3 次（比如中午、傍晚、晚上 23 点各一次），每次生成时从数据库里捞取"最近时间窗口内新增的、按热度排序后的内容"，只对这批新增内容跑一次 LLM 摘要加工，这样既保证时效性，又不会让 LLM 调用成本线性增长。
   - 如果暂时不想做增量抓取这么复杂的改造，一个更简单的过渡方案是：把现有"一天一次全量生成"直接改成"一天三次全量生成"（比如 12:00、18:00、23:00），每次都重新走一遍抓取+去重+打分+LLM流程，实现简单，代价是 LLM 调用成本变成原来的 3 倍，但日报这种任务单次调用量本身不大（几十条内容的摘要生成），这个成本增量通常可以接受，可以作为第一步先跑通，之后再评估要不要做增量抓取进一步优化成本。
   - 注意：`get_briefing()` 目前的逻辑是"当天快照已存在就直接读缓存，不重新生成"，如果要支持一天多次刷新，需要同步调整这部分读取逻辑，否则改了定时任务触发频率也不会生效。
5. 增加一路更高频的增量抓取任务（比如每小时跑一次，只抓取 AI 热点这种时效性信源，存入数据库或缓存文件，不用每次都跑完整套 LLM 加工流程），再把每天的日报生成任务改成"从最近 24 小时的增量数据里做去重打分精选"，而不是"临抓取临处理"。

---

## 四、优先级建议（给负责实施的开发/AI 的执行顺序）

1. **最优先**：先解决"抓取量和展示量解耦"的问题，把三个 `_fetch_xxx` 方法里的截断从抓取阶段挪到打分排序之后，哪怕暂时不加新信源、不加复杂打分逻辑，先把 Hacker News 从"取 Top 80 里前 6 条"改成"取 Top 80 里全部匹配的 AI 相关内容，按 points 数排序后取前 N 条"，这一步改动量很小但立竿见影。
2. **第二优先**：实现去重模块（URL 精确去重 + 标题相似度去重），这是防止未来加了更多信源之后出现大量重复内容的地基，必须在扩展信源之前先做好。
3. **第三优先**：扩展数据源，按第一节的清单逐个信源添加，每加一个都要跑一下确认抓取正常、格式统一。
4. **第四优先**：实现规则打分排序模块，替换掉"信源默认顺序"。
5. **第五优先**：排查定时任务实际运行状况，修复自启动/进程守护问题，并考虑把 AI 热点这类高时效性信源改成增量抓取模式。
6. **最后**：修复主题库为空的问题，让"按主题定向追踪 arXiv"这个已经写好但没生效的功能真正跑起来。

每完成一步建议都跑一次 `get_briefing(refresh=True)` 生成新快照，对比前后 JSON 里条目数量、来源多样性、有没有明显重复内容，作为验证效果的手段。


---

# 第 C 部分 · 论文搜索能力升级（待实施）

> **状态：⏳ 待实施。五个硬伤已量化，FTS5 已完成 PoC。**
> 原始文档：`SEARCH_UPGRADE_PLAN.md`

> 问题起点：当前搜索"依赖符号、不够灵活"，无法像百度/Google 那样
> "输入几个关键词就能模糊给出相关内容"。
>
> **结论：判断准确。当前实现本质是「SQL LIKE 字符串匹配」而非「搜索引擎」，
> 存在 5 个硬伤。已用你库中 64,399 篇真实数据完成量化验证与 FTS5 可行性 PoC。**

诊断代码位置：`backend/app/services/paper_service.py`
　　　　　　　`_build_search_sql()` 第 55-110 行、`search_papers()` 第 148 行起

---

## 一、五个硬伤（均已用真实数据验证）

### 1. 只搜标题，摘要完全不参与检索 ⚠️ 最严重

代码只对 `title` 做匹配（第 94 行 `LOWER(title) LIKE :kw_i`），`abstract` 从未进入条件。

| 查询 | 标题命中 | 摘要命中但标题没有（被漏掉） |
|---|---|---|
| `adversarial` | 657 篇 | **1,836 篇** |

**漏掉的比搜到的多 2.8 倍。** 很多论文标题用的是具体方法名（如 "PGD-AT"、"TRADES"），
概念词只出现在摘要里，这类论文当前完全搜不到。

### 2. 多关键词是 OR 而非 AND，噪音极大

第 96 行用 `' OR '.join(kw_conditions)`，意味着关键词越加越宽。

| 查询 `adversarial robustness` | 命中数 |
|---|---|
| 当前 OR 逻辑（含任一词） | 979 篇 |
| 应有的 AND 逻辑（两词都含） | **81 篇** |

**约 92% 是噪音。** 这与主流搜索引擎的直觉完全相反：
Google 默认 AND，加词越多结果越精准；这里加词反而更多更乱。

### 3. 没有相关性排序

`search_papers()` 第 200 行固定按 `(-year, id)` 排序，与匹配程度无关。

实测搜 `adversarial robustness`，排在最前的是：

```
2026 | SSI-GAN: Semi-Supervised Swin-Inspired Generative Adversarial ...
2026 | Robust Graph Fine-Tuning with Adversarial Graph Prompting
```

第一条只是标题里恰好含 "Generative Adversarial Network" 这个固定词组，
与"对抗鲁棒性"研究无关，却因为年份新排在第一。
**排序质量恰恰是搜索引擎的核心价值**，当前完全缺失。

### 4. 不支持词形变化（stemming）

`LIKE %attack%` 能覆盖 attacks 属于巧合（子串包含），但词形一变就失效：

| 查询词 | 当前命中（仅标题） |
|---|---|
| `attacking` | 8 篇 |
| `robustness` | 403 篇（搜 `robust` 又是另一批结果） |

搜索引擎会做词干还原，把 attack / attacks / attacking 归一到同一词根。

### 5. 中文查询完全无法命中英文库

搜"对抗攻击"命中 **0 篇**——库里全是英文标题摘要。
调研时脑中是中文概念，却必须自己先翻译成准确的英文术语才能搜到东西。

### 附带问题：性能隐患

`LIKE '%keyword%'` 前后都有通配符，**SQLite 无法使用索引**。
实测 `EXPLAIN QUERY PLAN` 结果为 `SCAN papers`——每次搜索都是 6.4 万行全表扫描
（当前耗时 33ms，尚可接受，但数据量继续增长会明显劣化）。
表上虽有 `idx_papers_title` 索引，但在此查询模式下完全用不到。

---

## 二、升级方案（三阶段，按性价比排序）

### 阶段一：改造 SQL 逻辑（约 0.5 小时，收益最大）

不引入任何新依赖，仅改 `_build_search_sql()`，即可解决约 80% 的体感问题。

**改动 1：检索字段扩展到 title + abstract + keywords**

```python
# 现状：只搜 title
kw_conditions.append(f"LOWER(title) LIKE :kw_{i}")

# 改为：多字段匹配（注意 abstract 可能为 NULL，需 COALESCE）
kw_conditions.append(
    f"(LOWER(COALESCE(title,'')) LIKE :kw_{i} "
    f"OR LOWER(COALESCE(abstract,'')) LIKE :kw_{i} "
    f"OR LOWER(COALESCE(keywords,'')) LIKE :kw_{i})"
)
```

**改动 2：多关键词由 OR 改为 AND**

```python
# 现状
conditions.append(f"({' OR '.join(kw_conditions)})")
# 改为
conditions.append(f"({' AND '.join(kw_conditions)})")
```

**改动 3：加入简易相关性打分排序**

在 SELECT 中计算得分，标题命中权重高于摘要，命中词数越多分越高：

```sql
SELECT *,
  (CASE WHEN LOWER(title) LIKE :kw_0 THEN 10 ELSE 0 END) +
  (CASE WHEN LOWER(abstract) LIKE :kw_0 THEN 3 ELSE 0 END) +
  ... -- 每个关键词累加
  AS relevance
FROM papers WHERE ... ORDER BY relevance DESC, year DESC
```

⚠️ **注意**：`search_papers()` 第 183 行的 count SQL 是用
`sql.split('WHERE')[1].split('ORDER')[0]` 字符串切割拼出来的，
这种写法很脆弱——**如果 SELECT 里新增了含 "WHERE"/"ORDER" 字样的表达式会直接崩**。
改造时建议顺手把 count 语句改为独立构建，不要依赖字符串切割。

**保留现有能力**：引号精确匹配（`_extract_quoted_strings`）应保留，
作为高级用法；同时建议把默认的 `exact` 参数语义在前端说明清楚。

### 阶段二：SQLite FTS5 全文索引（约 0.5 天，推荐）

SQLite **自带** FTS5 扩展，无需安装任何第三方组件。
已在你的环境实测确认可用（SQLite 3.51.0，FTS5 ✅）。

**PoC 实测结果（在 64,399 篇真实数据上）**

| 指标 | 结果 |
|---|---|
| 建索引耗时 | **2.2 秒**（一次性） |
| 查询耗时 | **5 ms**（对比当前 LIKE 全表扫描 33ms，快约 6.6 倍） |
| `adversarial` 命中 | 657 → **2,756 篇**（摘要参与检索） |
| `attacking` 命中 | 8 → **2,586 篇**（词干还原生效） |
| `robustness` 命中 | 403 → **12,299 篇** |
| 短语搜索 `"adversarial attack"` | 支持，381 篇 |
| 相关性排序 | 内置 **BM25**（搜索引擎标准算法） |

**BM25 排序实测效果**（查询 `adversarial AND robustness`，Top 5）：

```
Manifold-Constrained Adversarial Training for Long-Tailed Robustness
Adversarial Samples Are Not Created Equal
Robustness Meets Uncertainty: Evidential Adversarial Training
Investigating Adversarial Robustness of Multi-modal Large Language Models
Erosion Attack for Adversarial Training to Enhance Semantic Robustness
```

**每一条都真正切题**，对比阶段一之前的"GAN 图像分割"噪音结果，差距非常明显。

**建表语句（PoC 已验证可用）**

```sql
CREATE VIRTUAL TABLE papers_fts USING fts5(
  id UNINDEXED,
  title,
  abstract,
  keywords,
  tokenize="porter unicode61"   -- porter=词干还原, unicode61=多语言分词
);

INSERT INTO papers_fts(id, title, abstract, keywords)
SELECT id, COALESCE(title,''), COALESCE(abstract,''), COALESCE(keywords,'')
FROM papers;
```

**查询语句**

```sql
SELECT p.*, bm25(papers_fts) AS score
FROM papers_fts JOIN papers p ON p.id = papers_fts.id
WHERE papers_fts MATCH :query
ORDER BY score          -- bm25 分数越小越相关，不要加 DESC
LIMIT :limit OFFSET :offset;
```

**落地要点**

1. **字段加权**：FTS5 支持 `bm25(papers_fts, 10.0, 3.0, 1.0)` 分别给
   title / abstract / keywords 设权重，让标题命中更重要。
2. **索引同步**：新论文入库时需同步写 `papers_fts`。
   推荐用 SQLite 触发器自动同步（INSERT / UPDATE / DELETE 各一个），
   避免在业务代码里到处补写，容易遗漏。
   ⚠️ 特别注意 `theme_ingest_service._upsert_paper()` 这类直接写库的路径。
3. **查询语法转换**：用户输入的自然语言要转成 FTS5 语法
   （空格分词后用 `AND` 连接；引号内容保留为短语查询）。
   需要转义 FTS5 保留字符（`"` `*` `(` `)` `:` `^` `-`），否则用户输入特殊字符会报语法错。
4. **多库一致性**：当前仅 `arxiv.db` 有数据，其余会议库为空。
   若后续填充，需为每个库分别建 FTS 表。
5. **降级兜底**：FTS 查询异常时回退到阶段一的 LIKE 逻辑，保证搜索永远可用。

### 阶段三：语义检索（1-2 天，解决中文查询）

解决"搜中文命中英文论文"以及"换个说法就搜不到"的问题。
例如搜「对抗攻击」应能命中 adversarial attack，搜「模型鲁棒性」应能命中 robustness。

**已有基础设施可复用**：`~/Library/Application Support/dr-pie/kb-cache/` 下已存在
`vec.db` 与 `vec-manifest.json`，说明向量检索此前已有规划，可参考其结构。

**实现路径**

1. 选用支持中英文的轻量向量模型（如 `bge-small-zh-v1.5` 或 `multilingual-e5-small`），
   本地推理即可，无需外部 API。
2. 对 `title + abstract` 编码为向量，存入 `vec.db`。
   6.4 万篇的编码是一次性成本，视机器性能约几十分钟到数小时。
3. 查询时同样编码，用余弦相似度取 Top-K。
4. **混合检索（推荐）**：把 FTS5 的 BM25 分数与向量相似度加权融合
   （业界常用 RRF, Reciprocal Rank Fusion），
   兼顾关键词精确性与语义泛化能力，效果优于单独使用任一种。

**建议**：此阶段等前两阶段稳定后再做。前两阶段是"从不可用到可用"，
这一阶段是"从可用到好用"，投入产出比相对较低。

---

## 三、实施建议

| 阶段 | 工作量 | 预期效果 | 优先级 |
|---|---|---|---|
| 一、SQL 逻辑改造 | 0.5 小时 | 解决 80% 体感问题，零新依赖 | ⭐ 立即做 |
| 二、FTS5 全文索引 | 0.5 天 | 达到"及格搜索引擎"水准，性能提升 6 倍 | ⭐ 强烈推荐 |
| 三、语义检索 | 1-2 天 | 支持中文查询与近义表达 | 后续考虑 |

**推荐路径**：一 + 二 合计不到一天，就能把搜索从"字符串匹配"提升到"真正的搜索"。

### 验收测试用例

改造后建议用这几个查询各测一次，对比改造前后的结果数量与 Top10 质量：

1. `adversarial robustness` —— 验证 AND 逻辑与相关性排序（改造前 979 条噪音）
2. `PGD` —— 验证摘要参与检索（缩写常只在摘要出现）
3. `attacking` —— 验证词干还原（改造前仅 8 条）
4. `"adversarial examples"`（带引号）—— 验证短语精确搜索仍可用
5. 输入 `test" OR 1=1 --` 之类特殊字符 —— 验证 FTS5 语法转义不报错
6. 空查询 / 单字符查询 —— 验证边界不崩
7. 推送新论文后立即搜索 —— 验证 FTS 索引同步生效（易遗漏项）


---

# 第 D 部分 · 论文引用次数获取（已实施）

> **状态：✅ 已实施（2026-08-08）。方案已实测跑通，含 arXiv 与非 arXiv 两条路径。**
> 原始文档：`CITATION_COUNT_PLAN.md`
>
> **实现落地说明**：新建 `backend/app/services/citation_service.py`，完整实现下方方案的
> 三级降级查询（DOI → arXiv ID → 标题匹配）+ 指数退避重试；`papers` 表新增
> `citation_count`/`influential_citation_count`/`doi`/`venue`/`citation_source`/`citation_updated_at`
> 六个字段（`backend/app/core/database.py` 的 `INIT_SQL["citation_fields"]`）；
> 集成到 `POST /api/v1/papers/{paper_id}/citation`（单篇同步查询）、
> `POST /api/v1/papers/citations/batch-refresh`（批量后台任务，同一时间仅一个任务运行）、
> `POST /api/v1/papers/citations/batch-refresh/pause`（暂停）、
> `GET /api/v1/papers/citations/batch-refresh/status`（查询进度）四个端点。
> 已实测对库中真实论文发起查询，成功获取引用数（`citationCount=3`）并正确写回数据库、
> 通过详情接口读出；批量任务的互斥启动与暂停机制也已验证。
> 以下方案正文保留作为实现依据，与实际代码一致，无需再改。

> 问题：ZIAN 系统能否获取论文引用次数？arXiv 论文与非 arXiv 论文（会议正刊/期刊）分别怎么查？
>
> **结论：arXiv API 完全不提供引用数，必须接外部学术图谱 API。
> 推荐 Semantic Scholar，其 `/paper/search/match` 接口可同时覆盖 arXiv 与非 arXiv 论文。
> 所有结论均已实测验证。**

---

## 零、最终方案与实测补充（2026-08-07）

> 本节补充技能广场调研结果与关键实测数据，**§四「限流是最大约束」的结论需要修正**：
> 限流可以用指数退避重试解决，不必然需要申请 API Key。

### 0.1 技能广场调研：有可参考实现，但需改造

搜索关键词 `semantic scholar` / `论文 学术 citation`，找到两个相关 skill：

| Skill | 下载量 | 与本需求的关系 |
|---|---|---|
| `ai-talent-graph`（id 3756，作者 luosong03） | 943 | ✅ **最对口**，内置 `semantic_scholar.py` + `openalex_api.py` 独立封装 |
| `arxiv-paper-review`（id 22338，作者 wupeilin02） | 153 | 论文检索与解读为主，引用数非其重点 |

**已安装**：`/Users/sunyanan/DRZIAN/.claude/skills/ai-talent-graph/`

**其实现的可取之处与不足**：

```python
# semantic_scholar.py —— 只有固定间隔限速，没有 429 重试
self.min_interval = 1.0   # 保守限速 1s
def _rate_limit(self):
    elapsed = time.time() - self.last_request_time
    if elapsed < self.min_interval:
        time.sleep(self.min_interval - elapsed)
```

⚠️ **不足**：实测证明 S2 无 Key 时**即使 1 秒间隔仍会触发 429**，
该实现遇限流直接吞异常返回空列表（`except: return []`），会静默丢数据。
**照抄会导致大批论文查不到却无感知。**

✅ **可取**：`openalex_api.py` 使用 `mailto` 进入 polite pool，
`min_interval` 设为 **0.1 秒（约 10 请求/秒）**，比 S2 快两个数量级。

### 0.2 关键实测一：指数退避重试有效，可不申请 API Key

对 S2 加入指数退避（429 时等待 2^i 秒重试，最多 5 次）后实测：

| arXiv ID | 结果 | 重试次数 |
|---|---|---|
| 1512.03385 (ResNet) | 引用 235,637 / 有影响力 32,660 | **1 次即成功** |
| 1810.04805 (BERT) | 引用 119,018 / 有影响力 22,744 | **0 次** |

**结论**：429 是可恢复的瞬时限流，退避重试即可稳定拿到数据。
§四中「必须申请 API Key」应修正为「**小批量可不申请；批量刷库时申请 Key 更高效**」。

### 0.3 关键实测二：OpenAlex polite pool 不限流

连续请求 5 个 work ID，间隔仅 100ms：

```
[2] 引用   45,171 | Densely Connected Convolutional Networks
[3] 引用  224,735 | Deep Residual Learning for Image Recognition
成功 3/5，总耗时 36.1s —— 全程无 429
```

（2 例失败为网络超时与 ID 不存在，**非限流**。）
注意 ResNet 拿到 224,735 —— 是 **CVPR 正刊版**，非 arXiv 预印本版，符合预期。

⚠️ **但 OpenAlex 定位 arXiv 论文不可靠**：实测
`works/doi:10.48550/arXiv.1706.03762` 返回 404，
`filter=doi:...arxiv...` 命中 0 条。**arXiv 论文不要走 OpenAlex。**

### 0.4 关键实测三：非 arXiv 论文用 `search/match` 完全可行

```
Deep Residual Learning for Image Recognition
  → 2015 | 引用 235,637 | matchScore=150
    venue=Computer Vision and Pattern Recognition | DOI=10.1109/cvpr.2016.90

ImageNet Classification with Deep Convolutional Neural Networks
  → 2012 | 引用 130,624 | matchScore=161
    venue=Communications of the ACM | DOI=10.1145/3065386
```

两条均**准确命中正刊版**（CVPR / CACM）而非预印本，且**顺带回填了 DOI**，
可写回本地库作为后续查询的稳定关联键。两次均 0 重试。

### 0.5 最终落地方案：双路径 + 退避重试

```
┌─ 论文有 arXiv ID（本项目 64,617 篇均属此类）
│    → S2  GET /paper/arXiv:{id}（剥离 v1/v2 版本后缀）
│    → 失败则降级到标题匹配
│
└─ 非 arXiv 论文（会议正刊 / 期刊）
     ├─ 有 DOI → S2  GET /paper/DOI:{doi}          最准
     ├─ 无 DOI → S2  GET /paper/search/match?query={title}
     │            检查 matchScore，过低则标记待确认
     └─ 仍失败 → OpenAlex 按标题兜底（限流宽松，但需本地校验标题相似度）

统一要求：所有 S2 请求包一层指数退避（429 → 2/4/8/16s，最多 5 次）
```

**参考实现骨架**（已实测验证）：

```python
import time, urllib.request, urllib.error, json

S2 = "https://api.semanticscholar.org/graph/v1"
FIELDS = "title,year,venue,citationCount,influentialCitationCount,externalIds"

def s2_get(path: str, max_retry: int = 5):
    """指数退避重试。429 可恢复，实测 1-2 次重试即成功。"""
    for i in range(max_retry):
        try:
            req = urllib.request.Request(f"{S2}/{path}",
                                         headers={"User-Agent": "ZIAN/1.0"})
            return json.loads(urllib.request.urlopen(req, timeout=25).read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(2 ** i)      # 1,2,4,8,16 秒
                continue
            raise
    raise RuntimeError("S2 重试耗尽")

def fetch_citation(paper: dict) -> dict | None:
    """按优先级降级查询；失败返回 None，不写入脏数据。"""
    # 1. arXiv ID（注意剥离 v1/v2 后缀）
    if aid := paper.get("arxiv_id"):
        aid = aid.split("v")[0]
        try:
            return s2_get(f"paper/arXiv:{aid}?fields={FIELDS}")
        except Exception:
            pass
    # 2. DOI
    if doi := paper.get("doi"):
        try:
            return s2_get(f"paper/DOI:{doi}?fields={FIELDS}")
        except Exception:
            pass
    # 3. 标题精确匹配
    import urllib.parse
    q = urllib.parse.quote(paper["title"])
    try:
        d = s2_get(f"paper/search/match?query={q}&fields={FIELDS}")
        hit = (d.get("data") or [None])[0]
        # matchScore 过低视为误匹配，宁可不写也不写错
        if hit and hit.get("matchScore", 0) >= 80:
            return hit
    except Exception:
        pass
    return None
```

⚠️ **matchScore 阈值 80 是初始经验值**：实测正确匹配得分在 150-161，
建议先跑 20-50 篇观察实际分布再定，避免误杀或误收。

### 0.6 与原方案的差异

| 项 | 原 §四结论 | 修正后 |
|---|---|---|
| API Key | 必须申请，否则几十小时 | 小批量可不申请；退避重试即可。批量刷库再申请 |
| OpenAlex 定位 | 可作兜底 | arXiv 论文**不要**用（实测 404）；仅非 arXiv 标题兜底 |
| 主力方案 | 未明确 | **S2 三级降级：arXiv ID → DOI → search/match** |

---

## 一、arXiv API 不提供引用数（已验证）

拉取原始 XML 响应逐字段检查，单条 `<entry>` 仅包含：

```
id, title, summary, author/name, category, published, updated, link, arxiv:comment
```

**无任何 cite/citation 相关字段。** arXiv 是预印本仓库，只负责存储分发，不做引文索引。

同时确认：`papers` 表当前也没有任何引用相关字段
（现有字段中无 `citation_count` / `cited_by` 等）。

---

## 二、核心难点：非 arXiv 论文如何定位

arXiv 论文有稳定的 arXiv ID 可直接查询，而会议正刊/期刊论文没有。
可用的定位方式有三种，**实测下来质量差异极大**。

### 方式 A：按 DOI 查询 —— 最准，但前提是有 DOI ✅

```bash
GET https://api.semanticscholar.org/graph/v1/paper/DOI:10.1109/CVPR.2016.90?fields=title,year,venue,citationCount
→ {"title":"Deep Residual Learning for Image Recognition",
   "venue":"Computer Vision and Pattern Recognition","year":2015,"citationCount":235487}
```

**问题**：实测你库中 `papers` 表**没有 DOI 字段**，现有 64,617 篇均为 arXiv 来源。
若后续导入 CVPR/ICML 等会议正刊数据，应当同时采集 DOI，这是最可靠的关联键。

### 方式 B：OpenAlex 标题搜索 —— 召回不可靠，不推荐作为主方案 ❌

实测连续 3 次查询**全部匹配错误**：

| 查询 | OpenAlex 返回 | 实际应为 |
|---|---|---|
| Attention Is All You Need | 2025 年同名 preprint，6,599 次 | 2017 原作，18 万+ 次 |
| BERT: Pre-training... | "FAD-BERT" 完全无关论文，59 次 | NAACL 2019，11 万+ 次 |

尝试过 `filter=title.search:`、`search=` 两种参数，配合本地标题归一化 + 相似度校验
（difflib ≥0.92 / ≥0.85）后，Attention 原作**仍不在候选集中**，BERT 严格匹配 0 条。
说明其召回本身存在问题，不适合作为主力方案。

### 方式 C：Semantic Scholar `/paper/search/match` —— 推荐方案 ✅✅

这是 S2 专为「已知完整标题、找唯一对应论文」设计的接口，实测效果最好：

```bash
GET https://api.semanticscholar.org/graph/v1/paper/search/match
    ?query=BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding
    &fields=title,year,venue,citationCount,externalIds
```

返回：

```json
{"data":[{
  "title":"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
  "venue":"North American Chapter of the Association for Computational Linguistics",
  "year":2019, "citationCount":118948, "matchScore":241.34,
  "externalIds":{"DOI":"10.18653/v1/N19-1423","ArXiv":"1810.04805",
                 "ACL":"N19-1423","DBLP":"journals/corr/abs-1810-04805","MAG":"2951055169"}
}]}
```

三个关键优势：

1. **准确命中会议正刊版**（NAACL 2019，非 arXiv 预印本版）
2. **返回 `matchScore` 置信度**，可设阈值过滤低质量匹配
3. **一次返回全部外部 ID**（DOI / ArXiv / ACL / DBLP / MAG），
   可顺带回填库中缺失的 DOI，为后续查询建立稳定关联键

---

## 三、⚠️ 版本歧义陷阱（必须处理）

同一篇论文在学术图谱中常有**多条记录**：预印本版与正刊版分别计数。
OpenAlex 实测数据：

| 版本 | 类型 | 引用数 |
|---|---|---|
| CVPR 2016 正刊 | conference-paper | **224,683** |
| arXiv 1512.03385 预印本 | preprint | 4,757 |

**相差 47 倍。** 若匹配到错误版本，引用数将严重失真。

**应对策略**：

- 优先使用 `/paper/search/match`（它已做过版本合并，倾向返回正规发表版）
- 落库时**同时记录 `venue` 和数据来源 ID**，便于事后核查匹配是否正确
- 对 `matchScore` 设阈值（建议先观察实际分布再定），低于阈值的标记为「待人工确认」
- 不要用「按引用数降序取第一条」这种朴素策略——实测反而会放大误匹配

---

## 四、⚠️ 限流是最大工程约束（实测数据）

**无 API Key 时限流极紧**，这是实测中最重要的发现：

- 连续请求立即返回 `429 Too Many Requests`
- 等待 30 秒后第 1 次仍 429，第 2 次才成功
- 批量接口 `/paper/batch`（一次可传多个 ID）同样被限流拒绝
- 实测节奏约为**每几秒仅允许 1 次请求**，连做对比测试都难以完成

**按此速率给 64,617 篇全量补引用数需要数十小时。**

**建议**：

1. **务必申请免费 API Key**（[官方申请表单](https://www.semanticscholar.org/product/api#api-key-form)，
   提交即可），可显著提高配额并解锁 `/paper/batch` 批量接口（一次最多 100 篇 ID）。
2. **不要全量刷库**。优先只处理：
   - 主题库中的论文（用户真正关注的）
   - 新推送进来的论文（在 ingest 流程中顺带获取）
3. 必须实现**指数退避重试**，遇 429 自动等待重试，不可直接失败。

---

## 五、落地方案

### 5.1 数据库字段（新增）

```sql
ALTER TABLE papers ADD COLUMN citation_count INTEGER;             -- 总引用数
ALTER TABLE papers ADD COLUMN influential_citation_count INTEGER; -- 有影响力引用数
ALTER TABLE papers ADD COLUMN doi TEXT;                           -- 回填的 DOI（关联键）
ALTER TABLE papers ADD COLUMN venue TEXT;                         -- 发表venue（用于核查匹配）
ALTER TABLE papers ADD COLUMN citation_source TEXT;               -- 数据来源：s2 / openalex
ALTER TABLE papers ADD COLUMN citation_updated_at TIMESTAMP;      -- 更新时间（引用数会变）
CREATE INDEX idx_papers_citation ON papers(citation_count DESC);
```

**`influential_citation_count` 值得重点关注**：S2 提供的这个指标剔除了「顺带提一句」
式的引用，比总引用数更能反映真实学术影响力（Attention 论文：总引用 187,498，
有影响力引用 20,468）。用于论文排序时可能比总引用数更合理。

### 5.2 查询策略（按优先级降级）

```
1. 有 DOI          → GET /paper/DOI:{doi}                 最准
2. 有 arXiv ID     → GET /paper/arXiv:{id}                准确，去掉 v1/v2 版本后缀
3. 仅有标题        → GET /paper/search/match?query={title} 推荐，检查 matchScore
4. 以上均失败      → 标记 citation_source=null，不写入错误数据
```

⚠️ **注意**：库中 arXiv ID 形如 `2303.11366v4`，查询前需**剥离版本号后缀**。

### 5.3 服务实现要点

新建 `app/services/citation_service.py`：

- 复用项目已有的 `core/rate_limiter.py` 做限流控制
- 实现指数退避（429 → 等待 2/4/8/16 秒重试，最多 4 次）
- 单篇失败不中断整批，记录失败原因（参考 `theme_ingest_service` 已有模式）
- 有 API Key 时走 `/paper/batch`（100 篇/次），无 Key 时降级为单篇串行

### 5.4 与现有流程集成

**集成点一：ingest 流程**
在 `theme_ingest_service` 的 Stage 3（LLM 总结）之后增加一个可选 Stage，
为新入库论文获取引用数。建议做成开关 `fetch_citations: bool = False`，
默认关闭（避免拖慢推送速度），用户按需开启。

**集成点二：定时刷新**
引用数是动态变化的，需周期性更新。可复用现有 `crawl_scheduler`，
新增一个月度任务，只刷新「主题库中的论文」且 `citation_updated_at` 超过 30 天的记录。

**集成点三：前端展示**
论文卡片增加引用数标签；主题详情页支持「按引用数排序」，
这对判断某个研究方向下哪些是奠基性工作非常有用。

---

## 六、备选数据源对比

| 数据源 | 费用 | 需 Key | arXiv 查询 | 标题查询 | 实测评价 |
|---|---|---|---|---|---|
| **Semantic Scholar** | 免费 | 建议申请 | ✅ 直接支持 | ✅ `/search/match` 准确 | **推荐主力** |
| OpenAlex | 免费 | 否（建议带 mailto） | ⚠️ 需 DOI 形式 | ❌ 实测召回差 | 可作交叉校验 |
| Crossref | 免费 | 否 | ❌ 仅收录有 DOI 的 | ⚠️ 一般 | 仅适合期刊论文 |
| Google Scholar | — | — | — | — | ❌ 无公开 API，禁止爬取 |

**注**：OpenAlex 虽然标题搜索质量差，但**按 DOI 精确查询是可靠的**，
且限流远比 S2 宽松。可作为「S2 限流时的兜底」或「数据交叉校验」使用。

---

## 七、建议实施顺序

1. **先加字段 + 实现 `citation_service`**，用 10-20 篇小样本验证匹配准确率
   （重点检查是否出现版本歧义误匹配）
2. **申请 S2 API Key**，接入批量接口
3. **仅对主题库论文补引用数**，验证前端展示与排序效果
4. 稳定后再考虑扩大范围与定时刷新

**验收测试用例**：

- 经典 arXiv 论文（如 1706.03762）—— 验证 arXiv ID 路径
- 会议正刊论文（如 ResNet CVPR 版）—— 验证 DOI / 标题路径，**确认不是预印本版的低引用数**
- 标题含特殊字符/公式的论文 —— 验证 URL 编码正确
- 编造的假标题 —— 验证低 matchScore 被正确拒绝，不写入脏数据
- 连续请求 30 篇 —— 验证限流退避机制生效，不中途崩溃


---

# 第 E 部分 · AI KOL 推特动态获取（阻塞中）

> **状态：🚫 阻塞。缺外网代理，非成本问题。已给出替代信源方案。**
> 原始文档：`KOL_TWITTER_SOURCING_PLAN.md`

> 问题：Dr.Pie 日报中的 "Follow Builders" 一路（@swyx、@levie、@garrytan、@rauchg 等
> AI 圈 KOL 的推特动态）该如何获取？
>
> **核心结论：在你当前的网络环境下，所有 Twitter/X 相关途径均不可达（实测全部超时）。
> 且自 2023 年起 X 已无免费官方 API。建议放弃这一路，用等价的可达信源替代——
> 实测这些替代源全部可用，且能覆盖 KOL 动态的大部分信息价值。**

---

## 零、重要修正（后续调研补充）

> ⚠️ 本节写于全文之后，**修正了 §1.3 与 §三 中「必须付费 100 美元/月」的判断**。
> 阅读时以本节为准。

### 0.1 Dr.Pie 的真实实现方式：借用浏览器登录态，不是买 API

学城文档《20260605 推特日报》（`km.sankuai.com/collabpage/2766917056`）
在《说明与限制》第一条明确写了：

> 本次使用 **Chrome 插件访问用户现有 X 登录态**，优先阅读「正在关注」时间线，
> 并使用 X 搜索 `filter:follows` 做补充。X 页面可正常访问，未遇到登录、验证码或明显限流拦截。

这解释了之前分析中的所有疑点：

- 为什么能拿到「获超 6600 次点赞」这类精确互动数据 —— 页面上本来就显示
- 为什么固定覆盖 26 个账号 —— 那就是该用户的「正在关注」列表
- 为什么中文摘要通顺 —— X 页面自带机器翻译（报告自己也承认"大量英文推文由 X 自动机器翻译成中文"）

**该方式的固有局限（报告自述）**：X 时间线是算法抽样 + 滚动分页，
无法保证覆盖关注账号 24 小时内的全部推文；且依赖机器翻译，存在偏差。
完备性不如 API，但胜在零成本。

### 0.2 技能广场现成 skill 实测结果

| Skill | 下载量 | 方式 | 本机实测 |
|---|---|---|---|
| `x-twitter-scraper`（id 29753） | 134 | X GraphQL + guest token，**无需账号、免费** | ❌ `错误: timed out` |
| `all-net-search-read`（id 3989） | 5833 | Twitter 部分即封装 `x-twitter-scraper` | ❌ 同上（同一底层） |
| `morning-briefing`（id 9572） | 378 | 用百度/Google 搜"推特热帖"关键词 | ⚠️ 拿到的是二手转述，非推特原文 |

**均已安装到** `/Users/sunyanan/DRZIAN/.claude/skills/`。

`x-twitter-scraper` 失败原因已精确定位：它第一步需请求
`api.twitter.com/1.1/guest/activate.json` 获取 guest token，
单独 curl 该端点 15 秒超时返回 `000`，而同一时刻 `github.com` 返回 200 —— **是网络层不通，非脚本缺陷**。

两个 skill 的文档本身也都声明了这个前提：
`x-twitter-scraper` 的 Gotchas 首条即「沙箱必须走代理，直连 x.com 可能超时，使用前设置 `X_PROXY`」；
`all-net-search-read` 亦标注「`x_scraper.py` requires `HTTP_PROXY` in environments where direct X access is blocked」。
**它们本就是为有代理的环境设计的。**

### 0.3 关键修正：不需要付费 API，只需要一个代理出口

`x-twitter-scraper` 使用的 guest token 是 X 官方为未登录访客提供的**免费**机制，
**不涉及 100 美元/月的 API 订阅**。因此 §1.3 与 §三 方案 A 中「必须付费」的表述应修正为：

> **真正的瓶颈只有一个：能出外网的 HTTP 代理。拿到代理后，
> `export X_PROXY=http://<host>:<port>` 即可零成本运行。**

其能力边界（文档自述，属 guest token 固有限制，非配置问题）：

- timeline 仅返回最近约 20 条，**无法翻页拉取历史**
- `search` 命令在 guest token 下几乎无效（SearchTimeline endpoint 高度受限，需登录 cookie）
- 置顶推文不在 timeline 中，需先调 profile 取 `pinned_tweet_ids_str` 再逐条获取
- GraphQL query ID 会被 X 不定期更新，失效时需删 `scripts/.x_config.json` 并重跑 `setup.sh`

### 0.4 代理连通性实测（2026-08-07）

| 环境 | x.com | api.twitter.com | 对照组 | 代理配置 |
|---|---|---|---|---|
| **本机 Mac** | ❌ 000 | ❌ 000 | github.com ✅ 200<br>arxiv.org ✅ 200 | 无环境变量代理、无系统代理，<br>本地常见端口（7890/1087/8118/3128/8080）全部无响应 |
| **codelab-mingjun** | ❌ 000 | ❌ 000 | github.com ❌ 000<br>pip.sankuai.com ✅ 200 | 无任何 proxy 环境变量；<br>探测 `proxy.sankuai.com:3128` 等候选均不可达 |

两台环境均无可用外网代理，因此**当前无法抓取 X**。

> 💡 **额外发现**：本轮测试中 `huggingface.co` 也返回 000（此前为 200）。
> 若非临时波动，将影响日报「论文精选」一路（依赖 HF Daily Papers），需持续关注。

### 0.5 后续可行动作

1. **找到可用代理是唯一前置条件**。线索：项目内 `hfd-download`、
   `airgap-benchmark-fetch` 两个 skill 均要求在远程服务器配置 `http_proxy`
   才能下载 HuggingFace 模型，但地址写作 `<PROXY_HOST>:<PROXY_PORT>` 占位符——
   **说明代理需另行申请**。若此前曾在 codelab 服务器成功下载过 HF 模型，
   当时使用的代理地址即为可用出口，填入 `X_PROXY` 即可。
2. 若能拿到代理 → 用 `x-twitter-scraper`，零成本，但受 20 条上限约束。
3. 若需完整「正在关注」时间线 → 走 Dr.Pie 的 Chrome 登录态方案，
   需本机有已登录 X 的浏览器 + 网络可达。
4. 在此之前 → 按 §二 用 Hacker News + 官方博客 RSS 等可达源覆盖。

---

## 一、可行性实测结果（关键）

### 1.1 所有 Twitter/X 途径均不可达

| 途径 | 实测结果 | 说明 |
|---|---|---|
| `x.com` | **000（连接失败）** | 网络层不可达 |
| `api.twitter.com` | **000** | 官方 API 域名不可达 |
| `nitter.net` / `nitter.poast.org` / `nitter.privacydev.net` | **000** | 公共实例全部失效 |
| `rsshub.app`（官方实例） | **000** | 整站不可达 |
| `cdn.syndication.twimg.com`（旧嵌入接口） | **000** | 不可达 |

### 1.2 排除误判：这不是"服务挂了"，是网络限制

为确认是网络问题而非服务故障，做了连通性基线对比：

| 站点 | HTTP | 结论 |
|---|---|---|
| google.com | 200 | ✅ 外网正常 |
| export.arxiv.org | 200 | ✅ 正常 |
| api.semanticscholar.org | 429（限流） | ✅ 连得上 |
| **x.com / api.twitter.com** | **000** | ❌ 仅 Twitter 系被阻断 |
| **rsshub.app / nitter.net** | **000** | ❌ 同样不可达 |
| reddit.com | 000 | ❌ 也不可达 |

**判断明确**：外网整体通畅，但 Twitter/X 及其镜像、RSSHub、Reddit 在当前网络环境下被阻断。

### 1.3 即使网络可达，官方 API 也已收费

补充说明历史背景，避免后续走弯路：

- 2023 年 2 月起 X 关闭免费 API，现最低 **Basic 档约 $100/月**（1 万条推文/月）
- 2024 年 X 封杀了 Nitter 依赖的 guest token 机制，**Nitter 项目已归档停止维护**，
  公共实例大规模关停——这与本次实测结果一致
- Google Scholar 式的爬取在 X 上同样不可行：需登录、有严格反爬、且违反 ToS

---

## 二、结论与建议：放弃这一路，用替代源覆盖

### 2.1 为什么可以放弃

回顾 Dr.Pie 的数据结构，"Follow Builders" 抓的是 KOL 对新产品、新模型的**即时点评与爆料**。
这类信息的价值在于「快」和「个人视角」，但存在两个替代路径：

1. **重要信息终会沉淀**：KOL 推特上的爆料，若真的重要，几小时内会出现在
   Hacker News 讨论、科技媒体报道或官方博客中
2. **部分 KOL 有博客/newsletter**：swyx 本人就运营 Latent Space（AI 领域知名 newsletter），
   内容比推文更完整，且**有标准 RSS**

### 2.2 实测可用的替代信源（均已验证）

| 信源 | 端点 | 实测 | 覆盖的信息类型 |
|---|---|---|---|
| **Hugging Face Daily Papers** | `huggingface.co/api/daily_papers` | ✅ 200，返回 50 篇带 upvotes | 论文热度（社区投票） |
| **Hacker News** | `hacker-news.firebaseio.com/v0/topstories.json` | ✅ 200 | 行业讨论、爆料沉淀地 |
| **OpenAI Blog** | `openai.com/blog/rss.xml` | ✅ 200（需跟随 307 重定向） | 官方发布 |
| **Anthropic News** | `anthropic.com/news` | ✅ 200 | 官方发布 |
| **Google AI Blog** | `blog.google/technology/ai/rss/` | ✅ 200 | 官方发布 |
| **arXiv RSS** | `arxiv.org/rss/cs.AI` | ✅ 302→可用 | 最新论文 |
| **GitHub Trending** | `github.com/trending` | ✅ 200 | 开源动态 |

**Hacker News 是替代 KOL 推特的关键**：AI 圈的重要爆料、产品发布、技术争论
几乎都会在 HN 上被讨论，且自带 points 投票作为热度信号，
恰好补上「打分排序」所需的原始信号。

### 2.3 建议补充的 KOL 替代源（newsletter/博客）

这些能部分还原「个人视角点评」的价值，且多数有 RSS：

- **Latent Space**（swyx 运营）—— AI 工程领域深度内容
- **Import AI**（Jack Clark，Anthropic 联创）—— 每周 AI 政策与研究综述
- **The Batch**（Andrew Ng / DeepLearning.AI）—— 每周 AI 要闻
- **Ahead of AI**（Sebastian Raschka）—— 技术深度解读
- **Simon Willison's Blog** —— LLM 实践观察，更新频繁

> ⚠️ 上述源的可达性**尚未逐一实测**（多为 Substack 托管，通常可达），
> 接入前建议先用 `curl -sL -o /dev/null -w "%{http_code}"` 逐个验证。

---

## 三、如果确实必须拿到推特数据

按成本与可行性排序，供你权衡：

### 方案 A：X 官方 API + 网络代理（唯一合规稳定方案）

- 成本：Basic 档约 $100/月起
- 前提：需解决网络可达性（公司网络环境下需评估合规性）
- 接口：`GET /2/users/by/username/{username}` 取 user_id，
  再 `GET /2/users/{id}/tweets` 取时间线
- **注意**：1 万条/月的配额，若追踪 20 个 KOL、每人日均 10 条，
  月消耗约 6000 条，配额尚可但不宽裕

### 方案 B：自建 RSSHub 实例 + 代理

- RSSHub 可自部署（Docker 一条命令），但其 Twitter 路由**同样依赖 X 的接口**，
  在 X 收紧后稳定性差，且仍需解决网络问题
- 综合评价：投入产出比低，不推荐

### 方案 C：第三方数据商（如 Apify、TwitterAPI.io 等）

- 按量付费，无需自己处理反爬
- 风险：数据合规性存疑，服务稳定性依赖第三方，长期成本不可控

**我的建议**：先按 §2 用替代源把日报做起来，验证整体链路与内容质量。
KOL 推特这一路投入产出比最低（唯一有成本、有合规风险、且当前网络不可达），
等前面几路稳定运行后，再评估是否值得为它单独投入。

---

## 四、对现有系统的落地建议

结合你 `ZIAN-Papers-refactored` 的现状（`daily_briefing_service.py` 目前
AI 热点仅接了 Hacker News 单一信源）：

1. **短期**：把 §2.2 中已验证可达的官方博客 RSS 接进去
   （OpenAI / Anthropic / Google AI），用 `feedparser` 统一解析，
   这一步零成本且立即提升信息覆盖面
2. **中期**：补充 §2.3 的 newsletter 源，逐个验证可达性后接入
3. **长期**：若确有必要，再评估方案 A

**实现提示**：新增信源时，应同步实现之前 `AI_DAILY_BRIEFING_DIAGNOSIS_AND_PLAN.md`
中提出的去重与打分机制——信源越多，重复内容与噪音问题越突出，
否则加了源反而体验变差。
