# Zotero 作为论文工作台 —— 架构方案

> 本文是目标架构的设计记录。日期：2026-09-27。基于对两个数据库、ZIAN 后端 92 个端点、
> Zotero 10.0.3 数据模型的实测（所有结论都有实测凭据，见文末「实测凭据」）。
>
> ⚠️ **§2 及以后是历史设计记录**（含"写回 ZIAN 库 / outbox + 执行器 / 三道闸门"那一版）。
> **现行架构见下面的 §0.5** —— 2026-09-28 的解耦把它改掉了：插件拥有自己的库，
> ZIAN 的 arxiv.db 退化为只读论文池。历史章节保留，是因为里面的实测结论
> （Zotero 没有自定义字段、笔记能装哪些标签、公式渲染的坑…）**依然有效且仍在用**。

## 0. 目标（用户原话归纳）

把 ZIAN 的功能尽量搬到 Zotero 上，借助 Zotero 本身的能力做论文整理与阅读开发：

1. **Zotero 打通外部论文数据库**，能在其中直接检索论文入库（本地库或外部库皆可）
2. **在 Zotero 里用文件夹表达主题**：`ZIAN-Papers` 为根，子文件夹路径 = 主题（`A/B/C` → `A·B·C`），
   一篇论文可在多个文件夹 → 多个主题；论文可直接拖动换主题
3. **论文扩展字段在 Zotero 右侧展示并支持编辑**，编辑结果**实时同步回 ZIAN 库**
4. **AI 总结与主题趋势分析由桌面 agent（WorkBuddy）产出**，写成 skill；总结落到论文子笔记，
   公式要渲染，编排贴近 ZIAN 界面
5. **结构化抽取结果**（模型、实验现象、对比方法、评估指标、数据集）写入对应字段并在下方展示

## 0.5 现行架构（v0.11.0 解耦后，以此为准）

### 0.5.1 三层数据归属

| 层 | 位置 | 谁是权威 | 插件对它做什么 |
|---|---|---|---|
| Zotero 条目 | `zotero.sqlite` | Zotero | 建条目 / 建集合 / 写子笔记（就这些） |
| **插件自有库** | `<Zotero 数据目录>\zian\zian-store.sqlite`（SQLite，3 张表） | **本插件** | **读写**：ZIAN 专属字段、八点总结、抽取数据、主题调研报告 |
| 论文池 | `E:\ZIAN-Papers-system\backend\db\arxiv.db`（16.8 万篇） | ZIAN 项目 | **只读**：外部检索 + 新条目首次导入 |

自有库的 3 张表（建表语句的唯一真相在 `chrome/content/zian-store.js` 的 `ZIAN_STORE_SCHEMA`）：

- `zian_papers` —— 主键 `item_key`（Zotero 条目 key）。列覆盖：题录镜像（arxiv_id/title/authors/…）、
  主题、三个可编辑字段（core_question / manual_phenomena / manual_solutions）、
  AI 原值（ai_phenomena / ai_method_solutions）、八点总结（summary）、抽取 JSON（extraction_json）、
  写入痕迹（summary_provider / summary_model / summary_at / created_at / updated_at）
- `zian_themes` —— 主键 `theme`：关键词、分组路径、论文数、调研报告（analysis_md）、
  结构化统计（stats_md）、来源与时间
- `zian_meta` —— 键值（schema_version 等）

**为什么是分开的一个库、而不是每篇一个文件**：1054 篇的总结 3.0 MB、抽取 3.7 MB、摘要 1.32 MB，
合起来一个几 MB 的文件；拆成一千个文件只会让备份/统计/同步更难（超过 1 MB/条的 PDF 才值得拆）。

### 0.5.2 主题语义（R1–R3 的新版）

- **主题 = 该条目在作用域内的叶子文件夹路径**：`DPO/免参考与margin` → `DPO·免参考与margin`。
  `DPO` 有子文件夹 → 只是分类目录，**不算主题**（历史教训：不判叶子会把目录名写进主题，
  实测把主题集合从 26 个污染成 29 个）。
- **多主题**：一篇挂多个叶子文件夹 → 多个主题，**按码点排序**后用 `|` 连接
  （必须排序，否则同一组文件夹可能算出不同顺序 → "值没变却反复写"）。
- **删除条目**：只影响 Zotero 与自有库里那一行，**论文池一行都不会动**
  （池子是爬来的源数据，工作台删条目不等于源库删论文）。
- 不再有"文件夹名 → ZIAN 主题名"的映射表（`zotero_theme_map.json` 已废弃）。

### 0.5.3 写入路径（没有闸门了，但有备份）

| 动作 | 通道 | 保护 |
|---|---|---|
| 面板/Info 栏改字段 | 直写自有库（`Zotero.DBConnection` + 位置参数 + `ON CONFLICT` upsert） | 本会话首次编辑前自动 `backup()`（只留最近 5 份） |
| 改一个字段 | `upsertPaper(key, patch)` —— **只更新给出的列** | 未知列名**直接抛错**（拼错列名过去表现为"改了没反应"，最难查） |
| 从论文池导入 | 只读池子 → 写自有库 | 默认**只补空字段**：库里已有的非空值绝不被池里的旧值覆盖（`overwrite:true` 才反过来） |
| 写子笔记 | Zotero API | 内容没变则不动（`writeNote` 比对后返回 unchanged） |

**为什么可以直连写**：目标库是插件自己的，不存在"写坏外部权威数据"的风险，
所以 `writeEnabled` / 后端让位 / outbox + Python 执行器 这三样全部删除
（它们的全部存在理由就是"写外部库"）。

### 0.5.4 已删除的机制（不要再长回来）

| 删掉的东西 | 存在过的理由 | 现在为什么不需要 |
|---|---|---|
| `zian-outbox.json` + `zian-apply.py` | Gecko 无法在 pool 的 `papers` 表上 prepare 写语句（FTS 触发器） | 不写那个库了 |
| `start-executor.ps1` | 常驻进程轮询 outbox 与外部检索请求 | 外部检索改成**插件自己 spawn 一次性进程**（`runProcess` → `Zotero.Utilities.Internal.subprocess`） |
| `zian-static.ps1` + `zian-static-mode.json` | 声明"后端已让位，插件可以写库" | 不写那个库了 |
| 三道写入闸门（`checkWriteAllowed`） | 防 WAL 双写 / 防误删 / 写前备份 | 目标库是自己的 |
| Notifier 观察者 + 防抖自动同步 + "待同步"计数 | 拖动文件夹后写回 ZIAN | 主题是**派生值**，渲染时按文件夹现算；库里的 theme 在导入/批量任务时同步 |
| `zotero_theme_map.json` | 把文件夹名映射到池子里已存在的主题名 | 路径本身就是主题 |

`decouple_test.js` 里有**结构性防回归**断言：源码级检查 zian.js 里不再出现
`UPDATE papers` / `submitOps(` / `checkWriteAllowed(` / `startSyncWatch(` / `zotero_theme_map` 等，
所以这些东西想悄悄回来会被测试拦住。

⚠️ **一个有意保留的例外：推送清单（intake）通道**（v0.23.7）。
上面删掉的是"**插件写论文池 / 与后端互写**"那一类机制；intake 是反方向的 ——
外部 agent 写一个 JSON，插件**只往自己的库里加东西**（建 Zotero 条目 + 写自有库），
不碰论文池、不碰后端。协议与硬约束见 §0.5.11。

### 0.5.5 首次安装/换机的数据迁移

没有一次性迁移脚本，走**两条路**：

1. **懒导入**：打开哪篇论文，`findPaper()` 发现自有库里没有（或只有空壳）就从论文池导一次。
2. **批量导入**：菜单「ZIAN：从论文池导入全部条目」扫一遍作用域（一次性、幂等、只补空字段）。
   主题调研报告/统计走「ZIAN：导入主题调研报告」（从池里的 `theme_analysis` / `theme_stats` 搬）。

为什么不做成自动：这两步会写满 1000+ 行数据，属于"用户该知道发生了什么"的操作，
所以留成菜单上的一次点击，而不是启动时悄悄跑。

### 0.5.6 AI 产出通道（v0.12.0 起有按钮）

**铁律：本插件不调用任何付费 API。** 全部 AI 产出走用户自己的 agent 通道 `cbc`
（CodeBuddy Code CLI，走用户自己的额度）。代码里没有 API key，也不发 HTTP 请求。

**入口只有一个地方：论文区上方横栏**（v0.13.0 起，见 §0.5.7）。

| 入口 | 位置 | 做什么 | 耗时量级 |
|---|---|---|---|
| 「AI 总结」下拉 · 总结未总结的 | 论文区横栏 | 当前主题区域里还没有总结的论文，批量生成八点总结 + 结构化抽取 | 单篇实测 12~363 秒 |
| 「AI 总结」下拉 · 全部重新总结 | 论文区横栏 | 同上，但连已有的也重做 | 同上 × 篇数 / 并行数 |
| 「AI 总结」下拉 · 总结选中的条目 | 论文区横栏 | 只做列表里选中的那些 | 同上 |
| 「AI 总结」下拉 · 停止 | 论文区横栏 | 不再派发新任务，在跑的跑完即止 | — |
| 「生成/重写调研报告（agent）」 | 横栏「主题趋势」展开的视图里 | 该主题的调研报告（素材=该主题下所有精读论文） | 几分钟到十几分钟 |
| 「重算统计」 | 同上 | **纯本地聚合，0 次模型调用** | 毫秒 |
| 「复制报告 / 导出 Markdown」 | 同上 | 把统计块 + 报告导出（原来是趋势窗口的功能） | — |

#### 素材从哪来：**必须是一篇 PDF 的全文**（v0.18.0 起）

用户要求：「素材不应该流转到摘要，如果找不到对应 pdf，应该先根据对应的 pdf 链接下载 pdf，
然后将下载好的 pdf 挂在 zotero 相应位置（使得对应论文下应该有对应的 pdf），再取对应的
Pdf 全文再总结，下载好的 pdf 不必再删」。所以链子是：

```
① 条目下已有 PDF ──→ Zotero.Fulltext.getItemContent 取全文
   （没索引过 → 先 Zotero.Fulltext.indexItems([att.id], {complete:true}) 抽一次）
        │ 没有
        ▼
② pdf_url（或 arXiv id 拼 https://arxiv.org/pdf/<id>）
   → Zotero.Attachments.downloadFile(url, 临时文件, {enforceFileType:true})
   → Zotero.Attachments.importFromFile({parentItemID, file, contentType:"application/pdf"})
     （这一份进 Zotero storage，**永久保留**：论文下就能看到这个 PDF）
   → 索引、取全文                      meta.source = "downloaded"
        │ 下载失败
        ▼
③ 后端本地全文缓存（<backend>/cache/pdf_text/<sha1(pdf_url)>.txt）  meta.source = "full_text_cache"
        │ 都没有
        ▼
④ **判失败**（"不会退回用摘要"），把原因写清楚
```

四个必须记住的点（都有代价教训）：

- **绝不用摘要兜底**：宁可失败也不写一份可信度不同的总结。"有摘要没 PDF"现在是明确的失败。
- **下载要串行 + 至少 3 秒间隔**（`pdfMinGapMs`）：arXiv 的限流是**全局的**，
  4 个 worker 同时下会被一起挡，反而更慢。
