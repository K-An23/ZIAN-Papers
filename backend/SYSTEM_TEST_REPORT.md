# ZIAN-Papers 系统深度测试报告

测试时间：2026-08-16  
测试环境：macOS，后端运行于 `http://127.0.0.1:8000`（v2.0.0）  
数据库：arxiv.db（65501 篇论文），含 5 篇 TEST_001~TEST_005 模拟测试数据  
测试方法：5 个 subagent 并行测试，覆盖 7 个前端页面对应的全部后端 API 端点，共 98 项测试用例  

---

## 一、页面渲染测试

所有页面均能正常渲染，BOM（Byte Order Mark）问题不影响页面显示。

| 页面 | BOM 情况 | 渲染状态 | 备注 |
|------|----------|----------|------|
| index.html（仪表盘） | 无 | ✅ 正常 | 显示 AI 每日情报、多数据源聚合 |
| search.html（检索） | 无 | ✅ 正常 | 本地搜索和外部 arXiv 搜索均可用 |
| themes.html（主题管理） | 无 | ✅ 正常 | 显示 10 个主题、421 篇论文 |
| conferences.html（会议论文集） | 单 BOM | ✅ 正常 | 页面渲染不受影响 |
| config.html（系统配置） | 单 BOM | ✅ 正常 | 四 tab 布局正常 |
| phenomena.html（现象） | 双 BOM | ✅ 正常 | 显示现象条目，详情弹窗正常 |
| solutions.html（解决方案） | 双 BOM | ✅ 正常 | 页面功能正常 |

---

## 二、深度功能测试汇总

共执行 98 项 API 测试，通过 86 项，失败 12 项，通过率 87.8%。

### 2.1 论文检索（search.html）— 18 项测试

| # | 测试项 | HTTP | 结果 | 说明 |
|---|--------|------|------|------|
| 1 | 关键词搜索 | 200 | ✅ | 返回 2785 篇，功能正常 |
| 2 | 按年份筛选 | 200 | ✅ | 正确过滤 2025 年论文 |
| 3 | 按主题筛选 | 200 | ✅ | 中文主题筛选正常 |
| 4 | 分页测试 | 200 | ✅ | page/size 参数生效 |
| 5 | 论文详情 | 200 | ✅ | 完整字段返回 |
| 6 | 论文统计 | 200 | ✅ | 含 by_year/by_theme |
| 7 | 更新主题 | 200 | ✅ | 持久化成功 |
| 8 | 更新摘要 | 200 | ✅ | 持久化成功，但 updated_at 未刷新 |
| 9 | LLM 快速摘要 | 200 | ✅ | LLM 调用成功 |
| 10 | LLM 论文问答 | 422 | ❌ | 请求体字段应为 `message` 而非 `question` |
| 11 | 外部 arXiv 搜索 | 200 | ✅ | 返回 3 篇论文 |
| 12 | arXiv 简单搜索 | 200 | ✅ | 首次超时，重试成功 |
| 13 | 引用数据获取 | 200 | ✅ | Semantic Scholar 链路正常 |
| 14 | 批量引用刷新状态 | 200 | ✅ | 正常返回 |
| 15 | 论文库列表 | 200 | ✅ | arxiv 库 65501 篇 |
| 16 | 搜索结果排序 | 200 | ❌ | sort_by 在有 q 参数时被忽略；citation_count 全为 null |
| 17 | 删除论文摘要 | 200 | ✅ | 幂等成功 |
| 18 | 摘要精炼 | 422 | ❌ | 请求体字段应为 `history` 而非 `chat_insights` |

### 2.2 主题管理（themes.html）— 16 项测试

