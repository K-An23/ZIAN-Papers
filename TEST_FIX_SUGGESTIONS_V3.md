# ZIAN-Papers 平台第三轮测试修改建议

> 基于 2026-08-17 第三轮回归测试生成  
> 测试范围：7 个前端页面 + 后端 API 接口  
> 测试用例总数：80 项 | 通过：59 | 警告：10 | 失败：11  
> 上一轮（V2）问题修复率：已修复 13 项，未修复 3 项，新发现 7 项

---

## 一、上轮问题修复状态总览

### 已修复（13 项）

| V2 编号 | 问题 | 修复确认 |
|---------|------|---------|
| V2-N1 | 主题详情页 clearChatHistory 语法错误 | FIXED — 改为 async function，130 篇论文正确加载，12 项功能全部 PASS |
| V2-N2 | 搜索详情按钮 API 参数缺失（422） | FIXED — 请求带 conference=arxiv，弹窗加载完整 |
| V2-N3 | 自定义库论文删除前端未接入 | FIXED — 有"🗑️ 移除"按钮，调用 deletePaperFromLibrary，删除成功 |
| V2-N4 | 仪表盘三个按钮无 toast | FIXED — 三个按钮均有 toast 和确认对话框 |
| V2-C1 | 问题解决无统计图表 | 部分修复 — 新增两个图表容器，但 canvas 宽度为 0，图表不可见 |
| V2-C2 | 问题解决无分页 | FIXED — #sol-pagination 实现，页数>1 时显示页码 |
| V2-C3 | 问题解决无状态管理 | FIXED — 状态字段 open/in_progress/resolved，筛选和切换均工作，持久化验证通过 |
| V2-C4 | 问题解决无导出 | FIXED — exportSolutions() 函数实现 JSON 导出 |
| V2-C5 | 论文检索无分页 | 部分修复 — 分页代码存在，但搜索完成时不出现（需先操作排序才出现） |
| V2-C6 | 论文检索无排序 | FIXED — 4 个排序选项，切换后顺序变化 |
| V2-C7 | 论文检索无导出 | FIXED — exportSearchResults() 实现 JSON 下载 |
| V2-C8 | 实验现象无分类筛选 | FIXED — 7 个分类按钮，正向筛选正确 |
| V2-C10 | 实验现象无分页 | FIXED — 超过 20 条时出现页码，翻页正常 |

### 未修复（3 项）

| V2 编号 | 问题 | 本轮状态 |
|---------|------|---------|
| V2-C9 | 实验现象无统计图表 | NOT_FIXED — 仍未引入 ECharts |
| V2-C11 | 主题详情 metadata-stats 为空 | 部分修复 — 友好提示已显示（依赖 N1 修复后恢复），但元数据仍未提取 |
| V2-N4附录 | 配置页面向量配置保存无 toast | 未单独验证 |

---

## 二、新发现问题（7 项）

### N3-1. 主题管理页 growth_rate/monthly_trend 前端映射缺失（P0 — 回退Bug）

**影响页面**：themes.html  
**现象**：后端 API 已返回 growth_rate（如 Agent 记忆评测=1.0，Agent 记忆架构=-0.5）和 monthly_trend，但 `loadThemesFromServer()` 的 map 对象只保留了 id/name/icon/description/count/color/keywords，丢弃了 growth_rate 和 monthly_trend。导致"增长中/稳定/下降"状态筛选永远显示空或全量，"按增长率/按趋势"排序无效（全部比 0）。  
**严重程度**：P0 — 这是第二轮已修复的问题在第三轮回退了。  

**修复方案**：
```javascript
// themes.html — loadThemesFromServer() 约第 646-668 行
const theme = {
    id: t.id,
    name: t.name,
    icon: t.icon || '📄',
    description: t.description || '',
    count: t.paper_count || t.count || 0,
    color: t.color,
    keywords: t.keywords || [],
    growth_rate: t.growth_rate || 0,      // 补充
    monthly_trend: t.monthly_trend || 0,   // 补充
};
```

### N3-2. 会议论文集删除自定义库静默失败（P1）

**影响页面**：conferences.html  
**现象**：右键菜单"🗑️ 删除论文库"→ 确认对话框 → 点"确认删除"后对话框关闭但库仍在。直接调用 `deleteCustomLibrary(libId)` 可成功删除。  
**根因**：`confirmDeleteLibrary()` 先调 `closeDeleteConfirmModal()`，该函数将 `contextMenuLibId` 置为 null，随后 `deleteCustomLibrary(contextMenuLibId=null)` 静默失败。  