- **已有 PDF 就不重复下载**；附件没索引时先索引，不下载。
- **临时副本的删除要防御性检查**：先确认附件的文件路径与临时文件不同才删；
  抽不出文字（扫描件）/ 挂载失败时**保留**并把路径写进诊断（用户："下载好的 pdf 不必再删"）。

实测覆盖率（自有库 1054 篇）：`pdf_url` 1041 篇（98.8%）、`arxiv_id` 全部；两者都缺的
13 篇（`agent-*` 那种非 arXiv 来源）会明确失败。

#### 提示词可以在设置里改（v0.22.0 起）

`ZIAN：设置 → AI 提示词` 有两个输入框：**单篇总结**（pref `extensions.zian.summaryPrompt`）
与**主题趋势**（`themePrompt`）；留空 = 用内置默认。取值的唯一入口是
`ZIANAgent.systemPromptFor(zian, kind)`，它返回 `{text, source}`，`source` 会写进诊断
（"自定义（设置里的 summaryPrompt）"/"内置默认"）——**用户改了没生效时，先看这一行**。

⚠️ 两个必须记住的约束（**两份提示词的校验规则不同，别混用**；v0.23.2 修正）：
1. **单篇总结**：校验**逐字**要求八个小节标题（`## 1. 问题与场景定义` … `## 8. 评估指标与关键发现`）
   与 `<<<EXTRACT>>>` 抽取段（判定见 `parseSummary` 的 fatal 列表）。自定义提示词删了它们 →
   每篇都会判不合格。所以设置窗口会实时标红、保存时再提示一次，失败信息里也直接给出"补齐或清空"的修法。
2. **主题趋势**：只有**宽松**校验（`parseReport`：≥600 字符 / 有 markdown 小标题 / 不像被截断 /
   开头没有思考过程），**不要求**任何固定小节，也不必带 `<<<EXTRACT>>>`。内置默认是五节
   （`## 一、主题概览` … `## 五、公开问题与可做方向`），改成别的节名不会判失败。
   ⚠️ 设置窗口原先**拿单篇的规则去校验主题提示词** → 用户一「填入内置默认」就永远标红
   "缺 8 个小节标题、没有 EXTRACT 抽取段"（纯误报，v0.23.2 修）。
3. 内置默认的原文在 `prompts/runtime-summary-prompt.txt` / `runtime-theme-prompt.txt`，
   `agent_test` 第 10 节锁住"镜像 = 代码里的常量"；设置里改了提示词后，
   这两个文件**不再代表实际使用的内容**（诊断里的来源行才是）。

**填上就生效吗？** 是，前提是点了设置窗口的「保存」：取值是**每次调用现读 pref**
（`systemPromptFor`），不需要重启 Zotero、也不需要重装插件；「清空」= 写回空串 = 回落内置默认。
取证方式：诊断里那行 `[agent] 单篇总结用自定义（设置里的 summaryPrompt）的系统提示词（N 字符）`，
以及保存时的 `[prefs] 已保存并回读：…`（v0.23.2 起）。

**并行数**也在设置里（`batchParallel`，1~10，默认 4）：论文之间并行，单篇内部串行；
总耗时 ≈ 最慢那篇。上限由"服务端并发/限流 vs 本机进程开销"决定，**不是无限**，详见知识库
`cbc.md` 第 5.1 节。

#### 提示词在哪（用户问过，所以写死在这）

| 用途 | 运行时常量 | 可直接读的镜像文件 |
|---|---|---|
| 单篇八点总结 + 结构化抽取 | `zian-agent.js` 的 `ZIAN_AGENT_SUMMARY_SYS` | `prompts/runtime-summary-prompt.txt` |
| 主题调研报告 | `zian-agent.js` 的 `ZIAN_AGENT_THEME_SYS` | `prompts/runtime-theme-prompt.txt` |

镜像是**逐字**的（模板插值已展开），`agent_test.js` 第 10 节锁住"镜像 = 运行时常量"。
运行时在这段之后接素材。想看**某一次实际发出去的内容**：pref
`extensions.zian.keepPrompt = true` → 临时文件保留，路径在 `zian-diag.json` 里。

#### 三份历史提示词与现行内置默认的差别（2026-09-29 逐字比对；v0.23.5 起已合并）

仓库里一共躺着四份"八点总结"的提示词、两份"主题报告"的提示词。**只有变体一在跑**
（其余是历史资产，别照着它们改设置）：

| 版本 | 位置 | 与现行内置的差别 |
|---|---|---|
| **现行（生效）** | `zian-agent.js` 的 `ZIAN_AGENT_SUMMARY_SYS`（镜像 `prompts/runtime-summary-prompt.txt`） | — |
| 服务端（本仓库后端，走付费 API，**当前不在用**） | `backend/prompts/paper_summary_prompt.txt` | ① 输入侧用 `### N.` 并给**每节 3 条引导问题**（v0.23.5 已并进现行版，改成「第 N 节：…」的写作指导）；② **没有** `<<<EXTRACT>>>` 抽取段协议（现行版有，抽不出来就没有结构化统计）；③ 允许"拿不到全文就用摘要"，现行版**只吃 PDF 全文** |
| 老 skill（已退役） | `_retired/zian-paper-summary/prompts/eight_point.md` | 八节标题逐字相同；**每节一段写作要求**（v0.23.5 已并进现行版）；抽取只有一张实体表、没有 `<<<EXTRACT>>>` 标记协议（其保守规则"只抽原文出现的名字/空数组是正确的"也已并进现行版） |
| 插件里遗留的旧模板 | `prompts/zian_summary_prompt.txt` | 八节标题 + 每节一句说明；**没有** EXTRACT 协议。`agent_test` 用它只做"八节标题逐字一致"的比对（保证库里新老总结长得一样） |

主题报告：现行 `ZIAN_AGENT_THEME_SYS`（镜像 `prompts/runtime-theme-prompt.txt`）在 **v0.23.5**
把老 skill 的 `_retired/zian-theme-trends/prompts/theme_report.md`（六节、"计数必须引用"、
"口径差异要说明"、"长度 4000~8000 字符"）的详细要求并了进来，并保留可选的
「## 六、代表性论文速查」一节。`parseReport` 仍是**宽松**校验，所以第六节可有可无、
节名写法不同也不会判失败。

**v0.23.5 的合并原则**（以后再动提示词请照这个来）：**详细要求可以加，格式协议不能动** ——
八个 `## N. 标题` 必须逐字（校验按字面匹配）、`<<<EXTRACT>>>` + 一行 JSON + `<<<END>>>` 必须在。
`agent_test` 第 10 节现在除了"镜像 = 常量"，还逐条钉住这些实质性要求（数据集列全、基线列全、
第 8 节写完整、抽取保守、主题的计数与「材料中无记录」、口径差异、写作要求），
**删掉任何一条都会红**，不会等到总结质量下降才发现。

#### 设置窗口（prefs.xhtml）的五条硬约束（都是实测踩出来的）

1. **HTML 标签必须带 `html:` 前缀。** 这个文件的根是 XUL 的 `<window>`，**默认命名空间 = XUL**；
   裸写 `b` / `code` 会被解析进 XUL 命名空间，而 Zotero 的
   `chrome/toolkit/content/global/xul.css` 里有 `* { display: flex; }`（只命中 XUL 命名空间）
   → 每个裸内联标签都变成**块级 flex 容器**：一句解释被切成好几段，而且不再是粗体/等宽。
   用户 2026-09-29 报的"灰色小字莫名其妙地分成几段"就是它。`ui_test` 有断言盯着"正文里没有裸内联标签"。
   （对照：`search.xhtml` 的根是 HTML，所以那边裸标签没问题 —— 别把两边规则搞混。）
2. **选择项用 XUL 原生 `menulist`（下拉），不要 `<html:select>`。** 两者在 XUL 窗口里的差别是致命的：
   `html:select` 的弹出层不可靠 —— 用户实测"列表出来了，但被下方灰色小字盖住，选不中"；
   `menulist` 的 popup 是 XUL `menupopup`，而 Zotero 的 `xul.css` 里写着
   `menupopup, panel, tooltip { position: fixed; -moz-top-layer: auto; z-index: 2147483647; }`
   —— **顶层 + z-index 拉满，结构上不可能被页面元素盖住**。右侧箭头也不必自己画：
   `xul.css` 的 `dropmarker { -moz-default-appearance: -moz-menulist-arrow-button }` 提供。
   （v0.23.2 一度改成 `size>1` 的平铺列表来绕开遮盖，用户明确要求"要下拉弹出的"，v0.23.3 换回下拉。）
   ⚠️ 用 menulist 有两个必须记住的坑（都写进 `ui_test` 断言了）：
   - **不能用 `ml.value = ""` 选「不指定」**：空串是 falsy，`setInitialSelection()` 会当成"没指定"
     而自动选中**第 0 项**（= 默认模型）→ 表现成"我选的不指定，它自己跳回默认模型"。
     必须按 value 比对后显式 `ml.selectedItem = item`（见 `ZianPrefs.setPickerVal`）。
   - 显示文字来自**选中项的 `label` 属性**（`selectedItem` setter 会把它同步到 menulist 上），
     所以候选项必须写 `label="…"`，写 textContent 是不显示的。
   - ⚠️ **这个窗口没有 Gecko 的菜单皮肤表 `menu.css`**，弹层会变成"半成品"（v0.23.16）：
     `menuitem` 里 `.menu-text` 与 `.menu-highlightable-text` 两个 label 会**都显示**（每项文字画两遍），
     而且内层 label 缺 `pointer-events: none`（`menu.css:245-250`）⇒ 点候选词时事件目标是 label 而不是
     menuitem，表现成"弹层能弹出、悬停能高亮，点下去没反应"。
     链条：弹层影子根只 link `chrome://global/skin/global.css`（`elements/menupopup.js:123`），
     而该文件**只 `@import global-shared.css`**，不含 `menu.css`（本机 omni.ja 实测）。
     ⇒ `prefs.xhtml` 样式表第一行 `@import url("chrome://global/skin/menu.css")`（把整张表引进来），
     另加文档级兜底两条（藏 `.menu-highlightable-text` + 给内层 label `pointer-events: none`，
     弹层里的项是 light DOM，文档级选择器能命中）与 `ZianPrefs.wirePickerFallback()` 点击兜底；
     `ui_test` 有 4 条断言锁住这三层。
     ⚠️ 别用"换成 `toolbarbutton + menupopup`"来绕：同一个独立窗口里 `toolbarbutton` 里的
     `menupopup` **同样**拿不到 `menu.css`，换组件治不了这个根。
3. **内容区必须能滚、保存按钮固定在底部。** 窗口高度固定而内容越来越长 —— v0.23.1 的
   "点开设置看不到提示词和模型"就是新设置被挤到可视区之外且滚不到。
4. **保存后必须回读 pref 并写进诊断。** 这个窗口没有 GUI 通道给我验，
   "点了保存但一个字都没写进去"（拿不到插件对象 / 类型不对抛错）在界面上与成功**完全一样**。
   现在 `save()` 逐条回读并写 `[prefs] 已保存并回读：…`，状态行也直接显示"模型 X，强度 Y"。