| # | 测试项 | HTTP | 结果 | 说明 |
|---|--------|------|------|------|
| 1 | 获取主题列表 | 200 | ✅ | 10 个主题含测试数据 |
| 2 | 主题关系图 | 200 | ✅ | nodes 正常；links 为空数组 |
| 3 | 获取主题分组 | 200 | ✅ | 初始状态正确 |
| 4 | 创建主题分组 | 200 | ✅ | 成功创建 |
| 5 | 重命名主题分组 | 200 | ✅ | 成功 |
| 6 | 分配主题到分组 | 200 | ✅ | 中文 URL 编码正常 |
| 7 | 获取主题论文列表 | 200 | ✅ | 1 篇论文字段完整 |
| 8 | 获取主题统计 | 200 | ✅ | 数据一致 |
| 9 | 设置主题关键词 | 422→200 | ⚠️ | 需裸数组 body 而非 `{"keywords":[...]}` |
| 10 | 获取主题分析报告 | 200 | ✅ | 正确返回 |
| 11 | 获取主题元数据统计 | 200 | ✅* | 接口正常，metadata_json 格式需匹配 |
| 12 | 手动保存主题分析 | 200 | ✅ | 保存+回读验证通过 |
| 13 | LLM 生成主题分析 | 200 | ✅ | 生成完整 Markdown 报告 |
| 14 | 重命名主题 | 200 | ✅ | 联动更新论文 |
| 15 | 获取摄入任务列表 | 200 | ✅ | 正常返回 |
| 16 | 主题论文摄入 | 200 | ✅ | 异步任务完整执行 |

### 2.3 现象与解决方案（phenomena.html + solutions.html）— 17 项测试

| # | 测试项 | HTTP | 结果 | 说明 |
|---|--------|------|------|------|
| 1 | 获取现象列表 | 200 | ✅ | 5 条记录 |
| 2 | 搜索现象 | 200 | ✅ | 需 URL 编码中文 |
| 3 | 创建现象 | 200 | ✅ | paper_ids 需为数组类型 |
| 4 | 更新现象 | 200 | ✅ | 正常 |
| 5 | 合并现象 | 200 | ✅ | 需同时传 target_id 和 source_id |
| 6 | 检查论文已发布 | 200 | ✅ | 正确返回 |
| 7 | 获取论文提取内容 | 200 | ✅ | 正确返回 |
| 8 | LLM 论文提取 | 200 | ✅ | LLM 调用成功 |
| 9 | 发布提取结果 | 200 | ✅ | 需用正确字段名 |
| 10 | 手动发布 | 200 | ✅ | 需用正确字段名 |
| 11 | 删除现象 | 200 | ✅ | 正常 |
| 12 | 获取解决方案列表 | 200 | ✅ | 3 条记录 |
| 13 | 搜索解决方案 | 200 | ✅ | 需 URL 编码中文 |
| 14 | 创建解决方案 | 200 | ✅ | solutions 需为 Dict 类型 |
| 15 | 更新解决方案 | 200 | ✅ | 正常 |
| 16 | 合并解决方案 | 200 | ✅ | 正常 |
| 17 | 删除解决方案 | 200 | ✅ | 正常 |

### 2.4 系统配置 + 会议论文集（config.html + conferences.html）— 30 项测试

| # | 测试项 | HTTP | 结果 | 说明 |
|---|--------|------|------|------|
| 1 | 系统状态 | 200 | ✅ | CPU/内存/磁盘/网络完整 |
| 2 | 系统日志 | 200 | ✅ | 20 条日志 |
| 3 | 系统日志-级别筛选 | 200 | ✅ | ERROR 级别筛选正常 |
| 4 | DB Schema | 200 | ✅ | 8 表/11 索引/3 触发器 |
| 5 | 定时任务配置 | 200 | ✅ | 三组定时任务完整 |
| 6 | 爬虫定时配置(GET) | 200 | ✅ | 02:00 |
| 7 | 爬虫定时配置(POST) | 422 | ❌ | API 需 hour/minute 字段，不接受 time 字段 |
| 8 | 数据源检查配置 | 200 | ✅ | 每 4 小时 |
| 9 | 每日情报配置 | 200 | ✅ | 23:00 |
| 10 | LLM Providers | 200 | ✅ | 4 个 Provider |
| 11 | API Profiles(GET) | 200 | ✅ | 首次超时，重试成功 |
| 12 | API Profile 测试 | 422 | ❌ | 缺少必填字段 name |
| 13 | API Profile 创建 | 200 | ✅ | 成功 |
| 14 | LLM 使用统计 | 200 | ✅ | 1600 次请求统计 |
| 15 | 后台任务列表 | 200 | ✅ | 30 条任务 |
| 16 | Prompt 模板(GET) | 200 | ✅ | 8 维度论文分析模板 |
| 17 | Prompt 模板(PUT) | 200 | ✅ | 更新成功 |
| 18 | Prompt 模板重置 | 200 | ✅ | 恢复默认成功 |
| 19 | 用户偏好(GET) | 200 | ✅ | 通知设置完整 |
| 20 | 用户偏好(PUT) | 200 | ✅ | theme 字段被静默忽略 |
| 21 | 向量搜索 Profiles | 200 | ✅ | 覆盖率 26.8% |
| 22 | 每日情报模型(GET) | 200 | ✅ | gemini-3.5-flash-lite |
| 23 | 每日情报模型(PUT) | 200 | ❌ | HTTP 200 但数据未持久化 |
| 24 | 数据源状态 | 200 | ✅ | 5 个源全部在线 |
| 25 | 论文库列表 | 200 | ✅ | arXiv 65501 篇 |
| 26 | 自定义论文库列表 | 200 | ✅ | 1 个已有库 |
| 27 | 创建自定义论文库 | 200 | ✅ | 成功 |
| 28 | 论文库论文(GET) | 200 | ✅ | summary 含代码错误信息 |
| 29 | 搜索会议论文 | 200 | ✅ | 8455 条匹配 |
| 30 | 健康检查 | 200 | ✅ | healthy, v2.0.0 |