**修复方案**：
```javascript
// conferences.html — confirmDeleteLibrary() 约第 2699-2704 行
async function confirmDeleteLibrary() {
    // 先缓存变量
    const libId = contextMenuLibId;
    const libName = contextMenuLibName;
    // 再关闭弹窗
    closeDeleteConfirmModal();
    // 用缓存值调用
    await deleteCustomLibrary(libId, libName);
}
```

### N3-3. 问题解决页图表 canvas 宽度为 0（P1）

**影响页面**：solutions.html  
**现象**：新增了 #sol-status-chart 和 #sol-count-chart 两个 ECharts 容器，但初始化时 canvas 宽度为 0，图表不可见。容器 div 可见宽度为 566px，但 ECharts 在容器布局前就执行了 init。  

**修复方案**：
```javascript
// 方案一：延迟初始化
requestAnimationFrame(() => {
    initStatusChart();
    initCountChart();
});

// 方案二：初始化后手动 resize
const chart = echarts.init(document.getElementById('sol-status-chart'));
chart.resize(); // 强制重新计算尺寸

// 方案三：用 ResizeObserver 监听容器
const observer = new ResizeObserver(() => {
    if (chart && !chart.isDisposed()) chart.resize();
});
observer.observe(document.getElementById('sol-status-chart'));
```

### N3-4. 问题解决页卡片详情点击跳转 about:blank（P1）

**影响页面**：solutions.html  
**现象**：点击问题卡片后页面跳转到 about:blank，详情弹窗未打开。`showSolutionDetail()` 函数存在但 onclick 中的事件处理或参数传递有误。  

**修复方案**：检查卡片 onclick 中的 `event` 对象处理和 `showSolutionDetail` 调用参数，确保 `event.stopPropagation()` 和 `event.preventDefault()` 正确执行。可能是 onclick 中 JSON 序列化数据格式错误导致解析失败。

### N3-5. 问题解决页批量模式不生效（P2）

**影响页面**：solutions.html  
**现象**：点击"☑️ 批量"按钮后，`.batch-checkbox` 仍带 hidden，`#batch-controls` 仍为 hidden，批量模式未生效。  

**修复方案**：检查 `toggleBatchMode()` 是否正确切换 `batchModeActive` 状态，以及 `renderSolutions()` 后是否重新覆盖了复选框的 class。

### N3-6. 配置页面越界时间值显示"[object Object]"（P2）

**影响页面**：config.html  
**现象**：在 HH 输入框输入 99 或 25（绕过 HTML min/max），点击保存后显示"保存失败：[object Object]"。  
**根因**：`request()` 方法中 `throw new Error(body.detail)`，但 FastAPI 校验失败时 `body.detail` 是数组，被 Error 构造器强转为 "[object Object]"。该问题存在于三处重复的 request() 实现（L1054/L1190/L1346）。  

**修复方案**：
```javascript
// config.html — request() 方法
async function request(url, options) {
    const resp = await fetch(url, options);
    if (!resp.ok) {
        const body = await resp.json();
        const detail = body.detail || body.message || '请求失败';
        // 归一化数组格式的 detail
        const msg = Array.isArray(detail) 
            ? detail.map(d => d.msg || JSON.stringify(d)).join('; ')
            : String(detail);
        throw new Error(msg);
    }
    return resp.json();
}

// 同时补充客户端范围校验
function saveCrawlSchedule() {
    const hh = parseInt(document.getElementById('crawl-hh').value);
    const mm = parseInt(document.getElementById('crawl-mm').value);
    if (isNaN(hh) || hh < 0 || hh > 23) {
        showFeedback('crawl-schedule-feedback', '时必须在 0-23 之间', 'error');
        return;
    }
    if (isNaN(mm) || mm < 0 || mm > 59) {
        showFeedback('crawl-schedule-feedback', '分必须在 0-59 之间', 'error');
        return;
    }
    // ... 正常保存逻辑
}
```

### N3-7. 论文检索搜索完成后分页不出现（P2）

**影响页面**：search.html  
**现象**：搜索完成后分页控件不出现（走旧 `renderResults()` 一次性渲染全部），只有用户先操作排序下拉框才触发 `renderSearchPage()` 分页。  
**根因**：submit 回调中调用了旧的 `renderResults()` 而非 `applySortAndPage()`。  

**修复方案**：
```javascript
// search.html — 搜索完成回调
// 修改前
function onSearchComplete(results) {
    // ...
    renderResults(results);  // 旧方法，一次性渲染
}

// 修改后
function onSearchComplete(results) {
    // ...
    applySortAndPage();  // 新方法，排序+分页
}
```

---

## 三、其他观察到的问题

### O1. 实验现象分类筛选空结果回退全量（P2）