5. **控件与弹出层必须自己给底色 —— skin 样式表不会进插件窗口。**（v0.23.4 的教训，用户报
   "弹出的字和页面其他的字混在一起"）链条：
   - `xul.css`（UA 表）只给 `menupopup` **定位与层级**，没有任何 background/border/padding；
   - 外观全在 **skin** 表 `skin/classic/global/popup.css` 的 `menupopup::part(content)` 里，
     底色取自 `--panel-*` 变量；而浏览器窗口是**各自以文档级 link 加载
     `chrome://global/skin/global.css`** 的 —— 插件窗口没有这一步，那套规则根本不存在；
   - 同理 `menulist` 收起状态：它的皮肤表（影子根里 link `skin/menulist.css`）走
     `:host(:not([native]))` 分支，底色是 `var(--button-background-color)`，而 token 定义在
     文档级共享表里 → `var()` 无值 ⇒ 该声明在**计算值阶段整条失效** ⇒ 透明。
   → 结论：在这个窗口里，凡是"靠 skin/token 才有底色"的控件，都要在 `prefs.xhtml` 里**显式给色**
   （现在 `menupopup` 走宿主 + `::part(content)` + `--panel-*` 三保险，`menulist` 给 `Field`/`FieldText`）。
   系统色关键字（`Menu`/`MenuText`/`Field`/`FieldText`/`Highlight`/`HighlightText`）在 Gecko 140 的
   自带样式表里都在用，可以放心用；`ui_test` 有断言盯住这几条不许被删。
   ⚠️ v0.23.16 补充：**菜单皮肤表 `menu.css` 是可以文档级 link 进来的**（`prefs.xhtml` 现在用
   `@import` 引了它），菜单项那一套（`--menuitem-padding` / `[_moz-menuactive]` 高亮 /
   `.menu-text { pointer-events: none }`）从此不必再手抄；但 `popup.css` 仍未进（它不属于
   `global.css → global-shared.css` 这条链），**所以弹层底色仍要自己给，本节结论不变。**

#### 取 PDF 全文只有一个正确入口：`Zotero.PDFWorker.getFullText`（v0.19.0 的教训）

```js
// ✅ Zotero 10 真实存在，且是 Zotero 自己索引时用的同一条路（本地解析，不联网）
const { text, extractedPages, totalPages } = await Zotero.PDFWorker.getFullText(itemID, null);
```

⚠️ **不要再写 `Zotero.Fulltext.getItemContent(id)`——那个方法在 Zotero 10 里根本不存在**
（`xpcom/fulltext.js` 的公开 API 只有 `indexItems` / `canSearchContent` / `findTextInItems` /
`getPages` / `setItemContent` 等）。2026-09-28 就是它把线上搞挂了：调用抛 `TypeError`、
被 `try/catch` 吞掉，于是**所有能下载到 PDF 的论文都被误报成"可能是扫描件"**（用户实测 3 篇）。
两条永久规则由此定下：

1. **桩件只能实现核对过真实存在的 API。** 当时的测试桩实现了 `Fulltext.getItemContent`，
   所以离线 136 项全绿、真机全挂 —— 桩件把 bug 掩盖了。
   现在 `agent_test.js` 有源码级断言：代码里不得**调用** `Fulltext.getItemContent(`，
   必须走 `PDFWorker.getFullText`。
2. **关键依赖要有启动自检。** `ZIANAgent.apiSelfCheck()` 在启动时把"这些接口在不在"写进诊断：
   ```
   [agent] Zotero API 自检：PDFWorker.getFullText=有，Attachments.downloadFile=有，
   Attachments.importFromFile=有，Items.get=有，Fulltext.indexItems=有，
   Fulltext.getItemContent=**没有**(预期'没有')
   ```
   `zian-verify-live.py` 会核对这一行 —— 这样"接口不存在"这类问题**当场可见**，不用等用户踩。

失败原因也要**如实**：接口不可用 / PDF 无文字层（附抽到几页）/ 异常原文，分别写清楚，
不要一律糊成"可能是扫描件"。

#### 中间产物一律放数据目录，不写 C 盘 profile（v0.19.0）

`ZIAN.dataPath(name)` → `<Zotero 数据目录>/zian/<name>`（本机 `D:\zotero_data\zian`）。
原因是用户明确要求「下载副本或者任何的中间产物不要存到C盘，存在D盘的一个区域即可」——
一次批量总结能往 C 盘写几百 MB 的 PDF 副本。现有分工：

| 内容 | 路径 |
|---|---|
| 插件自有库 + 备份 | `D:\zotero_data\zian\zian-store.sqlite`（+.bak-*） |
| 下载的 PDF 中转副本 | `D:\zotero_data\zian\pdf\` |
| 提示词临时文件 | `D:\zotero_data\zian\tmp\` |
| 诊断文件 | `D:\zotero_data\zian\zian-diag.json` |
| arXiv 检索桥接 | `D:\zotero_data\zian\arxiv-request.json` / `arxiv-result.json` |

拿不到数据目录时 `dataPath` 会**退回 profile** 并记一行日志（宁可临时写 C 盘，也不让功能失效）；
`zian-verify-live.py` 有一条断言盯着"C 盘 profile 里没有插件的中间产物"。
**中转副本不是"最终那份"**：正式那份是 `importFromFile` 复制进 Zotero storage 的附件
（永久保留、论文下可见），中转副本在附件确认存在后才删。

#### 模型与推理强度：实测数据（v0.22.2）

| 事实 | 证据 |
|---|---|
| cbc 不指定 `--model` 时用 **`hy4-preview-f`** | 加 `--output-format json` 后，返回数组里 assistant 消息的 `providerData.model` |
| **默认推理强度没有官方值**，只能实测 | 同一道小题，`reasoning_tokens`：默认 147/580/177、minimal 233/184、high 290、max 558 → 默认与 minimal 同档但方差极大，只有 max 稳定变慢 |
| **`deepseek-v4.1-flash` 快约 3 倍**、思考少一个量级 | api 2.9 s vs hy4 的 8.4~11.4 s；reasoning_tokens 57 vs 147~580；且它理会 `--effort`（max→109） |
| 每次调用有约 **6.4k 输入 token** 的固定开销 | 返回 JSON 的 `usage.input_tokens`（cbc 自身的基础提示词，与我们塞的素材无关） |
| `total_cost_usd` 恒为 0 | 走的是用户 CodeBuddy 额度，不是按美元计费 |

因此插件默认 `--model deepseek-v4.1-flash`（pref `cbcModel`），
`--effort` 默认**不传**（pref `cbcEffort` 留空 = 用 cbc 默认）；两者都在设置里可选
（模型 17 个候选 + 「其他（手动填写）」+「不指定」，强度 7 档），调用日志里也会写
"模型 X，推理强度 Y"。

⚠️ **设置里的选择项是 XUL `menulist`（下拉）**（v0.23.3；v0.23.2 曾用平铺列表绕开遮盖，用户要求换回下拉）
—— 为什么必须是 menulist 而不是 `html:select`、以及"空串 value / label 属性"两个坑，见前面
「设置窗口（prefs.xhtml）的硬约束」第 2 条。

⚠️ **「不指定」必须真的不传参数**（v0.23.2 修的第二个 bug）：设置里「不指定」= 把 pref 写成**空串**，
而 `ZIAN.pref()` 把空串一律当"没设"→ 返回 fallback。于是 `cbcModelArgs` 原先用 `pref()` 读模型时，
"不指定"被静默换成默认模型 deepseek-v4.1-flash —— 用户怎么选都没用。
现在参数侧统一走 `ZIAN.prefRaw()`（只把 `undefined/null` 当没设，空串原样返回）。
这类 bug 只有真机能发现：**测试桩当时比真实现宽松**（旧桩把 `""` 原样返回），所以断言一直假绿 ——
`agent_test` 第 15 节现在同时钉住"桩件与真实 `pref` 同语义"和"agent 走 `prefRaw`"。

**改完怎么确认生效**：设置窗口里有「测试当前模型与强度（1 次调用）」按钮
（等价动作：pref `onceProbeModel=true` 启动跑一次）。它用**当前设置**真跑一次最小调用，
把"实际模型 + thinking tokens + api 耗时"打回界面与诊断。实机验证（2026-09-29）：

```text
[模型自检] 设置=deepseek-v4.1-flash / 强度=（cbc 默认） → 实际模型=deepseek-v4.1-flash，
          thinking=0 tokens，api=2460ms，总耗时 9s，回答="2"
[模型自检] 设置=hy4-preview / 强度=max              → 实际模型=hy4-preview，
          thinking=510 tokens，api=12596ms，总耗时 18s，回答="2"
```

参数只有一个来源：`ZIANAgent.cbcModelArgs(zian)` —— 正式调用与探针共用，
**别在别处再拼一遍**（两处走样就会出现"设置改了但实际没变"这种最难查的问题）。

**想自己复现这套测量**：`zotero-plugin-zian/.probe-omni/probe-model-effort2.py`（模型识别）
与 `probe-effort.py` / `probe-effort2.py`（推理强度对比），都用 `--output-format json`
把结果存盘，零额度复查。

#### cbc 的完整经验已沉淀到知识库

本文件只留结论要点；**可复用的一手经验**（零额度自检三步、延迟与并行的实测数据、
踩坑清单、探测脚本清单）写在知识库：

```
D:\ZIAN_KB\ZIAN的知识库\工具说明\cbc.md
```

改 cbc 相关代码之前先读它一遍，尤其是第六节「踩坑清单」与第四节「延迟」。

#### 跑外部进程必须拿到 stderr 与真实退出码（v0.20.2 的教训）

**不要用 `Zotero.Utilities.Internal.subprocess()` 当作主力** —— 它的实现（`xpcom/utilities_internal.js`）
只把 stdout 拼成字符串返回：

```js
let result = "";
while (str = await proc.stdout.readString()) { result += str; }
return result;      // 没有退出码、没有 stderr
```

2026-09-28 的第二次翻车就是它：`runProcess` 把 `code` **写死成 0**，
cbc.cmd 写在 stderr 上的真话被丢掉，用户看到的只有「cbc 退出码 0，输出为空」+ 36 毫秒返回，
完全没法排查。现在的实现（`ZIAN.runProcess` → `_runProcessReal`）：

```js
const { Subprocess } = ChromeUtils.importESModule("resource://gre/modules/Subprocess.sys.mjs");
const proc = await Subprocess.call({ command: exe, arguments: args,
                                     stdin: "ignore", stdout: "pipe", stderr: "pipe" });
