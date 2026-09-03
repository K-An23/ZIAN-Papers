# ZIAN-Papers 改进意见

**基于 2026-08-16 全系统测试**  
**测试报告**: 详见 `/Users/sunyanan/DRZIAN/ZIAN_SYSTEM_TEST_REPORT.md`

---

## 问题 1：错误响应格式不一致 [P1]

### 现象

后端存在两种错误响应格式：

**格式 A — 标准 APIResponse（通过 AppException 抛出）**:
```json
{
  "success": false,
  "code": "PAPER_NOT_FOUND",
  "message": "论文不存在: 99999"
}
```

**格式 B — FastAPI 默认 detail（Pydantic 验证失败 / 部分 HTTPException）**:
```json
{
  "detail": [
    {"type": "greater_than_equal", "loc": ["query","page"], "msg": "..."}
  ]
}
```

**格式 C — 字符串 detail（部分路由直接 raise HTTPException）**:
```json
{
  "detail": "自定义论文库不存在"
}
```

### 影响范围

以下场景返回非标准格式：

- 所有 Pydantic 验证失败（page=0, hour=25, 空 papers 列表等）→ 格式 B
- `DELETE /custom-libraries/{id}` 不存在时 → 格式 C
- `PUT /extraction/phenomena/{id}` 不存在时 → 格式 C
- `POST /scheduler/data-source-check-schedule` 间隔不合法时 → 格式 C

### 修复建议

在 `app/exceptions.py` 的 `register_exception_handlers` 中增加以下处理器：

```python
from fastapi.exceptions import RequestValidationError
from fastapi import HTTPException

async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """将 Pydantic 验证错误转为标准 APIResponse 格式"""
    errors = []
    for err in exc.errors():
        errors.append({
            "field": ".".join(str(loc) for loc in err.get("loc", [])),
            "message": err.get("msg", ""),
            "type": err.get("type", ""),
        })
    error_response = ErrorResponse(
        code="VALIDATION_ERROR",
        message="参数验证失败",
        details={"errors": errors},
    )
    return JSONResponse(
        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
        content=error_response.to_dict(),
    )

async def http_exception_handler(
    request: Request, exc: HTTPException
) -> JSONResponse:
    """将 HTTPException 转为标准 APIResponse 格式"""
    error_response = ErrorResponse(
        code="HTTP_ERROR",
        message=str(exc.detail) if exc.detail else "请求错误",
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.to_dict(),
    )
```

在 `register_exception_handlers` 中注册：

```python
app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
```

同时检查所有路由中直接 `raise HTTPException(status_code=404, detail="...")` 的代码，统一改为 `raise NotFoundException(message="...", ...)`。

**涉及文件**: `app/exceptions.py`, 所有 `app/api/v1/*.py` 中的 HTTPException 调用

---

## 问题 2：自定义库名称无去重校验 [P1]

### 现象

`POST /custom-libraries` 允许创建多个同名库。测试中成功创建了两个名为 "Test Mock Library" 的库。

### 影响

前端列表显示多行同名库，用户无法区分。主题管理和论文检索可能产生歧义。

### 修复建议

在 `app/services/library_service.py` 的创建方法中增加名称检查：

```python
async def create_library(self, name: str, description: str) -> LibraryInfo:
    # 检查重名
    existing = self.metadata.get("libraries", [])
    for lib in existing:
        if lib.get("name") == name:
            raise DuplicateException(
                message=f"库名称 '{name}' 已存在",
                resource_type="Library",
                identifier=name,
            )
    # ... 原有创建逻辑
```

**涉及文件**: `app/services/library_service.py`

---

## 问题 3：PublishManualRequest 模型字段类型不直观 [P2]

### 现象

`PublishManualRequest` 的 `manual_phenomena` 和 `manual_solutions` 字段类型为 `str`，但语义上 phenomena 应为列表、solutions 应为字典。调用方需要手动 JSON 序列化。

### 当前定义

```python
# app/models/extraction.py
class PublishManualRequest(BaseModel):
    paper_id: str
    paper_title: str
    conference: str
    manual_phenomena: str        # ← 应为 List[str]
    manual_solutions: str        # ← 应为 Dict[str, Any]
    force: bool = False
```

