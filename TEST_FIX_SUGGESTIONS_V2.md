# ZIAN-Papers 平台第二轮测试修改建议

> 基于 2026-08-17 第二轮回归测试生成  
> 测试范围：7 个前端页面 + 后端 API 接口  
> 测试用例总数：85 项 | 通过：61 | 警告：6 | 失败：18  
> 上一轮问题修复率：已修复 10 项，未修复 11 项，新发现 4 项

---

## 一、上轮问题修复状态总览

### 已修复（10 项）

| 编号 | 问题 | 修复确认 |
|------|------|---------|
| V1-1.2 | by_conference 大小写不一致 | FIXED — 统一为 "arXiv": 130 |
| V1-1.8 | API 文档 /docs 返回 404 | FIXED — 307 重定向至 /api/docs，Swagger UI 正常 |
| V1-1.8 | API /openapi.json 返回 404 | FIXED — 307 重定向，85 个 API 路径 |
| V1-2.1 | growth_rate/monthly_trend 字段未填充 | FIXED — API 返回有值，前端筛选排序生效 |
| V1-2.2 | 主题关联图 0 条边 | FIXED — 4 节点 6 条边 |
| V1-2.4 | 配置保存无 toast/不实时更新/不持久化 | FIXED — 三项均验证通过 |
| V1-2.5 | 复选框不可切换 | FIXED — Cyan ON / gray OFF 视觉切换正常 |
| V1-2.13 | 外部链接缺少 rel="noopener noreferrer" | FIXED — 186 个外部链接均已添加 |
| V1-2.14 | sessionStorage 缓存旧数据 | FIXED — PageState 带 30 分钟 TTL 过期保护 |
| V1-2.16 | ECharts 缺少 resize 监听 | FIXED — resize 事件监听器已注册 |

### 未修复（11 项）

| 编号 | 问题 | 本轮状态 |
|------|------|---------|
| V1-1.1 | 自定义库论文删除（后端 405） | 后端 FIXED，前端 NOT_FIXED — api-client.js 未实现 removePaper |
| V1-1.3 | 搜索结果无站内详情入口 | 前端新增了"详情"按钮，但 API 调用缺少 conference 参数，返回 422 |
| V1-1.4 | 问题解决页面无统计图表 | NOT_FIXED |
| V1-1.5 | 问题解决页面无分页 | NOT_FIXED |
| V1-1.6 | 问题解决页面无状态管理 | NOT_FIXED |
| V1-1.7 | 问题解决页面无导出 | NOT_FIXED |
| V1-2.6 | 论文检索无分页 | NOT_FIXED |
| V1-2.7 | 论文检索无排序 | NOT_FIXED |
| V1-2.8 | 论文检索无导出 | NOT_FIXED |
| V1-2.9 | 实验现象无分类筛选 | NOT_FIXED |
| V1-2.10 | 实验现象无统计图表 | NOT_FIXED |
| V1-2.11 | 实验现象无分页 | NOT_FIXED |

---

## 二、新发现问题（必须修复）

### N1. 主题详情页 JavaScript 语法错误（P0 — 阻断整页功能）

**影响页面**：theme_detail.html  
**现象**：`clearChatHistory()` 函数中使用了 `await`，但函数未声明为 `async`，导致整段内联脚本解析失败（`SyntaxError`）。页面持续显示"加载中..."，论文数为 0，排序、详情弹窗、导出、总结、提取等所有功能不可用。  
**根因**：`clearChatHistory` 使用了 `await PlatformDialog.confirm(...)` 但未声明 `async`。  
**影响范围**：主题详情页全部功能被阻断。  
**后端数据正常**：API `/api/v1/themes/{theme}/papers` 正确返回 130 篇论文，`/stats` 返回正确统计。  

**修复方案**：
```javascript
// 修改前
function clearChatHistory() {
    const confirmed = await PlatformDialog.confirm(...);
    // ...
}

// 修改后
async function clearChatHistory() {
    const confirmed = await PlatformDialog.confirm(...);
    // ...
}
```

**验证建议**：修复后加入 CI 静态语法检查（如 `node --check`），避免类似问题再次发生。

---