// ⚠️ 两个管道必须**并发**读：只读一个，另一个写满缓冲区就死锁（--help 有 12.8 KB）
await Promise.all([drain(proc.stdout, ...), drain(proc.stderr, ...)]);
const { exitCode } = await proc.wait();
```

四条永久规则：
1. **退出码必须是子进程真实给的**，绝不硬编码；拿不到就返回 -1 并说明。
2. **stderr 必须捕获**，失败时连同命令行一起写进诊断。
3. **兜底路径要如实降级**（"拿不到 stderr 与退出码"），不许假装成功。
4. **别给子进程留空 argv 元素**：`--tools ""` 改成 `--tools=`（语义等价，实测可解析）。

#### 零额度通道自检：`ZIAN.testCbcChannel()`（v0.20.2）

"cbc 通不通"以前只能花额度去试。现在有三步**不调用模型**的检查（启动时可用
pref `extensions.zian.onceTestCbc=true` 跑一次，也可以从「状态概况」对话框里看）：

| 步骤 | 命令 | 检查什么 |
|---|---|---|
| ① | `cbc --version` | 能启动 / 能收 stdout / 退出码是真的 |
| ② | `cbc -p --this-flag-does-not-exist x` | **失败路径看不看得见**（应非零退出 + stderr 有原因） |
| ③ | `cbc --help`（12.8 KB） | 大输出会不会被截断（量级与一次真实总结相当） |

真机实测全部通过（见 CHANGELOG v0.20.2）。**以后改这条链路，先跑自检再花额度。**

﻿#### 不许重复下载 PDF：条目下已有就只抽文字（v0.21.1）

`ensurePdfAndText` 在下载**之前**必须先 `pdfAttachmentOf(item)`；有 PDF 就只尝试抽文字，
抽不出就如实报「已有 PDF 但抽不出文字 → 请手动替换」，**绝不下载第二份**。

为什么要在这一层判：上层是"取不到文字才走到这里"，而**取不到文字的原因可能正是这份 PDF
是扫描件/坏了、或者当时的取文字接口是坏的**（v0.19.0 之前那个不存在的
`Fulltext.getItemContent`）→ 那时若无脑下载，每跑一次批量就给条目多挂一份 PDF。
实测：3 篇各挂了 2 份（时间戳相差 50 秒），就是这条没拦。

#### 清理动作：`ZIAN.cleanupPdfDupes()`（v0.21.1）

用户要求「跑完（尤其失败）就该收拾自己产生的东西」。所以有一个可重复执行的清理动作
（工具菜单「ZIAN：清理重复 PDF 与中转副本」/ pref `onceCleanupPdfDupes`）：

- **只碰自己下载的**：文件名必须匹配 `<条目key>-<13位时间戳>-<序号>.pdf`；用户自己的 PDF 一律不动。
- 同一父条目下留**最早一份**，其余用 Zotero 自己的 `item.eraseTx()` 删（storage 里的文件随之清掉）。
- 中转副本（`D:\zotero_data\zian\pdf\`）在"该条目仍挂着 PDF"时才删。
- 报出删了什么（诊断里逐条列出），便于核对。

⚠️ **实现上踩过的坑**：第一版用 `Zotero.DB.queryAsync` 扫 `itemAttachments` 表 →
真机上**整个任务静默挂住**（日志只有"一次性任务：清理…"，连收尾 flush 都没有）。
现在**只用已核对过的 item API**（`getByLibraryAndKey` / `getAttachments` / `eraseTx`），
并加了 **60 秒超时保护**与分步日志：任何一步卡住都会留下结论，不会再静默挂住。

#### 批量总结的并行度（用户问过，记下来）

| 环节 | 并行度 |
|---|---|
| 论文之间 | **并行**，默认 4 路（`extensions.zian.batchParallel`，1~10）。日志证据：3 条 `调用 cbc` 在 2 秒内同时发出，总耗时 520 秒 = 最慢那条（519 秒），不是三条之和（953 秒） |
| 单篇内部 | **串行**：一次 cbc；格式不合规才重试第二次 |
| PDF 下载 | **串行 + 最小间隔 3 秒**（arXiv 限流是全局的，4 个 worker 同时下会被一起挡） |

总耗时 ≈ 最慢那篇的 cbc 延迟；而单次 cbc 延迟波动极大（同一提示实测 12~519 秒），
**不是串行造成的**。核对自己的批次：看 `zian-diag.json` 里的
`[agent] 批量总结开始：共 N 篇，并行 M` 与每篇的 `cbc 返回 … 耗时 Xs`。

#### 怎么把长素材喂给 cbc（实测结论，别改回去）


`.probe-omni/probe-cbc-*.py` 里三次实测：

| 通道 | 结果 |
|---|---|
| `cbc -p "<提示>"` 命令行 | 提示超过约 **2190 字符**就报 "The command line is too long." ✗ |
| 提示从 **stdin** 喂 | 可行（3605 字符实测通过），但插件取 stdout 用的 `Zotero.Utilities.Internal.subprocess()` **不支持 stdin 管道** ✗ |
| `--system-prompt-file <文件>` + 短命令行提示 | **实测完全可行**：八个小标题齐全、EXTRACT JSON 可解析、无思考泄漏 ✓ |

所以最终方案是：**素材与格式要求写进临时文件当系统提示词，命令行只留一句短话**。
另外三个参数各自有理由，别省：

- `--tools ""` —— 禁掉全部工具（否则它会去读文件、跑命令，变成 agentic 多轮）
- `--max-turns 1` —— 只允许一轮，杜绝"先探索再回答"
- `--no-session-persistence` —— 不把这上千次调用写进用户的会话历史

#### 输出格式与解析

八个小节标题必须与 `prompts/zian_summary_prompt.txt`、skill 里**逐字一致**
（`## 1. 问题与场景定义` … `## 8. 评估指标与关键发现`），这样新老总结在库里长得一样；
`agent_test.js` 里有一条断言锁住这个跨文件契约。

抽取结果用显式分隔标记（而不是"让它输出 JSON"）：

```
## 8. ……
<<<EXTRACT>>>
{"core_question":"…","general_phenomena":"…","method_solutions":[…],"metadata":[…]}
<<<END>>>
```

解析器的三条原则（都有踩坑史）：

1. **抽 EXTRACT 必须在剥外层围栏之前** —— 反了的话，"整段被 ``` 包住 + 尾部的 ```json 块"
   这种输出会把 JSON 的收尾围栏一起吃掉，抽取段静默变 null（被 `agent_test.js` 抓住）。
2. **抽取段坏了不算整篇失败**：总结照存，只是没有结构化统计，并把原因记进 `meta.problems`。
   八点不全 / 正文过短 / 思考过程泄漏才算致命（历史事故：22735 字符思考过程被当正文写进库）。
3. **不合格就重试一次**（带上"上次缺什么"），两次都不行就**不写库** ——
   宁可这篇没有总结，也不要存半截内容。

#### AI 只写 AI 字段

`core_question` 是面板上可直接编辑的字段，用户可能手打过。所以生成总结时：

- `summary` / `extraction_json` / `summary_provider` / `summary_model` / `summary_at` —— AI 自有，覆盖
- `general_phenomena` / `method_solutions_json` —— AI 原值，覆盖（人工层在 `manual_*`）
- `core_question` —— **只在为空时才填**。重新生成属于"刷新 AI 产物"，
  不该把用户输入冲掉（宁可这个字段旧一点，也不能静默销毁用户数据）

#### 全文素材从哪来

优先级：Zotero 里挂着的 PDF 附件全文 → 后端 `cache/pdf_text/<sha1(pdf_url)>.txt`（159 篇已缓存，
**不碰网络**）→ 摘要。用了哪一种会如实写进 `meta.source`，
因为"基于全文"和"只有摘要"的可信度不同，面板上要能看出来。
（**不去网络下 PDF**：arXiv 有硬限流，实测并发下载会触发 429/406。）

### 0.5.7 界面入口一览（v0.13.0，含"一个功能只留一个入口"的取舍）

用户对界面提过两条硬要求，这一版按它们收口：

1. 「信息部分就按照 zotero 原样就好了」→ **不在 Zotero 原生信息栏里插任何东西**（那三行已删）
2. 「主题部分…不是放在 tools 那个地方」「AI 总结…这个应该也放在上方的那个横栏的按钮」
   → **AI 总结与主题趋势的唯一入口是论文区上方横栏**；工具菜单只留"窗口类/一次性"入口

| 位置 | 内容 |
|---|---|
| 右侧面板（条目侧栏） | 题录（标题/作者/年份·来源/引用/主题）+ ZIAN 字段（**逐条展示，点一条即改**，可增删）+ 结构化统计；**不重复渲染总结正文、不显示主题卡片** |
| 论文区上方横栏（与「新建条目」同一行，插在 `<spacer>` 之前） | **AI 总结**（带下拉：未总结的 / 全部重来 / 选中的 / 停止）+ **主题趋势** + 批量**进度条** |
| **论文列表下方**（`#zotero-items-pane-container` 的末尾，v0.16.0 起） | **主题趋势视图**：只看**当前主题**（概览常显 + **页签**切换：年份趋势 / 实验模型 / 对比方法 / 评估指标 / 数据集 / 调研报告），顶部有可拖拽 resizer（高度存 pref），工具行有「生成/重写调研报告（agent）」「重算统计」「复制报告」「导出 Markdown」「关闭」 |
| 工具菜单 | 只留：设置、补齐缺失的主题文件夹、检索外部论文库…、状态概况 |
| 设置窗口 | 作用域（根文件夹/主题路径） → **AI 提示词**（单篇总结 + 主题趋势，各带「填入内置默认 / 清空」） → **AI 并发** → **AI 模型与推理强度**（含「测试当前设置」按钮） → 数据（论文池路径、Python 解释器、cbc 通道、脚本目录、公式模式） → 笔记（自动写笔记、长度上限） |

**为什么删掉"主题趋势窗口"（原来是工具菜单里的一项）**：它与横栏视图是同一份内容的两条入口，
而用户明确说主题部分不要放 tools。删窗口时把它的「复制 / 导出 Markdown」搬进了横栏视图
（能力不减，入口只剩一个）。诊断日志里那句 `已打开主题趋势窗口` 从来没出现过 —— 说明它没被用过。

**为什么视图从"横栏下方"挪到"论文列表下方"、为什么只看当前主题（v0.16.0）**：
用户反馈「主题趋势以及数据集统计应该是在当前的主题下，而不是展示所有啊，参考 graph view
这个插件的做法。然后展示也是在最下面而不是最上面，要像 graph view」。

做法是**读出来的**，不是猜的 —— 从本机装的 `zoterostyle@polygon.org.xpi` 里读到
`chrome/content/scripts/zoterostyle.js` 的 `createContainer()`：

```js
const getTreeNode = () => document.querySelector("#item-tree-main") || …;
const container = ztoolkit.UI.createElement(document, "div", { id: "graph", styles: { width:"100%", minHeight:"200px", height: <pref> } });
const resizer = ztoolkit.UI.createElement(document, "div", { styles: { height:"1px", cursor:"ns-resize" } });
container.insertBefore(resizer, frame);      // 顶部拖拽条
mainNode.append(container);                  // 挂在条目树里 = 列表下方
// 拖动时：frame.style.display = "none"     // 先藏内容，避免每帧重排
```

我们照做的部分：挂在论文列表**下方**（`#zotero-items-pane-container` 末尾）、
顶部可拖拽 resizer、拖动时先藏内容、高度存 pref。
唯一不同的是父节点选择：Graph View 挂 `#item-tree-main`，而那个节点是虚拟表格**动态重建**的，
挂上去有被清掉的风险，所以挂它的静态父容器。
丝滑的其余部分（年份柱、统计条）用**纯 CSS transition**（先 0、下一帧设值），不引库、不逐帧跑 JS。
⚠️ Graph View 的丝滑另有一半来自 pixi.js(WebGL) 的力导向图 —— 那是"节点图"这一形态的产物，
统计图表用不上，也没有为此扩需求。

**横栏按钮怎么插进去的**（查 `omni.ja` 里的 `zoteroPane.xhtml` 得到，不是猜的）：

