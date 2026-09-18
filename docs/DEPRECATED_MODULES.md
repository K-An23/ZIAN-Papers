# 已废弃模块清单（保留代码，仅断开接入）

> 背景：系统的抓取与 AI 总结职责已整体移交给**桌面端 agent（WorkBuddy）**，
> ZIAN-Papers 退化为**纯展示层**——只读取 agent 投递的总结文件做可视化，自身不再抓取外部
> 数据源、不再调用 LLM 生成日报。
>
> 按约定：**所有 `.py` 文件一律保留**（便于学习与回溯），只断开接入。

---

## 一、已断开接入的功能

| 功能 | 断开位置 | 断开方式 |
|---|---|---|
| arXiv 主题批量抓取 | `crawl_scheduler.start()` | 注释掉 `_reschedule_daily_crawl()` |
| 外部数据源健康探测 | `crawl_scheduler.start()` | 注释掉 `_schedule_data_source_check()` |
| 日报定时抓取 + LLM 生成 | `crawl_scheduler.start()` | 注释掉 `_schedule_daily_briefing()` |
| 旧日报读取 API | `api/v1/__init__.py` | 注释掉 `daily_briefing` 路由挂载 |

**验证方式**：`CrawlScheduler().start()` 后 `scheduler.get_jobs()` 返回 `0` 个任务；
`GET /api/v1/daily-briefing` 返回 `404`。

**副带收益**：这同时消除了原先 arXiv 批量抓取触发的 **HTTP 429 限流**问题
（原实现为 16 主题 × 6 年份连续请求，见 CHANGELOG 2026-09-14 条目）。

---

## 二、已失效但保留的模块

以下模块**不再被任何运行路径调用**，文件保留供学习参考：

| 文件 | 行数 | 原职责 | 现状 |
|---|---|---|---|
| `app/services/daily_briefing_service.py` | 1074 | 抓取 HN/量子位/GitHub/HF + LLM 生成日报快照 | 已失效（路由已断开） |
| `app/services/arxiv_crawler_service.py` | 523 | arXiv 全量历史爬取 | 已失效（无调用方） |
| `app/services/crawl_scheduler.py` | 417 | 定时任务调度 | **部分失效**：抓取类任务已不注册；调度器本体仍在运行 |
| `app/services/data_source_health_service.py` | 234 | 探测外部数据源连通性 | 已失效（路由已断开） |
| `app/services/briefing_ranking_service.py` | 153 | 日报条目排序打分 | 已失效（仅被 daily_briefing_service 调用） |
| `app/api/v1/daily_briefing.py` | 70 | 日报 API | 已失效（路由未挂载） |
| `app/api/v1/data_sources.py` | 34 | 数据源状态 API | 已失效（依赖 health service 探测结果） |

### ⚠️ 部分保留（不可整体删除）

| 文件 | 保留原因 |
|---|---|
| `app/services/arxiv_service.py` | **混装**：既含"抓取"（已废弃），又含论文查询/保存/入库（前端搜索、主题详情页仍在用）。删除会导致搜索功能崩溃。 |
| `app/services/dashboard_service.py` | **未废弃**。它是"从论文库统计主题趋势/关键词"的纯可视化逻辑，不做 AI 总结、不抓外部源，正是新方案要保留的能力。 |
| `app/services/llm_usage_service.py` | **未废弃**。论文总结（`/summarize`）等页面级 AI 功能仍在使用并记录用量。 |
| `app/services/paper_summarizer.py` | **未废弃**。论文详情页的 AI 总结仍保留（本次仅废弃"仪表盘/日报"相关的自动化）。 |

---

## 三、数据目录现状

```
backend/cache/
├── agent/                          ★ 桌面 agent 投递箱（新架构的核心）
│   ├── raw/{aihot,github,hf,arxiv}/    原始素材（本系统不读）
│   ├── summary/                        ★ 总结产物（本系统读这里）
│   │   ├── trend_state.json                主看板：热点主题 + 热度变化
│   │   ├── daily/YYYY-MM-DD.json
│   │   ├── weekly/YYYY-Www.json
│   │   └── monthly/YYYY-MM.json
│   └── briefings/                      agent 生成的 HTML 日报
│
├── daily_briefings/                【历史资产】旧后端快照（2026-08-28 ~ 09-17），保留不删
├── crawl_progress/                 【废弃】旧爬虫进度
├── data_source_status.json         【废弃】健康探测缓存
├── ingest_tasks/                   【在用】主题导入任务
├── pdf_text/                       【在用】PDF 全文缓存
└── llm_usage.db                    【在用】LLM 用量记录
```

整个 `backend/cache/` 已在 `.gitignore` 中，不会被提交。

---

## 四、如何恢复某项功能

| 想恢复 | 操作 |
|---|---|
| arXiv 定时抓取 | 取消 `crawl_scheduler.start()` 中 `_reschedule_daily_crawl()` 的注释 |
| 数据源健康探测 | 取消 `start()` 中 `_schedule_data_source_check()` 的注释 |
| 日报定时生成 | 取消 `start()` 中 `_schedule_daily_briefing()` 的注释 |
| 旧日报页面 API | 取消 `api/v1/__init__.py` 中 `daily_briefing` 路由的注释 |

> 注意：恢复 arXiv 抓取会重新引入 429 限流风险，恢复前请先评估。

---

## 五、新架构的对接方式

桌面 agent 投递 → 本系统读取：

| 内容 | agent 写入路径 | API |
|---|---|---|
| 趋势主看板 | `summary/trend_state.json` | `GET /api/v1/agent-summary/trend` |
| 每日总结 | `summary/daily/YYYY-MM-DD.json` | `GET /api/v1/agent-summary/daily?date=` |
| 周报 | `summary/weekly/YYYY-Www.json` | `GET /api/v1/agent-summary/weekly?period=` |
| 月报 | `summary/monthly/YYYY-MM.json` | `GET /api/v1/agent-summary/monthly?period=` |
| 投递箱状态 | — | `GET /api/v1/agent-summary/status` |

投递目录可通过环境变量 `AGENT_SUMMARY_DIR` 覆盖，缺省为 `backend/cache/agent/summary`。

字段规范见 agent 工作区内的 `SCHEMA.md`。