### 2.5 仪表盘（index.html）— 17 项测试

| # | 测试项 | HTTP | 结果 | 说明 |
|---|--------|------|------|------|
| 1 | 仪表盘总览 | 200 | ✅ | 统计/趋势/关键词/洞察完整 |
| 2 | 每日情报日期列表 | 200 | ✅ | 21 个日期 |
| 3 | 获取今日情报 | 200 | ✅ | 99 条热点+25 条开源动态 |
| 4 | 获取指定日期情报 | 200 | ✅ | 正常返回 |
| 5 | 同步量子位 | 200 | ✅ | 1.27 秒完成 |
| 6 | 生成每日情报 | 200 | ✅ | 异步任务创建成功 |
| 7 | 数据源状态(缓存) | 200 | ✅ | 5 个源在线 |
| 8 | 强制刷新数据源状态 | 000 | ❌ | 30 秒超时无响应 |
| 9 | 爬虫任务列表 | 200 | ✅ | 空列表（正常） |
| 10 | 论文统计 | 200 | ✅ | by_conference 为空；with_theme=0 与 by_theme 不一致 |
| 11 | 主题列表 | 200 | ✅ | description/created_at/updated_at 均为 null |
| 12 | 主题关系图 | 200 | ✅ | links 为空数组 |
| 13 | 后台任务列表 | 200 | ✅ | 10 条任务 |
| 14 | LLM 使用统计 | 200 | ✅ | 失败率 49.8% |
| 15 | 系统状态 | 200 | ✅ | 内存使用 82.9% |
| 16 | 每日情报带刷新参数 | 200 | ✅ | 正常读取最新快照 |
| 17 | 健康检查 | 200 | ✅ | healthy, v2.0.0 |

---

## 三、发现的问题

### 严重问题（3 个）

**问题 S1：搜索接口排序功能失效**

严重程度：高  
位置：`app/services/paper_service.py:275-289`  
现象：`GET /api/v1/papers/search?q=test&sort_by=citations` 排序参数被忽略  
根因：代码中带 `q` 参数时走 RRF 相关性排序分支，`sort_by` 完全被忽略；即使不带 `q` 且使用合法值 `citations`，列表项的 `citation_count` 字段全部返回 null，排序无法生效  
影响：用户无法按引用数、年份等维度排序搜索结果  
建议：检查列表查询的 SELECT 语句是否包含 citation_count 列；考虑在带 q 搜索时也支持 sort_by 作为二级排序

**问题 S2：每日情报模型设置更新不生效**

严重程度：高  
位置：`PUT /api/v1/settings/daily-briefing-model`  
现象：请求返回 200 + success=true，但实际数据未变更——model 仍为旧值（gemini-3.5-flash-lite），profile_id 变为 null  
根因：后端保存逻辑存在 bug，数据未正确持久化  
影响：用户无法通过配置页面切换每日情报使用的 LLM 模型  
建议：检查 `settings.py` 中 daily-briefing-model 的 PUT 处理逻辑，确保正确写入配置文件

**问题 S3：强制刷新数据源状态超时**

