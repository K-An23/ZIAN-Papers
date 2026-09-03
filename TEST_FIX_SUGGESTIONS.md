# ZIAN-Papers 平台功能测试修改建议

> 基于 2026-08-16 全功能自动化测试生成的修改建议  
> 测试范围：7 个前端页面 + 后端 API 接口  
> 测试用例总数：80 项 | 通过：56 | 警告：16 | 失败：8

---

## 一、严重问题（FAIL — 必须修复）

### 1.1 自定义论文库无法删除论文

**影响页面**：conferences.html  
**API 端点**：`DELETE /api/v1/custom-libraries/{id}/papers/{paper_id}`  
**现象**：返回 `405 Method Not Allowed`，用户一旦将论文添加到自定义库就无法移除。  
**修复建议**：

后端（`app/api/v1/custom_libraries.py` 或等效路由文件）：
```python
@router.delete("/{library_id}/papers/{paper_id}")
async def remove_paper_from_library(library_id: int, paper_id: str):
    """从自定义论文库中移除论文"""
    result = await custom_library_repo.remove_paper(library_id, paper_id)
    if not result:
        raise HTTPException(status_code=404, detail="论文不存在于该库中")
    return {"success": True, "message": "论文已移除"}
```

前端（`conferences.html`）：
- 在论文卡片的操作按钮区域增加"🗑️ 移除"按钮（仅自定义库时显示）
- 点击后弹出确认对话框，确认后调用 DELETE API

---

### 1.2 by_conference 会议名称大小写不一致

**影响页面**：theme_detail.html（统计图表）  
**现象**：`GET /api/v1/themes/{theme}/stats` 返回 `by_conference: {"arXiv": 76, "arxiv": 54}`，同一会议因大小写不同被拆分为两个条目，导致统计图表数据不准确。  
**修复建议**：

方案一（推荐 — 入库时归一化）：
```python
# app/services/paper_service.py 或入库逻辑中
def normalize_conference_name(conf: str) -> str:
    """归一化会议名称"""
    if not conf:
        return "Unknown"
    # 统一 arXiv 写法
    conf_lower = conf.lower().strip()
    if conf_lower == "arxiv":
        return "arXiv"
    # 其他会议保持 title case
    return conf.strip()
```

方案二（查询时聚合）：
```python
# stats 查询中使用 LOWER() 聚合
SELECT LOWER(display_conf) as conf, COUNT(*) as count
FROM papers WHERE theme = :theme
GROUP BY LOWER(display_conf)
```

---

### 1.3 搜索结果缺少站内论文详情入口

**影响页面**：search.html  
**现象**：arXiv 搜索结果仅提供外部 arXiv 和 PDF 链接，无站内详情页入口，用户无法在平台内查看完整元数据、关联现象或分析内容。  
**修复建议**：

前端（`search.html`）：
- 在每条搜索结果卡片中增加"📋 查看详情"按钮
- 如果论文已入库（通过 `GET /api/v1/papers/{arxiv_id}` 检查），跳转到站内详情弹窗
- 如果论文未入库，提供"📥 导入并查看"按钮，先导入再展示详情

---

### 1.4 问题解决页面缺少统计图表

**影响页面**：solutions.html  
**现象**：页面未加载任何图表库，无数据可视化组件，仅有文本形式的"总计: N 条"计数。  
**修复建议**：

- 引入 ECharts 或 Chart.js（与 dashboard 页面保持一致）
- 增加"问题数量趋势图"（按创建时间分组）
- 增加"方案数量分布图"（按问题分组）
- 增加"关联论文 Top 10"柱状图

---

### 1.5 问题解决页面缺少分页

**影响页面**：solutions.html  
**现象**：所有问题一次性加载显示，无分页控件。数据量增大后会影响性能。  
**修复建议**：

后端 API 增加分页参数：
```python
@router.get("/problem-solutions")
async def list_solutions(page: int = 1, page_size: int = 20, search: str = None):
    offset = (page - 1) * page_size
    total = await repo.count(search)
    items = await repo.list(search, offset, page_size)
    return {"data": items, "total": total, "page": page, "page_size": page_size}
```

前端增加分页控件（参照 conferences.html 的分页实现）。

---

### 1.6 问题解决页面缺少状态管理

**影响页面**：solutions.html  
**现象**：问题数据无 `status` 字段，无状态切换功能（如"待处理"/"已解决"/"已关闭"）。  
**修复建议**：