```
<vbox id="zotero-items-pane-container">
  <toolbar id="zotero-toolbar-item-tree">
    <hbox id="zotero-items-toolbar"> …新建条目等… <spacer flex="1"/> <quick-search-textbox/> </hbox>
  </toolbar>
  <hbox id="zotero-items-pane" class="virtualized-table-container" flex="1">…论文列表…</hbox>
  ← 主题趋势视图插在这里（容器末尾 = 论文列表下方）
</vbox>
<!-- 注意：容器的兄弟节点才是 #zotero-items-splitter 与 <item-pane>，
     所以插在容器"内部末尾"不会干扰 Zotero 自己的 splitter 语义
     （那个 splitter 是 resizebefore="closest" = 调它前面的兄弟）。 -->
```

### 0.5.8 偏好键与一次性开关（v0.14.0）

两条硬规则，都是踩坑之后立的：

**1. 残留偏好键由插件自己清，绝不靠"关掉 Zotero 改 prefs.js"。**

`STALE_PREFS` 列的是**已经没有任何代码读**的键（旧同步层、旧批量导入、面板上撤掉的总结文本块、
一次性库迁移、旧启动自检）。清理由 `ZIAN.clearStalePrefs()` 在启动时用 `Zotero.Prefs.clear()` 完成。

为什么不是让安装脚本改 `prefs.js`（`-CleanStalePrefs`，已删）：
它要求 Zotero 完全退出，而 **Zotero 退出时会用内存快照把整个 `prefs.js` 重写一遍**。
2026-09-28 两个安装脚本撞在一起，结果 12 个死键一个都没删掉（`allThemes` / `importTagThemes` /
`selftest` 至今仍出现在配置编辑器里）。插件自己清没有这两个问题。

⚠️ 清单的**准入条件只有一个：源码里搜不到读点**（`pref("<key>"` 为 0 次）。
`decouple_test.js` 第 11 节把这个条件写成断言 —— 把还在用的键当垃圾删掉，比留着它糟得多。

**2. 一次性开关必须先复位、再执行。**

`ZIAN.runOneShot(key, delayMs, label, fn)` 三步：读 pref → **立刻置回 false** → 延时执行。
顺序是刻意的：失败或被关掉最多影响这一次，绝不会每次启动重跑。
教训来自 `onceCreateFolders`（一直是 `true`，每次启动都重扫主题文件夹）与 `onceWriteNotes`
（更早就没人复位）。这三个键**不是**残留键，不进 `STALE_PREFS` —— 在清单里删掉它们
会把用户还没跑成的那一次一起吞掉。

### 0.5.9 部署：安装器必须单实例（v0.14.0）

`install-when-zotero-closes.ps1` 的流程是"等 Zotero 退出 → 构建 → 替换 XPI → 改
`extensions.json` → 拉起 Zotero"，全程几十秒。**同一时刻只能有一个实例在跑**，
否则两个实例会抢 `prefs.js` 与状态文件，并造成"丢失更新"（实测：
`onceCreateFolders` 被一个脚本改成 false、又被另一个脚本用早先读到的副本覆盖回去）。
现在用锁文件 `zian-install.lock`（内容 = 持有者 PID）保证：第二个实例 `exit 8` 拒绝启动；
持有者已消失的陈旧锁自动接管；所有退出分支都释放锁。

### 0.5.10 为什么必须能证明"正在跑的是哪份字节"（v0.15.1）

2026-09-28 花了一整轮排查一个假象：**磁盘上是新版，跑的是旧代码**。
后来定位到两个独立的原因，两个都不是"版本号"能看出来的：

| 现象 | 真正原因 | 判据 | 修法 |
|---|---|---|---|
| 诊断里出现一句磁盘上**任何文件都没有**的日志（`registerInfoRows：注册 3 行`） | Gecko 的**编译脚本缓存**：本地 profile 的 `startupCache\startupCache.8.little` 按 URL 缓存已编译脚本，XPI 换新后仍可能喂旧的给 `loadSubScript` | 干净单进程重启后仍复现；清掉该缓存再装即消失 | 安装脚本在 Zotero 关闭时清 `startupCache`（缓存，自动重建） |
| 横栏按钮**从来没装上** | `bootstrap.js` 里裸写 `ZIANUI.install(...)`，而 `zian-ui.js` 的全局落在 `loadSubScript` 的目标对象 `ctx` 上 → `ReferenceError` | 诊断里没有一条 `ZIANUI` 日志；错误只写进会被 `flushDiag` 覆盖的那份记录 | 走 `ctx`（`ZIAN_UI`）；`zianLog()` 把 bootstrap 记录并进插件 `_diag`；`ui_test.js` 第 7 节做源码级断言 |

由此定下三条**永久规则**：

1. **`startup version=` 不等于"跑的是哪份代码"** —— 它来自 `extensions.json`，安装器改过就会变。
   唯一的凭据是：让插件把自己 rootURI 下的脚本读回来、报出 UTF-8 字节数与哈希，
   再与 XPI 里的真实内容对（`BUILD_TAG` + `ZIAN.codeFingerprint()`；
   读 XPI 必须用 `Zotero.File.getResourceAsync` —— jar 路径里带 `@`，
   同步 `getContents`/`pathToFile` 会 `NS_ERROR_FILE_UNRECOGNIZED_PATH`）。
2. **bootstrap 的日志必须并进插件的 `_diag`**（`zianLog`）。bootstrap 与 zian.js
   写的是同一个文件，而 `flushDiag` 只写自己的 `_diag` —— 直接用 `zianWriteDiag`
   写的内容会被之后任意一次 flush 整段抹掉。这正是那次错误"看不见"的原因。
3. **界面装配的第一行就要留痕**（`ZIANUI.install 进入`），并且**不要用
   `typeof X !== "undefined"` 判存在**：对未声明标识符 `typeof` 不抛错、永远是 `"undefined"`，
   会把整个安装静默跳过。同理，界面自检要报**真实尺寸**（0×0 = 用户看不到）。

实机核对工具：`zian-verify-live.py`（21 项，覆盖"装的是什么/跑的是什么/界面装上没有/
残留偏好键清掉没有"，不需要 Zotero 开着，也不信插件自己的说法）。

### 0.5.11 推送清单（intake）：WorkBuddy 调研结果 → Zotero（v0.23.7）

**背景**：ZIAN 后端废弃后，WorkBuddy（`E:\DRZIAN` 工作区）的文献调研结果不能再经
FastAPI/`arxiv.db` 落库。规范是那份决策文档：
`E:\DRZIAN\docs\zian-push-migration\DECISION_推送改投Zotero_2026-09-29.md`（D1~D4 + §4 协议）。

| 环节 | 谁做 | 做什么 |
|---|---|---|
| 预检 | WorkBuddy | 探 Zotero 进程；只读自有库列主题与篇数；按 `arxiv_id` / 归一化标题查重 |
| 投递 | WorkBuddy | 写 `<数据目录>\zian\zian-intake.json`（临时文件 + 原子替换） |
| 消费 | **本插件** `chrome/content/zian-intake.js` | 启动后 8 秒首扫，之后每 60 秒比对 mtime；有变化就处理 |
| 落库 | 本插件 | 三级查重 → 取元数据（池只读，缺则 arXiv 直查）→ 建 `preprint` 条目 → 按主题建集合链并挂条目 → 写自有库题录 → 登记主题行 |
| 回执 | 本插件 | 写同目录 `zian-intake-result.json`（`request_ts` 回填 + 逐条 ok/skipped/failed） |
| 总结与报告 | **用户手动** | 横栏「AI 总结」/「生成/重写调研报告（agent）」—— 与推送链路**解耦** |

四条硬约束（改这个通道前先读一遍）：

1. **论文池只读**：只用 `zian.query()`（只读连接）与 `runArxivOnce("search")`。
   **绝不**走 `importExternal()` —— 那条路会让 Python 写 `arxiv.db`。
2. **不产生 AI 内容**：清单不带 `summary`，intake 也不写 `analysis_md`（主题行只登记
   主题名 + 篇数 + `source=intake`）。八点总结与调研报告一律由用户按键触发。
3. **幂等**：轮询会反复看到同一份清单，WorkBuddy 也可能重推。三级查重
   （自有库 `arxiv_id` → 自有库归一化标题 → Zotero 条目 `extra` 里的 `ZIAN:<id>` 标记）
   命中即 `skipped`；已经处理过的 `request_ts` 会被短路（记在自有库 meta `intake_last_ts`，
   菜单入口与 `runNow()` 会 force 重跑）。
4. **「已在库」也要补挂集合**：论文很可能早就在库里、只是这次归到了另一个主题 ——
   那就只补挂目标集合，**不重复建条目**（用户明确要的能力："直接在已有的文件夹下
   进行对应的文献写入"）。

有意**不做**的事：**不下载 PDF**（`pdf_url` 只落库；PDF 由用户点「AI 总结」时按既有链路
`ensurePdfAndText` 下载并挂到条目下）。理由：推送要几十篇一次跑完，下载会引入
arXiv 限流与大量磁盘写入。

偏好键：`extensions.zian.intakePath`（默认 `D:\zotero_data\zian\zian-intake.json`，
留空则用 `<数据目录>/zian/zian-intake.json`）。手动入口：工具菜单
「ZIAN：处理推送清单（WorkBuddy 推送）」。

**真机排查入口**：插件启动时会往诊断写一行通道状态 ——
```text
[intake] 通道状态：清单 D:\zotero_data\zian\zian-intake.json｜存在=是（mtime=…）｜
         所在目录存在=是｜上次处理的 request_ts=…
```

"推送了但没反应"最常见的两个原因（清单路径写错 / 目录还没建）在这一行里直接可见 ——
这比让人去猜"是不是没装插件"划算得多。

**与 WorkBuddy 侧查重口径的两点对齐**（复核对方 `zian_common.py` 时发现并处理）：

1. **arXiv id 剥 `vN`**：对方 `norm_arxiv()` 会剥版本后缀，插件原来按原样比对 ——
   清单写 `2401.00001v2`、自有库存 `2401.00001` 时第一级查重就漏，只能靠标题兜底，
   标题再被改写过就会**重复建条目**；而且身份标记 `ZIAN:<id>` 是精确匹配，
   带 `vN` 的标记与既有条目对不上，下次推送又会建一遍。现在消费端统一走 `normArxivId()`
   （建索引与写库都按剥掉后缀的形态；池里实测 1054 行也都不带 `vN`）。
2. **标题归一化有一处已知差异**：插件的 `zian.normTitle()` 在归一化后**截断到 80 字符**，
   对方的 `norm_title()` 不截断。影响仅限于"超长标题"上对方的**预测**与插件的**判定**可能不一致 ——
   **插件是权威判定**，且方向偏保守（对方预判"待新增"、插件判 skipped，不会造成重复）。
   有意不去改成一致：`normTitle` 还被插件内部多处查重（Zotero 条目侧）共用，
   改它等于改动既有行为。

离线测试 `intake_test.js`（117 项）：三级查重、幂等、集合链、主题行只登记不写报告、
元数据补齐链路（清单 → 池 → arXiv → 都没有就判失败且不建条目）、回执内容、原子写、
轮询注册与 mtime 判定、**挂集合的事务/回读确认**（见下面 §0.5.12 的事故）。
**桩件保真性有专门断言**：假 store 对未知字段必须抛（与 `zian-store.js` 一致）、
假集合的 `addItem` 不在事务里必须**失败且不记成员**（与 `xpcom/data/collection.js` 一致）——
这个仓库吃过两次"桩件比真实现宽松导致假绿"的亏。

### 0.5.12 挂集合那个静默失败（v0.23.8 的事故与教训）

