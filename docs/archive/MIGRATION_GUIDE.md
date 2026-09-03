# ZIAN Papers v2.0 迁移指南

本文档描述了从旧版本迁移到新工程化版本的主要变化和注意事项。

## 📊 架构对比

### 旧版本 (v1.x)

```
ZIAN-Papers/
├── api/
│   ├── app.py              # 单一入口，所有路由
│   ├── db.py               # 简单数据库配置
│   ├── routes/
│   │   └── papers.py       # 路由与业务逻辑混合
│   └── services/
│       └── *.py            # 服务层代码较乱
├── *.html                  # 前端页面
└── main.js                 # 前端逻辑
```

**问题：**
- 代码组织混乱，职责不清
- 缺乏类型注解，容易出错
- 错误处理不一致
- 配置硬编码
- 没有日志系统
- 难以测试

### 新版本 (v2.0)

```
ZIAN-Papers-refactored/
├── backend/
│   ├── app/
│   │   ├── api/v1/         # 清晰的路由层
│   │   ├── models/         # Pydantic 数据模型
│   │   ├── services/       # 业务逻辑层
│   │   ├── core/           # 核心组件
│   │   ├── config.py       # 统一配置管理
│   │   ├── exceptions.py   # 自定义异常
│   │   └── logging_config.py # 结构化日志
│   ├── tests/              # 测试代码
│   └── Dockerfile
├── docker-compose.yml
└── README.md
```

**改进：**
- 分层架构，职责清晰
- 完整的类型注解
- 统一的错误处理
- 环境变量配置
- 结构化日志
- 易于测试

## 🔄 主要变化

### 1. 后端框架升级

| 特性 | 旧版本 | 新版本 |
|------|--------|--------|
| 框架 | Flask | FastAPI |
| ORM | SQLAlchemy 1.x | SQLAlchemy 2.0 |
| 验证 | 手动验证 | Pydantic v2 |
| 文档 | 无 | 自动生成 OpenAPI |
| 异步 | 不支持 | 原生支持 |

### 2. API 路径变化

| 旧路径 | 新路径 |
|--------|--------|
| `/api/papers` | `/api/v1/papers/search` |
| `/api/themes` | `/api/v1/themes` |
| `/api/arxiv/search` | `/api/v1/arxiv/search` |
| `/api/phenomena` | `/api/v1/extraction/phenomena` |

### 3. 响应格式统一

**旧格式：**
```json
{
  "success": true/false,
  "papers": [...],
  "message": "..."
}
```

**新格式：**
```json
{
  "success": true,
  "code": "SUCCESS",
  "message": "操作成功",
  "data": {
    "items": [...],
    "pagination": {
      "page": 1,
      "size": 10,
      "total": 100,
      "pages": 10
    }
  }
}
```

### 4. 配置管理

**旧方式：** 硬编码或分散配置

**新方式：** 统一环境变量配置 `.env`

```env
APP_DEBUG=false
APP_LOG_LEVEL=INFO
ARXIV_REQUEST_DELAY=3.0
SCHEDULER_DAILY_CRAWL_HOUR=2
```

### 5. 错误处理

**旧方式：** 各处 try-except，返回格式不一致

**新方式：** 自定义异常体系

```python
from app.exceptions import NotFoundException, ValidationException

# 抛出异常
raise NotFoundException(
    message="论文不存在",
    resource_type="Paper",
    resource_id=paper_id
)

# 统一返回格式
{
  "success": false,
  "code": "PAPER_NOT_FOUND",
  "message": "论文不存在",
  "details": {"resource_id": "123"}
}
```

## 🚀 迁移步骤

### 1. 备份数据

```bash
# 备份数据库
cp -r db db_backup_$(date +%Y%m%d)
```

### 2. 部署新服务

```bash
# 克隆新代码
git clone <new-repo> ZIAN-Papers-refactored
cd ZIAN-Papers-refactored

# 复制数据库
cp -r ../ZIAN-Papers/db .

# 配置环境变量
cp .env.example .env
# 编辑 .env 文件

# 启动服务
cd backend
pip install -r requirements.txt
python -m app.main
```

### 3. 验证功能

- [ ] 论文搜索正常
- [ ] 主题列表正常
- [ ] ArXiv 爬取正常
- [ ] 数据提取正常
- [ ] 统计信息正确

### 4. 切换前端

修改前端 API 基础路径：

```javascript
// 旧
const API_BASE = '/api';

// 新
const API_BASE = '/api/v1';
```

### 5. 监控运行

查看日志确认运行正常：

```bash
tail -f logs/app.log
tail -f logs/error.log
```

## 📝 数据库兼容性

新版本完全兼容旧数据库，无需迁移：

- SQLite 数据库格式不变
- 表结构自动适配
- 数据完整保留

## ⚠️ 注意事项

1. **Python 版本**：新服务需要 Python 3.10+
2. **依赖包**：需要重新安装依赖（requirements.txt 已精简）
3. **端口变化**：默认端口从 5000 改为 8000
4. **日志位置**：日志默认输出到 logs/ 目录

## 🔧 故障排查

### 启动失败

检查日志：
```bash
cat logs/error.log
```

常见问题：
- 端口被占用：修改 `.env` 中的 `APP_PORT`
- 数据库权限：检查 db/ 目录权限
- 依赖缺失：重新运行 `pip install -r requirements.txt`

### API 返回 404

确认请求路径正确：
- 旧路径：`/api/papers`
- 新路径：`/api/v1/papers/search`

### 数据库连接失败

检查：
1. 数据库文件存在
2. 文件权限正确
3. 路径配置正确

## 📞 获取帮助

如有问题，请：
1. 查看日志文件
2. 检查配置是否正确
3. 参考 API 文档 (`/api/docs`)

## 🎯 后续优化建议

1. 添加自动化测试
2. 配置 CI/CD 流程
3. 添加性能监控
4. 实现缓存层 (Redis)
5. 添加用户认证
