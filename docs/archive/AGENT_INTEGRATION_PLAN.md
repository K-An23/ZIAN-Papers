# Agent 调研结果自动入库联动方案

> 目标：在 CatPaw（或任意 Agent）里做完文献调研后，把调研到的论文自动推送到本系统，
> 在「会议论文集」界面以卡片形式展示。
>
> **结论先行：完全可以做到，而且你的系统已经具备 90% 的基础设施，
> 不需要改动前端，不需要新建数据表，主要工作量只是写一个推送脚本。**

---

## 一、可行性判断：现有系统已经具备什么

我查了一遍代码，联动所需的几个关键能力**都已经存在**：

| 需要的能力 | 现状 | 位置 |
|---|---|---|
| 论文数据结构 | ✅ 已有，字段齐全 | `models/paper.py` 的 `PaperCreate` |
| 自定义论文库（独立于 CVPR/ICML 等固定会议库） | ✅ 已有完整机制 | `services/library_service.py` |
| 建库 API | ✅ `POST /api/custom-libraries` | `conferences.html:2349` 在用 |
| 往库里加论文 API | ✅ `POST /api/custom-libraries/{lib_id}/papers` | `conferences.html:2520` 在用 |
| 会议论文集界面展示自定义库 | ✅ 已支持，自定义库会和会议 tab 并列显示 | `conferences.html:698-701, 790` |
| 重复推送不会产生脏数据 | ✅ `add_paper()` 用的是 `INSERT OR REPLACE`，天然幂等 | `library_service.py:146` |
| LLM 生成论文总结 | ✅ 已有 | `POST /api/v1/papers/{id}/summarize` |

**也就是说，你的系统本来就支持"手动在前端建一个自定义库、往里面加论文、然后在会议论文集界面看到卡片"这套流程。**
所谓的 Agent 联动，本质上只是**把这套手动操作换成 Agent 用 HTTP 请求自动完成**，不是要开发一个新功能。

---

## 二、推荐方案：Agent 通过 HTTP API 推送（改动最小）

### 整体流程

```
CatPaw 里做文献调研（deep-survey / arxiv skill 等）
  → 产出结构化论文列表（title / authors / abstract / pdf_url / year 等）
  → Agent 调用本系统 HTTP API
      1. POST /api/custom-libraries          创建一个调研专用库（如"VLM对抗学习-2026Q3"）
      2. POST /api/custom-libraries/{id}/papers   逐条推送论文
  → 打开会议论文集界面，新库出现在库列表里，点进去就是论文卡片
```

### 为什么推荐这个方案而不是直接写数据库

1. 走 API 会自动触发 `_update_paper_count()` 更新库统计，直接写 SQLite 会导致前端显示的论文数不准。
2. 走 API 有 Pydantic 校验，字段缺失/类型错误会立刻报错，不会写入脏数据。
3. 后端进程持有 SQLite 连接（且开了 WAL 模式，`db/` 目录下能看到大量 `.db-wal` / `.db-shm` 文件），外部进程直接写同一个库文件有并发写冲突风险。
4. 不需要 Agent 感知数据库路径和表结构，解耦更干净。

---

## 三、具体实施步骤

### 步骤 1：确认后端常驻运行

Agent 推送的前提是后端 API 可访问。先确认服务在跑：

```bash
curl http://127.0.0.1:8000/api/custom-libraries
```

（端口以 `backend/app/config.py` 或 `runtime_settings.json` 里的实际配置为准。）

如果没跑起来，用项目里现成的 `scripts/start_backend.sh` 启动；想让它长期可用，配合 `scripts/manage_autostart.sh` + `com.zianpapers.backend.plist` 做 macOS 开机自启。

### 步骤 2：先手工验证 API 契约

**在写任何自动化脚本之前，务必先用 curl 手工跑通一次**，确认请求体字段名和实际接口一致（下面的字段名是我根据 `library_service.add_paper()` 的 SQL 推断的，实际以接口定义为准，需要先找到 `/api/custom-libraries` 的路由文件确认）：

```bash
# 1. 建库
curl -X POST http://127.0.0.1:8000/api/custom-libraries \
  -H "Content-Type: application/json" \
  -d '{"name": "VLM对抗学习调研", "description": "CatPaw 自动推送"}'

# 2. 加一篇论文（用返回的 lib_id）
curl -X POST http://127.0.0.1:8000/api/custom-libraries/{lib_id}/papers \
  -H "Content-Type: application/json" \
  -d '{
    "id": "2607.21461",
    "title": "AREX: Towards a Recursively Self-Improving Agent",
    "authors": "Shuqi Lu, Chaofan Li",
    "abstract": "Deep research requires agents to...",
    "pdf_url": "https://arxiv.org/pdf/2607.21461",
    "year": 2026,
    "conference": "arXiv",
    "theme": "VLM对抗学习",
    "summary": ""
  }'
```

然后打开会议论文集页面确认卡片出现了。**这一步跑通，整件事就成了 80%。**

### 步骤 3：写一个推送脚本

在项目里加一个 `scripts/push_survey_results.py`，职责很简单：读入一个 JSON 文件（Agent 调研产出的论文列表）→ 建库（或复用已有库）→ 逐条 POST。