### N2. 搜索结果详情按钮 API 参数缺失（P0 — 新功能不可用）

**影响页面**：search.html  
**现象**：上一轮无站内详情入口，本轮新增了"详情"按钮和弹窗，但点击后显示"加载详情失败：HTTP 422"。  
**根因**：前端请求 `GET /api/v1/papers/{id}` 时未携带后端必填的 `conference` 参数。直接请求 `/api/v1/papers/{id}?conference=arxiv` 返回 200。  

**修复方案**：
```javascript
// search.html — 打开详情时补充 conference 参数
async function showPaperDetail(paper) {
    const conference = paper.conference || paper.source_db || 'arxiv';
    const response = await fetch(`${API_BASE}/api/v1/papers/${paper.id}?conference=${conference}`);
    // ...
}
```

---

### N3. 自定义库论文删除前端未接入（P1 — 后端已修复但前端缺失）

**影响页面**：conferences.html  
**现象**：后端 `DELETE /api/v1/custom-libraries/{id}/papers/{paper_id}` 已可用（返回 200），但 `api-client.js` 的 `customLibraries` 对象未实现 `deletePaper/removePaper` 方法，卡片和编辑弹窗也无"删除论文"按钮。  

**修复方案**：

1. 在 `api-client.js` 中增加方法：
```javascript
async removePaper(libraryId, paperId) {
    const resp = await fetch(`${BASE}/api/v1/custom-libraries/${libraryId}/papers/${paperId}`, {
        method: 'DELETE'
    });
    return resp.json();
}
```

2. 在 `conferences.html` 自定义库论文卡片中增加"🗑️ 删除"按钮：
```javascript
// 点击删除按钮
async function deletePaperFromLibrary(libId, paperId) {
    const confirmed = await PlatformDialog.confirm({
        message: '确定要从论文库中移除这篇论文吗？'
    });
    if (!confirmed) return;
    const result = await api.customLibraries.removePaper(libId, paperId);
    if (result.success) {
        PlatformDialog.toast('论文已移除', 'success');
        loadPapers(); // 刷新列表
    }
}
```

---

### N4. 仪表盘三个操作按钮仍无 toast 通知（P2）

**影响页面**：index.html  
**现象**：
- "重新加载快照"按钮 — 点击后无 toast
- "同步量子位当天内容"按钮 — 点击后无 toast  
- "重新生成日报"按钮 — 点击后无确认对话框和 toast

**根因**：`dailyBriefing` 对象的方法未调用 `PlatformDialog.toast()` 或 `PlatformDialog.confirm()`。

**修复方案**：
```javascript
// 重新加载快照
async load() {
    try {
        await api.dailyBriefing.reload();
        PlatformDialog.toast('✅ 快照已重新加载', 'success');
    } catch (e) {
        PlatformDialog.toast('❌ 加载失败', 'error');
    }
}

// 同步量子位
async syncQbitai() {
    try {
        await api.dailyBriefing.syncQbitai();
        PlatformDialog.toast('✅ 同步完成', 'success');
    } catch (e) {
        PlatformDialog.toast('❌ 同步失败', 'error');
    }
}

// 重新生成日报
async createGenerationTask() {
    const confirmed = await PlatformDialog.confirm({
        message: '重新生成日报将覆盖现有数据，确定继续吗？'
    });
    if (!confirmed) return;
    try {
        await api.dailyBriefing.regenerate();
        PlatformDialog.toast('✅ 日报生成已启动', 'success');
    } catch (e) {
        PlatformDialog.toast('❌ 生成失败', 'error');
    }
}
```

---

## 三、仍未修复的问题（从上一轮延续）

### C1. 问题解决页面无统计图表（P2）

**状态**：两轮均 FAIL  
**现象**：无任何图表库加载，无 canvas/svg/chart DOM 元素。  
**修复建议**：引入 ECharts（与仪表盘一致），增加问题数量趋势折线图、方案分布饼图、关联论文 Top 10 柱状图。

### C2. 问题解决页面无分页（P2）

**状态**：两轮均 FAIL  
**现象**：无分页控件，API 无 page/size 参数，一次性返回全量数据。  
**修复建议**：API 增加 page/page_size 参数，前端增加分页控件。

