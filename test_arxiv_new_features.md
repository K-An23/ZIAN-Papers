# arXiv 论文爬取功能测试文档

## 更新内容概述

### 1. 后端改进 (arxiv_service.py)

#### 新增功能：
- **多年份搜索**：`search_arxiv_multi_years()` - 支持一次爬取多个年份（默认2020-2025）
- **精确标题搜索**：`search_arxiv_exact_titles()` - 支持逗号分隔的论文标题精确匹配，不受年份限制
- **智能搜索模式检测**：`detect_search_mode()` - 自动识别是关键词搜索还是精确标题搜索

#### 改进的函数：
- **parse_keywords()**：增强了对逗号分隔标题列表的识别
- **run_crawl_task()**：支持多年份和精确标题两种搜索模式
- **CrawlTaskManager**：任务管理器新增 `year_details` 和 `search_mode` 字段

### 2. API路由改进 (papers.py)

#### 修改的端点：
- **POST /api/arxiv/crawl_all**
  - 不再需要 `year` 参数
  - 自动爬取2020-2025年（关键词模式）
  - 支持精确标题搜索（无年份限制）
  - 返回包含每个年份详情的结果

### 3. 前端改进 (search.html)

#### UI变化：
- 移除年份选择下拉框
- 更新说明文本，明确两种搜索模式
- 添加年份详情展示区域
- 按钮文本改为"开始爬取"

#### 功能改进：
- `crawlAll()` - 不再发送年份参数
- `showResult()` - 新增年份详情展示逻辑
- `pollTaskStatus()` - 传递 `year_details` 到结果显示

---

## 测试场景

### 场景1：关键词搜索（多年份）

**输入示例**：
```
关键词：LLM;reasoning
```

**预期行为**：
1. 自动搜索2020-2025年的论文
2. 显示每个年份的爬取详情：
   - 2020年：找到 X 篇，新增 Y 篇，跳过 Z 篇
   - 2021年：找到 X 篇，新增 Y 篇，跳过 Z 篇
   - ... (以此类推)
3. 显示总计结果

### 场景2：精确标题搜索

**输入示例**：
```
关键词：On improving adversarial transferability of vision transformers, Towards Transferable Adversarial Attacks on Vision Transformers
```

**预期行为**：
1. 识别为精确标题搜索模式
2. 搜索两个论文标题（不受年份限制）
3. 显示"精确标题搜索"详情：
   - 搜索标题数：2
   - 找到论文：X 篇
   - 新增：Y 篇，跳过：Z 篇

### 场景3：单个长标题

**输入示例**：
```
关键词：Attention Is All You Need
```

**预期行为**：
1. 如果标题长度>50且词数>5，识别为精确标题搜索
2. 如果不满足条件，作为关键词搜索2020-2025年

---

## 测试步骤

### 准备工作
1. 启动后端服务：`python api/app.py`
2. 打开浏览器访问：`http://localhost:5000/search.html`

### 测试1：关键词搜索
1. 在搜索框输入：`transformer;attention`
2. 点击"开始爬取"按钮
3. 观察进度条和状态信息
4. 完成后检查：
   - 是否显示2020-2025年的详情
   - 每个年份的统计是否正确
   - 总计是否正确

### 测试2：精确标题搜索
1. 在搜索框输入：
   ```
   On improving adversarial transferability of vision transformers, Towards Transferable Adversarial Attacks on Vision Transformers
   ```
2. 点击"开始爬取"按钮
3. 观察状态信息（应显示"精确标题搜索模式"）
4. 完成后检查：
   - 是否显示"精确标题搜索"详情
   - 是否找到对应的论文
   - 论文是否正确保存到数据库

### 测试3：混合场景
1. 测试各种输入组合：
   - 短关键词：`LLM`
   - 多关键词AND：`LLM;reasoning;inference`
   - 多关键词OR：`GPT,BERT,transformer`
   - 单个长标题
   - 多个标题

---

## 检查项

### 后端日志
检查终端输出：
- [ ] 是否正确识别搜索模式
- [ ] 是否按年份顺序爬取
- [ ] 是否正确统计每个年份的结果
- [ ] 是否有错误信息

### 前端显示
检查页面显示：
- [ ] 进度条是否正常更新
- [ ] 状态信息是否清晰
- [ ] 年份详情是否正确显示
- [ ] 总计统计是否准确
- [ ] 按钮状态是否正确恢复

### 数据库验证
查询 arxiv.db：
```sql
-- 检查新增的论文
SELECT COUNT(*) FROM papers WHERE crawl_date >= date('now');

-- 检查特定标题
SELECT title, year, published_date FROM papers 
WHERE title LIKE '%adversarial transferability%';
```

---

## 常见问题排查

### 问题1：未检测到精确标题模式
**可能原因**：标题太短或逗号分隔的标题中只有少数满足长度要求

**解决方案**：调整 `detect_search_mode()` 中的阈值参数

### 问题2：年份详情未显示
**可能原因**：`year_details` 未正确传递

**检查位置**：
1. `run_crawl_task()` 是否更新 `year_details`
2. `pollTaskStatus()` 是否传递 `year_details`
3. `showResult()` 是否正确处理 `year_details`

### 问题3：爬取速度慢
**说明**：多年份爬取会比单年份慢6倍（6个年份）

**优化建议**：
- 每个年份之间有3秒间隔（arXiv API限制）
- 可以在后台运行，不影响用户其他操作

---

## 示例命令

### 使用Python直接测试后端函数
```python
from api.services.arxiv_service import detect_search_mode, search_arxiv_exact_titles, search_arxiv_multi_years

# 测试搜索模式检测
mode, data = detect_search_mode("LLM;reasoning")
print(f"模式: {mode}, 数据: {data}")

mode, data = detect_search_mode("Title 1, Title 2 with more words here")
print(f"模式: {mode}, 数据: {data}")

# 测试精确标题搜索
titles = ["Attention Is All You Need"]
papers = search_arxiv_exact_titles(titles)
print(f"找到 {len(papers)} 篇论文")

# 测试多年份搜索
papers, year_details = search_arxiv_multi_years("transformer", [2020, 2021])
print(f"总共找到 {len(papers)} 篇论文")
print(f"年份详情: {year_details}")
```

---

## 更新日志

### 2026-01-06
- ✅ 实现多年份自动搜索（2020-2025）
- ✅ 实现精确标题搜索功能
- ✅ 添加智能搜索模式检测
- ✅ 前端移除年份选择，简化操作
- ✅ 添加年份详情展示
- ✅ 更新API文档和用户说明