**影响页面**：phenomena.html  
**现象**：选择某分类后如无匹配现象，不显示"暂无数据"，而是回退显示全部数据。  
**根因**：`renderPhenomenaPage()` 中 `filteredPhenomena.length ? filteredPhenomena : allPhenomena`，空数组 length=0 为 falsy，回退到 all。  

**修复方案**：
```javascript
// 用标志区分"未筛选"和"筛选后为空"
const papersToRender = currentCategory 
    ? filteredPhenomena  // 有分类则用筛选结果（即使是空数组）
    : allPhenomena;      // 无分类用全量
```

### O2. 会议论文 AND 搜索语义待确认（P3）

**影响页面**：conferences.html  
**现象**：使用分号（AND）搜索 `diffusion;transformer` 时，返回结果中部分卡片仅含 transformer 不含 diffusion，疑似退化为 OR 或模糊匹配。  
**建议**：用 curl 对 `/api/v1/papers/search?q=diffusion;transformer` 与 `q=diffusion,transformer` 对比结果集差异，定位是前端拼接还是后端解析问题。

### O3. API /docs 仍返回 307 重定向（P3）

**说明**：`/docs` 和 `/openapi.json` 返回 307 重定向（到 `/api/docs` 和 `/api/openapi.json`），跟随后 200。这实际上是 FastAPI 的默认 slash redirect 行为，不是 bug。上轮测试已确认跟随重定向后页面正常。建议测试标准统一为"跟随重定向后 200 即为 PASS"。

---

## 四、修复优先级排序

| 优先级 | 编号 | 问题简述 | 影响面 |
|--------|------|---------|--------|
| **P0** | N3-1 | themes.html growth_rate 前端映射缺失（回退Bug） | 状态筛选和排序失效 |
| **P1** | N3-2 | conferences.html 删除自定义库静默失败 | 用户无法删除库 |
| **P1** | N3-3 | solutions.html 图表 canvas 宽度为 0 | 统计图表不可见 |
| **P1** | N3-4 | solutions.html 卡片详情跳转 about:blank | 详情功能不可用 |
| **P2** | N3-5 | solutions.html 批量模式不生效 | 批量操作不可用 |
| **P2** | N3-6 | config.html 越界值显示 [object Object] | 错误提示不友好 |
| **P2** | N3-7 | search.html 搜索完成分页不出现 | 分页需额外操作才出现 |
| **P2** | O1 | phenomena.html 分类筛选空结果回退全量 | 筛选误导 |
| **P3** | V2-C9 | phenomena.html 仍无统计图表 | 可视化缺失 |
| **P3** | O2 | conferences.html AND 搜索语义待确认 | 搜索精度 |
| **P3** | O3 | API /docs 307 重定向 | 非bug，标准统一问题 |

---

## 五、三轮测试改进趋势

| 指标 | 第一轮 | 第二轮 | 第三轮 |
|------|--------|--------|--------|
| 测试用例总数 | 80 | 85 | 80 |
| 通过数 | 56 | 61 | 59 |
| 失败数 | 8 | 18 | 11 |
| 上轮问题修复率 | — | 48% | 81% |
| 新发现问题数 | — | 4 | 7 |
| P0 问题数 | 3 | 2 | 1 |

### 趋势分析

1. **修复率大幅提升**：从第二轮的 48% 提升到第三轮的 81%，说明开发团队在第二轮修改中大幅改善了问题。
2. **P0 问题持续减少**：从第一轮 3 个→第二轮 2 个→第三轮 1 个，最严重的问题在逐步消除。
3. **新发现问题性质变化**：第三轮新发现的 7 个问题中，大部分是新功能的细节缺陷（图表初始化时机、分页触发路径、变量顺序 bug），而非核心功能缺失。
4. **唯一的回退Bug**：N3-1（growth_rate 前端映射缺失）是第二轮已修复的问题在第三轮回退了，需要特别关注回归测试。
5. **实验现象统计图表**是唯一一个三轮均未修复的问题，建议优先引入 ECharts。

---

## 六、总结

第三轮测试结果显示，第二轮报告的 16 个问题中已修复 13 个（修复率 81%），相比第二轮的 48% 有显著提升。核心功能的完整性和可用性大幅改善。

新发现的 7 个问题中，最严重的是 N3-1（growth_rate 前端映射缺失的回退Bug），这是第二轮已修复的问题再次出现。其次是 N3-2（删除自定义库变量顺序 bug）和 N3-3（图表 canvas 宽度 0）。

建议按 P0 → P1 → P2 顺序修复，同时建立前端代码的 CI 语法检查和冒烟测试，避免回退Bug 再次发生。
