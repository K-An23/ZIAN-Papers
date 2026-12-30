# ZIAN-Papers · Zotero 论文研究工作台插件 (v0.23.18)

![ZIAN-Papers 外部论文检索与按主题导入（示例数据）](docs/images/interface.png)

图中为插件检索窗口的浏览器预览，论文与主题均为示例数据。

将 ZIAN-Papers 的主题化论文管理、扩展研究字段、AI 八点总结与结构化信息抽取直接内嵌到 Zotero 7–10 客户端中。插件拥有独立的本地 SQLite 存储库（`zian/zian-store.sqlite`），与外部 arXiv 论文池保持只读解耦，AI 总结与主题趋势报告通过本地自有 `cbc` 通道产出，无需调用额外付费 API。

可在主题面板、搜索窗口和偏好设置中核对插件版本。

## 核心特性

- **叶子文件夹即研究主题**：以 `ZIAN-Papers` 集合为作用域，叶子子文件夹路径自动映射为主题（如 `DPO/免参考与margin` → `DPO·免参考与margin`），支持单篇论文挂载多个文件夹对应多主题，直接拖拽即可调整归属。
- **插件自有 SQLite 存储**：在 `<Zotero 数据目录>/zian/zian-store.sqlite` 中维护 `zian_papers`、`zian_themes` 与 `zian_meta` 三张表，支持在 Zotero 右侧面板即点即改核心问题（`core_question`）、实验现象与方法方案，会话首次编辑自动保留最近 5 份备份。
- **外部论文池检索与无损补全**：只读对接本地 arXiv 论文池，支持在 Zotero 内直接检索入库；导入时默认只补空字段，绝不覆盖用户已手工编辑的内容。
- **AI 八点总结与结构化抽取**：将论文总结与结构化抽取（模型、实验现象、对比方法、评估指标、数据集）同步渲染至 Zotero 子笔记（支持数学公式渲染）与详情面板。

## 目录结构

```text
zotero-plugin-zian/
├── manifest.json                         # Zotero WebExtension / Bootstrap 清单 (v0.23.18)
├── bootstrap.js                          # 插件生命周期入口
├── prefs.js                              # 默认首选项配置
├── chrome/                               # 核心存储层 (zian-store.js)、UI 面板与样式
├── locale/                               # 多语言本地化文案
├── prompts/                              # 八点总结、信息抽取与主题调研提示词模板
├── zian-arxiv.py / zian-audit.py         # 外部论文池检索、数据审计与迁移辅助脚本
├── install-when-zotero-closes.ps1        # Zotero 关闭后自动安装更新与备份脚本
├── ARCHITECTURE.md                       # 完整架构演进、数据模型与实测凭据文档
└── zian-papers.xpi                       # 打包生成的 Zotero 插件安装包
```

## 安装与开发说明

1. **常规安装**：在 Zotero 中打开 `工具 → 插件 → 从文件安装插件 (Install Plugin From File…)`，选择本目录下的 `zian-papers.xpi`。
2. **无缝热更辅助**：日常修改打包后，可运行 `install-when-zotero-closes.ps1`，在 Zotero 退出后自动替换配置目录中的扩展包并保留回滚备份。
3. **测试与校验**：目录内包含 `store_test.js`、`intake_test.js`、`decouple_test.js`、`note_math_test.js` 与 `ui_test.js` 等分项回归脚本；详细设计边界见 [ARCHITECTURE.md](ARCHITECTURE.md)。

## Agent CLI

在项目根目录使用 Node.js 22.13+。用只读连接查询插件自己的 SQLite 库。默认数据目录 D:/zotero_data，可设置 ZOTERO_DATA_DIR。paper 显示已保存的论文总结和研究字段。数据库状态不代表 Zotero 在线。

```text
node agent-cli.cjs --help
node agent-cli.cjs status
```

可用命令为 `status | themes | search TEXT | paper ITEM_KEY`。成功输出 JSON，帮助输出文本。退出码 0 表示成功，1 表示运行失败，2 表示参数错误。
