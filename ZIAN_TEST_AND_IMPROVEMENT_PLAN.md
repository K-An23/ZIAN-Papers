# ZIAN-Papers 系统测试与改进计划

> **文档用途**：供 code agent 阅读并执行。每个条目包含：问题描述、根因分析、改进方案、涉及文件、测试用例。
>
> **系统路径**：`/Users/sunyanan/ZIAN-Papers-refactored/backend`
>
> **后端技术栈**：FastAPI + SQLite (WAL) + SQLAlchemy
>
> **前端技术栈**：原生 HTML/JS + Tailwind CSS + ECharts + KaTeX

---

## 目录

1. [卡片排序逻辑](#1-卡片排序逻辑)
2. [会议论文集部分](#2-会议论文集部分)
3. [仪表盘部分](#3-仪表盘部分)
4. [主题部分](#4-主题部分)
5. [论文检索](#5-论文检索)
6. [现象和问题解决与论文检索结合](#6-现象和问题解决与论文检索结合)
7. [系统配置按钮测试](#7-系统配置按钮测试)
8. [附录：已知的前置 Bug 清单](#8-附录已知的前置-bug-清单)

---

## 1. 卡片排序逻辑

### 问题描述

系统中论文卡片（会议论文集、主题详情页、搜索结果等）的排序逻辑不统一，部分页面缺少明确的排序规则，用户无法感知卡片排列的依据。

### 现状分析

| 页面 | 文件 | 当前排序逻辑 | 问题 |
|------|------|-------------|------|
| 会议论文集 | `conferences.html` | 后端返回 `(-year, id)` | 无相关性排序，用户搜索时结果不按匹配度排列 |
| 主题详情页论文 | `theme_detail.html` | 后端 `get_papers_by_theme` 按 `year DESC` | 同上 |
| 搜索结果 | `search.html` | arXiv API 默认 relevance | 正常 |
| 仪表盘热点 | `index.html` | `dashboard_service.py` 按时间趋势 | 正常但逻辑不透明 |

后端 `paper_service.py` 已实现 FTS5 BM25 排序（`bm25(papers_fts, 10.0, 3.0, 1.0)`，title 权重 10、abstract 权重 3、keywords 权重 1），LIKE 降级路径也有计算相关性分数（标题匹配 30 分、标题关键词 10 分、摘要关键词 3 分）。但问题在于：

- 非搜索场景（如浏览会议论文）仍按 `year DESC` 排序，没有"热点因素"参与
- 主题详情页的论文列表没有排序选项
- 引用次数已存储在数据库中（`citation_count` 字段），但排序完全未利用这一信息

### 改进方案

**方案 A：统一排序上下文（推荐）**

在前端论文列表区域增加排序选择器，提供以下排序模式：

| 排序模式 | 后端实现 | 适用场景 |
|---------|---------|---------|
| 相关度（默认，搜索时） | FTS5 BM25 分数 / LIKE 计算分数 | 搜索结果 |
| 年份降序（默认，浏览时） | `year DESC, created_at DESC` | 会议论文集浏览 |
| 引用数降序 | `citation_count DESC NULLS LAST, year DESC` | 所有列表 |
| 最近添加 | `created_at DESC` | 所有列表 |
| 标题字母序 | `title ASC` | 所有列表 |

**后端改动**：

文件：`backend/app/services/paper_service.py`

在 `search_papers` 方法中增加 `sort_by` 参数（或复用已有的 `PaperSearchParams`）。当非搜索场景（无 `q` 参数）时，根据 `sort_by` 选择排序逻辑：

```python
# PaperSearchParams 增加 sort_by 字段
sort_by: str = "default"  # "default" | "citations" | "recent" | "title"

# 在 _build_search_sql 或查询后处理中：
if sort_by == "citations" and not q:
    order_by = "citation_count DESC NULLS LAST, year DESC"
elif sort_by == "recent" and not q:
    order_by = "created_at DESC"
elif sort_by == "title" and not q:
    order_by = "title ASC"
else:
    order_by = "year DESC, id"  # 现有默认
```

注意：`citation_count` 列可能在新数据库中不存在，需通过 PRAGMA introspection 检查列可用性（现有代码已有此模式）。

**前端改动**：

在各论文列表页面增加排序下拉框，通过 query 参数传递给后端：

```html
<select id="sort-by" onchange="loadPapers()">
    <option value="default">默认排序</option>
    <option value="citations">引用数降序</option>
    <option value="recent">最近添加</option>
    <option value="title">标题排序</option>
</select>
```

**方案 B：前端排序（轻量替代）**

如果后端改动成本太高，可在前端拿到论文列表后按 `citation_count` 或 `year` 在 JS 中二次排序。缺点是无法分页排序（只能排当前页的数据），不推荐。

### 涉及文件

- `backend/app/services/paper_service.py` — 增加排序逻辑
- `backend/app/api/v1/papers.py` — 传递排序参数
- `backend/static/conferences.html` — 前端排序选择器
- `backend/static/theme_detail.html` — 前端排序选择器
- `backend/static/api-client.js` — API 调用增加 sort_by 参数

### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T1.1 | 打开会议论文集，默认浏览 | 论文按年份降序排列 |
| T1.2 | 搜索 "attention" 后查看结果 | 结果按相关度排列，含 "attention" 的标题排在前面 |
| T1.3 | 切换排序为"引用数降序" | 引用数高的论文排在前面（需数据库中有 citation_count 数据） |
| T1.4 | 切换排序为"最近添加" | 最近入库的论文排在前面 |
| T1.5 | 进入主题详情页，查看论文列表 | 列表有排序选项，默认按年份降序 |
| T1.6 | 翻页后切换排序 | 排序应用到全部数据，不仅仅是当前页 |

---

## 2. 会议论文集部分

### 2.1 自定义论文库编辑功能

#### 问题描述

自定义论文库应允许编辑库名称、引入论文的年份、名称、PDF 链接等信息。需要验证编辑功能是否正常工作。

#### 现状分析

文件：`backend/app/services/library_service.py`

`LibraryService` 提供了以下方法：
- `rename_library(lib_id, name, description)` — 编辑库名称和描述
- `update_paper(lib_id, paper_id, update)` — 编辑库内论文的字段（白名单：title, authors, abstract, pdf_url, year, theme）
- `add_paper(lib_id, paper)` — 添加论文（`INSERT OR REPLACE`，幂等）
- `delete_library(lib_id)` — 删除整个库

前端 `conferences.html` 中：
- 自定义库名称编辑通过右键菜单 `showContextMenu` 触发
- 论文卡片的编辑入口需要确认是否在 UI 中完整暴露

文件：`backend/app/api/v1/custom_libraries.py`
- PUT `/api/v1/libraries/{lib_id}` — 更新库名称/描述
- PUT `/api/v1/libraries/{lib_id}/papers/{paper_id}` — 更新库内论文

#### 改进方案

1. 确认 `conferences.html` 中自定义库的编辑 UI 是否完整暴露（右键菜单中的重命名、论文卡片的编辑按钮）
2. 增加自定义库管理面板：在自定义库标签页下，列出所有论文，每张卡片提供"编辑"和"删除"按钮
3. 编辑表单应包含字段：标题、作者、年份、PDF 链接、摘要、主题标签
4. 确保编辑后能实时刷新卡片内容

#### 涉及文件

- `backend/static/conferences.html` — 编辑 UI、右键菜单
- `backend/static/api-client.js` — `api.customLibraries.updatePaper()` 调用
- `backend/app/api/v1/custom_libraries.py` — 确认 PUT 端点完整性

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.1.1 | 右键自定义库 → 重命名 | 库名称更新成功，页面标签同步刷新 |
| T2.1.2 | 编辑自定义库中的论文标题 | 标题更新成功，卡片显示新标题 |
| T2.1.3 | 编辑论文的 PDF 链接 | 链接更新成功，点击能跳转到新链接 |
| T2.1.4 | 编辑论文年份 | 年份更新成功，列表排序可能变化 |
| T2.1.5 | 编辑论文主题标签 | 主题更新成功，主题管理页面能查到该论文 |
| T2.1.6 | 取消编辑 | 不保存修改，原数据不变 |
| T2.1.7 | 编辑后刷新页面 | 修改被持久化，刷新后不丢失 |

---

### 2.2 非自定义论文库不允许更改会议名称

#### 问题描述

系统预设的会议论文库（arxiv、cvpr、iclr、neurips 等）的名称不应被修改，需要确认前端和后端都有保护。

#### 现状分析

后端 `custom_libraries.py` 的 PUT 端点只操作 `libraries_metadata.json`，不影响预设数据库。但前端 `conferences.html` 的右键菜单 `showContextMenu` 是否对所有库都显示"重命名"选项需要确认。

#### 改进方案

1. 前端：在 `showContextMenu` 中判断库类型，仅对自定义库显示"重命名"/"删除"选项
2. 后端：在 PUT `/api/v1/libraries/{lib_id}` 中增加校验——如果 `lib_id` 对应的数据库不是自定义库（即不在 `libraries_metadata.json` 中），返回 403

```python
# custom_libraries.py PUT 端点增加校验
if lib_id not in metadata:
    raise HTTPException(status_code=403, detail="预设会议库不允许修改名称")
```

3. 在 `DatabaseManager.get_libraries()` 返回的结果中增加 `is_custom: bool` 字段，前端据此控制菜单显示

#### 涉及文件

- `backend/static/conferences.html` — `showContextMenu` 函数
- `backend/app/api/v1/custom_libraries.py` — PUT 端点增加校验
- `backend/app/services/library_service.py` — `get_libraries()` 增加 `is_custom` 标记

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.2.1 | 右键 arxiv 库 | 菜单中不显示"重命名"/"删除"选项 |
| T2.2.2 | 右键 cvpr 库 | 同上 |
| T2.2.3 | 右键自定义库 | 菜单中显示"重命名"/"删除"选项 |
| T2.2.4 | 通过 API 直接调用 PUT 更改 arxiv 库名 | 返回 403 错误 |

---

### 2.3 收集 2025 年 arXiv 论文，测试年份选择功能

#### 问题描述

需要收集 2025 年的 arXiv 论文来验证年份选择功能的正确性。

#### 现状分析

文件：`backend/static/conferences.html`

`CONF_CONFIG` 对象 жестко定义了每个会议的年份范围：

```javascript
const CONF_CONFIG = {
    arxiv: { years: [2023, 2024, ...] },  // 需确认是否包含 2025
    cvpr: { years: [2020, 2021, ..., 2024] },
    // ...
};
```

同时 `selectYear()` 函数根据选中的年份过滤论文。后端 `paper_service.py` 的 `search_papers` 通过 `year` 参数过滤。

文件：`backend/app/core/database.py`

`DatabaseManager.get_libraries()` 返回每个数据库可用的年份列表，但前端 `CONF_CONFIG` 可能是硬编码的而不是从后端动态获取的。

#### 改进方案

1. **前端年份列表动态化**：从后端 `api.dashboard.getOverview()` 或新增一个 `api.papers.getYears()` 端点获取实际可用年份，替代硬编码的 `CONF_CONFIG.years`

2. **收集 2025 年 arXiv 论文**：
   - 通过系统配置页面的"数据采集"功能，设置爬取 2025 年的 arXiv 论文
   - 或通过 API 直接调用：`POST /api/v1/arxiv/crawl`，指定 `year=2025`
   - 也可通过论文检索页搜索 2025 年论文后批量导入

3. **年份筛选验证**：确认 `year` 参数在后端的过滤逻辑正确——检查 `paper_service.py` 中 `SearchEngine._build_search_sql` 对 year 的处理（`WHERE year = :year` 或 `WHERE year LIKE`）

#### 涉及文件

- `backend/static/conferences.html` — `CONF_CONFIG` 配置、`selectYear` 函数
- `backend/app/services/arxiv_service.py` — 爬取 2025 年论文
- `backend/app/services/paper_service.py` — 年份过滤逻辑

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.3.1 | 爬取 2025 年 arXiv 论文（少量测试，如 keyword="LLM"） | 论文成功入库，年份为 2025 |
| T2.3.2 | 打开会议论文集，选择 arxiv → 2025 | 显示 2025 年的论文列表 |
| T2.3.3 | 切换年份到 2024 再切回 2025 | 列表正确切换 |
| T2.3.4 | 在 2025 年下搜索关键词 | 搜索结果只包含 2025 年论文 |
| T2.3.5 | 检查年份下拉框 | 2025 年选项存在且可选中 |

---

### 2.4 勾选主题弹窗的滚动条

#### 问题描述

在论文卡片上勾选主题时，弹窗中的可选主题列表可能很长，需要确保弹窗有固定最大高度和滚动条。

#### 现状分析

文件：`backend/static/conferences.html`

主题选择弹窗的 HTML 结构和样式需要检查。当前可能存在的问题：
- 弹窗 body 没有设置 `max-height` 或 `overflow-y: auto`
- 主题列表渲染时直接铺开，数量多时超出视口

#### 改进方案

对所有弹窗（主题选择、论文详情、编辑表单等）统一增加约束：

```css
/* 所有 modal body 统一约束 */
.modal-body {
    max-height: 60vh;
    overflow-y: auto;
}

/* 或使用 Tailwind 类 */
class="max-h-[60vh] overflow-y-auto"
```

具体到主题选择弹窗：

```html
<div id="theme-modal" class="fixed inset-0 z-50 ...">
    <div class="modal-content max-w-md">
        <div class="modal-header">选择主题</div>
        <div class="modal-body max-h-[60vh] overflow-y-auto">
            <!-- 主题列表 -->
        </div>
    </div>
</div>
```

同时确保弹窗内容渲染后自动滚动到顶部（避免上一次的滚动位置残留）。

#### 涉及文件

- `backend/static/conferences.html` — 主题选择弹窗的 HTML 和 CSS
- `backend/static/theme_detail.html` — 主题切换弹窗（`openThemeChangeModalFromDetail`）
- `backend/static/css/` 下的共享样式文件（如有）

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.4.1 | 创建 20+ 个主题后打开论文的主题选择弹窗 | 弹窗内容区域有滚动条，弹窗整体不超出视口 |
| T2.4.2 | 在弹窗中向下滚动 | 滚动流畅，不带动背景页面滚动 |
| T2.4.3 | 关闭弹窗再打开 | 滚动位置重置到顶部 |
| T2.4.4 | 弹窗在低分辨率屏幕下显示 | 仍然有滚动条，不溢出屏幕 |
| T2.4.5 | 主题详情页的"更改主题"弹窗 | 同样有滚动条约束 |

---

### 2.5 一键总结失败但仍显示已总结

#### 问题描述

点击"一键总结"后，总结失败但 UI 仍显示"已总结"状态。错误信息为：

```
[SUMMARY_FAILED] ❌ 总结失败
请求异常: api.papers.summarize is not a function
```

#### 根因分析

这是前端 API 调用的 bug。错误信息 `api.papers.summarize is not a function` 表明 `api-client.js` 中没有定义 `summarize` 方法，但 `conferences.html` 或 `main.js` 中调用了它。

检查 `backend/static/api-client.js` 中的 `api.papers` 对象：

```javascript
api.papers = {
    search: (params) => ...,
    get: (id, conf) => ...,
    update: (id, conf, data) => ...,
    updateSummary: (id, conf, summary) => ...,
    deleteSummary: (id, conf) => ...,
    // 是否有 summarize 方法？
    chat: (id, conf, messages) => ...,
    refineSummary: (id, conf, feedback) => ...,
    getStats: () => ...,
    searchByTitle: (query, exact) => ...,
};
```

需要确认：
1. `api.papers.summarize` 是否存在
2. 后端 `POST /api/v1/papers/{id}/summarize` 端点是否存在
3. 前端调用 `api.papers.summarize()` 的代码在哪

同时，"失败仍显示已总结"的问题说明：
- 总结请求失败后，前端未正确回滚 UI 状态
- 或后端在失败时仍然更新了 `summary` 字段为错误信息

#### 改进方案

**1. 补全 API 客户端方法**

文件：`backend/static/api-client.js`

```javascript
api.papers = {
    // ... 现有方法 ...
    summarize: (id, conf, options = {}) =>
        fetch(`${API_BASE}/papers/${id}/summarize?conference=${conf}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(options)
        }).then(r => r.json()),
    // ...
};
```

**2. 修复 UI 状态回滚**

文件：`backend/static/conferences.html`（或 `theme_detail.html`）

在调用 `summarize` 的函数中增加 try-catch：

```javascript
async function regenerateSummary(paperId, conf) {
    try {
        showLoading(paperId);
        const res = await api.papers.summarize(paperId, conf);
        if (res.success) {
            // 更新 UI 为"已总结"
            updateSummaryBadge(paperId, 'done');
        } else {
            // 回滚 UI 为"未总结"
            updateSummaryBadge(paperId, 'none');
            showToast('总结失败: ' + (res.message || '未知错误'), 'error');
        }
    } catch (err) {
        updateSummaryBadge(paperId, 'none');
        showToast('总结请求异常: ' + err.message, 'error');
    } finally {
        hideLoading(paperId);
    }
}
```

**3. 后端确认**

文件：`backend/app/api/v1/papers.py`

确认 `POST /api/v1/papers/{paper_id}/summarize` 端点存在且正确返回错误信息。失败时不应写入 `summary` 字段。

#### 涉及文件

- `backend/static/api-client.js` — 补全 `api.papers.summarize` 方法
- `backend/static/conferences.html` — `regenerateSummary()` 函数增加错误处理
- `backend/static/theme_detail.html` — `startBatchSummarize()` / `confirmBatchSummarize()` 增加错误处理
- `backend/app/api/v1/papers.py` — 确认 summarize 端点

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.5.1 | 对一篇有摘要的论文点击"生成总结" | 总结成功，显示总结内容，badge 变为"已总结" |
| T2.5.2 | 对一篇无摘要的论文点击"生成总结" | 提示"论文缺少摘要，无法生成总结"，badge 保持"未总结" |
| T2.5.3 | 关闭 LLM API 配置后点击"生成总结" | 提示"LLM 未配置"，badge 保持"未总结" |
| T2.5.4 | 总结请求超时 | 提示超时错误，badge 保持"未总结" |
| T2.5.5 | 总结成功后刷新页面 | 总结内容持久化，badge 显示"已总结" |
| T2.5.6 | 批量总结（主题详情页）中部分失败 | 失败项显示错误状态，成功项显示"已总结"，进度条正常推进 |

---

### 2.6 数据库外接迁移能力

#### 问题描述

当前数据库以 SQLite 文件形式嵌入在系统目录中。需要确认系统是否支持"框架与数据库分离"的部署方式——即迁移时只需搬代码框架，数据库可通过配置外接。

#### 现状分析

文件：`backend/app/core/database.py`

`DatabaseManager` 的初始化逻辑：

```python
class DatabaseManager:
    def __init__(self):
        self.db_dir = Path(__file__).parent.parent.parent / "data"  # 或类似路径
        self.engines = {}
        # 自动发现 .db 文件
```

数据库路径硬编码为相对路径。系统配置中没有环境变量或配置文件来指定外部数据库路径。

当前数据库文件列表（在 `data/` 目录下）：
- `arxiv.db`
- `cvpr.db`
- `iclr.db`
- `neurips.db`
- `icml.db`
- `acl.db`
- `emnlp.db`
- `kaacl.db`
- 自定义库文件（`custom_libs/` 目录）

#### 改进方案

**1. 支持环境变量配置数据库路径**

文件：`backend/app/core/database.py`

```python
class DatabaseManager:
    def __init__(self):
        # 优先从环境变量读取，fallback 到默认路径
        db_dir_env = os.environ.get("ZIAN_DB_DIR")
        if db_dir_env:
            self.db_dir = Path(db_dir_env)
        else:
            self.db_dir = Path(__file__).parent.parent.parent / "data"

        # 也支持绝对路径列表（用冒号或逗号分隔）
        extra_db_paths = os.environ.get("ZIAN_EXTRA_DB_PATHS", "")
        # ...
```

**2. 增加配置文件**

文件：`backend/config.yaml`（新建）或复用现有的 `.env`

```yaml
database:
  dir: "./data"  # 默认路径，可改为绝对路径
  extra_paths:    # 额外的数据库文件搜索路径
    - "/mnt/shared_db/"
```

**3. 部署说明**

迁移时：
- 代码框架：`git clone` 或复制项目目录（不含 `data/` 目录）
- 数据库：将 `data/` 目录（或其中的 `.db` 文件）单独拷贝到目标机器
- 配置：设置 `ZIAN_DB_DIR=/path/to/data` 环境变量指向数据库位置

**4. 数据库结构验证工具**

增加一个 CLI 命令或 API 端点（`GET /api/v1/system/db-schema`），输出所有数据库的表结构和记录数：

```python
@app.get("/api/v1/system/db-schema")
async def get_db_schema():
    """返回所有数据库的表结构、记录数、索引信息"""
    result = {}
    for db_name, engine in db_manager.engines.items():
        with engine.connect() as conn:
            tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            for table in tables:
                count = conn.execute(f"SELECT COUNT(*) FROM {table[0]}").fetchone()[0]
                schema = conn.execute(f"PRAGMA table_info({table[0]})").fetchall()
                result[db_name][table[0]] = {
                    "count": count,
                    "columns": [{"name": r[1], "type": r[2]} for r in schema]
                }
    return result
```

#### 涉及文件

- `backend/app/core/database.py` — 支持 `ZIAN_DB_DIR` 环境变量
- `backend/app/core/config.py`（如有）— 配置文件支持
- `backend/app/api/v1/system.py` — 新增数据库结构查询端点

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.6.1 | 设置 `ZIAN_DB_DIR=/tmp/test_db`，启动系统 | 系统能从指定路径加载数据库 |
| T2.6.2 | 不设置环境变量，启动系统 | 系统从默认 `data/` 目录加载 |
| T2.6.3 | 将数据库文件移到外部目录，通过环境变量指向 | 系统正常工作，论文数据可正常查询 |
| T2.6.4 | 调用 `GET /api/v1/system/db-schema` | 返回所有数据库的表结构、记录数 |
| T2.6.5 | 框架代码迁移到新机器（不含 data 目录），设置 `ZIAN_DB_DIR` 指向已有数据库 | 系统启动正常，数据完整 |

---

### 2.7 确认数据库结构和表单结构

#### 问题描述

需要全面梳理数据库的 DDL 结构、索引、约束，确保所有表的字段定义清晰可查。

#### 现状分析

文件：`backend/app/core/database.py`

**`papers` 表（所有会议库通用）**：

```sql
CREATE TABLE papers (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors TEXT,
    abstract TEXT,
    pdf_url TEXT,
    year INTEGER,
    summary TEXT DEFAULT '',
    theme TEXT DEFAULT '',
    published_date TEXT,
    conference TEXT DEFAULT '',
    keywords TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    -- 扩展字段（通过 ALTER TABLE 添加）
    extraction_status TEXT DEFAULT 'pending',
    extraction_error TEXT,
    metadata_json TEXT,
    core_question TEXT,
    general_phenomena TEXT,
    method_solutions_json TEXT,
    raw_summary_output TEXT,
    raw_method_output TEXT,
    manual_phenomena TEXT,
    manual_solutions TEXT,
    -- 引用相关字段
    citation_count INTEGER,
    influential_citation_count INTEGER,
    doi TEXT,
    venue TEXT,
    citation_source TEXT,
    citation_updated_at TIMESTAMP
);
```

**FTS5 虚拟表**：

```sql
CREATE VIRTUAL TABLE papers_fts USING fts5(
    title, abstract, keywords, id UNINDEXED,
    tokenize = 'porter unicode61'
);
-- 配合 INSERT/UPDATE/DELETE 触发器同步
```

**arXiv 库额外表**：

```sql
CREATE TABLE theme_analysis (
    theme TEXT UNIQUE,
    content TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE general_phenomena (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL,
    paper_ids TEXT,
    paper_titles TEXT,
    source TEXT DEFAULT 'manual',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE problem_solutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem TEXT NOT NULL,
    solutions_dict TEXT,
    source TEXT DEFAULT 'manual',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

**索引**：

```sql
CREATE INDEX idx_papers_year ON papers(year);
CREATE INDEX idx_papers_theme ON papers(theme);
CREATE INDEX idx_papers_title ON papers(title);
CREATE INDEX idx_papers_citation ON papers(citation_count);
```

#### 改进方案

1. 在 `database.py` 中增加 `print_schema()` 方法，在日志中打印完整的数据库结构
2. 在系统配置页面增加"数据库结构"查看面板
3. 编写一份 `DATABASE_SCHEMA.md` 文档，记录所有表结构、索引、触发器、约束
4. 确认所有数据库（arxiv、cvpr、iclr 等）的表结构是否完全一致——非 arXiv 库可能缺少 `general_phenomena` 和 `problem_solutions` 表

#### 涉及文件

- `backend/app/core/database.py` — `print_schema()` 方法
- `backend/static/config.html` — 数据库结构查看面板
- 新建 `DATABASE_SCHEMA.md` — 结构文档

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T2.7.1 | 调用 `GET /api/v1/system/db-schema` | 返回所有数据库的所有表结构 |
| T2.7.2 | 对比 arxiv.db 和 cvpr.db 的表结构 | `papers` 表结构一致，arxiv.db 额外有 `theme_analysis` 等表 |
| T2.7.3 | 检查 FTS5 虚拟表是否存在 | 所有库都应有 `papers_fts` 表和同步触发器 |
| T2.7.4 | 检查索引完整性 | `idx_papers_year`、`idx_papers_theme`、`idx_papers_title` 存在 |
| T2.7.5 | 对比代码中 DDL 与实际数据库结构 | 一致，无遗漏字段 |

---

## 3. 仪表盘部分

### 3.1 三个部分的来源与更新规则

#### 问题描述

需要梳理仪表盘三个主要展示区域的信源、更新时间规则、展示逻辑，以及顶部三个按钮的功能。

#### 现状分析

文件：`backend/static/index.html` + `backend/app/services/daily_briefing_service.py` + `backend/app/services/dashboard_service.py`

仪表盘包含以下区域：

**区域一：AI 日报（顶部）**
- 信源：
  - Hacker News（top 200，按 AI 关键词过滤）
  - 官方 RSS（OpenAI Blog、Anthropic Blog、DeepMind Blog、QbitAI 量子位）
  - HuggingFace Daily Papers
  - GitHub Trending
- 更新规则：通过 APScheduler 定时任务生成（`crawl_scheduler.py`），默认每天一次。也可通过"刷新"按钮手动触发。
- 展示逻辑：三栏（热点资讯、论文、开源项目），每栏展示 6-10 条，含标题、摘要、来源、时间。
- 三个按钮：
  1. **刷新日报** — 调用 `api.dailyBriefing.get(date, refresh=true)`，强制重新生成当天日报
  2. **同步量子位** — 调用 `api.dailyBriefing.syncQbitai()`，叠加量子位今日文章到当前快照
  3. **日期选择** — 加载历史日报快照

**区域二：数据洞察卡片（中间）**
- 信源：本地数据库（所有 `.db` 文件聚合）
- 更新规则：每次打开页面时实时查询
- 展示逻辑：
  - 总论文数、已总结论文数、主题数量
  - 主题趋势（近 90 天 vs. 前 90 天的对比）
  - 上升 / 下降主题列表
- 数据来源：`dashboard_service.py` 的 `overview()` 方法

**区域三：数据可视化（底部）**
- 信源：本地数据库
- 更新规则：实时查询
- 展示逻辑：
  - 主题分布饼图（ECharts）
  - 月度趋势折线图（Top 5 主题）
  - 关键词云（需要 `echarts-wordcloud` 插件，**当前未引入**）

#### 已知 Bug

1. `crawlerUtils.showProgress()` 引用了 `document.getElementById('crawl-progress')` 和 `document.getElementById('current-crawl-task')`，但这两个 DOM 元素在 HTML 中不存在 → 当有爬虫任务运行时会报 `Cannot read properties of null` 错误
2. 关键词云图表使用 `type: 'wordCloud'`，但页面未引入 `echarts-wordcloud.min.js` → 关键词云不会渲染

#### 改进方案

1. **补全缺失的 DOM 元素**：在 `index.html` 中添加 `#crawl-progress` 和 `#current-crawl-task` 元素（爬虫进度横幅）

2. **引入 echarts-wordcloud 插件**：
   ```html
   <script src="https://cdn.jsdelivr.net/npm/echarts-wordcloud@2/dist/echarts-wordcloud.min.js"></script>
   ```

3. **增加数据来源说明**：在每个区域增加信息提示（tooltip 或小字说明），告知用户数据来源和更新时间

4. **三个按钮功能确认**：
   - "刷新日报"：确认通过 `api.dailyBriefing.get(today, refresh=true)` 重新抓取所有信源
   - "生成日报"：确认通过 `api.dailyBriefing.generate()` 在后台异步生成
   - "同步量子位"：确认通过 `api.dailyBriefing.syncQbitai()` 叠加量子位内容
   - 检查按钮点击后是否有 loading 状态和成功/失败反馈

5. **日报生成优化**：
   - `_fetch_hacker_news()` 串行获取 200 条 HN 故事，改为并发（`asyncio.gather` 或 `ThreadPoolExecutor`）
   - 增加日志记录每个信源的抓取耗时和成功/失败状态

#### 涉及文件

- `backend/static/index.html` — 补全 DOM 元素、引入 wordcloud 插件、增加数据来源说明
- `backend/app/services/daily_briefing_service.py` — 优化 HN 抓取并发性
- `backend/app/services/dashboard_service.py` — 确认统计逻辑

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T3.1.1 | 打开仪表盘首页 | 三个区域正常渲染，无 JS 报错 |
| T3.1.2 | 点击"刷新日报"按钮 | 显示 loading 状态，日报内容更新 |
| T3.1.3 | 点击"同步量子位"按钮 | 量子位最新文章出现在日报中 |
| T3.1.4 | 切换日期到昨天 | 显示昨天的日报快照 |
| T3.1.5 | 检查关键词云 | 关键词云正常渲染（需修复 wordcloud 插件后） |
| T3.1.6 | 触发爬虫任务 | 爬虫进度横幅正常显示，无 null 引用错误 |
| T3.1.7 | 检查数据洞察卡片 | 总论文数等统计数字与数据库实际数量一致 |

---

### 3.2 热点展示的排序逻辑

#### 问题描述

仪表盘的热点主题排序逻辑不透明，需要梳理清楚。

#### 现状分析

文件：`backend/app/services/dashboard_service.py`

`overview()` 方法中的趋势计算逻辑：

```python
# 近 90 天 vs. 前 90 天的论文数量变化
current_period = papers with published_date in [now-90d, now]
previous_period = papers with published_date in [now-180d, now-90d]
growth_rate = (current_count - previous_count) / previous_count
# 按增长率排序
rising_themes = sorted(themes, key=lambda t: t.growth_rate, reverse=True)[:5]
falling_themes = sorted(themes, key=lambda t: t.growth_rate)[:5]
```

潜在问题：
- `theme_service.py:114` 中 `current_year = 2024` 硬编码，影响"近期"计算
- `published_date` 可能为空或格式不一致
- 增长率计算在前期数量为 0 时会产生除零错误或无穷大

#### 改进方案

1. 修复 `current_year` 硬编码：改为 `datetime.now().year`
2. 增加除零保护：
   ```python
   if previous_count > 0:
       growth_rate = (current_count - previous_count) / previous_count
   else:
       growth_rate = 1.0 if current_count > 0 else 0.0  # 新兴主题
   ```
3. 在前端显示排序依据（如"按近期增长率排序"）

#### 涉及文件

- `backend/app/services/dashboard_service.py` — 修复增长率计算
- `backend/app/services/theme_service.py:114` — 修复 `current_year` 硬编码
- `backend/static/index.html` — 显示排序依据说明

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T3.2.1 | 查看仪表盘趋势 | 上升/下降主题列表与实际数据一致 |
| T3.2.2 | 对某个主题在近 90 天添加论文 | 该主题出现在"上升主题"中 |
| T3.2.3 | 某主题前 90 天有论文、近 90 天无 | 该主题出现在"下降主题"中 |
| T3.2.4 | 某主题前 90 天和近 90 天都无论文 | 不出现在上升/下降列表中（不除零报错） |
| T3.2.5 | 检查月度趋势折线图 | 折线数据与数据库中的 `published_date` 一致 |

---

### 3.3 统计部分的逻辑

#### 问题描述

仪表盘底部的统计区域（总论文数、已总结、主题数等）需要梳理数据来源和计算逻辑。

#### 现状分析

文件：`backend/app/services/dashboard_service.py` — `overview()` 方法
文件：`backend/app/services/paper_service.py` — `get_statistics()` 方法

统计逻辑：
- `total_papers`：遍历所有数据库的 `SELECT COUNT(*) FROM papers`
- `summarized_papers`：`SELECT COUNT(*) FROM papers WHERE summary IS NOT NULL AND summary != ''`
- `theme_count`：从所有论文的 `theme` 字段拆分去重后计数
- `keyword_frequency`：从论文的 `keywords` 字段或 `title+abstract` 中提取关键词并统计频率

潜在问题：
- `paper_service.py` 的 `get_statistics()` 可能与 `dashboard_service.py` 的统计逻辑重复或不一致
- 关键词提取正则 `[A-Za-z][A-Za-z0-9+.#-]{2,}|[\u4e00-\u9fff]{2,}` 可能提取到噪音
- 跨库统计时没有考虑去重（同一论文可能存在于多个库中）

#### 改进方案

1. 统一统计入口：所有仪表盘统计都走 `dashboard_service.py`，移除 `paper_service.py` 中冗余的 `get_statistics()`
2. 增加统计缓存：避免每次打开页面都全表扫描（可用内存缓存 + TTL 5 分钟）
3. 关键词提取增加停用词过滤
4. 跨库去重：按论文标题相似度或 ID 去重

#### 涉及文件

- `backend/app/services/dashboard_service.py` — 统计逻辑
- `backend/app/services/paper_service.py` — 移除冗余 `get_statistics()`
- `backend/static/index.html` — 统计卡片渲染

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T3.3.1 | 查看仪表盘统计数字 | 总论文数 = 各库论文数之和 |
| T3.3.2 | 对某库添加一篇论文 | 总论文数 +1 |
| T3.3.3 | 生成一篇论文的总结 | 已总结数 +1 |
| T3.3.4 | 查看关键词云 | 关键词不含停用词（如 "the"、"and"） |
| T3.3.5 | 同一论文存在于 arxiv 和 cvpr 库 | 总论文数不重复计数（如果实现了去重） |

---

### 3.4 仪表盘逻辑改动评估

#### 改进方案

综合以上分析，仪表盘需要的改动：

1. 修复 `crawlerUtils` 缺失 DOM 元素引用（阻断级）
2. 引入 `echarts-wordcloud` 插件（高优先级）
3. 修复 `current_year = 2024` 硬编码
4. 优化 HN 抓取并发性
5. 增加统计缓存
6. 增加数据来源和更新时间的 UI 提示
7. 确认三个按钮的功能完整性（loading、成功/失败反馈）

---

## 4. 主题部分

### 4.1 子树目录形式

#### 问题描述

当前主题以平铺卡片网格形式展示，缺乏分类层次。用户希望改为左侧侧边栏的树形目录结构，支持收起/展开、点击文件夹查看该文件夹下所有主题、编辑文件夹名称。

#### 现状分析

文件：`backend/static/themes.html`

当前布局：
- 顶部：搜索框 + 过滤/排序下拉 + 操作按钮
- 主体：主题卡片网格（grid layout），每个卡片显示主题名、论文数、关键词、操作按钮

没有分类/分组体系，所有主题平铺展示。

后端 `theme_service.py` 的 `get_all_themes()` 返回一个扁平的主题列表，没有层级概念。

#### 改进方案

**数据模型**：在 `themes_metadata.json`（或新建 `theme_groups.json`）中增加分组结构：

```json
{
    "groups": [
        {
            "id": "group_1",
            "name": "大语言模型",
            "theme_names": ["LLM训练", "RLHF", "In-Context Learning"]
        },
        {
            "id": "group_2",
            "name": "计算机视觉",
            "theme_names": ["目标检测", "图像分割", "VLM"]
        }
    ]
}
```

**前端布局**：

```
┌─────────────────┬──────────────────────────────────┐
│  主题目录       │  主题卡片区域                     │
│                 │                                  │
│  📁 大语言模型  │  [LLM训练]  [RLHF]  [ICL]       │
│   📁 LLM训练    │                                  │
│   📁 RLHF      │                                  │
│   📁 ICL       │                                  │
│  📁 计算机视觉  │                                  │
│   📁 目标检测   │                                  │
│  📁 未分组      │                                  │
│   📁 主题A     │                                  │
│   📁 主题B     │                                  │
└─────────────────┴──────────────────────────────────┘
```

**交互逻辑**：
- 点击文件夹：展开/收起子项
- 点击主题名：右侧显示该主题的卡片（论文数、关键词等）
- 右键文件夹：编辑名称、删除文件夹
- 右键主题：移动到其他文件夹、重命名、删除
- 拖拽主题到文件夹：修改分组
- "未分组" 文件夹始终存在，包含所有未分配到分组的主题

**后端 API**：

```
GET    /api/v1/themes/groups          — 获取分组结构
POST   /api/v1/themes/groups          — 创建新分组
PUT    /api/v1/themes/groups/{id}     — 编辑分组名称
DELETE /api/v1/themes/groups/{id}     — 删除分组（主题移入未分组）
PUT    /api/v1/themes/{name}/group    — 将主题移入指定分组
```

#### 涉及文件

- `backend/static/themes.html` — 整页重构布局
- `backend/app/services/theme_service.py` — 新增分组管理方法
- `backend/app/api/v1/themes.py` — 新增分组 API 端点
- `backend/static/api-client.js` — 新增分组 API 调用

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.1.1 | 打开主题管理页 | 左侧显示树形目录，右侧显示主题卡片 |
| T4.1.2 | 点击文件夹 | 文件展开/收起子项 |
| T4.1.3 | 点击主题名 | 右侧显示该主题的详情卡片 |
| T4.1.4 | 点击文件夹名称 | 右侧显示该文件夹下所有主题的卡片 |
| T4.1.5 | 右键文件夹 → 编辑名称 | 文件夹名称更新成功 |
| T4.1.6 | 拖拽主题到另一个文件夹 | 主题移动成功 |
| T4.1.7 | 删除文件夹 | 文件夹内主题移入"未分组" |
| T4.1.8 | 刷新页面 | 分组结构持久化 |
| T4.1.9 | 新建主题后 | 自动出现在"未分组"中 |

---

### 4.2 搜索主题和排序功能恢复

#### 问题描述

主题管理页面的搜索和排序功能不工作。

#### 根因分析

文件：`backend/static/themes.html`

`applyFilters()` 函数只实现了搜索过滤（按主题名匹配），但完全忽略了排序下拉框 `#theme-sort` 的值。同时，过滤下拉框 `#theme-filter`（热门/增长/稳定/下降）也没有被读取。

```javascript
// 当前 applyFilters 只做了搜索过滤
applyFilters() {
    const searchTerm = ...;
    this.filteredThemes = this.allThemes.filter(t => 
        t.name.toLowerCase().includes(searchTerm)
    );
    // 排序逻辑完全缺失 — 没有读取 #theme-sort 的值
    // 过滤逻辑也缺失 — 没有读取 #theme-filter 的值
    this.renderThemesGrid(this.filteredThemes);
}
```

#### 改进方案

补全 `applyFilters()` 函数：

```javascript
applyFilters() {
    const searchTerm = document.getElementById('theme-search')?.value.toLowerCase() || '';
    const sortBy = document.getElementById('theme-sort')?.value || 'count';
    const filterBy = document.getElementById('theme-filter')?.value || 'all';

    let result = [...this.allThemes];

    // 1. 搜索过滤
    if (searchTerm) {
        result = result.filter(t =>
            t.name.toLowerCase().includes(searchTerm) ||
            (t.keywords || []).some(k => k.toLowerCase().includes(searchTerm))
        );
    }

    // 2. 分类过滤
    if (filterBy !== 'all') {
        result = result.filter(t => {
            switch (filterBy) {
                case 'hot': return t.paper_count >= 10;
                case 'growing': return (t.growth_rate || 0) > 0.1;
                case 'stable': return Math.abs(t.growth_rate || 0) <= 0.1;
                case 'declining': return (t.growth_rate || 0) < -0.1;
                default: return true;
            }
        });
    }

    // 3. 排序
    switch (sortBy) {
        case 'count':
            result.sort((a, b) => b.paper_count - a.paper_count);
            break;
        case 'growth':
            result.sort((a, b) => (b.growth_rate || 0) - (a.growth_rate || 0));
            break;
        case 'name':
            result.sort((a, b) => a.name.localeCompare(b.name, 'zh'));
            break;
        case 'trend':
            result.sort((a, b) => (b.monthly_trend || 0) - (a.monthly_trend || 0));
            break;
    }

    this.filteredThemes = result;
    this.renderThemesGrid(result);
}
```

确保搜索框、排序下拉、过滤下拉的 `change`/`input` 事件都绑定了 `applyFilters()`。

#### 涉及文件

- `backend/static/themes.html` — `applyFilters()` 函数、事件绑定

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.2.1 | 在搜索框输入"LLM" | 只显示名称含"LLM"的主题 |
| T4.2.2 | 清空搜索框 | 显示所有主题 |
| T4.2.3 | 排序选择"按论文数" | 论文数多的主题排在前面 |
| T4.2.4 | 排序选择"按增长率" | 增长率高的排在前面 |
| T4.2.5 | 排序选择"按名称" | 按字母/拼音排序 |
| T4.2.6 | 过滤选择"热门" | 只显示论文数 ≥ 10 的主题 |
| T4.2.7 | 过滤选择"增长中" | 只显示增长率 > 10% 的主题 |
| T4.2.8 | 同时使用搜索 + 过滤 + 排序 | 三个条件叠加生效 |

---

### 4.3 推送论文和批量操作按钮

#### 问题描述

主题页面的"推送论文"和"批量操作"两个按钮的功能不明确/未实现。

#### 现状分析

文件：`backend/static/themes.html`

- **推送论文**：`openIngestDialog()` — 打开一个表单抽屉，用户输入主题名、论文 JSON 数组、关键词、综述文本，提交后调用 `api.themes.ingest()`。这个功能已实现并验证过，用于从 Agent 调研结果推送到 ZIAN 系统。
- **批量操作**：`batchOperations()` — 当前是一个 **stub**，只弹 `alert('批量操作功能开发中...')`。

#### 改进方案

**推送论文**：功能已可用，建议优化 UI：
- 改为表单抽屉（已部分实现），提供更友好的 JSON 编辑器
- 增加格式校验和示例
- 增加预览功能（解析 JSON 后显示论文列表预览）

**批量操作**：需要实现完整功能：

```javascript
batchOperations() {
    // 进入批量模式，每张主题卡片显示 checkbox
    const checkboxes = document.querySelectorAll('.theme-checkbox');
    checkboxes.forEach(cb => cb.classList.remove('hidden'));

    // 底部浮动操作栏显示：
    // - 全选/取消全选
    // - 批量删除（确认后逐个调用 api.themes.remove）
    // - 批量归入分组（弹出分组选择，移入指定文件夹）
    // - 取消批量操作
}
```

#### 涉及文件

- `backend/static/themes.html` — `openIngestDialog()` 优化、`batchOperations()` 实现
- `backend/static/api-client.js` — 确认 `api.themes.remove()` 调用

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.3.1 | 点击"推送论文" | 打开表单抽屉，可输入主题名和论文 JSON |
| T4.3.2 | 在表单中输入合法 JSON 并提交 | 系统开始导入论文，进度条更新 |
| T4.3.3 | 输入非法 JSON 并提交 | 表单校验提示格式错误，不提交 |
| T4.3.4 | 点击"批量操作" | 进入批量模式，卡片显示 checkbox |
| T4.3.5 | 选中多个主题后点击"批量删除" | 确认后删除选中的主题 |
| T4.3.6 | 选中多个主题后点击"归入分组" | 弹出分组选择，选择后移动成功 |
| T4.3.7 | 点击"取消"退出批量模式 | checkbox 隐藏，恢复正常浏览 |

---

### 4.4 主题关联分析的逻辑

#### 问题描述

需要梳理主题关联分析（关系图）的实现逻辑和数据来源。

#### 现状分析

文件：`backend/static/themes.html` — `initThemeRelationChart()` 函数

当前实现使用 **随机数据** 生成关系图：

```javascript
initThemeRelationChart() {
    // 使用 Math.random() 生成节点大小和连接关系
    // 这不是基于真实数据的关联分析
}
```

没有调用任何后端 API 获取主题间的关联数据。

#### 改进方案

**1. 后端计算主题关联度**

文件：`backend/app/services/theme_service.py`

新增方法：

```python
async def get_theme_relationships(self) -> dict:
    """计算主题间的关联度。
    
    关联度定义：两主题同时出现在同一篇论文的 theme 字段中的频率。
    返回 {"nodes": [...], "links": [...]} 供 ECharts force graph 渲染。
    """
    # 1. 扫描所有论文的 theme 字段（pipe-delimited）
    # 2. 统计每对主题的共现次数
    # 3. 归一化为 0-1 的关联强度
    # 4. 过滤掉关联强度低于阈值的边
    # 5. 返回节点（主题名、论文数）和边（source、target、value）
```

**2. 前端渲染真实数据**

```javascript
async initThemeRelationChart() {
    const res = await api.themes.getRelationships();
    if (!res.success) return;
    
    const option = {
        series: [{
            type: 'graph',
            layout: 'force',
            data: res.data.nodes.map(n => ({
                name: n.name,
                symbolSize: Math.max(20, Math.min(80, n.paper_count * 2)),
                value: n.paper_count
            })),
            links: res.data.links.map(l => ({
                source: l.source,
                target: l.target,
                value: l.strength
            })),
            force: { repulsion: 200, edgeLength: [50, 200] },
            // ...
        }]
    };
    chart.setOption(option);
}
```

**3. 后端 API**

```
GET /api/v1/themes/relationships — 返回主题关联图数据
```

#### 涉及文件

- `backend/app/services/theme_service.py` — 新增 `get_theme_relationships()`
- `backend/app/api/v1/themes.py` — 新增关联图端点
- `backend/static/themes.html` — 替换随机数据为真实 API 调用
- `backend/static/api-client.js` — 新增 `api.themes.getRelationships()`

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.4.1 | 打开主题管理页，查看关系图 | 显示基于真实共现数据的关联图 |
| T4.4.2 | 两主题常在同一论文中同时标注 | 它们之间有较粗的连线 |
| T4.4.3 | 无共现的两主题 | 它们之间没有连线 |
| T4.4.4 | 节点大小 | 与论文数量成正比 |
| T4.4.5 | 调用 API | 返回合法的 nodes/links 结构 |

---

### 4.5 状态下拉选择恢复

#### 问题描述

主题管理页面的"所有状态"下拉选择不起作用。

#### 根因分析

文件：`backend/static/themes.html`

`#theme-filter` 下拉框的 change 事件可能未绑定到 `applyFilters()`，或 `applyFilters()` 没有读取该下拉框的值（与 4.2 同一问题）。

#### 改进方案

与 4.2 统一修复。确保 `#theme-filter` 的 change 事件绑定到 `applyFilters()`，并在 `applyFilters()` 中读取并应用过滤逻辑。

如果后端需要支持按状态过滤（而非前端过滤），则增加 `status` 参数到 `GET /api/v1/themes`：

```python
# themes.py
@router.get("")
async def list_themes(status: str = None):
    themes = await theme_service.get_all_themes()
    if status and status != "all":
        themes = [t for t in themes if t.get("status") == status]
    return themes
```

注意：需要在 `get_all_themes()` 中计算主题状态（hot/growing/stable/declining），基于论文数量和增长率。

#### 涉及文件

- `backend/static/themes.html` — 事件绑定、`applyFilters()` 逻辑

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.5.1 | 下拉选择"热门" | 只显示论文数多的主题 |
| T4.5.2 | 下拉选择"增长中" | 只显示近期增长的主题 |
| T4.5.3 | 下拉选择"所有状态" | 显示所有主题 |
| T4.5.4 | 组合使用状态下拉 + 搜索 | 两个过滤条件叠加 |

---

### 4.6 提取功能检验

#### 问题描述

主题详情页中的"提取"功能存在问题，需要检验。

#### 现状分析

文件：`backend/static/theme_detail.html` — `startThemeExtraction()` 函数

该功能从主题下的论文中提取现象（phenomena）和问题解决方案（problem-solutions）。

文件：`backend/app/api/v1/extraction.py`

相关端点：
- `POST /api/v1/extraction/extract/{paper_id}` — 对单篇论文执行提取
- `GET /api/v1/extraction/phenomena` — 获取提取结果
- `GET /api/v1/extraction/problem-solutions` — 获取问题解决方案

潜在问题：
- 提取功能依赖 LLM，如果 LLM 未配置会失败
- 提取结果写入 `general_phenomena` 和 `problem_solutions` 表（仅 arxiv.db 有这些表）
- 非 arXiv 库的论文提取后，结果可能写入失败
- 提取结果的 UI 展示和关联是否正确

#### 改进方案

1. 检查 `startThemeExtraction()` 的调用链：从前端 → API → LLM → 写入数据库 → 返回结果
2. 确认提取结果在哪展示：是否在主题详情页的特定 tab 中
3. 修复可能的问题：
   - 非 arXiv 库论文的提取结果写入路径（可能需要指定目标库或写入 arxiv.db）
   - LLM 未配置时的友好提示
   - 提取进度反馈
4. 增加提取结果的展示区域

#### 涉及文件

- `backend/static/theme_detail.html` — `startThemeExtraction()` 及结果展示
- `backend/app/api/v1/extraction.py` — 提取端点
- `backend/app/services/extraction_service.py`（或对应服务）— 提取逻辑

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.6.1 | 在主题详情页点击"提取" | 开始提取，显示进度 |
| T4.6.2 | 提取完成后 | 显示提取到的现象和解决方案列表 |
| T4.6.3 | 对无总结的论文执行提取 | 跳过或先自动生成总结 |
| T4.6.4 | LLM 未配置时点击提取 | 友好提示"请先配置 LLM" |
| T4.6.5 | 提取后查看现象页面 | 提取结果出现在现象列表中 |
| T4.6.6 | 提取后查看问题解决方案页面 | 提取结果出现在解决方案列表中 |

---

### 4.7 统一提示框

#### 问题描述

系统中同时使用了浏览器原生 `alert()`/`confirm()`/`prompt()` 和自定义的提示组件，需要统一。

#### 现状分析

各页面混用情况：
- `themes.html`：使用了 `PlatformDialog.prompt()`（自定义）但在某些地方仍用 `alert()`
- `conferences.html`：混用 `confirm()` 和自定义 modal
- `phenomena.html`：有自定义 `showToast()` 但也有 `alert()`
- `solutions.html`：同上
- `batchOperations()` 中使用了 `alert('批量操作功能开发中...')`

#### 改进方案

**1. 建立统一的 UI 组件库**

在 `backend/static/js/ui-components.js`（新建）或扩展现有 JS 文件中定义：

```javascript
// 统一 Toast 提示
window.ZIANToast = {
    show(message, type = 'info', duration = 3000) { ... },
    success(message) { this.show(message, 'success'); },
    error(message) { this.show(message, 'error', 5000); },
    warning(message) { this.show(message, 'warning'); },
    info(message) { this.show(message, 'info'); }
};

// 统一确认对话框（替代 confirm()）
window.ZIANConfirm = {
    async show({ title, message, confirmText, cancelText, type }) { ... }
};

// 统一输入对话框（替代 prompt()）
window.ZIANPrompt = {
    async show({ title, placeholder, defaultValue, validate }) { ... }
};
```

**2. 全局替换**

在所有 HTML 文件中：
- `alert(msg)` → `ZIANToast.info(msg)` 或 `ZIANToast.error(msg)`
- `confirm(msg)` → `await ZIANConfirm.show({ message: msg })`
- `prompt(msg)` → `await ZIANPrompt.show({ title: msg })`

**3. 样式**

使用 Tailwind CSS 保证与系统整体风格一致，包含图标、动画和颜色语义（success=绿色、error=红色、warning=黄色、info=蓝色）。

#### 涉及文件

- 新建 `backend/static/js/ui-components.js`
- `backend/static/conferences.html` — 替换原生对话框
- `backend/static/themes.html` — 替换原生对话框
- `backend/static/theme_detail.html` — 替换原生对话框
- `backend/static/phenomena.html` — 替换原生对话框
- `backend/static/solutions.html` — 替换原生对话框
- `backend/static/search.html` — 替换原生对话框
- `backend/static/config.html` — 替换原生对话框
- `backend/static/index.html` — 替换原生对话框

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T4.7.1 | 触发成功提示 | 显示绿色 toast，3 秒后自动消失 |
| T4.7.2 | 触发错误提示 | 显示红色 toast，5 秒后消失 |
| T4.7.3 | 触发确认对话框 | 显示自定义对话框，有确认/取消按钮 |
| T4.7.4 | 触发输入对话框 | 显示自定义输入框，有验证和提交 |
| T4.7.5 | 全局搜索 `alert(`, `confirm(`, `prompt(` | 不存在原生调用（全部替换完成） |
| T4.7.6 | 在低分辨率屏幕查看提示框 | 提示框居中显示，不溢出 |

---

## 5. 论文检索

### 5.1 增大最大结果数

#### 问题描述

论文检索页面的最大结果数限制太小。

#### 现状分析

文件：`backend/static/search.html`

搜索表单中有一个最大结果数下拉框（`maxResults`），当前选项可能限制在 50 或 100。

文件：`backend/app/services/arxiv_service.py`

`search()` 方法的 `max_results` 参数直接传递给 arXiv API。arXiv API 单次请求最多返回 200 条（通过 `max_results` 参数），但可以通过分页获取更多。

#### 改进方案

1. 前端增大选项：

```html
<select id="max-results">
    <option value="20">20 篇</option>
    <option value="50">50 篇</option>
    <option value="100" selected>100 篇</option>
    <option value="200">200 篇</option>
    <option value="500">500 篇</option>
</select>
```

2. 后端支持大结果集分页：

```python
# arxiv_service.py
async def search(self, keywords, year, max_results):
    # arXiv API 单次最多 200 条，大于 200 时分页获取
    batch_size = 200
    all_results = []
    for start in range(0, max_results, batch_size):
        batch = await self._fetch_batch(query, start, min(batch_size, max_results - start))
        all_results.extend(batch)
        if len(batch) < batch_size:
            break  # 没有更多结果了
    return all_results
```

3. 前端对大批量结果增加分页或虚拟滚动展示

#### 涉及文件

- `backend/static/search.html` — 增大下拉选项
- `backend/app/services/arxiv_service.py` — 支持分页获取大结果集
- `backend/app/api/v1/arxiv.py` — 传递 max_results 参数

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T5.1.1 | 选择 200 篇搜索 | 返回最多 200 条结果 |
| T5.1.2 | 选择 500 篇搜索 | 分页获取，返回最多 500 条结果 |
| T5.1.3 | 搜索结果不足 500 条 | 返回实际数量，不报错 |
| T5.1.4 | 大结果集的加载时间 | 500 条在 30 秒内返回（arXiv API 限速） |

---

### 5.2 后台检索不阻断

#### 问题描述

用户点击检索后切换到其他页面，检索进程应继续在后台运行。返回检索页面时能看到结果。

#### 现状分析

文件：`backend/static/search.html`

当前搜索逻辑：
1. 用户点击搜索按钮 → 前端调用 `api.crawler.search()` → 等待响应 → 渲染结果
2. 如果用户在等待期间切换页面，当前实现使用 `sessionStorage` 保存搜索状态（`persistState()`），有 30 分钟 TTL
3. 但搜索请求本身是同步等待的——如果用户切换页面，fetch 请求不会取消但用户回来后需要手动恢复

`persistState()` 保存了搜索关键词和已返回的结果，但**不保存正在进行的请求状态**。

#### 改进方案

**方案：后台搜索 + 全局状态管理**

1. **搜索请求转为后台任务**：

```javascript
// 全局搜索管理器（放在独立 JS 文件中，如 search-manager.js）
window.SearchManager = {
    currentSearch: null,  // { keywords, year, maxResults, status, results, error }
    
    startSearch(keywords, year, maxResults) {
        this.currentSearch = { keywords, year, maxResults, status: 'searching', results: null };
        this._doSearch(keywords, year, maxResults);
    },
    
    async _doSearch(keywords, year, maxResults) {
        try {
            const res = await api.crawler.search(keywords, year, maxResults);
            this.currentSearch.status = 'done';
            this.currentSearch.results = res.data || [];
        } catch (err) {
            this.currentSearch.status = 'error';
            this.currentSearch.error = err.message;
        }
        // 通知所有打开的搜索页面
        window.dispatchEvent(new CustomEvent('search-complete'));
    },
    
    getStatus() {
        return this.currentSearch?.status || 'idle';
    },
    
    getResults() {
        return this.currentSearch?.results || [];
    }
};
```

2. **页面恢复逻辑**：

```javascript
// search.html 页面加载时
document.addEventListener('DOMContentLoaded', () => {
    const status = SearchManager.getStatus();
    if (status === 'searching') {
        showSearchingIndicator();
        // 监听完成事件
        window.addEventListener('search-complete', () => {
            const results = SearchManager.getResults();
            renderResults(results);
        }, { once: true });
    } else if (status === 'done') {
        renderResults(SearchManager.getResults());
    } else if (status === 'error') {
        showError(SearchManager.currentSearch.error);
    }
});
```

3. **后端支持（可选）**：如果希望搜索在服务器端持久化（即使用户关闭浏览器也能恢复），可以将搜索任务存为后台任务：

```
POST /api/v1/arxiv/search-async — 启动异步搜索任务，返回 task_id
GET  /api/v1/arxiv/search-tasks/{task_id} — 轮询搜索任务状态和结果
```

#### 涉及文件

- `backend/static/search.html` — 搜索状态管理、页面恢复逻辑
- 新建 `backend/static/js/search-manager.js` — 全局搜索管理器
- `backend/app/api/v1/arxiv.py` — 可选的异步搜索端点

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T5.2.1 | 点击搜索后立即切换到其他页面 | 搜索在后台继续 |
| T5.2.2 | 搜索完成后回到搜索页面 | 自动显示搜索结果 |
| T5.2.3 | 搜索进行中回到搜索页面 | 显示"正在搜索..."状态 |
| T5.2.4 | 搜索失败后回到搜索页面 | 显示错误信息和重试按钮 |
| T5.2.5 | 搜索完成后在结果中导入论文 | 导入成功，已导入项标记更新 |
| T5.2.6 | 同时发起两次搜索 | 第二次搜索替换第一次（或排队） |

---

### 5.3 arXiv 检索逻辑梳理

#### 问题描述

需要全面梳理 arXiv 检索的代码逻辑，确保搜索准确性和稳定性。

#### 现状分析

文件：`backend/app/services/arxiv_service.py`

**检索流程**：

```
前端 search.html
  → api.crawler.search(keywords, year, maxResults)
  → POST /api/v1/arxiv/search
  → ArxivService.search(keywords, year, max_results)
    → _build_query(keywords, year)  — 构造 arXiv API query
    → _fetch_with_retry(query, start, max_results)
      → _fetch_batch_with_fallback(query, start, max_results)
        → _fetch_batch(query, start, max_results)  — 主 endpoint
        → _fetch_batch(query, start, max_results)  — fallback endpoint
      → 指数退避重试（3次，429 特殊处理）
    → _parse_xml(xml_data)
      → _parse_entry(entry)  ← 之前有 Element 真值判断 bug（已修复）
    → mark_existing_papers(papers)  — 标记已在库中的论文
  → 返回结果列表
```

**query 构造逻辑**：

`search()` 方法（面向前端自然语言）：
- 空格分词 → AND 连接
- 引号 `"..."` → 精确匹配短语
- `+word` → 必须包含
- `-word` → 排除
- year 参数 → `submittedDate:[start TO end]`

`search_papers()` 方法（面向程序布尔查询）：
- `;` 或 `AND` → 交集
- `,` 或 `OR` → 并集
- `"..."` → 精确匹配

**已知问题**（部分已修复）：

| 问题 | 状态 | 说明 |
|------|------|------|
| `_parse_entry` 中 Element 真值判断恒为 False | ✅ 已修复 | `if not all([...])` → `if any(elem is None ...)` |
| `_fetch_batch` 硬编码 `sortBy=submittedDate` | ✅ 已修复 | 增加 `sort_by` 可选参数 |
| `_fetch_batch` 使用 `asyncio.get_event_loop()` | ⚠️ 待修复 | Python 3.10+ 已废弃，改用 `get_running_loop()` |
| `save_papers` 中 N+1 查询模式 | ⚠️ 待优化 | 逐条 SELECT 去重，大批量时慢 |
| `_request_lock` 惰性初始化竞态 | ⚠️ 低风险 | 理论上可能竞态，实际不太会触发 |

#### 改进方案

1. **修复 `asyncio.get_event_loop()` 废弃调用**：

```python
# 修复前
loop = asyncio.get_event_loop()
# 修复后
loop = asyncio.get_running_loop()
```

2. **优化批量去重**：

```python
async def save_papers(self, papers, check_duplicates=True):
    if not check_duplicates:
        # 批量 INSERT
        ...
        return len(papers)
    
    # 批量查询已存在的 ID 和标题
    existing_ids = set()
    existing_titles = set()
    ids = [p.id for p in papers]
    titles = [p.title for p in papers]
    
    # 一次性查询
    results = conn.execute(
        "SELECT id, title FROM papers WHERE id IN ({}) OR title IN ({})".format(
            ",".join(["?"] * len(ids)),
            ",".join(["?"] * len(titles))
        ),
        ids + titles
    ).fetchall()
    
    for row in results:
        existing_ids.add(row[0])
        existing_titles.add(row[1])
    
    # 过滤新论文
    new_papers = [p for p in papers if p.id not in existing_ids and p.title not in existing_titles]
    # 批量 INSERT
    ...
```

3. **增加搜索日志**：记录每次搜索的 query、结果数、耗时、来源（前端/ingest），便于排查问题

4. **前端搜索语法提示**：在搜索框下方显示支持的语法（空格=AND、引号=精确匹配、+/-包含/排除）

#### 涉及文件

- `backend/app/services/arxiv_service.py` — 修复废弃调用、优化去重、增加日志
- `backend/static/search.html` — 搜索语法提示

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T5.3.1 | 搜索 "attention is all you need" | 返回 Vaswani 等人的经典论文（relevance 排序） |
| T5.3.2 | 搜索 `transformer "vision"` | 返回标题/摘要含 "vision transformer" 的论文 |
| T5.3.3 | 搜索 `LLM +reasoning -survey` | 返回含 LLM 和 reasoning 但不含 survey 的论文 |
| T5.3.4 | 搜索结果中标记已入库 | 正确标记已在本地库中的论文 |
| T5.3.5 | 批量导入 50 篇论文 | 导入成功，去重正确 |
| T5.3.6 | 搜索后查看后端日志 | 记录了 query、结果数、耗时 |
| T5.3.7 | arXiv API 返回 429 | 自动退避重试，最终返回结果 |

---

## 6. 现象和问题解决与论文检索结合

### 问题描述

"现象"（phenomena）和"问题解决"（problem-solutions）页面目前是独立的 CRUD 管理界面，与论文检索系统没有打通。用户希望将两者结合，使得在检索论文时能看到相关的现象和解决方案，在查看现象时能跳转到对应论文。

#### 现状分析

文件：`backend/static/phenomena.html` + `backend/static/solutions.html`

当前状态：
- 现象和解决方案通过人工提取或 LLM 提取产生，存储在 arxiv.db 的 `general_phenomena` 和 `problem_solutions` 表中
- 现象页面支持搜索（但实现是全量拉取 + 前端过滤，效率低）
- 解决方案页面支持搜索（后端过滤）
- 两者都支持关联论文（通过 `paper_ids` 字段），但没有与论文检索页面联动

已发现的 Bug：
- `phenomena.html` 的 `batchDelete()` 成功后调用 `loadPhenomena()`，但该函数不存在（应为 `loadAllPhenomena()`）→ **ReferenceError**
- `phenomena.html` 的 `updateBatchDeleteButton()` 引用 `#select-all-checkbox`，实际元素 ID 是 `#select-all` → 更新逻辑失效
- `solutions.html` 的 `highlightKeywords()` 存在正则注入风险和 XSS 风险
- `solutions.html` 的 `marked.setOptions({ sanitize: false })` 允许原始 HTML 渲染 → XSS 风险

#### 改进方案

**1. 论文检索页面增加"相关现象"和"解决方案"标签**

在 `search.html` 的搜索结果卡片中，如果该论文有关联的现象或解决方案，显示标签和快速跳转链接：

```html
<div class="paper-card">
    <h3>论文标题</h3>
    <p>摘要...</p>
    <div class="tags">
        <span class="tag tag-phenomenon" onclick="goToPhenomenon(id)">
            🔬 3 个相关现象
        </span>
        <span class="tag tag-solution" onclick="goToSolution(id)">
            💡 2 个解决方案
        </span>
    </div>
</div>
```

后端增加端点：

```
GET /api/v1/extraction/by-paper/{paper_id} — 返回该论文关联的所有现象和解决方案
```

**2. 现象/解决方案页面增加论文检索入口**

在 `phenomena.html` 和 `solutions.html` 的详情弹窗中，显示关联论文的卡片（含标题、年份、总结摘要），并提供"跳转到论文"按钮。

**3. 论文卡片增加"提取现象"入口**

在会议论文集和主题详情页的论文卡片上，增加"提取现象"快捷按钮，点击后直接对该论文执行提取操作。

**4. 修复已知 Bug**

- `phenomena.html`：`batchDelete()` 中 `loadPhenomena()` → `loadAllPhenomena()`
- `phenomena.html`：`updateBatchDeleteButton()` 中 `#select-all-checkbox` → `#select-all`
- `solutions.html`：`highlightKeywords()` 增加正则转义
- `solutions.html`：`marked.setOptions({ sanitize: true })` 或使用 DOMPurify
- `phenomena.html`：搜索改为后端分页过滤，不拉全量
- 两者的 `batchDelete()` 改为批量 API 调用（或 `Promise.all` 并发删除）

**5. 统一搜索入口**

在全局搜索框中增加搜索范围选择：
- 搜论文（默认）
- 搜现象
- 搜解决方案
- 全部

后端增加统一搜索端点：

```
GET /api/v1/search?q=关键词&type=all&page=1&size=20
  → 返回 { papers: [...], phenomena: [...], solutions: [...] }
```

#### 涉及文件

- `backend/static/search.html` — 增加相关现象/解决方案标签
- `backend/static/phenomena.html` — 修复 Bug、增加论文检索入口
- `backend/static/solutions.html` — 修复 Bug、增加论文检索入口
- `backend/static/conferences.html` — 卡片增加"提取现象"按钮
- `backend/static/theme_detail.html` — 卡片增加"提取现象"按钮
- `backend/app/api/v1/extraction.py` — 新增 `by-paper/{paper_id}` 端点
- `backend/app/services/extraction_service.py` — 查询论文关联的现象和解决方案

#### 测试用例

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T6.1 | 在论文检索结果中查看卡片 | 有关联现象的论文显示标签 |
| T6.2 | 点击"3 个相关现象"标签 | 跳转到现象页面并高亮对应现象 |
| T6.3 | 在现象详情弹窗中查看关联论文 | 显示论文标题、年份、摘要 |
| T6.4 | 点击"跳转到论文" | 跳转到论文详情或会议论文集对应位置 |
| T6.5 | 批量删除现象后 | 列表正确刷新，不报 ReferenceError |
| T6.6 | 搜索特殊字符（如括号） | 不报正则错误 |
| T6.7 | 全局搜索选择"全部" | 返回论文 + 现象 + 解决方案的混合结果 |

---

## 7. 系统配置按钮测试

### 问题描述

系统配置页面（`config.html`）的每个按钮和功能都需要逐一测试。

#### 现状分析

文件：`backend/static/config.html`

配置页面有 4 个 Tab：

**Tab 1: 数据采集**
- 爬虫定时任务配置（`scheduleManager.saveCrawlSchedule()`）— 配置 arXiv 爬取的时间间隔
- 数据源健康检测刷新（`configUtils.refreshDataSources(force)`）— 检测各数据源可访问性
- 向量搜索配置（如有）
- 后台任务列表查看（`api.settings.getBackgroundTasks(30)`）

**Tab 2: API 配置**
- LLM API Key 输入和保存
- API 提供商选择（OpenAI / Anthropic / 自定义）
- 模型选择
- API 用量统计

**Tab 3: 系统监控**
- CPU / 内存 / 磁盘 / 网络实时指标（`configUtils.refreshMetrics()`，每 5 秒轮询）
- 实时日志查看（`configUtils.refreshLogs()`，支持级别过滤）

**Tab 4: 用户设置**
- 界面偏好
- 通知设置（邮件 / 浏览器推送）
- 深色/浅色模式（当前禁用，标注"功能开发中"）

已知 Bug：
- CSS 语法错误：`.nav-link.active::after` 和 `.status-indicator` 缺少左花括号 `{`
- 深色模式未实现
- 邮件通知只是 UI 设置，没有实际发送逻辑

#### 测试用例清单

**Tab 1: 数据采集**

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T7.1.1 | 设置爬虫定时为每天 9:00 并保存 | 保存成功，刷新后值保持 |
| T7.1.2 | 设置爬虫定时为每小时并保存 | 保存成功 |
| T7.1.3 | 关闭爬虫定时并保存 | 保存成功，定时任务暂停 |
| T7.1.4 | 点击"刷新数据源状态" | 各数据源显示在线/离线状态 |
| T7.1.5 | 查看后台任务列表 | 显示最近 30 个任务及其状态 |
| T7.1.6 | 手动触发爬虫任务 | 任务开始执行，状态变为 running |
| T7.1.7 | 设置日报定时任务并保存 | 保存成功 |
| T7.1.8 | 设置数据源检测定时并保存 | 保存成功 |

**Tab 2: API 配置**

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T7.2.1 | 输入 OpenAI API Key 并保存 | 保存成功，Key 不明文显示 |
| T7.2.2 | 输入无效 API Key | 保存后在使用时报错（或保存时校验） |
| T7.2.3 | 切换 API 提供商为 Anthropic | 模型列表更新为 Anthropic 模型 |
| T7.2.4 | 选择不同的模型 | 保存成功，后续 LLM 调用使用新模型 |
| T7.2.5 | 查看 API 用量统计 | 显示调用次数、Token 消耗等 |
| T7.2.6 | 不配置任何 API Key | 系统其他功能（总结、提取等）提示"请先配置 LLM" |
| T7.2.7 | 编辑 Prompt 模板并保存 | 保存成功，后续总结使用新 prompt |

**Tab 3: 系统监控**

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T7.3.1 | 切换到系统监控 Tab | CPU/内存/磁盘/网络指标正常显示 |
| T7.3.2 | 等待 5 秒 | 指标自动刷新 |
| T7.3.3 | 切换到其他 Tab | 指标轮询暂停（节省资源） |
| T7.3.4 | 查看日志 | 显示最近日志条目 |
| T7.3.5 | 过滤日志级别为 ERROR | 只显示 ERROR 级别日志 |
| T7.3.6 | 修复 CSS 语法错误后 | 导航栏 active 样式和状态指示器正确渲染 |

**Tab 4: 用户设置**

| 编号 | 操作 | 预期结果 |
|------|------|---------|
| T7.4.1 | 开启邮件通知 | 保存成功（但实际不发邮件，显示"功能开发中"提示） |
| T7.4.2 | 开启浏览器推送 | 请求浏览器通知权限 |
| T7.4.3 | 查看深色模式开关 | 显示"功能开发中"，不可点击 |
| T7.4.4 | 修改界面偏好并保存 | 保存到 localStorage，刷新后保持 |

#### 涉及文件

- `backend/static/config.html` — CSS 修复、功能完善
- `backend/app/api/v1/scheduler.py` — 定时任务配置端点
- `backend/app/api/v1/settings.py` — API Key、Prompt 等配置端点
- `backend/app/api/v1/system.py` — 系统监控端点
- `backend/app/api/v1/data_sources.py` — 数据源状态端点

---

## 8. 附录：已知的前置 Bug 清单

以下是代码审查中发现的所有已知 Bug，按优先级排列。这些 Bug 应在执行上述改进之前或同时修复。

### 阻断级（P0）

| 编号 | 文件 | 描述 | 修复方案 |
|------|------|------|---------|
| B0.1 | `api-client.js` | `api.papers.summarize` 方法不存在，导致一键总结功能完全不可用 | 补全 `summarize` 方法 |
| B0.2 | `phenomena.html` | `batchDelete()` 中调用 `loadPhenomena()`，该函数不存在（应为 `loadAllPhenomena()`），导致批量删除后页面崩溃 | 修正函数名 |

### 高优先级（P1）

| 编号 | 文件 | 描述 | 修复方案 |
|------|------|------|---------|
| B1.1 | `themes.html` | `applyFilters()` 未实现排序逻辑，排序下拉完全无效 | 补全排序和过滤逻辑 |
| B1.2 | `themes.html` | `batchOperations()` 是 stub，只弹 alert | 实现批量操作功能 |
| B1.3 | `themes.html` | `initThemeRelationChart()` 使用 `Math.random()` 生成假数据 | 接入真实主题共现数据 |
| B1.4 | `index.html` | `crawlerUtils` 引用不存在的 DOM 元素 `#crawl-progress`、`#current-crawl-task` | 补全 DOM 元素 |
| B1.5 | `index.html` | 关键词云使用 `echarts-wordcloud` 但未引入该插件 | 引入 `echarts-wordcloud.min.js` |
| B1.6 | `conferences.html` | 总结失败后 UI 仍显示"已总结"，不回滚状态 | 增加 try-catch 和状态回滚 |
| B1.7 | `api-client.js` | `updateSummary` 和 `updateTheme` 通过 query 参数传递长文本，可能超 URL 长度限制 | 改为 request body 传递 |

### 中优先级（P2）

| 编号 | 文件 | 描述 | 修复方案 |
|------|------|------|---------|
| B2.1 | `theme_service.py:114` | `current_year = 2024` 硬编码 | 改为 `datetime.now().year` |
| B2.2 | `config.html` | CSS 语法错误：`.nav-link.active::after` 和 `.status-indicator` 缺少左花括号 | 补全 CSS 花括号 |
| B2.3 | `phenomena.html` | `updateBatchDeleteButton()` 引用 `#select-all-checkbox`，实际 ID 是 `#select-all` | 修正元素 ID |
| B2.4 | `solutions.html` | `highlightKeywords()` 正则注入风险 | 转义正则特殊字符 |
| B2.5 | `solutions.html` | `marked.setOptions({ sanitize: false })` XSS 风险 | 改为 `sanitize: true` 或使用 DOMPurify |
| B2.6 | `arxiv_service.py:451` | 使用废弃的 `asyncio.get_event_loop()` | 改为 `asyncio.get_running_loop()` |
| B2.7 | `conferences.html` 等 | 5 个 HTML 文件仍有 UTF-8 BOM（`EF BB BF`） | 去除 BOM |
| B2.8 | `theme_detail.html` | 约 15 处旧 API 路径（`/api/theme_papers` 等）需对齐到 `/api/v1/themes/...` | 批量替换 API 路径 |

### 低优先级（P3）

| 编号 | 文件 | 描述 | 修复方案 |
|------|------|------|---------|
| B3.1 | `phenomena.html` | `searchPhenomena()` 全量拉取后前端过滤，效率低 | 改为后端分页过滤 |
| B3.2 | `phenomena.html` / `solutions.html` | `batchDelete()` 逐条串行删除 | 改为 `Promise.all` 并发或批量 API |
| B3.3 | `library_service.py` | `get_engine()` 每次创建新 engine 不缓存 | 增加 engine 缓存 |
| B3.4 | `arxiv_service.py` | `save_papers` 中 N+1 查询去重 | 改为批量查询 |
| B3.5 | `daily_briefing_service.py` | `_fetch_hacker_news()` 串行获取 200 条 HN 故事 | 改为并发获取 |
| B3.6 | `main.js` | mock 数据与真实 API 调用混用 | 移除 mock 数据 |
| B3.7 | `papers.py:67` | `Pagination(pages=0)` 可能始终返回 0 | 确认是否自动计算 |
| B3.8 | `library_service.py` / `theme_service.py` | JSON 元数据文件无锁，并发写入可能丢数据 | 增加文件锁 |

---

## 执行顺序建议

按依赖关系和优先级排列的推荐执行顺序：

**阶段一：修复阻断级 Bug（P0）**
1. B0.1 — 补全 `api.papers.summarize` 方法
2. B0.2 — 修复 `phenomena.html` 函数名

**阶段二：修复高优先级 Bug（P1）**
3. B1.6 — 修复总结失败后的 UI 状态回滚
4. B1.7 — 修复 `updateSummary` / `updateTheme` 参数传递方式
5. B1.1 — 恢复主题搜索和排序功能
6. B1.4 + B1.5 — 修复仪表盘 DOM 元素和 wordcloud 插件
7. B2.7 — 清除 5 个 HTML 文件的 BOM
8. B2.8 — 对齐 `theme_detail.html` 旧 API 路径
9. B2.2 — 修复 `config.html` CSS 语法

**阶段三：功能完善**
10. 第 1 节 — 卡片排序逻辑
11. 第 4.2 节 — 恢复主题排序和过滤
12. 第 4.5 节 — 恢复状态下拉
13. 第 4.7 节 — 统一提示框
14. 第 5.1 节 — 增大检索最大结果数
15. 第 5.2 节 — 后台检索不阻断
16. 第 2.4 节 — 弹窗滚动条约束
17. 第 4.3 节 — 实现批量操作功能

**阶段四：结构性改动**
18. 第 2.6 节 — 数据库外接迁移能力
19. 第 4.1 节 — 主题子树目录形式
20. 第 6 节 — 现象/解决方案与论文检索结合
21. 第 3 节 — 仪表盘逻辑梳理和改动
22. 第 4.4 节 — 主题关联分析接入真实数据

**阶段五：测试验证**
23. 第 2.3 节 — 收集 2025 年 arXiv 论文，测试年份
24. 第 2.1 节 — 自定义库编辑功能测试
25. 第 2.7 节 — 数据库结构确认
26. 第 7 节 — 系统配置按钮逐项测试
27. 第 5.3 节 — arXiv 检索逻辑端到端测试
28. 第 4.6 节 — 提取功能检验

---

> **文档版本**：v1.0
>
> **最后更新**：2026-08-12
>
> **维护说明**：code agent 在执行每个条目时，请在对应位置标注完成状态和 PR/commit 编号。