数据库 `problem_solutions` 表增加 `status` 字段：
```sql
ALTER TABLE problem_solutions ADD COLUMN status TEXT DEFAULT 'open';
```
前端增加状态标签和切换下拉框，支持按状态筛选。

---

### 1.7 问题解决页面缺少导出功能

**影响页面**：solutions.html  
**现象**：无导出按钮，不支持 CSV、JSON 等格式导出。  
**修复建议**：

参照 `theme_detail.html` 中的 `exportToJSON()` 函数，在 solutions.html 中增加：
```javascript
function exportSolutions() {
    const dataStr = JSON.stringify(allSolutions, null, 2);
    const blob = new Blob([dataStr], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `solutions_${new Date().toISOString().slice(0,10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
}
```

---

### 1.8 API 文档端点不可用

**影响 API**：`GET /docs` 和 `GET /openapi.json`  
**现象**：返回 404，FastAPI 自动文档被禁用。  
**修复建议**：

在 FastAPI 应用初始化时启用文档（或在生产环境中故意禁用则在开发环境中启用）：
```python
app = FastAPI(
    title="ZIAN-Papers API",
    docs_url="/docs",       # 确保未被设为 None
    redoc_url="/redoc",
    openapi_url="/openapi.json"
)
```

---

## 二、中等问题（WARNING — 建议修复）

### 2.1 主题页 growth_rate / monthly_trend 字段未填充

**影响页面**：themes.html  
**现象**：`loadThemesFromServer()` 只映射了 id、name、icon、description、count、color、keywords，未设置 `growth_rate` 和 `monthly_trend`。导致"增长中/稳定/下降"状态筛选和"按增长率/按趋势"排序功能无法正常工作（`abs(undefined) <= 0.1` 恒为 true）。  
**修复建议**：

```javascript
// themes.html — loadThemesFromServer() 中补充字段映射
const theme = {
    id: t.id,
    name: t.name,
    icon: t.icon || '📄',
    description: t.description || '',
    count: t.paper_count || t.count || 0,
    color: t.color,
    keywords: t.keywords || [],
    growth_rate: t.growth_rate || 0,      // 新增
    monthly_trend: t.monthly_trend || 0,   // 新增
};
```

后端 `/api/v1/themes` 端点需确认是否返回 `growth_rate` 和 `monthly_trend` 字段，如未返回需在查询中计算（基于近 30 天 vs 上 30 天的论文增量）。

---

### 2.2 主题关联图无边数据

**影响页面**：themes.html  
**现象**：`GET /api/v1/themes/relationships` 返回 7 个节点但 0 条边，力导向图显示为散点。  
**修复建议**：

方案一：基于共享论文计算关联
```python
# app/api/v1/themes.py
async def get_theme_relationships():
    # 查询同时属于多个主题的论文
    query = """
        SELECT t1.name as source, t2.name as target, COUNT(*) as weight
        FROM paper_themes pt1
        JOIN paper_themes pt2 ON pt1.paper_id = pt2.paper_id AND pt1.theme_id < t2.theme_id
        JOIN themes t1 ON pt1.theme_id = t1.id
        JOIN themes t2 ON pt2.theme_id = t2.id
        GROUP BY t1.name, t2.name
        HAVING weight > 0
    """
```

方案二：基于共享关键词计算相似度作为 fallback 边

方案三：无边时显示提示信息"当前主题间无关联数据"

---

### 2.3 metadata-stats 统计全为空

**影响页面**：theme_detail.html  
**现象**：`GET /api/v1/themes/{theme}/metadata-stats` 返回的全为空字典，4 个图表标签页显示空白。  
**修复建议**：

```javascript
// theme_detail.html 中渲染图表前检查数据
function renderMetadataChart(canvasId, data, label) {
    const entries = Object.entries(data || {});
    if (entries.length === 0) {
        const ctx = document.getElementById(canvasId).parentElement;
        ctx.innerHTML = '<div class="text-center text-gray-500 py-8">暂无数据，请先执行论文提取功能</div>';
        return;
    }
    // ... 正常渲染图表
}
```

---

### 2.4 配置页面保存功能缺少反馈

**影响页面**：config.html  
**现象**：点击"保存"按钮后无 toast 通知，"当前设置"文本不实时更新，刷新页面后值可能回滚。  
**修复建议**：

```javascript
// config.html — saveCrawlSchedule() 修改
async saveCrawlSchedule() {
    const hh = parseInt(document.getElementById('crawl-hh').value);
    const mm = parseInt(document.getElementById('crawl-mm').value);
    
    // 输入验证
    if (hh < 0 || hh > 23) { PlatformDialog.toast('小时必须在 0-23 之间', 'error'); return; }
    if (mm < 0 || mm > 59) { PlatformDialog.toast('分钟必须在 0-59 之间', 'error'); return; }
    
    try {
        const result = await api.config.saveCrawlSchedule({ hh, mm });
        if (result.success) {
            PlatformDialog.toast('✅ 保存成功', 'success');
            // 实时更新显示文本
            document.getElementById('current-schedule').textContent = `每天 ${String(hh).padStart(2,'0')}:${String(mm).padStart(2,'0')}`;
        } else {
            PlatformDialog.toast('❌ 保存失败: ' + result.message, 'error');
        }
    } catch (e) {
        PlatformDialog.toast('❌ 网络错误', 'error');
    }
}
```

---

### 2.5 配置页面复选框状态不可切换

**影响页面**：config.html  
**现象**：点击"启用自动抓取"复选框后，checked 状态未视觉切换。  
**修复建议**：

检查是否存在 JavaScript 代码在 click 事件中阻止了默认行为，或后端返回的状态覆盖了前端设置。确保：
```javascript
checkbox.addEventListener('change', (e) => {
    // 不要在 change handler 中重新设置 e.target.checked
    // 只读取值并保存
    const enabled = e.target.checked;
    api.config.saveAutoCrawl(enabled);
});
```

---

### 2.6 论文检索缺少分页功能

**影响页面**：search.html  
**现象**：通过"最大结果数"限制单次返回，但无分页控件，500 篇时列表过长。  
**修复建议**：

增加前端分页（搜索结果已一次性返回，前端切片即可）：
```javascript
let currentPage = 1;
const pageSize = 20;

function renderSearchResults(papers) {
    const totalPages = Math.ceil(papers.length / pageSize);
    const start = (currentPage - 1) * pageSize;
    const pageItems = papers.slice(start, start + pageSize);
    // 渲染 pageItems
    renderPagination(totalPages);
}
```

---

### 2.7 论文检索缺少排序功能

**影响页面**：search.html  
**现象**：搜索结果顺序完全由 arXiv 接口返回决定，用户无法按发布时间、相关性等排序。  
**修复建议**：

增加排序下拉框：
```html
<select id="search-sort-by">
    <option value="default">默认排序</option>
    <option value="date-desc">最新发布</option>
    <option value="date-asc">最早发布</option>
    <option value="title">标题排序</option>
</select>
```

---

### 2.8 论文检索缺少导出功能

**影响页面**：search.html  
**现象**：无搜索结果导出能力。  
**修复建议**：

增加 CSV/JSON/BibTeX 导出按钮，参照 theme_detail.html 的 `exportToJSON()` 实现。

---

### 2.9 实验现象页面缺少分类筛选

**影响页面**：phenomena.html  
**现象**：仅提供关键词搜索，无分类、标签、时间、论文数等多维筛选。  
**修复建议**：

- 增加分类标签字段（如"性能""精度""训练稳定性"等）
- 增加筛选侧边栏，支持按分类、关联论文数、创建时间筛选

---

### 2.10 实验现象页面缺少统计图表

**影响页面**：phenomena.html  
**现象**：未发现任何图表库或图表容器。  
**修复建议**：

增加 ECharts 图表：
- 现象总量趋势（按创建时间分组折线图）
- 分类分布（饼图）
- 关联论文数 Top 10（柱状图）

---

### 2.11 实验现象页面缺少分页

**影响页面**：phenomena.html  
**现象**：一次性加载全部现象，无分页或虚拟滚动。  
**修复建议**：

参照 conferences.html 的分页实现，增加前端或服务端分页。

---

### 2.12 主题列表缺少分页

**影响页面**：themes.html  
**现象**：所有主题一次性渲染，当前 7 条无问题，但主题增加到 50+ 时可能影响性能。  
**修复建议**：

增加懒加载或分页机制，当主题数量超过 20 时自动启用。

---

### 2.13 外部链接缺少安全属性

**影响页面**：index.html（以及所有页面）  
**现象**：外部链接使用 `target="_blank"` 但未添加 `rel="noopener noreferrer"`。  
**修复建议**：

全局搜索替换：
```html
<!-- 修改前 -->
<a href="https://example.com" target="_blank">
<!-- 修改后 -->
<a href="https://example.com" target="_blank" rel="noopener noreferrer">
```

---

### 2.14 sessionStorage 缓存可能显示旧数据

**影响页面**：solutions.html（及其他使用 state-persist.js 的页面）  
**现象**：30 分钟缓存有效期内优先从缓存恢复数据，搜索结果可能不反映最新操作。  
**修复建议**：

搜索/筛选操作时清除缓存：
```javascript
function searchSolutions() {
    sessionStorage.removeItem('academic_platform_page_state:solutions');
    // 然后执行搜索
}
```

---

### 2.15 外部链接缺少 noopener

**影响页面**：index.html 新闻链接  
**现象**：安全最佳实践建议添加 `rel="noopener noreferrer"`。

---

### 2.16 图表缺少响应式 resize

**影响页面**：index.html  
**现象**：ECharts 图表未监听窗口 resize 事件。  
**修复建议**：

```javascript
window.addEventListener('resize', () => {
    [themePieChart, trendLineChart, keywordCloudChart].forEach(chart => {
        if (chart) chart.resize();
    });
});
```

---

## 三、优化建议（低优先级）

### 3.1 仪表盘操作缺少用户反馈
- "重新加载快照""同步量子位当天内容""重新生成日报"按钮点击后无 toast 通知
- 建议增加操作成功/失败的 toast 提示

### 3.2 重新生成日报缺少确认对话框
- 该操作会覆盖现有数据，建议增加确认对话框

### 3.3 新闻分类筛选显示数量
- 建议在每个分类按钮上显示该分类的文章数量

### 3.4 配置页面输入验证
- HH 输入框应限制 0-23，MM 应限制 0-59
- 配置名称应增加唯一性校验

### 3.5 自定义库缺少可见的删除按钮
- conferences.html 中删除自定义库只能通过树形目录右键菜单，建议增加可见的删除按钮

### 3.6 搜索页特殊字符搜索优化
- 当前特殊字符搜索返回 0 结果但不报错，可考虑给出"关键词包含特殊字符可能导致无结果"的提示

---

## 四、修复优先级排序

| 优先级 | 问题编号 | 问题简述 | 影响面 |
|--------|---------|---------|--------|
| P0 | 1.1 | 自定义库无法删除论文 | 数据管理受阻 |
| P0 | 1.2 | 会议名称大小写不一致 | 统计数据错误 |
| P0 | 1.8 | API 文档不可用 | 开发效率 |
| P1 | 1.3 | 搜索无站内详情入口 | 用户体验 |
| P1 | 2.1 | growth_rate 未填充 | 筛选排序失效 |
| P1 | 2.4 | 配置保存无反馈 | 用户困惑 |
| P1 | 2.5 | 复选框不可切换 | 配置无法修改 |
| P2 | 1.4 | 问题解决无图表 | 数据可视化缺失 |
| P2 | 1.5 | 问题解决无分页 | 性能隐患 |
| P2 | 1.6 | 问题解决无状态管理 | 功能不完整 |
| P2 | 1.7 | 问题解决无导出 | 数据不可导出 |
| P2 | 2.6 | 搜索无分页 | 大量结果体验差 |
| P2 | 2.9 | 现象页无分类筛选 | 管理困难 |
| P2 | 2.10 | 现象页无图表 | 可视化缺失 |
| P2 | 2.11 | 现象页无分页 | 性能隐患 |
| P3 | 2.2 | 关联图无边 | 可视化不完整 |
| P3 | 2.3 | metadata-stats 为空 | 图表空白 |
| P3 | 2.7 | 搜索无排序 | 排序不便 |
| P3 | 2.8 | 搜索无导出 | 不可导出 |
| P3 | 2.13 | 外部链接安全属性 | 安全隐患 |
| P3 | 2.14 | 缓存旧数据 | 数据可能过时 |
| P3 | 2.16 | 图表不响应式 | 窗口缩放图表不变 |

---

## 五、总结

本次测试覆盖了平台的 7 个前端页面和后端 API，共计 80 项测试用例。核心功能（论文库管理、主题管理、日报生成、实验现象 CRUD）基本可用，但在以下方面需要改进：

1. **数据一致性**：会议名称大小写不一致导致统计数据错误，需要入库时归一化
2. **功能完整性**：自定义库论文删除、搜索结果详情、问题解决状态管理等核心功能缺失
3. **用户反馈**：多个页面的操作缺少 toast/toast 通知，用户无法感知操作结果
4. **数据可视化**：问题解决和实验现象页面缺少图表，主题详情的统计图表数据为空
5. **分页与性能**：多个列表页面缺少分页，数据量增大后存在性能风险
6. **安全性**：外部链接缺少 `rel="noopener noreferrer"` 属性

建议按上述优先级排序逐步修复，P0 级别问题应立即处理。