### C3. 问题解决页面无状态管理（P2）

**状态**：两轮均 FAIL  
**现象**：数据模型无 status 字段，无状态切换 UI。  
**修复建议**：数据库增加 status 列（pending/in_progress/resolved），前端增加状态标签和筛选。

### C4. 问题解决页面无导出（P2）

**状态**：两轮均 FAIL  
**现象**：无导出按钮和逻辑。  
**修复建议**：增加 JSON/CSV 导出按钮，参照 theme_detail.html 的 exportToJSON()。

### C5. 论文检索无分页（P2）

**状态**：两轮均 FAIL  
**现象**：无分页控件，500 篇时列表过长。  
**修复建议**：前端分页（对已返回结果切片），每页 20 条。

### C6. 论文检索无排序（P2）

**状态**：两轮均 FAIL  
**现象**：无排序控件。  
**修复建议**：增加排序下拉框（相关性/最新发布/最早发布/标题）。

### C7. 论文检索无导出（P3）

**状态**：两轮均 FAIL  
**现象**：无导出功能。  
**修复建议**：增加 CSV/BibTeX/JSON 导出。

### C8. 实验现象无分类筛选（P2）

**状态**：两轮均 FAIL  
**现象**：仅关键词搜索，无分类/标签筛选。  
**修复建议**：增加分类标签字段和筛选侧边栏。

### C9. 实验现象无统计图表（P2）

**状态**：两轮均 FAIL  
**现象**：无图表库或图表容器。  
**修复建议**：增加 ECharts 图表（总量趋势、分类分布、关联论文 TopN）。

### C10. 实验现象无分页（P2）

**状态**：两轮均 FAIL  
**现象**：一次性加载全部现象。  
**修复建议**：增加服务端分页与前端分页控件。

### C11. 主题详情页 metadata-stats 为空（P3）

**状态**：前端代码已实现友好提示逻辑（"暂无统计数据，请先执行提取"），但因 N1 语法错误阻断整页脚本，实际仍显示空白。修复 N1 后将自动显示友好提示。130 篇论文尚未提取元数据，需执行提取后才有真实图表。

---

## 四、修复优先级排序

| 优先级 | 编号 | 问题简述 | 影响面 |
|--------|------|---------|--------|
| **P0** | N1 | 主题详情页 JS 语法错误阻断整页 | 主题详情完全不可用 |
| **P0** | N2 | 搜索详情按钮 API 参数缺失 | 新增功能不可用 |
| **P1** | N3 | 自定义库论文删除前端未接入 | 后端已修但前端无法使用 |
| **P2** | C1-C4 | 问题解决页面图表/分页/状态/导出 | 功能不完整 |
| **P2** | C5-C6 | 论文检索分页/排序 | 大量结果体验差 |
| **P2** | C8-C10 | 实验现象分类/图表/分页 | 管理和可视化缺失 |
| **P2** | N4 | 仪表盘三按钮无 toast | 用户无操作反馈 |
| **P3** | C7 | 论文检索无导出 | 不可导出 |
| **P3** | C11 | metadata-stats 为空 | 图表空白（依赖 N1 修复） |

---

## 五、总结

第二轮测试结果显示，上一轮报告的 21 个问题中已修复 10 个（修复率 48%），主要集中在 API 层面（会议名归一化、growth_rate 填充、主题关系边数据、API 文档启用）和仪表盘配置页面（保存反馈、复选框切换、安全属性、缓存机制、图表 resize）。

仍未修复的 11 个问题集中在三个页面的功能性缺失：问题解决页面（图表/分页/状态/导出）、论文检索（分页/排序/导出）、实验现象（分类/图表/分页）。

新发现的 4 个问题中，N1（主题详情页 JavaScript 语法错误）最为严重，导致整个主题详情页功能不可用，应立即修复。N2（搜索详情 API 参数缺失）使新增功能不可用，也应优先处理。N3（自定义库删除前端未接入）表明后端修复后前端未同步更新。N4（仪表盘按钮无 toast）是上一轮遗留问题，仍未修复。

建议按 P0 → P1 → P2 的顺序逐步修复，特别是 N1 和 N2 应立即处理。
