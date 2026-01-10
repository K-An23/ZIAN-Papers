# 引号语法功能说明

## 更新概述

现在搜索功能支持使用引号 `""` 或 `""` 来标记精确的论文标题，这样标题中的逗号、分号等特殊字符就不会被误认为是分隔符。

---

## 功能特性

### 1. 引号语法（推荐）✨

**用引号括住的内容会被视为完整的论文标题，进行精确匹配**

#### 语法规则
- 使用英文双引号 `"Title"` 或中文引号 `"Title"`
- 引号内的逗号、分号等不会被解析为分隔符
- 多个引号标题之间用逗号分隔表示 OR 关系

#### 示例

| 输入 | 效果 |
|------|------|
| `"Attention Is All You Need"` | 精确搜索这个标题 |
| `"Title 1", "Title 2"` | 精确搜索这两个标题（OR） |
| `"Title with, comma inside"` | 标题中的逗号被保留 |
| `"Long title", keyword` | 精确标题 OR 关键词 |

---

### 2. 关键词语法（保持兼容）

**不带引号的内容按关键词处理**

#### 语法规则
- 分号 `;` 表示 AND（与）
- 逗号 `,` 表示 OR（或）
- 空格表示 AND（与）

#### 示例

| 输入 | 效果 |
|------|------|
| `LLM,GPT,BERT` | 包含LLM 或 GPT 或 BERT |
| `LLM;reasoning` | 包含LLM 且 reasoning |
| `deep learning` | 包含deep 且 learning |

---

### 3. 混合使用 🎯

**可以同时使用引号标题和关键词**

#### 示例

```
输入: "Attention Is All You Need", transformer, attention
效果: (精确匹配这个标题) OR (包含transformer) OR (包含attention)
```

```
输入: "BERT: Pre-training of Deep Bidirectional Transformers", GPT
效果: (精确匹配BERT论文) OR (包含GPT)
```

---

## 使用场景

### 场景1：标题包含逗号 ✅

**问题**：论文标题 `"On improving adversarial transferability of vision transformers, Part 1"` 包含逗号

**旧方式（不准确）**：
```
On improving adversarial transferability of vision transformers, Part 1
# 会被解析为两个关键词：
# 1. On improving adversarial transferability of vision transformers
# 2. Part 1
```

**新方式（精确）**：
```
"On improving adversarial transferability of vision transformers, Part 1"
# 被视为一个完整标题，逗号保留
```

---

### 场景2：搜索多个特定论文 ✅

**需求**：搜索两篇特定论文

**使用引号**：
```
"On improving adversarial transferability of vision transformers", "Towards Transferable Adversarial Attacks on Vision Transformers"
```

**效果**：精确匹配这两个标题（OR关系）

---

### 场景3：混合精确和模糊搜索 ✅

**需求**：搜索一篇特定论文，同时搜索包含某些关键词的论文

**示例**：
```
"Attention Is All You Need", transformer, self-attention
```

**效果**：
- 精确匹配 "Attention Is All You Need"
- OR 包含 transformer 的论文
- OR 包含 self-attention 的论文

---

## 技术实现

### arXiv 搜索

在 `arxiv_service.py` 中：

1. **extract_quoted_strings()** - 提取引号内容
2. **parse_keywords()** - 改进的关键词解析
   - 优先提取引号内容作为精确标题
   - 剩余内容按关键词语法处理
   - 引号标题和关键词之间用 OR 连接

### 会议论文搜索

在 `papers.py` 的 `/search-papers` 端点：

1. 检测输入是否包含引号
2. 提取引号内容进行精确标题匹配
3. 剩余关键词进行模糊搜索
4. 合并结果并去重

---

## 测试用例

### 测试1：基本引号功能
```python
# 运行测试
python test_quote_syntax.py
```

### 测试2：实际搜索

#### arXiv 搜索：
```
输入: "Attention Is All You Need"
预期: 找到这篇经典论文
```

#### 会议论文搜索：
```
输入: "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding"
预期: 精确匹配BERT论文
```

---

## API 示例

### arXiv API

```bash
# 精确标题搜索
curl -X POST http://localhost:5000/api/arxiv/crawl_all \
  -H "Content-Type: application/json" \
  -d '{"keywords": "\"Attention Is All You Need\""}'

# 多个标题
curl -X POST http://localhost:5000/api/arxiv/crawl_all \
  -H "Content-Type: application/json" \
  -d '{"keywords": "\"Title 1\", \"Title 2\""}'

# 混合搜索
curl -X POST http://localhost:5000/api/arxiv/crawl_all \
  -H "Content-Type: application/json" \
  -d '{"keywords": "\"Exact Title\", keyword1, keyword2"}'
```

### 会议论文 API

```bash
# 精确标题搜索
curl "http://localhost:5000/api/search-papers?query=\"BERT論文標題\""

# 混合搜索
curl "http://localhost:5000/api/search-papers?query=\"Exact Title\", keyword"
```

---

## 前端使用

在搜索框中：

```
✅ "Attention Is All You Need"
✅ "Title 1", "Title 2"
✅ "Long title with, comma", keyword
✅ transformer, attention
✅ LLM;reasoning
```

---

## 注意事项

1. **引号必须成对出现**
   - ✅ `"Title"`
   - ✅ `"Title"`
   - ❌ `"Title'` （不匹配）

2. **引号内容会被精确匹配**
   - 标题必须完全一致（包括大小写、标点）
   - 建议从原始来源复制标题

3. **兼容性**
   - 不使用引号的旧搜索方式仍然有效
   - 自动检测逻辑保持不变

4. **性能**
   - 引号搜索速度更快（精确匹配）
   - 建议已知标题时使用引号

---

## 更新日志

### 2026-01-07
- ✅ 添加引号语法支持
- ✅ 实现 `extract_quoted_strings()` 函数
- ✅ 改进 `parse_keywords()` 函数
- ✅ 更新会议论文搜索 API
- ✅ 更新前端提示文本
- ✅ 添加测试用例

---

## 示例对比

### 示例1：标题包含逗号

**标题**：`"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding, Part 1"`

| 方式 | 输入 | 结果 |
|------|------|------|
| 旧方式 | `BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding, Part 1` | ❌ 被分成两部分 |
| 新方式 | `"BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding, Part 1"` | ✅ 精确匹配 |

### 示例2：搜索多篇论文

**需求**：搜索 Attention 和 Transformer 两篇论文

| 方式 | 输入 | 结果 |
|------|------|------|
| 旧方式 | 需要分两次搜索 | ❌ 操作繁琐 |
| 新方式 | `"Attention Is All You Need", "Attention and Augmented Recurrent Neural Networks"` | ✅ 一次搜索 |