**现象**（用户报）：WorkBuddy 侧第一次真实推送，回执 `ok: true`、`created: 10`，主题文件夹
也建出来了，但**用户在 Zotero 里什么也看不到**。直读 `zotero.sqlite` 的结果：
10 个 `preprint` 条目都在、`collections` 里 `ZIAN-Papers/大模型架构/DeepSeek` 也在、
而 **`collectionItems` 里一行都没有** —— 条目建出来了但没归档。

**根因**（`F:\Zotero\app\omni.ja` 的 `xpcom/data/collection.js`）：

```js
Zotero.Collection.prototype.addItem = function (itemID, options) { return this.addItems([itemID], options); };
Zotero.Collection.prototype.addItems = async function (itemIDs, options = {}) {
  ...
  Zotero.DB.requireTransaction();     // ← 不在事务里就失败
  let item = this.ChildObjects.get(itemID);
  item.addToCollection(this.id);
  await item.save(options);
};
```

`addItems` 是 **async**：没有事务时它**以「被拒绝的 Promise」失败，不是同步抛错**。
当时的代码是 `col.addItem(id); await col.saveTx();`（照抄 zian.js 里的老写法，**没 await `addItem`**）
⇒ 那个 rejection 被静默吞掉 ⇒ 回执与日志全都显示成功。
**同一个老写法在 `zian.js` 的 `mirrorPapersToZotero()` 里也有**（已一并修掉）。

**修法（三条一起做，缺一不可）**：

1. 放进 `Zotero.DB.executeTransaction(async () => { await col.addItem(id); })` —— 满足 `requireTransaction()`；
2. **await** 它 —— 让失败变成我能捕获的异常；
3. 挂完**直读 DB 回读确认**（`SELECT 1 FROM collectionItems WHERE collectionID=? AND itemID=?`），
   没进去就退回 item 侧 API（`item.addToCollection()` + `saveTx()`，自带事务），
   两条都失败才抛错 —— 错误会进回执的 `reason`，**不再有静默成功**。

**教训（写进规矩）**：

- **凡是"写数据"的 Zotero API，先查它在源码里是不是 async、要不要事务，再决定怎么 await**；
  拿不准就用"写完回读一次"兜底。这个项目已经因为"以为写成功了"栽过三次
  （`Fulltext.getItemContent` 不存在、cbcModel 空串被折、这次的挂集合）。
- **桩件必须照真实现语义**：测试里那个假集合原来把 `addItem` 写成同步成功，所以永远测不出来。
  现在桩件不在事务里调 `addItem` 会失败、且不记成员 —— 与真机同款，旧代码会在测试里就红。


**依赖的 API 都有本机凭据**（照 `apiSelfCheck` 的规矩：桩件只能实现核对过真实存在的 API）。
在装的 Zotero 10.0.3（`F:\Zotero\omni.ja` 与 `F:\Zotero\app\omni.ja`）里逐个找到调用点：

| 依赖 | 凭据（本机自带代码里的调用点） |
|---|---|
| `Zotero.Items.getByLibraryAndKey(libID, key)` | `chrome/content/zotero/.../relatedBox.js:238`、`noteEditor.js:283` 等 |
| `item.setCreators([{creatorType, name}])` | `xpcom/data/item.js:5769`、`renameFiles.mjs:264` |
| `collection.addItem(id)` + `saveTx()` | `zoteroPane.js:1462`（`ref.addItem(itemID)`）；插件自身的 `mirrorPapersToZotero` 已用此路建过 1000+ 条目 |
| `IOUtils.move(` / `IOUtils.stat(` / `IOUtils.remove(` / `IOUtils.makeDirectory(` | `modules/DownloadCore.sys.mjs:727`、`modules/osfile.mjs:139`、`chrome/content/scaffold/translators.js:36` 等 |
| `(await IOUtils.stat(p)).lastModified` 的返回形状 | `scaffold/translators.js`（`fmtime = (await IOUtils.stat(entry.path)).lastModified`）、`crashes.js` 同款用法 |
| `preprint` 条目类型 | `lib/zoteroTypeSchemaData.js`（类型表里有 `preprint`） |

### 0.5.13 "AI 总结只读了摘要"——其实是笔记没跟着总结更新（v0.23.9）

**现象**（用户报，2026-10-02）：重做过 AI 总结的论文，Zotero 笔记里的总结写着
"原文称其为 human-centered memory management 框架，但**摘要**未给出内部模块、记忆表示、
读写流程或算法伪代码"—— 看起来就是模型只对着摘要写。他据此问"原理上应该是对 PDF 内容总结啊"。

**查证（直读两个库，不靠猜）**：库里那篇的总结是 8973 字符、`meta.source=downloaded`（PDF 全文），
含子模背包、antimatroid、regret 界等摘要里根本没有的公式，模型甚至自己写出
"素材在表 1 与复杂度段落处被截断"（那是 60000 字符上限）；**笔记里是另一份 2340 字符的旧文本**。
全库比对：被插件重做过全文总结的 54 篇，笔记 **54/54 全是旧的**；其中 29 篇正文带"摘要未给出"口吻。

**根因（两条，各自独立）**：

1. **笔记只在"面板渲染"时才写**（`paint()` → `syncNote`）。批量/重做总结后库里已是新内容，
   笔记却要等用户在 Zotero 里点开**那篇论文**才更新；而用户看的多半是**笔记**本身
   （点笔记不触发面板渲染）⇒ 看到的一直是旧文本。批量跑完只清了面板缓存，没人刷新笔记。
2. **来源标注只认 `full_text` 前缀**（面板 `renderStats` 与笔记 `buildNoteHTML` 各写了一遍），
   而插件自己下载 PDF 那条路打的标签是 `downloaded`、缓存那条是 `full_text_cache`
   ⇒ "对着全文写的"总结被标成"基于标题+摘要抽取"，进一步坐实了误判。
   （用户那条笔记是 2026-09-28 10:22–11:14 之间写的旧快照 —— 那 52 分钟里"表格版面"
   已引入而 `via` 还没包成"已从论文池导入（…）"，这个时间窗能唯一确定笔记的写入时刻。）

**修法**：① 判据收敛成 `ZIAN.isFullTextSource()` 一处，三种全文标签都认；
② 新增 `ZIAN.refreshNote(item)`，`batchSummarize` 逐篇回调 `onItemDone` → UI 层在成功时调用它
（先失效面板渲染缓存，否则下次点开又会把旧 data 写回去）。

**教训（写进规矩）**：**"库里更新了"不等于"用户看到的更新了"。**
凡是"AI 产出落库"的功能，都要问一句"用户是在哪里看这个结果的"，然后让那条路同步刷新；
否则数据是对的、用户看到的是旧的，而这种错位会被归因成"模型不行"。
另外：同一份判断逻辑写在两个地方（这里的好处是"面板和笔记看起来一致"），
一旦判据不完整就会**同时错两处**，所以判据要收敛成一个函数。

## 1. 三个决定性事实（实测，不是推测）

| # | 事实 | 凭据 | 对方案的影响 |
|---|---|---|---|
| F1 | **Zotero 没有自定义字段能力** | `customFields` / `customItemTypes` / `customBaseFieldMappings` / `customItemTypeFields` 四张表**行数全为 0**；`preprint` 仅 21 个固定字段；全库 123 个字段名固定 | 扩展字段（`general_phenomena`、`method_solutions_json`…）**在 Zotero 里没有合法位置**，必须留在 ZIAN |
| F2 | **ZIAN 后端已有完整读写接口** | `/openapi.json`：92 个端点，66 个写；`PaperUpdate` schema 接受 **23 个字段**，含 title/authors/abstract/theme/summary/keywords/core_question/general_phenomena/method_solutions_json/manual_* /extraction_* /global_sync_* | 不需要直连数据库；一个 `PUT /api/v1/papers/{id}` 就能覆盖所有同步需求 |
| F3 | **ZIAN 已经为「同步 + 人工修正」设计过** | `global_sync_status` / `global_sync_error` / `global_synced_at` / `manual_phenomena` / `manual_solutions` 字段存在但**全空**（从未使用） | 语义留白已被预留，不必新增表 |

补充实测：ZIAN 的「多主题」用 **`|`** 分隔（`多模态遗忘|LLM遗忘·梯度与偏好优化`，实证 1 篇）。
结构化抽取表已存在且**已有数据**：`general_phenomena` 448 行、`problem_solutions` 351 行、
`theme_analysis` 14 行。→ **用户要的结构化字段不需要改 ZIAN 表结构。**

## 2. 用户的两个关键决策（本轮确认）

- **ZIAN 退化为「数据源 + 仅前端可视化」**，不再做后端数据处理 → 编辑入口唯一化到 Zotero
- **ZIAN 表结构暂不调整** → 扩展字段沿用现有列
- **「存储库样式」指 Zotero 侧**，不是 ZIAN 侧（用户澄清）
- **ZIAN 库只增改、绝不删**：主题被移除时从 `theme` 字段里移除那个主题，
  **论文行永远不动**。没有任何代码路径可以删除 ZIAN 的论文。
- **写入方式：直连数据库（方案 B）**，因为后端不再写这个库 → 没有并发写者 → 直连安全，
  且少一个故障点（不依赖后端进程存活）。**代价**：插件需自己懂 ZIAN 表结构。

## 2.1 方案 B 的安全设计（对应已实测的风险）

| 风险 | 实测凭据 | 对策 |
|---|---|---|
| **WAL 双写**：后端与插件同时写会损坏库 | `journal_mode = wal`，`-wal` 里有 5037 KB 未落盘改动 | 每次写入前探测后端端口，活着就**拒绝并记录**，绝不"尽力而为" |
| **误删源数据** | ZIAN 是 789.9 MB 权威源 | SQL 白名单：只允许 `INSERT`/`UPDATE`，`DELETE`/`DROP`/`ALTER`/`TRUNCATE`/`REPLACE` 全部拒绝；含多语句绕过也拦 |
| **写坏了没法回退** | 库是单文件 | 本会话首次写入前自动备份主库 + `-wal` + `-shm`，备份后校验大小 |
| **误改** | 一次批量写可能改几百条 | 必须先 `previewThemeSync()` 预览（只算不写），列出新旧值，确认后才 apply |
| **只读锁被绕过** | `PRAGMA query_only` 是**软锁**（只拦 SQL 层）；`mode=ro` 才是硬锁 | 日常读连接保持 `query_only=1`；写入用独立的 `_writeConn`，**用完即关**，读路径永远没有写能力 |

**默认关闭**：`extensions.zian.writeEnabled = false`。写权威源数据必须用户显式打开。

## 3. 简化后的架构

### 3.1 角色分工

| 层 | 承担者 | 职责 |
|---|---|---|
| 工作台（唯一编辑入口） | **Zotero** | 整理、阅读、引用、拖拽换主题、编辑字段与笔记 |
| 数据仓库（唯一权威存储） | **ZIAN 库** | 35 列论文数据、结构化抽取、主题分析 |
| 写入通道 | **ZIAN 后端 HTTP API** | 所有写入都经它，插件与 agent 共用 |
| AI 生产 | **WorkBuddy agent** | 单篇总结、主题趋势分析（写成 skill） |
| 胶水 | **Zotero 插件** | 事件捕获、API 调用、右侧面板展示与编辑 |

### 3.2 数据流