关键设计点：

- **入参**：一个 JSON 文件路径 + 库名称。JSON 格式建议直接复用你 DRZIAN 工作区里已有的 `all_papers_deduped.json` 那种结构，减少格式转换成本。
- **字段映射**：Agent 产出的字段名（比如 arxiv skill 输出的 `arxiv_id`、`summary`）和系统要求的字段名（`id`、`abstract`）大概率对不上，脚本里做一层映射，缺失字段给默认值（比如 `conference` 统一填 `"arXiv"`）。
- **幂等**：因为 `add_paper` 是 `INSERT OR REPLACE`，同一篇论文重复推送只会覆盖不会重复，所以脚本不需要自己做去重，但建议推送前用 `id` 在本地列表内先去重一次，减少无效请求。
- **失败处理**：单篇失败不要中断整批，记录下来最后统一报告成功/失败数量。

### 步骤 4：让 Agent 自动调用

有两种接入方式，按你的使用习惯选：

**方式 A：Agent 直接调 HTTP（推荐，最灵活）**
在 CatPaw 里做完调研后，直接让 Agent 用 bash 执行 `curl`，或者跑步骤 3 的脚本。可以把这个约定写进 `DRZIAN/AGENTS.md`，比如加一条规则：

> 文献调研（deep-survey / arxiv 等 skill）完成后，若用户要求同步到系统，
> 调用 `python3 /Users/sunyanan/ZIAN-Papers-refactored/scripts/push_survey_results.py <结果JSON路径> --library "<库名>"`

这样以后你只要说"把这次调研结果推到我的系统里"，Agent 就知道该怎么做。

**方式 B：封装成一个 CatPaw skill（更规范，适合高频使用）**
在 `DRZIAN/.catpaw/skills/` 下建一个 `push-to-zian` skill，把上面的 API 调用逻辑和字段映射规则写进 `SKILL.md`。好处是 Agent 能自动识别意图触发，不用每次都显式说明路径；成本是要多写一个 skill 文件。

建议**先做方式 A 跑通**，用顺手了再考虑封装成 skill。

---

## 四、字段映射建议（调研结果 → 系统论文卡片）

Agent 调研产出的信息通常比系统字段更丰富，建议这样对应：

| 系统字段 | 来源 | 说明 |
|---|---|---|
| `id` | arXiv ID，或标题 hash | 必填，作为去重主键，**务必保证稳定**（同一篇论文每次生成的 id 要一致，否则会重复入库） |
| `title` | 论文标题 | 必填 |
| `authors` | 作者列表 | 系统存的是字符串，列表要 `", ".join()` |
| `abstract` | 论文摘要 | 建议存英文原文摘要 |
| `pdf_url` | PDF 链接 | 方便前端点击跳转 |
| `year` | 发表年份 | 整数 |
| `conference` | 会议名，arXiv 论文填 `"arXiv"` | 卡片上展示的来源标签 |
| `theme` | **本次调研的主题名** | 建议统一填调研主题，方便后续按主题筛选 |
| `summary` | Agent 生成的中文总结 | **这是最有价值的字段**，可以把 Agent 调研时生成的中文解读直接写进来，省掉之后再点"生成总结"调 LLM 的成本 |

特别说明 `summary` 这个字段：你的系统有 `POST /api/v1/papers/{id}/summarize` 可以事后调 LLM 生成总结，但既然 Agent 在调研阶段本来就理解过这些论文，**直接把 Agent 的分析结论写进 `summary` 一起推送过来是更划算的做法**，既省 LLM 调用成本，质量往往也比只看标题摘要生成的总结更好。

---

## 五、可能遇到的问题

1. **`/api/custom-libraries` 的具体请求体格式**：这个路由我在 `app/api/v1/` 下没直接找到（前端调的是 `/api/custom-libraries` 而不是 `/api/v1/custom-libraries`），需要先定位它在哪注册的，确认字段名。可以启动后端后访问 `http://127.0.0.1:8000/docs` 看 FastAPI 自动生成的接口文档，这是最快的确认方式。

2. **论文 id 冲突**：如果不同调研主题推送了同一篇论文到同一个库，会互相覆盖。建议要么按调研主题分库（一次调研一个库），要么 id 里带上主题前缀。推荐**按调研主题分库**，语义更清晰，会议论文集界面里也是一个主题一个入口。

3. **一次推送量大时的性能**：逐条 POST 如果有几百篇会比较慢。先按逐条实现（简单可靠），如果确实慢，再考虑给后端加一个批量导入接口（参考已有的 `ArxivImportRequest`，它支持一次传最多 1000 篇，可以直接抄这个模式）。

---

## 六、工作量预估

| 任务 | 预估 |
|---|---|
| 手工 curl 验证 API 契约 | 10 分钟 |
| 写推送脚本 `push_survey_results.py` | 半小时到一小时 |
| 在 `AGENTS.md` 里加约定规则 | 10 分钟 |
| （可选）封装成 CatPaw skill | 一小时 |

**核心结论：不需要改前端、不需要改数据库结构、不需要动现有业务逻辑，只是加一个外部推送脚本。**
系统本身已经为这件事准备好了所有零件，缺的只是把它们串起来的那根线。
