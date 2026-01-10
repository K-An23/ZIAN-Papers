# 会议论文集搜索功能修复

## 问题
在会议论文集页面搜索时，输入：
```
"MiroThinker: Pushing the Performance Boundaries of Open-Source Research Agents via Model, Context, and Interactive Scaling"
```

返回了大量不相关的结果。

## 原因
会议论文集使用 `/api/papers` 端点，该端点调用 `build_keyword_condition()` 函数构建查询条件。
该函数不支持引号语法，会把整个输入（包括引号）按空格、逗号、分号分割成多个关键词，导致模糊匹配返回大量结果。

## 修复
修改 `api/utils/search.py` 中的 `build_keyword_condition()` 函数：

1. **检测引号** - 识别输入中的引号（英文 `"` 或中文 `"`）
2. **提取标题** - 调用 `extract_quoted_strings()` 提取引号内容
3. **精确匹配** - 对引号内容使用 `title = :param` 进行精确匹配
4. **兼容性** - 保留原有的关键词搜索逻辑（`build_keyword_condition_legacy`）

## 修复效果

### 修复前
```
输入: "MiroThinker: Pushing..."
行为: 按空格分割成多个关键词，模糊匹配
结果: 返回几十篇包含 "MiroThinker" 或 "Pushing" 等词的论文
```

### 修复后
```
输入: "MiroThinker: Pushing..."
行为: 识别引号，精确匹配标题
结果: 只返回标题完全匹配的论文（0篇或1篇）

日志:
[搜索] build_keyword_condition 检测到引号
[搜索] 提取的标题: ['MiroThinker: Pushing...']
```

## 测试方法

1. 重启服务
2. 访问 `http://localhost:5000/conferences.html`
3. 在搜索框输入：`"MiroThinker: Pushing the Performance Boundaries of Open-Source Research Agents via Model, Context, and Interactive Scaling"`
4. 点击搜索

**预期结果**：
- 如果数据库中有该论文，返回1篇
- 如果没有，返回0篇
- 不应该返回大量不相关的论文

## 支持的语法

1. **精确标题**：`"Exact Title"`
2. **多个标题**：`"Title 1", "Title 2"`
3. **混合搜索**：`"Exact Title", keyword1, keyword2`
4. **关键词AND**：`keyword1;keyword2`
5. **关键词OR**：`keyword1,keyword2`

## 前端更新

更新了搜索框的提示文本：
```
支持：分号(;)表示「与」，逗号(,)表示「或」，引号("")表示「精确标题」
```
