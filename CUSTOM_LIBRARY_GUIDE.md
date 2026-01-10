# 自定义论文库功能使用指南

## 功能概述

新增的自定义论文库功能允许您创建和管理自己的论文集合，适用于以下场景：

- 📚 收录无法自动爬取的会议/期刊论文（如ICRA、Nature等）
- 📝 管理个人精选论文集合
- 🔖 创建特定主题的论文库

**所有论文字段与现有会议论文库保持一致**，确保统一的数据结构和展示效果。

## 核心功能

### 1. 创建自定义论文库

**位置**：会议论文集页面 → 选择会议区域 → "➕ 创建自定义论文库"按钮

**操作步骤**：
1. 点击"创建自定义论文库"按钮
2. 填写库名称（必填），如"ICRA 2024"、"Nature 精选论文"
3. 填写描述（可选），说明论文库的用途或来源
4. 点击"创建"按钮

**技术实现**：
- 每个自定义库对应一个独立的SQLite数据库文件
- 存储在 `db/custom_libraries/` 目录下
- 元数据保存在 `db/custom_libraries/libraries_metadata.json`

### 2. 添加论文

**位置**：选中自定义库后，论文列表区域会显示"➕ 添加论文"按钮

**论文字段**（与会议论文库一致）：

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| ID | 文本 | ✅ | 唯一标识，如 `paper_001`、`arxiv_2401.12345` |
| 标题 | 文本 | ✅ | 论文完整标题 |
| 作者 | 文本 | - | 多个作者用逗号分隔 |
| 年份 | 整数 | - | 发表年份 |
| 摘要 | 长文本 | - | 论文摘要 |
| TLDR | 文本 | - | 一句话总结 |
| 主题领域 | 文本 | - | 如 `Computer Vision`, `NLP` |
| 关键词 | 文本 | - | 多个关键词用逗号分隔 |
| PDF链接 | URL | - | 论文PDF链接 |

**操作步骤**：
1. 在会议选择区域选中自定义论文库
2. 点击"➕ 添加论文"按钮
3. 填写论文信息（ID和标题为必填）
4. 点击"添加论文"按钮

### 3. 浏览和搜索

自定义库中的论文与会议论文库完全一致的展示方式：
- ✅ 卡片式展示
- ✅ 分页浏览
- ✅ 关键词搜索（支持分号`;`表示AND，逗号`,`表示OR，引号`""`表示精确标题）
- ✅ 论文详情弹窗
- ✅ 主题标签编辑

### 4. 删除论文库

**位置**：会议选择区域，悬停在自定义库按钮上会显示"×"删除按钮

**注意**：删除操作不可恢复，请谨慎操作！

## API接口文档

### 后端API路由

所有API路径前缀：`/api`

#### 1. 列出所有自定义库
```
GET /custom-libraries
```

**响应**：
```json
{
  "success": true,
  "libraries": [
    {
      "id": "custom_1736217600_1234",
      "name": "ICRA 2024",
      "description": "机器人领域顶会",
      "db_path": "/path/to/db/custom_libraries/custom_1736217600_1234.db",
      "created_at": "2025-01-07T10:00:00",
      "paper_count": 15
    }
  ]
}
```

#### 2. 创建自定义库
```
POST /custom-libraries
Content-Type: application/json
```

**请求体**：
```json
{
  "name": "ICRA 2024",
  "description": "机器人领域顶会"
}
```

#### 3. 添加论文
```
POST /custom-libraries/{lib_id}/papers
Content-Type: application/json
```

**请求体**：
```json
{
  "id": "icra_2024_001",
  "title": "Robot Navigation in Complex Environments",
  "authors": "John Doe, Jane Smith",
  "year": 2024,
  "abstract": "This paper presents...",
  "TLDR": "Novel robot navigation method",
  "primary_area": "Robotics",
  "keywords": "robot, navigation, path planning",
  "pdf_url": "https://example.com/paper.pdf"
}
```

#### 4. 查询论文列表
```
GET /custom-libraries/{lib_id}/papers?page=1&pageSize=20&keywords=navigation
```

#### 5. 删除论文库
```
DELETE /custom-libraries/{lib_id}
```

#### 6. 更新论文
```
PUT /custom-libraries/{lib_id}/papers/{paper_id}
Content-Type: application/json
```

#### 7. 删除论文
```
DELETE /custom-libraries/{lib_id}/papers/{paper_id}
```

## 数据库结构

### 论文表结构（papers）

```sql
CREATE TABLE papers (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    authors TEXT,
    abstract TEXT,
    TLDR TEXT,
    primary_area TEXT,
    keywords TEXT,
    pdf_url TEXT,
    year INTEGER,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

### 元数据文件（libraries_metadata.json）

```json
[
  {
    "id": "custom_1736217600_1234",
    "name": "ICRA 2024",
    "description": "机器人领域顶会",
    "db_path": "/path/to/db/custom_libraries/custom_1736217600_1234.db",
    "created_at": "2025-01-07T10:00:00.000000",
    "paper_count": 15
  }
]
```

## 技术架构

### 后端模块

1. **custom_library_service.py**
   - `CustomLibraryManager` 类：管理自定义库的增删查改
   - `Paper` 类：SQLAlchemy ORM模型
   - 数据库引擎管理

2. **routes/custom_libraries.py**
   - Flask Blueprint：`/api/custom-libraries` 路由组
   - RESTful API接口

3. **app.py**
   - 注册自定义库路由

### 前端模块

1. **conferences.html**
   - 创建论文库弹窗：`#create-library-modal`
   - 添加论文弹窗：`#add-paper-modal`
   - JavaScript函数：
     - `renderConferences()` - 异步加载自定义库
     - `createLibrary()` - 创建论文库
     - `openAddPaperModal()` - 打开添加论文表单
     - `submitAddPaper()` - 提交论文数据
     - `deleteCustomLibrary()` - 删除论文库

## 测试方法

### 1. 使用测试脚本
```bash
# 确保Flask服务器运行中
python api/app.py

# 运行测试脚本
python test_custom_library.py
```

### 2. 前端测试
1. 打开浏览器访问 `http://localhost:5000/conferences.html`
2. 点击"创建自定义论文库"按钮
3. 填写信息并创建
4. 选中新建的论文库
5. 点击"添加论文"按钮
6. 填写论文信息并提交
7. 验证论文是否正确显示

## 常见问题

### Q1: 论文ID重复怎么办？
**A**: 系统会提示"论文ID已存在"，请使用不同的ID。建议使用有意义的前缀，如 `icra2024_001`。

### Q2: 如何批量导入论文？
**A**: 可以编写Python脚本调用API批量导入，参考 `test_custom_library.py` 的示例代码。

### Q3: 删除论文库后能恢复吗？
**A**: 不能！删除操作会删除数据库文件，数据无法恢复。请谨慎操作。

### Q4: 自定义库能否导出/导入？
**A**: 当前版本不支持，但可以直接复制 `db/custom_libraries/` 目录下的数据库文件实现备份和迁移。

## 下一步扩展

可能的功能增强方向：

1. 📤 **导入导出**
   - 支持从CSV/JSON批量导入论文
   - 导出论文库为标准格式

2. 🔄 **同步功能**
   - 从DOI/arXiv自动获取论文信息
   - 与Zotero等文献管理工具集成

3. 🏷️ **分类标签**
   - 为论文库设置分类标签
   - 支持按标签筛选

4. 👥 **协作功能**
   - 多用户共享论文库
   - 评论和标注

## 技术支持

如有问题或建议，请联系开发团队。
