# ZIAN Papers 数据库结构文档

> 生成时间：2026-08-15
> 自动化验证脚本：`tests/test_db_schema.py`
> API 端点：`GET /api/v1/system/db-schema`

## 1. 数据库概览

系统使用 SQLite 作为存储引擎，每个会议论文库对应一个独立的 `.db` 文件。

| 数据库名 | 文件路径 | 类型 | 说明 |
|---------|---------|------|------|
| arxiv | `backend/db/arxiv.db` | 预设库 | arXiv 论文，含扩展表 |
| cvpr | `backend/db/cvpr.db` | 预设库 | CVPR 论文 |
| iclr | `backend/db/iclr.db` | 预设库 | ICLR 论文 |
| neurips | `backend/db/neurips.db` | 预设库 | NeurIPS 论文 |
| custom_* | `backend/custom_libs/*.db` | 自定义库 | 用户创建，仅含 papers 表 |

## 2. 核心表结构

### 2.1 `papers` 表（所有库通用）

| 列名 | 类型 | 非空 | 主键 | 默认值 | 说明 |
|------|------|------|------|--------|------|
| id | TEXT | ✓ | 🔑 | - | 论文唯一标识 |
| title | TEXT | ✓ | | - | 论文标题 |
| authors | TEXT | | | - | 作者列表 |
| abstract | TEXT | | | - | 摘要 |
| pdf_url | TEXT | | | - | PDF 链接 |
| year | INTEGER | | | - | 发表年份 |
| summary | TEXT | | | '' | AI 总结 |
| theme | TEXT | | | '' | 主题标签（`\|` 分隔多值） |
| published_date | TEXT | | | - | 发布日期 |
| conference | TEXT | | | '' | 会议名称 |
| keywords | TEXT | | | - | 关键词 |
| created_at | TIMESTAMP | | | CURRENT_TIMESTAMP | 创建时间 |
| updated_at | TIMESTAMP | | | CURRENT_TIMESTAMP | 更新时间 |
| extraction_status | TEXT | | | 'pending' | 提取状态 |
| extraction_error | TEXT | | | - | 提取错误信息 |
| metadata_json | TEXT | | | - | 元数据 JSON |
| core_question | TEXT | | | - | 核心问题 |
| general_phenomena | TEXT | | | - | 实验现象 |
| method_solutions_json | TEXT | | | - | 方法方案 JSON |
| raw_summary_output | TEXT | | | - | 原始总结输出 |
| raw_method_output | TEXT | | | - | 原始方法输出 |
| manual_phenomena | TEXT | | | - | 手动现象 |
| manual_solutions | TEXT | | | - | 手动方案 |
| citation_count | INTEGER | | | - | 引用数 |
| influential_citation_count | INTEGER | | | - | 影响力引用数 |
| doi | TEXT | | | - | DOI |
| venue | TEXT | | | - | 发表场所 |
| citation_source | TEXT | | | - | 引用来源 |
| citation_updated_at | TIMESTAMP | | | - | 引用更新时间 |

### 2.2 FTS5 全文搜索虚拟表

```sql
CREATE VIRTUAL TABLE papers_fts USING fts5(
    title, abstract, keywords, id UNINDEXED,
    tokenize = 'porter unicode61'
);
```

配合 INSERT/UPDATE/DELETE 触发器自动同步。

### 2.3 arXiv 库扩展表

#### `theme_analysis` 表

| 列名 | 类型 | 主键 | 说明 |
|------|------|------|------|
| theme | TEXT | UNIQUE | 主题名称 |
| content | TEXT | | 主题分析内容 |
| updated_at | TIMESTAMP | | 更新时间 |

#### `general_phenomena` 表

| 列名 | 类型 | 主键 | 说明 |
|------|------|------|------|
| id | INTEGER | AUTOINCREMENT | 自增 ID |
| content | TEXT | | 现象内容 |
| paper_ids | TEXT | | 关联论文 ID |
| paper_titles | TEXT | | 关联论文标题 |
| source | TEXT | | 来源（默认 'manual'） |
| created_at | TIMESTAMP | | 创建时间 |
| updated_at | TIMESTAMP | | 更新时间 |

#### `problem_solutions` 表

| 列名 | 类型 | 主键 | 说明 |
|------|------|------|------|
| id | INTEGER | AUTOINCREMENT | 自增 ID |
| problem | TEXT | | 问题描述 |
| solutions_dict | TEXT | | 解决方案字典 |
| source | TEXT | | 来源（默认 'manual'） |
| created_at | TIMESTAMP | | 创建时间 |
| updated_at | TIMESTAMP | | 更新时间 |

## 3. 索引

| 索引名 | 表 | 说明 |
|--------|-----|------|
| idx_papers_year | papers | 按年份查询加速 |
| idx_papers_theme | papers | 按主题查询加速 |
| idx_papers_title | papers | 按标题查询加速 |
| idx_papers_citation | papers | 按引用数排序加速 |

## 4. 触发器

FTS5 同步触发器：

| 触发器名 | 事件 | 说明 |
|----------|------|------|
| papers_ai | AFTER INSERT | 同步到 FTS 表 |
| papers_ad | AFTER DELETE | 从 FTS 表删除 |
| papers_au | AFTER UPDATE | 更新 FTS 表 |

## 5. 自定义库结构

自定义库仅包含 `papers` 表（基础字段），不含 FTS 虚拟表和扩展表。

```sql
CREATE TABLE IF NOT EXISTS papers (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors TEXT,
    abstract TEXT,
    pdf_url TEXT,
    year INTEGER,
    conference TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    theme TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

## 6. 结构验证

可通过以下方式验证数据库结构：

1. **API 端点**：`GET /api/v1/system/db-schema` 返回所有数据库的完整结构
2. **前端面板**：系统配置页面 → 系统监控标签 → 数据库结构面板
3. **测试脚本**：`python3 tests/test_db_schema.py`
4. **代码方法**：`db_manager.print_schema()` 返回完整结构字典
