# 自定义论文库功能 - 更新说明

## 🎉 新增功能

### 核心能力
- ✅ 支持创建自定义论文库（用户自定义库名）
- ✅ 在自建论文库中手动添加论文
- ✅ 论文字段与现有会议论文库完全一致
- ✅ 统一的浏览、搜索、管理界面

### 使用场景
1. 收录无法自动爬取的会议/期刊（如ICRA、Nature、Science等）
2. 管理个人精选论文集
3. 创建特定研究主题的论文库

## 📁 新增文件

### 后端
- `api/services/custom_library_service.py` - 自定义库管理服务
- `api/routes/custom_libraries.py` - RESTful API路由
- `api/app.py` - 已更新，注册新路由

### 前端
- `conferences.html` - 已更新，新增：
  - 创建论文库弹窗
  - 添加论文弹窗
  - 自定义库按钮（带删除功能）
  - 添加论文按钮（仅在选中自定义库时显示）

### 测试与文档
- `test_custom_library.py` - API测试脚本
- `CUSTOM_LIBRARY_GUIDE.md` - 完整使用指南

## 🗄️ 数据结构

### 论文表字段（与会议论文库一致）
```python
- id: 主键，唯一标识
- title: 标题（必填）
- authors: 作者
- abstract: 摘要
- TLDR: 简要总结
- primary_area: 主题领域
- keywords: 关键词
- pdf_url: PDF链接
- year: 年份
- created_at: 创建时间
```

### 存储位置
- 数据库文件：`db/custom_libraries/{lib_id}.db`
- 元数据：`db/custom_libraries/libraries_metadata.json`

## 🚀 快速开始

### 1. 启动服务器
```bash
cd api
python app.py
```

### 2. 打开前端
浏览器访问：`http://localhost:5000/conferences.html`

### 3. 创建论文库
1. 点击"➕ 创建自定义论文库"按钮
2. 输入库名和描述
3. 点击创建

### 4. 添加论文
1. 选中刚创建的论文库
2. 点击"➕ 添加论文"按钮
3. 填写论文信息（ID和标题必填）
4. 点击提交

## 🔧 API接口

### 基础URL
`http://localhost:5000/api`

### 主要接口
- `GET /custom-libraries` - 列出所有自定义库
- `POST /custom-libraries` - 创建新库
- `DELETE /custom-libraries/{lib_id}` - 删除库
- `GET /custom-libraries/{lib_id}/papers` - 查询论文
- `POST /custom-libraries/{lib_id}/papers` - 添加论文
- `PUT /custom-libraries/{lib_id}/papers/{paper_id}` - 更新论文
- `DELETE /custom-libraries/{lib_id}/papers/{paper_id}` - 删除论文

详细API文档见 `CUSTOM_LIBRARY_GUIDE.md`

## 🧪 测试

运行测试脚本验证功能：
```bash
python test_custom_library.py
```

## ⚠️ 注意事项

1. **论文ID必须唯一**：建议使用有意义的前缀，如 `icra2024_001`
2. **删除不可恢复**：删除论文库会直接删除数据库文件
3. **字段一致性**：添加论文时字段必须与会议论文库保持一致

## 📊 技术栈

- **后端**：Flask + SQLAlchemy + SQLite
- **前端**：HTML + JavaScript + Tailwind CSS
- **数据库**：每个自定义库独立的SQLite数据库

## 🎯 下一步计划

- [ ] 批量导入功能（CSV/JSON）
- [ ] 从DOI/arXiv自动获取论文信息
- [ ] 论文库导出功能
- [ ] 多用户协作支持

## 📝 更新历史

### 2025-01-07
- ✅ 初始版本发布
- ✅ 支持创建自定义论文库
- ✅ 支持手动添加论文
- ✅ 完整的前后端集成
- ✅ 大小写不敏感的搜索匹配
- ✅ 引号语法支持（精确标题搜索）

---

详细使用指南请查看：[CUSTOM_LIBRARY_GUIDE.md](./CUSTOM_LIBRARY_GUIDE.md)