### 修复建议

将字段类型改为语义正确的类型，在 service 层做序列化：

```python
class PublishManualRequest(BaseModel):
    paper_id: str
    paper_title: str
    conference: str
    manual_phenomena: List[str] = Field(default_factory=list)
    manual_solutions: Dict[str, Any] = Field(default_factory=dict)
    force: bool = False
```

在 `extraction_service.py` 的 `publish_manual` 方法中，将 List/Dict 序列化为 JSON 字符串后再写入数据库的 `manual_phenomena` 和 `manual_solutions` 列。

**涉及文件**: `app/models/extraction.py`, `app/services/extraction_service.py`

---

## 问题 4：前端多处绕过 api-client.js 直接 fetch [P2]

### 现象

5 处直接 `fetch()` 调用绕过了 api-client.js 的统一封装：

1. `theme_detail.html:713` — 直接 fetch 主题论文列表
2. `theme_detail.html:1475-1568` — `requestSummarySettings()` 获取 API profiles 和 prompt
3. `conferences.html:1480-1606` — 与 #2 完全相同的 `requestSummarySettings()` 重复副本
4. `config.html:1050-1650` — 5 个内联 mini-client 覆盖 scheduler/settings 全部 API

### 影响

- 错误处理不一致（inline fetch 和 apiRequest 的错误解析逻辑不同）
- 维护成本高（同一个 API 调用逻辑散布在多个文件中）
- config.html 的 inline 实现中 `throw on !body.success` 与 apiRequest 的行为不同

### 修复建议

逐步将 inline fetch 迁移到 api-client.js：

1. 在 api-client.js 中补充缺失的方法：
   - `api.scheduler.getAll/getCrawl/updateCrawl/getDSCheck/updateDSCheck/getBriefing/updateBriefing`
   - `api.settings.apiProfiles.full CRUD + test`  
   - `api.settings.vectorSearch.full CRUD + test + activate + preview + backfill + backfillPause`
   - `api.settings.backgroundTaskLogs(id)`
   - `api.settings.dailyBriefingModel.get/update`

2. 将 `requestSummarySettings()` 提取为 api-client.js 的 `api.settings.getSummarySettings()`
3. 将 config.html 的 5 个 mini-client 替换为 api-client.js 调用
4. 删除所有 inline fetch 调用

**涉及文件**: `static/api-client.js`, `static/theme_detail.html`, `static/conferences.html`, `static/config.html`

---

## 问题 5：papers.get/papers.update 未使用 encodeURIComponent [P2]

### 现象

`api-client.js` 第 57、62 行构建 URL 时未编码路径参数：

```javascript
// 第 57 行
async get(paperId, conference) {
    return apiRequest(`/papers/${paperId}?conference=${conference}`);
}
// 第 62 行  
async update(paperId, conference, data) {
    return apiRequest(`/papers/${paperId}?conference=${conference}`, 'PUT', data);
}
```

其他方法（如 `updateSummary`、`deleteSummary`、`updateTheme`）同样未编码。

### 影响

如果 `paperId` 或 `conference` 包含 `&`、`#`、`/`、空格等特殊字符，URL 会被截断或注入额外参数。

### 修复建议

统一使用 `encodeURIComponent`：

```javascript
async get(paperId, conference) {
    return apiRequest(`/papers/${encodeURIComponent(paperId)}?conference=${encodeURIComponent(conference)}`);
}
```

对所有接受路径参数的方法执行同样修改。

**涉及文件**: `static/api-client.js`

---

## 问题 6：index.html 脚本加载顺序问题 [P2]

### 现象

`index.html:283-284` 按以下顺序加载脚本：

```html
<script src="main.js?v=20260811-1"></script>
<script src="api-client.js?v=20260811-1"></script>
```

其他所有页面都是 api-client.js 先加载。index.html 之所以正常工作，仅因为 main.js 中所有 `api.*` 调用都在 `DOMContentLoaded` 回调内（即 `main.js:784-817`），在回调执行时 api-client.js 已加载完毕。

### 影响