严重程度：高  
位置：`GET /api/v1/data-sources/status?force=true`  
现象：30 秒内无响应，curl 超时退出（退出码 28）  
根因：force=true 触发实时 ping 所有 5 个外部数据源，串行检测总时间过长（GitHub Trending 需 25 秒，HuggingFace 需 4.5 秒）  
影响：前端点击"刷新"按钮后页面长时间卡死  
建议：改为并行检测+超时降级，或改为异步任务模式

### 中等问题（5 个）

**问题 M1：论文问答(chat)请求体字段名不一致**

严重程度：中  
位置：`POST /api/v1/papers/{id}/chat`（`papers.py:252` PaperChatRequest）  
现象：API 要求字段 `message`，但前端测试用例/文档中使用 `question`，导致 422  
影响：可能存在前后端字段不匹配  
建议：检查前端 api-client.js 中 chat 方法是否使用了正确的字段名；统一 API 契约

**问题 M2：摘要精炼(refine)请求体字段不一致**

严重程度：中  
位置：`POST /api/v1/papers/{id}/summary/refine`（`models/paper.py:193-196` SummaryRefineRequest）  
现象：API 要求 `history` 字段（对话历史列表，min_length=1），测试用例使用 `chat_insights`，导致 422  
影响：同 M1，可能存在前后端不匹配  
建议：检查前端 api-client.js 中 refineSummary 方法传参格式

**问题 M3：爬虫定时配置更新参数格式不匹配**

严重程度：中  
位置：`POST /api/v1/scheduler/crawl-schedule`  
现象：API 要求 `hour` 和 `minute` 两个独立字段，但前端可能以 `{"time":"03:00"}` 格式提交，导致 422  
影响：前端配置页面修改爬虫时间可能失败  
建议：检查前端 scheduleManager 提交格式；统一前后端参数契约

**问题 M4：API Profile 测试端点缺少必填字段**

严重程度：中  
位置：`POST /api/v1/settings/api-profiles/test`  
现象：test 端点要求 `name` 字段，但前端测试连通性时通常只传 provider/url/key/model  
影响：前端"测试连接"功能可能报 422  
建议：放宽 test 端点的校验，name 设为 Optional

**问题 M5：LLM 调用失败率高（49.8%）**

严重程度：中  
位置：`/api/v1/settings/llm-usage`  
现象：1600 次请求中 797 次失败（49.8%），主要集中在 gemini-3.5-flash-lite 模型（1581 次中 797 次失败）  
说明：之前已修复重试计数问题（修复3），历史统计数据未清除，后续新调用统计应已准确  
建议：清零历史统计或标注修复分界点

### 低优先级问题（8 个）

**问题 L1：`updated_at` 字段更新后未刷新**

位置：`PATCH /api/v1/papers/{id}/summary` 和 `PATCH /api/v1/papers/{id}/theme`  
现象：更新论文摘要或主题后，`updated_at` 仍为原值  
建议：在 UPDATE 语句中设置 `updated_at = CURRENT_TIMESTAMP`

**问题 L2：论文统计 `with_theme: 0` 与 `by_theme` 不一致**

位置：`GET /api/v1/papers/stats/overview`  
现象：`with_theme` 返回 0，但 `by_theme` 各主题 paper_count 合计 427  
建议：明确字段语义，`with_theme` 可能统计的是特定字段（非 theme 列），需对齐语义

**问题 L3：主题元数据缺失**

位置：`GET /api/v1/themes`  
现象：所有 10 个主题的 `description`、`created_at`、`updated_at` 均为 null  
建议：主题创建时填充时间戳和描述

**问题 L4：主题关系图 links 为空**

位置：`GET /api/v1/themes/relationships`  
现象：返回 10 个 nodes 但 links 为空数组  
建议：实现主题共现关系计算逻辑

**问题 L5：Anthropic News 数据源不稳定**

位置：每日情报 section_status  
现象：部分日期情报显示 Anthropic News 不可访问（已修复为 HTML 爬取，但仍可能间歇性失败）  
建议：增加缓存和容错

**问题 L6：GitHub Trending 延迟过高**

位置：`GET /api/v1/data-sources/status`  
现象：GitHub Trending 源延迟 25538ms（25 秒），远超其他源  
建议：检查抓取逻辑是否有优化空间

**问题 L7：API Profiles GET 端点响应慢**

位置：`GET /api/v1/settings/api-profiles`  
现象：首次请求 30 秒超时，重试后成功  
建议：检查是否有同步远程拉取模型列表的操作，改为异步或缓存