```
                    ┌──────────────── ZIAN 库（权威存储，只由后端写）────────────────┐
                    │  papers(35列) · general_phenomena · problem_solutions · theme_analysis │
                    └───────────────▲───────────────────────────┬──────────────────┘
                                    │ 写（HTTP）                 │ 读（HTTP）
                    ┌───────────────┴───────────┐               │
                    │  ZIAN 后端 :8765 （92端点） │◄──────────────┤
                    └───────────────▲───────────┘               │
                        ┌───────────┴──────────┐                │
                        │ WorkBuddy agent      │                │
                        │ 总结/主题分析 → 写入  │                │
                        └──────────────────────┘                │
                                                                ▼
                                          ┌──────────────────────────────┐
                                          │ Zotero 插件                   │
                                          │ · 展示（右侧面板）             │
                                          │ · 编辑（字段/笔记）            │
                                          │ · 捕获事件（拖拽/改名/删除）    │
                                          └──────────────┬───────────────┘
                                                         │ 写（HTTP）
                                                         ▼
                                                    ZIAN 后端
```

### 3.3 为什么这样更简单（回答用户的问题）

用户的判断是对的。简化来自三点：

1. **单写者**：所有写入都经后端（插件和 agent 都走 HTTP）→ 不再有"Zotero 直连 SQLite 与后端并发写"
   的损坏风险，也不用关心建表、索引、事务。
2. **单向为主**：Zotero 是唯一编辑入口 → 不需要双向冲突解决。只有一个例外：**agent 通过后端写
   总结/分析**，Zotero 侧需要"拉取更新"（轮询，非推送）。
3. **一个端点通吃**：`PUT /api/v1/papers/{paper_id}` 接受 23 个字段 → 插件不需要为每种字段写一条
   同步路径，统一走一个更新调用。

**代价（必须承认）**：实时同步的上限是"Zotero → ZIAN 可即时，ZIAN → Zotero 需轮询"。
因为 Zotero 插件无法被外部进程推送通知。

### 3.4 主题同步的语义（用户已澄清，需固化为规则）

> 用户原话：「zotero 删论文时，zian 数据库不会变，因为在 zotero 删论文表示删了该论文的对应主题，
> 但论文仍然存在于数据库中。zotero 中展示的都是已经分配了主题的论文。」

由此确定**规则 R1–R4**：

- **R1（文件夹是主题的权威）**：Zotero 的文件夹归属是主题的**唯一真相**；ZIAN 的 `theme` 字段
  是**派生值**，由"这篇论文在哪些文件夹里"计算得出。
- **R2（多主题）**：论文在多个文件夹 → 多主题，按 ZIAN 现有格式用 `|` 连接写回。
  公式：`theme = folders.map(路径转主题).sort().join("|")`，路径转主题即 `A/B/C` → `A·B·C`（分隔符可配）。
- **R3（删除 = 移除主题，不删论文）**：在 Zotero 里删除条目 → 只从 ZIAN 的 `theme` 里**移除**该主题；
  **绝不删除 ZIAN 的论文行**。理由：论文是爬取来的源数据，用户删一个工作台条目不该让源库丢数据。
  若要真删，另设显式操作。
- **R4（新建文件夹 = 新主题）**：在 `ZIAN-Papers` 下新建文件夹 → 同步调用
  `POST /api/v1/themes` 建主题（请求体 `ThemeCreate{name, description?, keywords?}`）。

### 3.5 技术难点与对策

| 难点 | 对策 |
|---|---|
| **删除条目时拿不到它的 arXiv ID**（Notifier 删除事件触发时条目已消失） | 插件维护"最近选中条目"缓存；删除事件到达时用缓存反查。同时以 `extra` 里的 `ZIAN:<id>` 标记兜底 |
| **同步回声**（插件写 ZIAN → 轮询读回 → 再写 Zotero → 又触发事件） | 每次写入记录 `(paperID, field, value, ts)` 指纹；轮询回读到相同值即跳过 |
| **笔记是 HTML，ZIAN 的 summary 是纯文本/Markdown** | 约定 ZIAN 的 `summary` 为权威；Zotero 笔记里带机器可读锚点（id 与内容哈希），只有哈希变化才回写，回写时做 HTML→Markdown 转换 |
| **结构化字段（模型/现象/方法/数据集）在 Zotero 里没地方放** | 展示层用自定义面板只读呈现（从 ZIAN 拉）；写入层走 `PUT /api/v1/papers/{id}` 的 `general_phenomena` / `method_solutions_json` |
| **ZIAN 后端可能没启动** | 面板显示后端连通状态；写操作失败进本地队列，后端恢复后重放。**不做直连数据库兜底**（避开并发写风险） |

## 4. 分期计划

| 阶段 | 内容 | 状态 |
|---|---|---|
| **Phase 1** | **主题同步**：拖拽换文件夹 / 新建文件夹 / 条目进回收站 → 写回 ZIAN `theme`；三道安全闸门 | **✅ 代码完成（v0.7.0，离线测试 30 项全过，待真机验证）** |
| **Phase 2（一部分）** | **面板展示 ZIAN 扩展字段**（AI 总结 / 主题 / 抽取状态 / 普遍现象 / 方法方案）+ **三个字段可编辑并写回** | **✅ 已完成（v0.10.2，edit_test.js 全过）** |
| Phase 2（剩余） | 其余 ZIAN 字段（`general_phenomena` / `method_solutions_json` 等 AI 原值）的独立编辑入口 | 不做，且有理由：这两列是"AI 原值"，人工修订走 `manual_*` 覆盖层（面板与 Info 栏都已提供）。直接编辑 AI 原值会让"这条是 AI 产出的还是人改的"无法区分 |
| **Phase 3** | **AI 总结的生产端**：八点结构总结 + 结构化抽取 → 写库 → 插件渲染成笔记 | **✅ 已完成**（v0.16 起生产端**在插件里**：`zian-agent.js` 的 `summarizePaper`，走用户的 cbc；原付费脚本 `zian-summarize.py` 2026-09-28 已删） |
| **Phase 4** | **主题趋势分析**：调研报告 + 主题级结构化统计在趋势视图展示 | **✅ 生产端 + 展示端都完成**（报告 = `generateThemeReport`；统计 = `themeStats` 本地聚合；原 `zian-theme-analysis.py` 已删） |
| **Phase 5** | **结构化统计**（模型/方法/指标/数据集）：面板 + 笔记 + 主题视图页签 | **✅ 已完成**（本地聚合，0 次模型调用；原 `zian-theme-stats.py` 已删） |
| **Phase 6** | **外部论文库检索入库**：本地优先检索 + arXiv 兜底 + 导入 ZIAN + 镜像到 Zotero | **✅ 已完成（`zian-arxiv.py` + `search.xhtml`，端到端验证过）** |

### 内容生产端（Phase 3/4/5 的"上游"）

⚠️ **2026-09-28 变更（用户："插件的那 5 个脚本如果没有用就删掉"）**：
下面这张表是**历史记录**了。`zian-summarize.py` / `zian-theme-stats.py` /
`zian-theme-analysis.py` / `zian-extract-backfill.py` / `zian-fill-missing.py`
**已从仓库删除** —— 它们都直接调后端 DeepSeek API（**付费**），而插件一条都不再调用。
现在生产端全在插件里，且**不产生付费调用**：

| 原来的脚本（已删） | 现在谁做 | 数据落点 |
|---|---|---|
| `zian-summarize.py` | `chrome/content/zian-agent.js` · `summarizePaper`（走用户的 cbc） | 插件自有库 `zian_papers.summary` + `extraction_data` |
| `zian-theme-stats.py` | `chrome/content/zian-agent.js` · `themeStats`（**纯本地聚合，0 次模型调用**） | 插件自有库 `zian_themes.stats`（文本）＋ 视图里的图表（实时算） |
| `zian-theme-analysis.py` | `chrome/content/zian-agent.js` · `generateThemeReport`（走用户的 cbc） | 插件自有库 `zian_themes.analysis` |
| `zian-arxiv.py` | 保留（检索/导入，不涉及 LLM） | 见 Phase 6 |

即：**LLM 相关的三个脚本全部退场**，插件里的按钮（「AI 总结」/「生成调研报告」）是唯一入口；
统计与年份趋势永远是本地算的。历史脚本的参数细节（`max_tokens` 陷阱等）见下一节，
它们仍然是"为什么现在这么写"的依据。

### 推理模型的 max_tokens 是个真陷阱（实测教训）

`deepseek-v4-flash` 是**推理模型**：`max_tokens` 预算先被思考过程占用，留给正文的才够写多长。

实测数据（同一个主题、同一份素材，只改 max_tokens）：

| max_tokens | 输出 | 结果 |
|---|---|---|
| 8192 | 15227 字符 | ✗ 那 15227 字符**全是思考过程**（预算耗尽在思考阶段） |
| 16384 | 5129 字符 | ✓ 完整报告 |
| 32768 | 5499 字符 | ✓ 完整报告 |

后果（都是事后才发现的，库里真的留下了坏数据）：
- `zian-summarize.py` 用 8192 时，**5 篇 summary 被截断**：有的后三节全空
  （各节长度 `[296,840,800,2174,549,0,0,0]`），有的断在公式中间
  （`{\mathrm{GRPO}}(\theta)=\frac{1}{\sum_{i=1}^N|\tau_i|}\sum_{`）。
  更糟的是这些**能通过"八点至少 4 节非空"的旧校验**（前几节是完整的）。
- `zian-theme-analysis.py` 同样中招：正文写到第 3/4 节就断。

所以两处都把默认 `max_tokens` 提到 **16384**，并且校验加了两条**专门针对截断**的判断：
末两节不能为空、末尾必须像完整句子（断在公式/半句上要拦住）。

**校验的度**：只守"长度下限 / 不是思考过程泄漏 / 确实写完了"三件事。
不要强制五个小节标题齐全——模型偶尔把 `## 一、主题概览` 写成 `## 一. 主题概览`，
过严的标题匹配会把合格报告误杀（实测误杀过 3 次），而内容是否覆盖那些方面用户一眼能看出来。

**两点说明（诚实记录现状）**：

1. **`extraction_data` / `theme_stats` / `theme_analysis.paper_count` 都是脚本新增的**，
   不是 ZIAN 原字段。用户的约束是"表结构暂不调整"，所以没有把"数据集/实验模型/对比方法/
   评估指标"塞进 `general_phenomena` / `method_solutions_json`（那会污染既有语义）。
   新增列 + 一张表是破坏性最小的做法；脚本用 `ALTER TABLE ... ADD COLUMN`（幂等），
   `CREATE TABLE IF NOT EXISTS`，**从不删列/删表**。
2. **内容生产是渐进的**：先给该主题的论文做「AI 总结」（插件按钮，走 cbc），才有该主题的
   八点总结与结构化抽取；主题视图里的年份趋势与四类统计由这些抽取结果**实时聚合**
   （本地算，0 次模型调用）。1054 篇有主题论文里，八点总结与结构化抽取的覆盖率随时间增长。

### 面板上"结构化统计"的四类从哪来

`paper_extractor.METADATA_TYPES = (experimental_model, baseline_method, evaluation_metric, dataset)`
—— 与插件里的 `STAT_KINDS` 一一对应。这是**跨脚本的隐式契约**：改动一方必须同时改另一方，
`edit_test.js` 里有用例锁定四类标签与解析行为。