如果未来在 main.js 顶层添加任何 `api.*` 引用，index.html 会抛出 ReferenceError。

### 修复建议

调整 index.html 中的脚本加载顺序，将 api-client.js 放在 main.js 之前：

```html
<script src="api-client.js?v=20260811-1"></script>
<script src="main.js?v=20260811-1"></script>
```

**涉及文件**: `static/index.html`

---

## 问题 7：getTodayStats 时区 bug [P3]

### 现象

`api-client.js:475` 使用 `new Date().toISOString().split('T')[0]` 获取「今天」的日期，但 `toISOString()` 返回的是 UTC 时间。北京时间 00:00-08:00 创建的任务会被归到 UTC 的「昨天」。

### 修复建议

使用本地日期：

```javascript
function getLocalDateString() {
    const d = new Date();
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
}
// 替换 toISOString().split('T')[0] 为 getLocalDateString()
```

**涉及文件**: `static/api-client.js`

---

## 问题 8：main.js 大量死代码 [P3]

### 现象

`main.js` 包含大量未使用的 mock 代码：
- `mockData` 对象 — 多个 mock 数据集
- `chartConfigs` — 图表配置模板，未被实际调用
- `searchUtils.filterPapers` — 模拟搜索过滤
- `themeUtils`、`paperUtils`、`reportUtils` — 工具函数均未被任何页面使用
- `crawlerUtils.API_BASE`（index.html:485）也已是死代码

### 修复建议

移除所有死代码。实际使用的功能（如有）迁移到对应的专用 JS 文件中。main.js 应仅保留 index.html 仪表盘所需的初始化逻辑和数据加载。

**涉及文件**: `static/main.js`, `static/index.html`

---

## 问题 9：主题关系图链接为空 [P3]

### 现象

`GET /themes/relationships` 返回 9 个节点但 0 条链接。原因：arXiv 论文通常只有一个主题标签，不存在主题共现。

### 修复建议

两种方案择一：

方案 A — 支持多主题标签：在论文入库时支持逗号分隔的多主题字段，或改为主题关联表。

方案 B — 降低共现阈值并基于关键词重叠：即使论文只有一个主题，如果两个主题的关键词集合有交集，可以生成弱关联链接。

**涉及文件**: `app/services/theme_service.py` 的 `get_relationships` 方法

---

## 问题 10：多个后端端点无前端 UI 入口 [P3]

### 现象

以下后端 API 已完整实现但前端未提供操作界面：

| 端点 | 功能 |
|------|------|
| `POST /papers/{id}/quick-summary` | 快速摘要 |
| `POST /papers/{id}/citation` | 单篇引用同步 |
| `POST /papers/citations/batch-refresh` | 批量引用刷新 |
| `GET /papers/summary/status` | 总结配置状态 |
| `GET /arxiv/search/simple` | 简化版 arXiv 搜索 |
| `GET /themes/ingest/tasks` | 导入任务列表 |
| `GET/PUT /settings/daily-briefing-model` | 日报模型配置 |

### 修复建议

根据产品优先级逐步添加前端 UI。如果是纯 API-only 端点（如给 Agent 调用的），在 README 中明确标注。

**涉及文件**: 相关前端 HTML 文件、api-client.js

---

## 优先级排序

| 优先级 | 问题编号 | 问题 | 工作量 |
|--------|---------|------|--------|
| P1 | #1 | 错误响应格式不一致 | 中（2-3h） |
| P1 | #2 | 自定义库名称无去重 | 小（0.5h） |
| P2 | #3 | PublishManualRequest 类型不直观 | 小（1h） |
| P2 | #4 | 前端绕过 api-client.js | 大（1-2d） |
| P2 | #5 | encodeURIComponent 缺失 | 小（0.5h） |
| P2 | #6 | 脚本加载顺序 | 极小（5min） |
| P3 | #7 | getTodayStats 时区 bug | 小（0.5h） |
| P3 | #8 | main.js 死代码清理 | 中（2h） |
| P3 | #9 | 主题关系图链接为空 | 中（2-3h） |
| P3 | #10 | 端点无 UI 入口 | 大（按需） |