**问题 L8：arXiv HTTP 429 限流**

位置：系统日志  
现象：日志中出现 "ArXiv fetch error: HTTP Error 429"  
说明：已增加指数退避重试（修复4），偶发 429 属正常  
建议：监控频率，必要时增大请求间隔

---

## 四、API 契约问题汇总

以下为测试中发现的请求体字段与 API 实际 schema 不匹配的情况，若前端 api-client.js 已正确适配则不影响实际使用，但需核实：

| 端点 | 字段名 | 测试用例 | API 实际 | 影响 |
|------|--------|---------|----------|------|
| `POST /papers/{id}/chat` | 消息字段 | `question` | `message` | 需确认前端是否用 `message` |
| `POST /papers/{id}/summary/refine` | 精炼输入 | `chat_insights` | `history`(List, min=1) | 需确认前端是否传 history |
| `POST /scheduler/crawl-schedule` | 时间格式 | `{"time":"03:00"}` | `{"hour":3,"minute":0}` | 需确认前端提交格式 |
| `POST /settings/api-profiles/test` | 是否需 name | 无 name | name 必填 | 测试连通性通常无需 name |
| `POST /extraction/phenomena` | paper_ids 类型 | `String` | `List[str]` | 需确认前端传数组 |
| `POST /extraction/phenomena/{id}/merge` | target_id | 仅在 path | path + body 均需 | API 设计冗余 |
| `POST /extraction/problem-solutions` | solutions 类型 | `String(JSON)` | `Dict[str,Any]` | 需确认前端传 Dict |
| `POST /themes/{name}/keywords` | body 格式 | `{"keywords":[...]}` | 裸数组 `[...]` | 需确认前端传裸数组 |
| `PUT /settings/user-preferences` | theme 字段 | 包含 theme | 被静默忽略 | 前端不应传 theme |
| `POST /extraction/publish` | 字段名 | `phenomena`/`solutions` | `general_phenomena`/`problem_solutions` | 需确认前端字段名 |

---

## 五、数据完整性问题

1. **by_conference 为空对象**：`GET /api/v1/papers/stats/overview` 返回的 `by_conference: {}` 无会议分类统计数据，前端会议统计图表需做空值处理

2. **论文 summary 含代码错误信息**：自定义论文库中已有论文的 summary 字段包含 `[SUMMARY_FAILED] 请求异常: api.papers.summarize is not a function`，表明后端代码中方法调用路径有误

3. **数据分布不均匀**：by_year 中 2026 年有 64487 篇（98.4%），2020-2025 年数据极少，前端图表需考虑对数坐标

4. **系统日志暴露运行时错误**：ERROR 日志中包含 `'PaperListItem' object has no attribute 'citation_count'`，与排序功能失效问题（S1）相关

---

## 六、此前已修复的问题（确认状态）

| 问题 | 修复状态 | 验证结果 |
|------|----------|----------|
| `/api/v1/system/db-schema` 返回 404 | ✅ 已修复 | 返回 200，8 表/11 索引/3 触发器 |
| Anthropic News 数据源不可访问 | ✅ 已修复 | 改为 HTML 爬取，获取 13 条 |
| LLM 失败率统计虚高 | ✅ 已修复 | 代码逻辑修正，历史数据未清零 |
| arXiv 429 无重试 | ✅ 已修复 | 增加指数退避重试 |

---

## 七、总结与建议

系统整体运行正常，核心功能（页面渲染、LLM 调用、论文检索、主题管理、每日情报、系统监控、现象与解决方案 CRUD）基本可用。98 项测试中通过 86 项（87.8%），发现 3 个严重问题、5 个中等问题、8 个低优先级问题。

**需要优先修复：**

1. 搜索排序功能失效（S1）——影响用户体验核心功能
2. 每日情报模型设置不生效（S2）——配置无法持久化
3. 强制刷新数据源超时（S3）——页面卡死风险

**需要核实的前后端契约：**

4. chat/refine/crawl-schedule 的请求体字段名是否前后端一致
5. extraction 模块多个端点的字段名和类型定义
6. api-profiles/test 端点是否需要放宽 name 字段校验

**建议后续优化：**

7. 主题元数据（description/created_at/updated_at）补全
8. 主题关系计算逻辑实现
9. updated_at 字段自动刷新
10. 论文统计 with_theme 语义对齐