### Phase 2 已实现：可编辑字段的取舍

面板上可编辑的字段写在 `EDIT_FIELDS`（key = Zotero 侧字段名，col = ZIAN 真实列名）：

| 面板标签 | ZIAN 列 | 说明 |
|---|---|---|
| 核心问题 | `core_question` | AI 抽取，人工可改 |
| 普遍现象 | `manual_phenomena` | **人工修订列**，展示时优先于 `general_phenomena` |
| 方法 / 方案 | `manual_solutions` | **人工修订列**，展示时优先于 `method_solutions_json` |

三条关键取舍：

1. **为什么只做这三个**：`manual_*` 是"人工覆盖 AI"的语义层，本来就是给人改的；
   `core_question` 是短文本，改起来没有歧义。而 `method_solutions_json` 是 JSON 原文，
   **不提供直接编辑**（太容易写坏），只在编辑时把 AI 值用 `parseMethodSolutions`
   解析成可读列表放在输入框下方当参考，要改就用人工列写纯文本覆盖。
2. **必须提供"清空"入口**：人工列一旦写进去，原先没有任何入口能改回空值
   （面板读值用的是 `manual || ai`，空的人工值会继续显示 AI 值，看起来像"没生效"）。
   所以人工列有值时提供「还原为 AI 值」，语义就是 `manual_* = ''`。
3. **写回与主题同步走同一条路**：outbox → Python 执行器。原因见 §2 与 §7.x——
   Gecko 的 `mozIStorage` 无法在 `papers` 表上 prepare 写语句（连
   `UPDATE papers SET theme = theme` 都失败），这是实测结论，不是设计偏好。
   因此同样受三道闸门保护，且只允许 `UPDATE`，**绝不 DELETE**。

面板上的按钮已全部移除（「刷新 / 写入·更新笔记 / 同步主题到 ZIAN」三个都是重复自动行为，
删掉不损失能力）。自动行为与保留的状态提示：

| 原来的按钮 | 现在的自动机制 |
|---|---|
| 刷新 | 每次打开论文都走 `onAsyncRender` 重新取数（缓存 TTL 30s） |
| 写入／更新笔记 | `autoNote=true`（默认）时 `paint()` 每次都自动写；内容相同返回 `unchanged` 不做无谓 `saveTx` |
| 总结落库后刷新笔记 | `batchSummarize` 每篇跑完回调 `onItemDone` → `ZIANUI.runBatch` 调 `ZIAN.refreshNote(item)`（只对成功的）；见 §0.5.13 |
| 同步主题到 ZIAN | `autoSyncTheme=true`（默认）时拖动后 900ms 自动写 |

需要全量核对的入口保留在**工具菜单**：「同步主题到 ZIAN（先预览）」。
闸门挡住自动同步时，面板底部会显示「待同步：N 篇论文」——**这条提示必须保留**，
否则用户完全不知道自己的拖动没有落库。

### Phase 1 已实现的行为

| 触发 | 行为 |
|---|---|
| 把论文拖进/拖出 `ZIAN-Papers` 下的文件夹 | 收到 `collection-item` 的 `add`/`remove` 事件（条目**还活着**，能读到 ZIAN id）→ 标记为待同步 |
| 在 `ZIAN-Papers` 下新建/改名/删除文件夹 | 收到 `collection` 事件 → 标记主题定义变化 |
| 条目进回收站 | 收到 `item` 的 `trash` 事件（条目仍存在）→ 记下 ZIAN id，主题将从 ZIAN 移除、论文保留 |
| 点「同步主题到 ZIAN」（工具菜单，先预览） | 扫描 → 预览新旧值 → 确认 → 只执行 `UPDATE papers SET theme = ...` |

**关键源码依据**（决定为什么用 `collection-item` 而不是 `item` 的 delete）：
`dataObject.js` `_finalizeErase` 在**事务提交、对象卸载之后**才 `Notifier.queue('delete',...)`，
事件到手时条目已消失、读不到 `extra`；而 `item.js` L2084 / L2340 的
`Notifier.queue('add'|'remove', 'collection-item', collectionID + '-' + itemID, ...)`
是在条目还活着的时候发出的。

## 5. 实测凭据索引

| 结论 | 怎么测出来的 |
|---|---|
| Zotero 无自定义字段 | `customFields`/`customItemTypes`/`customBaseFieldMappings`/`customItemTypeFields` 四表 `COUNT(*)` 均为 0；`itemTypes` 40 种、`fields` 123 个 |
| preprint 字段 | `itemTypeFields` 查 `itemTypeID=31` → 21 个字段 |
| 后端接口 | `GET http://127.0.0.1:8765/openapi.json` → 92 端点，`PaperUpdate` 23 属性 |
| 多主题格式 | `SELECT DISTINCT theme FROM papers` → 26 个取值，其中 1 个含 `\|` |
| 结构化表已有数据 | `general_phenomena` 448 / `problem_solutions` 351 / `theme_analysis` 14 行 |
| Zotero 库现状 | 7847 items，其中插件导入 1033（`ZIAN-IMPORT:1790482564575`） |

## 6. 明确不做的事（防止范围蔓延）

- 不改 ZIAN 的表结构（用户明确要求）
- 不直连 ZIAN 的 SQLite 做写入（并发风险）
- 不让 Zotero 成为数据的权威存储（它装不下扩展字段）
- 不做真正的双向实时推送（Zotero 侧无推送通道）

## 7. 生态调研结论（2026-09，可复用/必须自写）

调研覆盖 Zotero 生态 325 个插件 + Zotero 官方源码与文档。以下为与本项目直接相关的结论。

### 7.1 可以直接复用（不要重造）

| 能力 | 现成方案 | 备注 |
|---|---|---|
| **笔记里的数学公式** | **Zotero 原生 KaTeX** | 官方自 2022 起支持；`zotero/note-editor` 依赖 `@benrbray/prosemirror-math` + `katex`。输出 `span.math` / `pre.math` 即可 |
| **条目信息栏可编辑字段** | `Zotero.ItemPaneManager.registerInfoRow({ editable: true, onGetData, onSetData })` | **官方 API，正是 Phase 2 需要的**。在 Info 区块里看起来就是原生字段 |
| **条目列表自定义列** | `Zotero.ItemTreeManager.registerColumn` | 可用于展示 ZIAN 字段 |
| **事件监听** | `Zotero.Notifier.registerObserver` | 类型表含 `collection-item`、`relation`；事件含 `add/modify/remove/move/delete/trash` |
| **按标识符批量入库** | Zotero 内置 Add Item by Identifier | 支持 ISBN/DOI/PMID/arXiv ID/Bibcode，可空格/逗号分隔批量 |
| **自定义字段（受限）** | `extra` 字段的 key-value 行 | 官方唯一支持路径；用 `zotero-plugin-toolkit` 的 `ExtraFieldTool` 解析 |
| **引用/关系图可视化** | `leike0813/zotero-agents`（含主题图，AGPL）、`yimmy23/zotero-refs`（OpenAlex 边） | 可借鉴，但"聚合到主题节点"无先例 |

### 7.2 必须自写（无先例或架构限制）

| 需求 | 为什么必须自写 |
|---|---|
| **主题层级持久化为集合树** | 现有插件最多做到"平级兄弟集合"（XT Classifier）或"手工层级标签"（zotero-style nested tags）。**没有任何插件把 LLM 主题归属与持久化层级打通** |
| **主题趋势分析（随时间演化）** | 零插件。现有的时间序列插件统计的是阅读行为，不是主题趋势 |
| **外部库关键词/布尔检索** | **架构限制**：Zotero 的 search translator 只能被内置的"按标识符添加"调用，无法在插件里复用于关键词检索。只能直连 arXiv / PubMed / Crossref / OpenAlex API |
| **Crossref / Semantic Scholar / OpenAlex 检索** | 没有对应 translator，也没有插件 |

### 7.3 踩过的坑（写笔记时必须遵守）

| 坑 | 后果 | 我们的处理 |
|---|---|---|
| **条目 key 用了非法字符**（`0` / `1` / `O` / `I`） | 条目**读得到、主题也同步得动**，但一写子笔记就报 `key is not valid`。堆栈落在 Zotero 的 `checkKey` → `DataObject._setParentKey` → `Item._setParentID` | ✅ 已修：key 必须只用 `23456789ABCDEFGHIJKLMNPQRSTUVWXYZ`（32 字符）。**绝不能用 `uuid4().hex[:8]`**——十六进制含 `0`/`1`，实测 66% 命中非法 |
| 笔记缺 `div[data-schema-version]` | 未来版本 Zotero 会把笔记**当只读打开** | ✅ 已修：所有笔记包在 `<div data-schema-version="9">` 里 |
| **公式内容被 HTML 实体转义**（`>` → `&gt;`） | KaTeX **静默失败**（不报错、不渲染） | ✅ 已修：`renderMath` 在生成 math 节点前 `unescapeHTML`（`&amp;` 最后还原，避免二次还原） |
| 数学渲染末尾又转义一次 | 我们自己生成的 `<sup>` 变成 `&lt;sup&gt;` | ✅ 已修：新增 `escapeMathHTML()`，只转义文字、保留生成的标签（白名单覆盖 `mdToHTML` 的全部输出标签） |
| Markdown 解析破坏公式（`_`/`*` 变 `<em>`） | 公式被撕裂 | 已有：`renderMath` 先把公式替换成占位符、处理完文本再还原 |
| 块级公式 `pre.math` 渲染有争议 | 有开发者实测报告称应降级为 `\displaystyle` 的 `span.math` | ⚠️ **未定论，需真机实测**（见下） |

> **外部改库后必须自检 key 合法性。** 任何绕过 Zotero API 直接 INSERT 条目的脚本
> （历史上是 `zian-fill-missing.py`，该脚本已于 2026-09-28 删除）都要用 `zian-fix-keys.py` 复核一遍：
> 非法 key 不会当场报错，只会在**之后写笔记时**才暴露，且症状很容易被误判成
> 「同步坏了」。排查时先看 `zian-diag.json` 里有没有 `key is not valid`。


### 7.4 需要真机实测才能定论的一点

官方 schema 定义块级公式是 `pre.math`（`toDOM: ['pre', {class:'math'}, '$$'+text+'$$']`），
但有插件作者实测报告称 `pre.math` 在编辑器里渲染异常、应采用 `\displaystyle` 的 `span.math` 放在 `<p>` 里。
**两种说法我都无法靠读源码定论，必须在你机器上写一条含块级公式的笔记实测。**
当前实现按官方 schema 输出 `pre.math`（并在 `renderMath` 里把 `pre.math` 从 `<p>` 中拆出来）。

### 7.5 兼容性注意

- `Zotero.ItemPaneManager.registerInfoRow` 在 7.0.x 曾有 `is not a function` 的报错记录，
  8.0.0 起参数才完整（`position` / `multiline` / `nowrap` / `onSetData`）。
  → 代码里做**特性探测**，manifest 的 `strict_min_version` 建议定在 8.0。
- Zotero 10 破坏性变更：选择器改复数（`getSelectedCollections()`，旧的会抛错）、
  `ItemTree#collectionTreeRow` 移除、`Search#addCondition()` 对旧参数抛错。
  → 本项目当前未使用这些 API，但升级时要注意。
- **一律以解包 XPI 里的 manifest 为准**，不要信仓库里的源码 manifest（多个插件存在不一致）。
